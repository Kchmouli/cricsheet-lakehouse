"""Find descriptive IPL chase comparisons for local editorial review."""

import argparse
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

SCOPE = """competition='Indian Premier League' AND format='T20'
    AND level='club' AND gender='male' AND balls_per_over=6"""


def compare(records, minimum):
    """Keep only differences whose direction survives every single-match removal."""

    indexed = {(r["match_id"], r["band"]): r for r in records}
    if len(indexed) != len(records):
        raise ValueError("Duplicate match and band for one batter")

    def totals(band):
        sample = [r for r in records if r["band"] == band]
        return {
            k: sum(r[k] for r in sample) for k in ("runs", "balls", "dismissals")
        } | {"innings": sum(r["balls"] > 0 for r in sample)}

    low, high = totals(8), totals(12)
    if any(t["balls"] < minimum or t["innings"] < 10 for t in (low, high)):
        return None
    for t in (low, high):
        t["strike_rate"] = round(100 * t["runs"] / t["balls"], 2)
        t["outs_per_100"] = round(100 * t["dismissals"] / t["balls"], 2)

    def gap(exclude=None):
        def rate(t, band):
            removed = indexed.get((exclude, band))
            if removed is None:
                return 100 * t["runs"] / t["balls"]
            return 100 * (t["runs"] - removed["runs"]) / (t["balls"] - removed["balls"])

        return rate(high, 12) - rate(low, 8)

    gaps = [round(gap(mid), 2) for mid in {r["match_id"] for r in records}]
    delta = round(gap(), 2)
    if min(gaps + [delta]) <= 0 <= max(gaps + [delta]):
        return None
    return {
        "required_8_to_under_10": low,
        "required_12_plus": high,
        "strike_rate_difference": delta,
        "leave_one_out_range": [min(gaps), max(gaps)],
        "robust_gap": min(map(abs, gaps)),
    }


def discover(db, minimum=100, limit=10):
    if minimum < 1 or limit < 1:
        raise ValueError("Minimum balls and limit must be positive")
    if db.execute("PRAGMA user_version").fetchone()[0] < 5:
        raise ValueError("Refresh the catalog to schema 5")
    version = db.execute("SELECT version FROM checkpoint").fetchone()
    if not version:
        raise ValueError("Catalog has no checkpoint")
    total, eligible = db.execute(f"""SELECT count(*),sum(EXISTS(
        SELECT 1 FROM batter_pressure b WHERE b.match_id=m.match_id))
        FROM matches m WHERE {SCOPE}""").fetchone()
    cursor = db.execute(f"""SELECT match_id,date,season,sha256,player_id,player,band,
        b.runs,b.balls,b.dismissals FROM matches JOIN batter_pressure b USING(match_id)
        JOIN innings i USING(match_id) JOIN figures f USING(match_id,player_id,number,team)
        WHERE {SCOPE} AND i.number=2 AND band IN (8,12)
        ORDER BY date,match_id,band,player_id""")
    players = defaultdict(list)
    for row in cursor:
        record = dict(zip([c[0] for c in cursor.description], row, strict=True))
        players[record["player_id"]].append(record)
    candidates = []
    for pid, records in players.items():
        stats = compare(records, minimum)
        if stats:
            candidates.append(
                {
                    "id": "ipl-rr12-vs-8-" + pid,
                    "player": records[-1]["player"],
                    **stats,
                    "evidence": records,
                }
            )
    candidates.sort(key=lambda c: (-c["robust_gap"], c["id"]))
    return {
        "source": "Cricsheet https://cricsheet.org/",
        "catalog_version": version[0],
        "scope": "IPL, standard regulation chases",
        "fixtures": total,
        "eligible_chases": eligible or 0,
        "minimum_balls_per_band": minimum,
        "minimum_innings_per_band": 10,
        "players_observed": len(players),
        "qualified": len(candidates),
        "candidates": candidates[:limit],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument("--minimum", type=int, default=100)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("BEGIN")
            report = discover(db, args.minimum, args.limit)
    except (sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(report, indent=2))
        return
    print(
        f"IPL | {report['eligible_chases']}/{report['fixtures']} matches included | {report['qualified']} candidates | Cricsheet"
    )
    print(
        "Strike rate at 8 to under 10 vs 12+ required (balls). Difference after removing one match at a time."
    )
    for c in report["candidates"]:
        a, b = c["required_8_to_under_10"], c["required_12_plus"]
        print(
            f"{c['player']}  {a['strike_rate']} ({a['balls']}) -> {b['strike_rate']} ({b['balls']})  {c['leave_one_out_range']}"
        )


if __name__ == "__main__":
    main()
