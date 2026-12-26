"""Build local preview drafts from an editorial JSON schedule."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from zipfile import BadZipFile

from .context import METRICS, context
from .discover import shortlist, sources
from .social import scoped_story

REQUIRED = {"date", "competition", "gender", "level", "format", "balls_per_over"}
OPTIONAL = {"team", "opponent", "player", "last_seasons", "metric"}


def schedule(rows, today, days):
    if not isinstance(rows, list) or days < 1:
        raise ValueError("Use a JSON array and a positive window")
    selected = []
    seen = set()
    for index, row in enumerate(rows, 1):
        if (
            not isinstance(row, dict)
            or REQUIRED - row.keys()
            or row.keys() - REQUIRED - OPTIONAL
        ):
            raise ValueError(f"Missing or unknown fields in row {index}")
        for k, v in row.items():
            if k in ("last_seasons", "balls_per_over"):
                if type(v) is not int or v < 1:
                    raise ValueError(f"Invalid {k} in row {index}")
            elif not isinstance(v, str) or not v.strip() or v != v.strip():
                raise ValueError(f"Invalid {k} in row {index}")
        if "metric" in row and row["metric"] not in METRICS:
            raise ValueError(f"Unknown metric in row {index}")
        if "opponent" in row and "team" not in row:
            raise ValueError(f"Missing team in row {index}")
        day = date.fromisoformat(row["date"])
        key = json.dumps(row, sort_keys=True)
        if 0 <= (day - today).days < days and key not in seen:
            selected.append((day, row))
            seen.add(key)
    return sorted(selected, key=lambda pair: pair[0])


def preview(db, row, today, archives, limit, history, fresh=False):
    filters = {k: v for k, v in row.items() if k != "date"}
    cutoff = today - timedelta(days=1)
    report = context(db, as_of=cutoff.isoformat(), **filters)
    scope = report["scope"]
    if archives or scope["format"] in ("Test", "MDM"):
        if not archives:
            raise ValueError("Supply --archive to check multi-day end dates")
        needed = {
            r["match_id"]: r["sha256"]
            for c in report["candidates"]
            for r in c["evidence"]
        }
        for mid, doc in sources(needed, archives):
            if max(map(date.fromisoformat, doc["info"]["dates"])) >= today:
                raise ValueError(f"Match {mid} overlaps the preview cutoff")
    shortlist(report, history, limit, fresh=fresh)
    title = row["competition"]
    if "team" in row:
        title += " / " + row["team"]
    if "opponent" in row:
        title += " vs " + row["opponent"]
    scope["preview"] = f"Preview for {row['date']} | {title}."
    scope["schedule"] = row
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schedule", type=Path)
    parser.add_argument("--today", type=date.fromisoformat, default=date.today())
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--limit", type=int, default=2)
    parser.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument(
        "--history", type=Path, default=Path("data/story-reviews.sqlite")
    )
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--archive", type=Path, action="append")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--channel", default="msedge")
    args = parser.parse_args()
    try:
        if args.limit < 1:
            raise ValueError("Use a positive limit")
        rows = schedule(
            json.loads(args.schedule.read_text(encoding="utf-8-sig")),
            args.today,
            args.days,
        )
        if not rows:
            print("No scheduled previews in this window")
            return
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("BEGIN")
            if args.out:
                args.out.mkdir(parents=True, exist_ok=False)
            for index, (day, row) in enumerate(rows, 1):
                try:
                    report = preview(
                        db,
                        row,
                        args.today,
                        args.archive,
                        args.limit,
                        args.history,
                        args.fresh,
                    )
                except ValueError as exc:
                    print(f"{day} {row['competition']} skipped: {exc}")
                    continue
                scope = report["scope"]
                if not report["candidates"]:
                    print(scope["preview"], "No eligible stories")
                    continue
                for c in report["candidates"]:
                    print(scoped_story(c, scope)[-1], c["review_key"])
                if args.out:
                    from .social import render

                    render(
                        report,
                        scope["first"][:4] + "-" + scope["last"][:4],
                        args.out / f"{day}-{index:03d}",
                        args.channel,
                    )
    except (ValueError, OSError, sqlite3.Error, ImportError, BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
