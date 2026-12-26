"""Rank player archive cards within a single catalog matchup."""

import argparse
import json
import sqlite3
from bisect import bisect_left
from collections import defaultdict
from contextlib import closing
from fractions import Fraction
from pathlib import Path
from zipfile import BadZipFile

from .discover import sources
from .moments import longest_dots, moment, running_window


def performances(doc):
    n = 20 if doc["info"]["match_type"] == "ODI" else 10
    for inn in doc["innings"]:
        if inn.get("super_over"):
            continue
        bat = defaultdict(list)
        bowl = defaultdict(list)
        for over in inn["overs"]:
            for d in over["deliveries"]:
                if "wides" not in d.get("extras", {}):
                    bat[d["batter"]].append(d["runs"]["batter"])
                bowl[d["bowler"]].append(d["runs"]["total"])
        for name, runs in bat.items():
            if len(runs) >= 2 * n:
                yield "bat", name, sum(runs[-n:]) - sum(runs[:n])
            best = running_window(runs)
            if best is not None:
                yield "running", name, best[1]
        for name, runs in bowl.items():
            yield "dots", name, longest_dots(runs)[1]


def rank(entries, player=None):
    pools = defaultdict(list)
    for mode, name, value, mid in entries:
        pools[mode].append(value)
    for pool in pools.values():
        pool.sort()
    ranked = []
    for mode, name, value, mid in entries:
        if value <= 0 or (player and player != name):
            continue
        pool = pools[mode]
        count = len(pool) - bisect_left(pool, value)
        rarity = Fraction(count, len(pool))
        if rarity <= Fraction(1, 10):
            ranked.append((rarity, mid, mode, name, value, count, len(pool)))
    return sorted(ranked)


def scout(
    db,
    archives,
    teams,
    fmt,
    gender,
    limit=5,
    player=None,
    *,
    before=None,
    level=None,
    competition=None,
):
    a, b = teams
    if a == b or (limit is not None and limit < 1):
        raise ValueError("Choose distinct teams and a positive limit")
    rows = db.execute(
        """SELECT match_id,sha256,EXISTS(
    SELECT 1 FROM batter_pressure bp WHERE bp.match_id=m.match_id)
    FROM matches m WHERE format=? AND gender=? AND
    (? IS NULL OR m.date < ?) AND (? IS NULL OR level=?) AND
    (? IS NULL OR competition=?) AND ((team1=? AND team2=?) OR (team1=? AND team2=?))""",
        (
            fmt,
            gender,
            before,
            before,
            level,
            level,
            competition,
            competition,
            a,
            b,
            b,
            a,
        ),
    ).fetchall()
    needed = {mid: digest for mid, digest, ok in rows if ok}
    entries = []
    for mid, doc in sources(needed, archives):
        entries.extend((*item, mid) for item in performances(doc))
    picks = {}
    for _, mid, mode, name, value, count, total in rank(entries, player):
        if mid in picks:
            continue
        picks[mid] = {
            "match_id": mid,
            "pick": f"{mode}:{name}",
            "value": value,
            "equal_or_higher": count,
            "eligible_innings": total,
        }
        if limit is not None and len(picks) == limit:
            break
    for mid, doc in sources({m: needed[m] for m in picks}, archives if picks else []):
        story = moment(mid, needed[mid], doc, picks[mid]["pick"])
        picks[mid].update(
            date=story["date"], title=story["slides"][0]["title"], sha256=needed[mid]
        )
    return {
        "teams": teams,
        "gender": gender,
        "format": fmt,
        "catalog_matches": len(rows),
        "eligible_matches": len(needed),
        "candidates": list(picks.values()),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("teams", nargs=2)
    p.add_argument("--format", choices=["T20", "ODI"], required=True)
    p.add_argument("--gender", choices=["male", "female"], required=True)
    p.add_argument("--archive", type=Path, action="append", required=True)
    p.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    p.add_argument("--player")
    p.add_argument("--limit", type=int, default=5)
    args = p.parse_args()
    try:
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            print(
                json.dumps(
                    scout(
                        db,
                        args.archive,
                        args.teams,
                        args.format,
                        args.gender,
                        args.limit,
                        args.player,
                    ),
                    indent=2,
                )
            )
    except (ValueError, OSError, sqlite3.Error, BadZipFile) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
