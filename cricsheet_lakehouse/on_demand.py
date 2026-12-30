"""On-demand research from a single read-only catalog snapshot."""

import argparse
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from zipfile import BadZipFile

from .eligibility import RATE_RULES, require_draft
from .context import METRICS, context
from .discover import review_key, sources
from .fixtures import FEEDS
from .insight_rank import score
from .recaps import build
from .timing import india_today


def selection_key(scope, item):
    data = json.dumps([scope, item], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()[:24]


def checked_card(raw, filters, key, archives, today):
    """Revalidate the chosen evidence before any browser or file operations."""
    require_draft(raw["scope"])
    items = [c for c in raw["candidates"] if selection_key(raw["scope"], c) == key]
    if len(items) != 1:
        raise ValueError("Unknown or changed selection. Run research again.")
    item = items[0]
    needed = {r["match_id"]: r["sha256"] for r in item["evidence"]}
    for _, doc in sources(needed, archives):
        if max(doc["info"]["dates"]) >= today.isoformat():
            raise ValueError("Only completed historical dates can be exported")
    scope = {**raw["scope"], "on_demand": {"filters": filters, "selection": key}}
    card = {**item, "review_key": review_key(item)}
    return {
        **raw,
        "candidates": [card],
        "scope": scope,
        "topics": {card["topic"]: scope},
    }


def edition_report(db, root, name, today, limit):
    config = json.loads((root / "recap-series.json").read_text(encoding="utf-8-sig"))
    term = name.strip().casefold()
    if not term:
        raise ValueError("Choose a nonempty edition ID")
    selected = [item for item in config if item["id"].casefold() == term] or [
        item for item in config if item["id"].casefold().startswith(term + " ")
    ]
    if len(selected) != 1:
        options = [item["id"] for item in selected or config]
        raise ValueError(f"Choose one configured edition ID from {options}")
    name = selected[0]["id"]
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
                "selection": selection_key([name, fixtures], lead),
            }
        )
    result["candidates"] = sorted(ranked, key=lambda r: -r["score"])[:limit]
    return result


def query(root, *, edition=None, limit=5, **filters):
    """Return research only. Do not use cached recommendations or write history."""
    return _run(root, edition, limit, filters, None)


def export_selected(
    root,
    *,
    select,
    out,
    edition=None,
    limit=5,
    channel="msedge",
    brand_dir=None,
    **filters,
):
    if not select or not out:
        raise ValueError("Supply both --select and --out for one local draft")
    if Path(out).exists():
        raise ValueError("Choose a new output folder")
    kind, report = _run(root, edition, limit, filters, select)
    if kind == "edition":
        from .series import export

        export(report, Path(out), channel, brand_dir=brand_dir)
    else:
        from .social import render

        scope = report["scope"]
        render(
            report,
            scope["first"][:4] + "-" + scope["last"][:4],
            Path(out),
            channel,
            brand_dir=brand_dir,
        )
    return {
        "selection": select,
        "local_draft": str(out),
        "status": "pending owner review",
    }


