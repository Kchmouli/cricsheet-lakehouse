"""Check source coverage before making time-sensitive cricket claims."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import BadZipFile

from . import incremental, landing, operations
from .scorecard import compare_card, validate_card
from .timing import IST


def changes(known, incoming):
    result = {k: [] for k in ("new", "revised", "conflict", "older")}
    for mid, item in incoming.items():
        old = known.get(mid)
        if old is None:
            kind = "new"
        elif item["revision"] > old["revision"]:
            kind = "revised"
        elif item["revision"] < old["revision"]:
            kind = "older"
        elif item["sha256"] != old["sha256"]:
            kind = "conflict"
        else:
            continue
        result[kind].append(mid)
    return result


def coverage(db, today, fixtures):
    if not isinstance(fixtures, list):
        raise TypeError("Expected a fixture array")
    latest = db.execute("SELECT max(date) FROM matches").fetchone()[0]
    lag = (today - date.fromisoformat(latest)).days if latest else None
    issues = []
    if lag is None or not 0 <= lag <= 1:
        issues.append("Check latest catalog match date")
    missing = []
    checked = 0
    results = []
    for row in fixtures:
        day = date.fromisoformat(row["date"])
        has_result = "expected_winner" in row
        if "scorecard" in row:
            if not has_result:
                raise ValueError("Scorecard requires a sourced winner")
            validate_card(row)
        if has_result != ("result_url" in row):
            raise ValueError("Supply both expected_winner and result_url")
        if has_result:
            source = urlsplit(row["result_url"])
            if (
                source.scheme != "https"
                or not source.hostname
                or source.username is not None
            ):
                raise ValueError("Provide a public HTTPS result URL")
            if (
                row["expected_winner"] not in (row["team"], row["opponent"])
                or day > today
            ):
                raise ValueError(
                    "Expected a completed match with a participating winner"
                )
        elif day >= today:
            continue
        a, b = row["team"], row["opponent"]
        if not a or not b or a == b:
            raise ValueError("Expected two different teams")
        checked += 1
        found = db.execute(
            """SELECT winner,match_id FROM matches WHERE date=? AND gender=? AND level=? AND format=?
        AND (level='international' OR competition=?) AND
        ((team1=? AND team2=?) OR (team1=? AND team2=?))""",
            (
                day.isoformat(),
                row["gender"],
                row["level"],
                row["format"],
                row["competition"],
                a,
                b,
                b,
                a,
            ),
        ).fetchall()
        if has_result:
            if not found:
                state = "missing"
            elif len(found) > 1:
                state = "ambiguous"
            elif found[0][0] == row["expected_winner"]:
                state = "matched"
            else:
                state = "conflict"
            differences = []
            if "scorecard" in row and len(found) == 1:
                differences = compare_card(db, found[0][1], row["scorecard"])
                if differences:
                    state = "conflict"
            results.append(
                {
                    "date": row["date"],
                    "team": a,
                    "opponent": b,
                    "expected_winner": row["expected_winner"],
                    "result_url": row["result_url"],
                    "catalog_winners": [w for w, _ in found],
                    "comparison": state,
                    "scorecard_checked": "scorecard" in row and len(found) == 1,
                    "differences": differences,
                }
            )
        if not found:
            missing.append(row)
    if any(r["comparison"] in ("conflict", "ambiguous") for r in results):
        issues.append("Check disputed or ambiguous official results")
    if missing:
        issues.append("Confirm missing fixtures, postponements or publication delays")
    if fixtures and not checked:
        issues.append("No past fixtures supplied for comparison")
    return {
        "today_ist": today.isoformat(),
        "latest_match": latest,
        "lag_days": lag,
        "fixtures_checked": checked,
        "result_checks": results,
        "unmatched": missing,
        "issues": issues,
    }


def assess(root, at, fixtures, feed=None):
    latest = operations.health(root, at)
    with closing(
        sqlite3.connect(
            (root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        db.execute("BEGIN")
        version = db.execute("SELECT version FROM checkpoint").fetchone()
        if not version or version[0] != latest["version"]:
            raise ValueError("Catalog version mismatch")
        report = coverage(db, at.astimezone(IST).date(), fixtures)
    report.update(
        refresh_started=latest["started"],
        feed=latest["feed"],
        version=latest["version"],
    )
    if at - datetime.fromisoformat(latest["started"]) >= timedelta(hours=24):
        report["issues"].append("Refresh is at least 24 hours old")
    if feed:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.zip"
            landing.download(landing.BASE + landing.FEEDS[feed], path)
            incoming, _ = landing.inspect_archive(path)
        state = incremental.current(root / "incremental")
        if state["version"] != latest["version"]:
            raise ValueError("Snapshot changed during probe")
        diff = changes(state["matches"], incoming)
        report.update(probe=feed, probe_matches=len(incoming), changes=diff)
        if any(diff.values()):
            report["issues"].append("Review source changes before use")
    report["status"] = "HOLD" if report["issues"] else "PASS"
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--fixtures", type=Path, help="Expected completed fixture requests")
    p.add_argument("--probe", choices=sorted(landing.FEEDS))
    args = p.parse_args()
    try:
        fixtures = (
            json.loads(args.fixtures.read_text(encoding="utf-8-sig"))
            if args.fixtures
            else []
        )
        if args.fixtures and not fixtures:
            raise ValueError("Empty fixture list")
        report = assess(args.root, operations.now(), fixtures, args.probe)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
        sqlite3.Error,
        BadZipFile,
    ) as exc:
        p.error(str(exc))
    print(json.dumps(report, indent=2))
    return int(report["status"] == "HOLD")


if __name__ == "__main__":
    raise SystemExit(main())
