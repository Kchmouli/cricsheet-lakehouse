"""Build local preview drafts from an editorial JSON schedule."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from zipfile import BadZipFile

from . import brand, tournament
from .context import METRICS, context
from .discover import add_context, analyze, shortlist, sources
from .editorial import MINIMUM, rank_topic
from .eligibility import require_draft
from .social import scoped_story
from .timing import away_option, eligible, india_today, window

REQUIRED = {"date", "competition", "gender", "level", "format", "balls_per_over"}
OPTIONAL = {"team", "opponent", "player", "last_seasons", "metric", "profile", "kind"}
MULTI = {"fourth-runs", "fourth-balls", "recovery", "pressure", "workload"}
ONE = {"control", "chase", "acceleration"}


def profile_options(row):
    mode = row.get("profile")
    if not mode:
        return {}
    if "metric" in row:
        raise ValueError("Choose a profile or a metric")
    fmt = row["format"]
    category = "domestic" if row["level"] == "club" else "international"
    if row["level"] not in ("club", "international"):
        raise ValueError("Unknown competition level")
    if fmt in ("T20", "IT20") and row["balls_per_over"] == 6 and mode in MINIMUM:
        if (
            "opponent" in row
            or ("team" in row and mode not in ("team-share", "collapse"))
            or ("player" in row and mode == "collapse")
        ):
            raise ValueError(
                "Use team only for team-share or collapse, player except for collapse, and no opponent for T20 profiles"
            )
        return {"t20": mode}
    if fmt == "T20" and row["balls_per_over"] == 5 and mode in ("control", "finish"):
        return {"hundred": mode}
    if fmt == "ODM" and mode in ONE | {"finish"}:
        return {category + "_one_day": mode}
    if fmt == "ODI" and mode in ONE:
        return {"odi": mode}
    if fmt == "MDM" and mode in MULTI:
        return {category + "_multi_day": mode}
    if fmt == "Test" and mode in MULTI:
        if mode.startswith("fourth-"):
            return {"fourth_innings": mode.split("-")[1]}
        return {"test_recovery": True} if mode == "recovery" else {"test_bowling": mode}
    raise ValueError(f"Unsupported profile {mode} for {fmt}")


def t20_report(db, row, today, archives):
    mode = row["profile"]
    selection = tournament.resolve(
        db,
        row["competition"],
        row["gender"],
        row["level"],
        row["format"],
        row.get("last_seasons"),
        before=today.isoformat(),
    )
    if not archives and mode != "team-share":
        raise ValueError("Supply --archive for this T20 profile")
    report = analyze(db, mode, archives, MINIMUM[mode], selection)
    if mode == "pressure":
        add_context(report, archives)
    report["candidates"] = list(rank_topic(mode, report["candidates"]))
    scope = selection["info"]
    scope["t20_profile"] = mode
    if "player" in row:
        name = row["player"]
        players = db.execute(
            f"SELECT DISTINCT player_id,player FROM matches JOIN figures USING(match_id) WHERE {selection['sql']}",
            selection["params"],
        ).fetchall()
        ids = {pid for pid, _ in players if pid == name} or {
            pid for pid, label in players if name.casefold() in label.casefold()
        }
        if len(ids) != 1:
            raise ValueError(f"Expected one tournament player, found {len(ids)}")
        report["candidates"] = [
            c for c in report["candidates"] if c["player_id"] in ids
        ]
    if "team" in row:
        report["candidates"] = [
            c
            for c in report["candidates"]
            if c["team"].casefold() == row["team"].casefold()
        ]
    report.update(scope=scope, topics={mode: scope})
    report.setdefault(
        "catalog_version", db.execute("SELECT version FROM checkpoint").fetchone()[0]
    )
    return report


def schedule(rows, today, days, *, away=None):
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
        if "kind" in row and row["kind"] != "evergreen":
            raise ValueError(f"Unknown editorial kind in row {index}")
        if "metric" in row and row["metric"] not in METRICS:
            raise ValueError(f"Unknown metric in row {index}")
        if "opponent" in row and "team" not in row:
            raise ValueError(f"Missing team in row {index}")
        profile_options(row)
        day = date.fromisoformat(row["date"])
        key = json.dumps(row, sort_keys=True)
        if (
            0 <= (day - today).days < days
            and key not in seen
            and (away is None or eligible(day, today, away))
        ):
            selected.append((day, row))
            seen.add(key)
    return sorted(selected, key=lambda pair: pair[0])


def preview(db, row, today, archives, limit, history, fresh=False):
    filters = {k: v for k, v in row.items() if k not in ("date", "profile", "kind")}
    if row["competition"] == "International head-to-head":
        if (
            row["level"] != "international"
            or not row.get("opponent")
            or not row.get("team")
            or "profile" in row
            or "last_seasons" in row
        ):
            raise ValueError(
                "International head-to-head requires both teams and basic metrics across events"
            )
        filters.pop("competition")
    cutoff = today - timedelta(days=1)
    options = profile_options(row)
    if "t20" in options:
        report = t20_report(db, row, today, archives)
    else:
        if "hundred" in options or (
            row["format"] in ("Test", "MDM")
            and row.get("profile") in {"pressure", "workload", "recovery"}
        ):
            filters["archives"] = archives
        report = context(db, as_of=cutoff.isoformat(), **filters, **options)
    require_draft(report["scope"])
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
    if row.get("kind") == "evergreen":
        scope["preview"] = f"Cricket history | {title}."
    scope["schedule"] = row
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schedule", type=Path)
    parser.add_argument("--today", type=date.fromisoformat, default=india_today())
    away_option(parser)
    parser.add_argument("--days", type=int, default=2)
    parser.add_argument("--limit", type=int, default=2)
    parser.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument(
        "--history", type=Path, default=Path("data/story-reviews.sqlite")
    )
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--archive", type=Path, action="append")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--channel", default="msedge")
    brand.option(parser)
    args = parser.parse_args()
    if args.days < 1:
        parser.error("Positive days required")
    args.days = (
        max(args.days, window(args.today, args.away_date))
        if args.away_date
        else args.days
    )
    if args.today > india_today():
        parser.error(
            "Future --today is not allowed. Use --away-date for unavailable dates."
        )
    try:
        if args.limit < 1:
            raise ValueError("Use a positive limit")
        rows = schedule(
            json.loads(args.schedule.read_text(encoding="utf-8-sig")),
            args.today,
            args.days,
            away=args.away_date,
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
                        brand_dir=args.brand_dir,
                    )
    except (ValueError, OSError, sqlite3.Error, ImportError, BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