def _run(root, edition, limit, filters, select):
    if not 1 <= limit <= 10:
        raise ValueError("Choose 1 to 10 results")
    today = india_today()
    filters = {k: v for k, v in filters.items() if v is not None}
    if edition is not None and filters:
        raise ValueError("Select an edition separately from scorecard filters")
    if "matchup" in filters:
        if "team" in filters or "opponent" in filters:
            raise ValueError("Choose --matchup for both sides or --team for one side")
        pair = filters.pop("matchup")
        if (
            not isinstance(pair, (list, tuple))
            or len(pair) != 2
            or not all(isinstance(t, str) and t.strip() for t in pair)
        ):
            raise ValueError("Supply two team names")
        filters.update(team=pair[0].strip(), opponent=pair[1].strip(), both_sides=True)
    if "competition" in filters:
        aliases = {k: v[0] for k, v in FEEDS.items() if v[0]}
        aliases.update(ilt20="International League T20", smat="Syed Mushtaq Ali Trophy")
        name = filters["competition"].strip()
        filters["competition"] = aliases.get(name.casefold(), name)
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
        metadata = {
            "source": "Cricsheet",
            "catalog_version": checkpoint[0],
            "as_of_ist": today.isoformat(),
            "latest_catalog_date": latest,
            "catalog_lag_days": (today - date.fromisoformat(latest)).days
            if latest
            else None,
        }
        if edition is not None:
            report = edition_report(db, root, edition, today, limit)
        else:
            cutoff = filters.get("as_of", (today - timedelta(days=1)).isoformat())
            if date.fromisoformat(cutoff) >= today:
                raise ValueError("Use a cutoff before today in India")
            filters["as_of"] = cutoff
            archives = (
                sorted(
                    (root / "landing").glob("*/source.zip"),
                    key=lambda p: -p.stat().st_size,
                )
                if filters.get("response")
                else None
            )
            raw = context(db, archives=archives, **filters)
            report = {"state": "research", "scope": raw["scope"], "candidates": []}
            if filters.get("metric") in RATE_RULES:
                if select is not None:
                    require_draft(raw["scope"])
                report["candidates"] = raw["candidates"][:limit]
                return {**metadata, **report}
            # Count before limiting so a tie across the cutoff remains visible.
            positions = {}
            if not filters.get("player"):
                for item in raw["candidates"]:
                    if item["topic"] in METRICS and "total" in item:
                        totals = positions.setdefault(item["topic"], {})
                        totals[item["total"]] = totals.get(item["total"], 0) + 1
            for item in raw["candidates"][:limit]:
                fact = {
                    k: v
                    for k, v in item.items()
                    if k not in ("evidence", "headline", "repeat_index")
                }
                if item["topic"] in positions:
                    totals = positions[item["topic"]]
                    fact["sample_rank"] = 1 + sum(
                        count for value, count in totals.items() if value > item["total"]
                    )
                    fact["joint_leaders"] = totals[item["total"]] if fact["sample_rank"] == 1 else 0
                    fact["tied"] = totals[item["total"]] > 1
                fact["selection"] = selection_key(raw["scope"], item)
                fact["source_matches"] = len({r["match_id"] for r in item["evidence"]})
                if fact["source_matches"] == 1:
                    fact["match_id"] = item["evidence"][0]["match_id"]
                report["candidates"].append(fact)
        if select is not None:
            chosen = [r for r in report["candidates"] if r["selection"] == select]
            if len(chosen) != 1:
                raise ValueError(
                    "Selection missing or changed. Rerun the same research query."
                )
            archives = sorted(
                (root / "landing").glob("*/source.zip"), key=lambda p: -p.stat().st_size
            )
            if edition is not None:
                from .recap_draft import compose

                request = {
                    "kind": "series",
                    "id": report["scope"]["edition"],
                    "ranks": [chosen[0]["recap_rank"]],
                }
                return "edition", compose(db, root, request, today, archives)
            return "card", checked_card(raw, filters, select, archives, today)
        return {**metadata, **report}


def main():
    if sys.argv[1:2] == ["locations"]:
        from .locations import main as locations_main
        return locations_main(sys.argv[2:])
    if sys.argv[1:2] == ["career"]:
        from .career import main as career_main
        return career_main(sys.argv[2:])
    if sys.argv[1:2] == ["critical"]:
        from .critical_draft import main as critical_main
        return critical_main(sys.argv[2:])
    if sys.argv[1:2] == ["matchup"]:
        from .critical_draft import matchup_main
        return matchup_main(sys.argv[2:])
    if sys.argv[1:2] == ["strategic"]:
        from .strategic_projects import main as strategic_main
        return strategic_main(sys.argv[2:])
    if sys.argv[1:2] == ["wpl"]:
        from .wpl_research import main as wpl_main
        return wpl_main(sys.argv[2:])
    if sys.argv[1:2] == ["coverage-profiles"]:
        from .coverage_profile import main as coverage_profile_main
        sys.argv = [sys.argv[0], *sys.argv[2:]]
        return coverage_profile_main()
    if sys.argv[1:2] == ["spells"]:
        from .bowling_spells import main as spells_main
        return spells_main(sys.argv[2:])
    if sys.argv[1:2] and sys.argv[1] in ("toss", "knockout", "form"):
        from .descriptive_analytics import main as descriptive_main
        return descriptive_main(sys.argv[1:])

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument(
        "--matchup",
        nargs=2,
        metavar=("TEAM", "OPPONENT"),
        help="Include players from both teams in their head-to-head matches",
    )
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
    parser.add_argument(
        "--response",
        choices=("dots", "boundaries"),
        help="Compare same-over next-delivery boundary rates in a T20 competition",
    )
    parser.add_argument("--metric", choices=(*METRICS, *RATE_RULES))
    parser.add_argument("--highlights", action="store_true", default=None)
    parser.add_argument("--select", help="Selection key from the same query")
    parser.add_argument(
        "--out", type=Path, help="New local folder for one selected draft"
    )
    parser.add_argument("--channel", default="msedge")
    parser.add_argument("--brand-dir", type=Path)
    args = vars(parser.parse_args())
    options = {key: args.pop(key) for key in ("select", "out", "channel", "brand_dir")}
    try:
        if options["select"] is not None or options["out"] is not None:
            result = export_selected(**args, **options)
        else:
            result = query(**args)
        print(json.dumps(result, indent=2))
    except (
        OSError,
        ValueError,
        KeyError,
        sqlite3.Error,
        ImportError,
        BadZipFile,
    ) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
