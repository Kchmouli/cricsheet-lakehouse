"""Suggest seven days of stories from a local fixture request list."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path
from zipfile import BadZipFile

from .scout import scout
from .timing import away_option, eligible, india_today


def reviewed(path):
    if not path.exists():
        return set()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        return {
            Path(folder).name
            for (folder,) in db.execute("SELECT DISTINCT folder FROM decisions")
            if Path(folder).name.isdecimal()
        }


def choose(options, used, players, last, previous, seen):
    ordered = []
    for item in options:
        mode, name = item["pick"].split(":", 1)
        if item["match_id"] in used or name in players:
            continue
        ordered.append(
            (
                (
                    (tuple(item["fixture"]), mode, item["value"]) in seen,
                    mode == previous.get(tuple(item["fixture"])),
                    mode == last,
                    Fraction(item["equal_or_higher"], item["eligible_innings"]),
                    item["match_id"],
                ),
                item,
            )
        )
    return min(ordered, key=lambda pair: pair[0])[1] if ordered else None


def week(db, archives, requests, plan, history, *, today=None, away=()):
    today = today or india_today()
    start = date.fromisoformat(plan["start"])
    days = {(start + timedelta(days=i)).isoformat(): [] for i in range(7)}
    cache = {}
    for r in requests:
        day = r["date"]
        if (
            day not in days
            or not eligible(date.fromisoformat(day), today, away)
            or r["format"] not in ("ODI", "T20")
            or r["balls_per_over"] != 6
        ):
            continue
        teams = tuple(sorted((r["team"], r["opponent"])))
        level = r["level"]
        comp = None if level == "international" else r["competition"]
        key = (teams, r["format"], r["gender"], level, comp)
        if key not in cache:
            cache[key] = scout(
                db,
                archives,
                teams,
                r["format"],
                r["gender"],
                limit=None,
                before=today.isoformat(),
                level=level,
                competition=comp,
            )
        days[day].append(cache[key])
    used = set(history)
    for folder in [*plan["days"].values(), *plan.get("reserves", [])]:
        if folder:
            used.add(Path(folder).name)
    players = set()
    last = None
    previous = {}
    seen = set()
    report = []
    for day, pools in days.items():
        target = date.fromisoformat(day)
        if not eligible(target, today, away):
            report.append(
                {
                    "day": day,
                    "reason": "past" if target < today else "deferred",
                    "suggestion": None,
                    "existing_draft": None,
                }
            )
            continue
        options = [
            {
                **c,
                "fixture": pool["teams"],
                "gender": pool["gender"],
                "format": pool["format"],
                "eligible_matches": pool["eligible_matches"],
                "catalog_matches": pool["catalog_matches"],
            }
            for pool in pools
            for c in pool["candidates"]
        ]
        pick = choose(options, used, players, last, previous, seen)
        fallback = plan["days"].get(day)
        if pick:
            used.add(pick["match_id"])
            last, name = pick["pick"].split(":", 1)
            players.add(name)
            seen.add((tuple(pick["fixture"]), last, pick["value"]))
            previous[tuple(pick["fixture"])] = last
            reason = "candidate"
        else:
            reason = "no fresh candidate" if pools else "no supported fixture"
        report.append(
            {
                "day": day,
                "reason": reason,
                "generated_on": today.isoformat(),
                "advance": (target - today).days > 1,
                "suggestion": pick,
                "existing_draft": fallback,
            }
        )
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("requests", type=Path)
    p.add_argument("plan", type=Path)
    p.add_argument("--archive", type=Path, action="append", required=True)
    p.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    p.add_argument("--ledger", type=Path, default=Path("data/owner-decisions.sqlite"))
    away_option(p)
    args = p.parse_args()
    try:
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            report = week(
                db,
                args.archive,
                json.loads(args.requests.read_text(encoding="utf-8-sig")),
                json.loads(args.plan.read_text(encoding="utf-8-sig")),
                reviewed(args.ledger),
                away=args.away_date,
            )
        print(
            json.dumps(
                {"ledger_present": args.ledger.exists(), "days": report}, indent=2
            )
        )
    except (KeyError, ValueError, OSError, sqlite3.Error, BadZipFile) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
