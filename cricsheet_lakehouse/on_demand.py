"""On-demand research from a single read-only catalog snapshot."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from .context import METRICS, context
from .insight_rank import score
from .recaps import build
from .timing import india_today


def edition_report(db, root, name, today, limit):
    config = json.loads((root / "recap-series.json").read_text(encoding="utf-8-sig"))
    selected = [item for item in config if item["id"] == name]
    if len(selected) != 1:
        raise ValueError("Choose one configured edition ID")
    entry = build(db, selected, today, None)["series"][name]
    fixtures = entry["fixtures"]
    days = [f["date"] for f in fixtures if f["state"] == "ready"]
    held = entry["state"] != "ready" or not days or max(days) >= today.isoformat()
    result = {
        "state": "hold" if held else "ready",
        "scope": {
            "edition": name,
            "recorded": len(days),
            "last": max(days, default=None),
        },
        "candidates": [],
    }
    if held:
        result["checks"] = [
            {k: f[k] for k in ("date", "team", "opponent", "state")}
            for f in fixtures
            if f["state"] not in ("ready", "cancelled")
            or f["date"] >= today.isoformat()
        ]
        result["verification"] = entry.get(
            "tournament", {"complete": entry["complete"]}
        )
        return result
    age = (today - date.fromisoformat(max(days))).days
    ranked = []
    for rank, lead in enumerate(entry["insights"], 1):
        ranked.append(
            {
                "topic": lead["topic"],
                "team": lead["team"],
                "summary": lead["summary"],
                "score": sum(score(lead, age).values()),
                "recap_rank": rank,
            }
        )
    result["candidates"] = sorted(ranked, key=lambda r: -r["score"])[:limit]
    return result


def query(root, *, edition=None, limit=5, **filters):
    """Return research only. Do not use cached recommendations or write history."""
    if not 1 <= limit <= 10:
        raise ValueError("Choose 1 to 10 results")
    today = india_today()
    filters = {k: v for k, v in filters.items() if v is not None}
    if edition is not None and filters:
        raise ValueError("Select an edition separately from scorecard filters")
    if not edition and not any(
        filters.get(k) for k in ("competition", "match_id", "team", "player", "format")
    ):
        raise ValueError("Select a competition, match, team, player, format or edition")
    uri = (root / "analytics.sqlite").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        checkpoint = db.execute("SELECT version FROM checkpoint").fetchone()
        if not checkpoint:
            raise ValueError("Initialize the catalog first")
        latest = db.execute(
            "SELECT max(date) FROM matches WHERE date<?", (today.isoformat(),)
        ).fetchone()[0]
        if edition is not None:
            report = edition_report(db, root, edition, today, limit)
        else:
            cutoff = filters.get("as_of", (today - timedelta(days=1)).isoformat())
            if date.fromisoformat(cutoff) >= today:
                raise ValueError("Use a cutoff before today in India")
            filters["as_of"] = cutoff
            raw = context(db, **filters)
            report = {"state": "research", "scope": raw["scope"], "candidates": []}
            for item in raw["candidates"][:limit]:
                fact = {
                    k: v
                    for k, v in item.items()
                    if k not in ("evidence", "headline", "repeat_index")
                }
                fact["source_matches"] = len({r["match_id"] for r in item["evidence"]})
                if fact["source_matches"] == 1:
                    fact["match_id"] = item["evidence"][0]["match_id"]
                report["candidates"].append(fact)
        return {
            "source": "Cricsheet",
            "catalog_version": checkpoint[0],
            "as_of_ist": today.isoformat(),
            "latest_catalog_date": latest,
            "catalog_lag_days": (today - date.fromisoformat(latest)).days
            if latest
            else None,
            **report,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--limit", type=int, default=5)
    for key in (
        "edition",
        "match-id",
        "competition",
        "team",
        "opponent",
        "player",
        "season",
        "gender",
        "level",
        "format",
        "since",
        "as-of",
    ):
        parser.add_argument("--" + key)
    for key in ("year", "last-seasons", "balls-per-over"):
        parser.add_argument("--" + key, type=int)
    parser.add_argument("--metric", choices=METRICS)
    parser.add_argument("--highlights", action="store_true", default=None)
    try:
        print(json.dumps(query(**vars(parser.parse_args())), indent=2))
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
