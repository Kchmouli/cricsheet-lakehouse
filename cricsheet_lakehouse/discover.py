"""Find descriptive T20 chase comparisons for local editorial review."""

import argparse
import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from . import tournament
from .catalog import pressure_rows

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


def discover(db, minimum=100, limit=10, scope=SCOPE, params=()):
    if minimum < 1 or (limit is not None and limit < 1):
        raise ValueError("Minimum balls and limit must be positive")
    if db.execute("PRAGMA user_version").fetchone()[0] < 5:
        raise ValueError("Refresh the catalog to schema 5")
    version = db.execute("SELECT version FROM checkpoint").fetchone()
    if not version:
        raise ValueError("Catalog has no checkpoint")
    total, eligible = db.execute(
        f"""SELECT count(*),sum(EXISTS(
        SELECT 1 FROM batter_pressure b WHERE b.match_id=m.match_id))
        FROM matches m WHERE {scope}""",
        params,
    ).fetchone()
    cursor = db.execute(
        f"""SELECT match_id,date,season,sha256,player_id,player,band,
        b.runs,b.balls,b.dismissals FROM matches JOIN batter_pressure b USING(match_id)
        JOIN innings i USING(match_id) JOIN figures f USING(match_id,player_id,number,team)
        WHERE {scope} AND i.number=2 AND band IN (8,12)
        ORDER BY date,match_id,band,player_id""",
        params,
    )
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
                    "player_id": pid,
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


def matched(rows, exclude=None):
    """Give both bands the same mix of overs and wickets in hand."""
    groups = defaultdict(lambda: {8: [0, 0], 12: [0, 0]})
    for mid, band, over, wickets, runs, balls in rows:
        if mid == exclude:
            continue
        t = groups[over, wickets][band]
        t[0] += runs
        t[1] += balls
    weighted = [0.0, 0.0]
    weight = cells = 0
    for pair in groups.values():
        common = min(pair[8][1], pair[12][1])
        if not common:
            continue
        cells += 1
        weight += common
        for i, band in enumerate((8, 12)):
            runs, balls = pair[band]
            weighted[i] += common * runs / balls
    if not weight:
        return None
    a, b = (100 * x / weight for x in weighted)
    return {
        "shared_contexts": cells,
        "overlap_weight": weight,
        "sr_8_to_under_10": round(a, 2),
        "sr_12_plus": round(b, 2),
        "gap": round(b - a, 2),
    }


def sources(needed, archives):
    found = set()
    for path in archives:
        with ZipFile(path) as archive:
            for mid in sorted(needed.keys() - found):
                try:
                    raw = archive.read(mid + ".json")
                except KeyError:
                    continue
                if hashlib.sha256(raw).hexdigest() != needed[mid]:
                    continue
                found.add(mid)
                yield mid, json.loads(raw)
    missing = needed.keys() - found
    if missing:
        raise ValueError(
            f"Missing matching source for {len(missing)} fixtures including {min(missing)}"
        )


def add_context(report, archives):
    needed = {
        r["match_id"]: r["sha256"] for c in report["candidates"] for r in c["evidence"]
    }
    matches = {}
    for mid, doc in sources(needed, archives):
        chase = doc["innings"][1]
        people = doc["info"]["registry"]["people"]
        data = defaultdict(list)
        for (name, band, over, wickets), stats in pressure_rows(
            chase, chase["target"]["runs"], 20, by_context=True
        ).items():
            data[people[name], band].append([over, wickets, *stats])
        matches[mid] = data
    for c in report["candidates"]:
        rows = []
        for r in c["evidence"]:
            mid, band = r["match_id"], r["band"]
            parts = matches[mid][r["player_id"], band]
            if [sum(x[i] for x in parts) for i in (2, 3, 4)] != [
                r["runs"],
                r["balls"],
                r["dismissals"],
            ]:
                raise ValueError(f"Pressure totals disagree for {mid}")
            r["contexts"] = [
                {
                    "over": o,
                    "wickets_left": w,
                    "runs": runs,
                    "balls": balls,
                    "dismissals": outs,
                }
                for o, w, runs, balls, outs in parts
            ]
            rows.extend(
                (mid, band, o, w, runs, balls) for o, w, runs, balls, _ in parts
            )
        result = matched(rows)
        c["matched"] = result
        if result:
            checks = [matched(rows, mid) for mid in sorted({r[0] for r in rows})]
            gaps = [x["gap"] for x in checks if x]
            result["leave_one_out_range"] = (
                [min(gaps), max(gaps)] if len(gaps) == len(checks) else None
            )
            result["stable_direction"] = len(gaps) == len(checks) and all(
                g * result["gap"] > 0 for g in gaps
            )
            result["meets_minimum_weight"] = (
                result["overlap_weight"] >= report["minimum_balls_per_band"]
            )


def review_key(candidate):
    sources = sorted({(r["match_id"], r["sha256"]) for r in candidate["evidence"]})
    digest = hashlib.sha256(json.dumps(sources).encode()).hexdigest()
    return candidate["id"] + "@" + digest[:16]


def shortlist(report, history, limit, *, fresh=False, reviewed=None, archives=None):
    """Filter before limiting. Only explicit reviews persist, after archive checks."""
    if limit < 1:
        raise ValueError("Limit must be positive")
    seen = set()
    if history.exists():
        with closing(
            sqlite3.connect(history.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            seen = {row[0] for row in db.execute("SELECT story FROM story_reviews")}
    candidates = report["candidates"]
    keys = {review_key(c): c["id"] for c in candidates}
    if reviewed:
        if reviewed not in keys:
            raise ValueError("Unknown or stale review key. Run discovery again.")
        seen.add(keys[reviewed])
    for c in candidates:
        c["review_key"] = review_key(c)
        c["reviewed"] = c["id"] in seen
    report["reviewed_count"] = sum(c["reviewed"] for c in candidates)
    report["candidates"] = [c for c in candidates if not fresh or not c["reviewed"]][
        :limit
    ]
    if archives:
        add_context(report, archives)
    if reviewed:
        history.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(history)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS story_reviews(story TEXT PRIMARY KEY, review_key TEXT NOT NULL, reviewed_at TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            db.execute(
                "INSERT OR IGNORE INTO story_reviews(story,review_key) VALUES (?,?)",
                (keys[reviewed], reviewed),
            )


def response_report(db, topic, archives, minimum=50, scope=SCOPE, params=()):
    from .responses import responses

    if not archives or minimum < 1:
        raise ValueError("Responses require --archive and a positive minimum")
    needed = dict(
        db.execute(f"SELECT match_id,sha256 FROM matches WHERE {scope}", params)
    )
    if not needed:
        raise ValueError("No tournament matches found")
    if topic == "finishing":
        from .finishing import finishing

        eligible = dict(
            db.execute(
                f"""SELECT match_id,sha256 FROM matches m WHERE {scope}
            AND EXISTS (SELECT 1 FROM batter_pressure b WHERE b.match_id=m.match_id)""",
                params,
            )
        )
        return finishing(minimum, len(needed), eligible, sources(eligible, archives))
    if topic == "collapse":
        from .collapse import collapses

        return collapses(minimum, needed, sources(needed, archives))
    if topic in ("dependency", "rotation"):
        from .scoring import scoring

        return scoring(topic, minimum, needed, sources(needed, archives))
    return responses(topic, minimum, needed, sources(needed, archives))


def analyze(db, topic, archives, minimum, selection):
    from .team_share import team_share

    scope, params = selection["sql"], selection["params"]
    if topic == "pressure":
        data = discover(db, minimum, None, scope, params)
    elif topic == "team-share":
        data = team_share(db, minimum, scope, params)
    else:
        data = response_report(db, topic, archives, minimum, scope, params)
    return tournament.identify(data, selection)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument(
        "--topic",
        choices=(
            "pressure",
            "dots",
            "boundaries",
            "dependency",
            "rotation",
            "collapse",
            "finishing",
            "team-share",
        ),
        default="pressure",
    )
    parser.add_argument(
        "--minimum",
        type=int,
        help="Minimum observations per group (pressure 100, responses/finishing 50, dependency/rotation 500, collapse/team-share 10)",
    )
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument(
        "--archive",
        type=Path,
        action="append",
        help="Pinned source ZIPs for matching or response analysis (repeatable)",
    )
    parser.add_argument(
        "--history",
        type=Path,
        default=Path("data/story-reviews.sqlite"),
        help="Local editorial review history",
    )
    parser.add_argument(
        "--fresh", action="store_true", help="Exclude previously reviewed story IDs"
    )
    parser.add_argument(
        "--reviewed", metavar="KEY", help="Mark one displayed review key as reviewed"
    )
    parser.add_argument("--json", action="store_true")
    tournament.arguments(parser)
    args = parser.parse_args()
    try:
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("BEGIN")
            pressure = args.topic == "pressure"
            scoring = args.topic in ("dependency", "rotation")
            default = {"pressure": 100, "collapse": 10, "team-share": 10}.get(
                args.topic, 500 if scoring else 50
            )
            minimum = args.minimum if args.minimum is not None else default
            report = analyze(
                db, args.topic, args.archive, minimum, tournament.from_args(db, args)
            )
        if args.history.resolve() == args.db.resolve():
            raise ValueError("Use a separate review history")
        shortlist(
            report,
            args.history,
            args.limit,
            fresh=args.fresh,
            reviewed=args.reviewed,
            archives=args.archive if pressure else None,
        )
    except (sqlite3.Error, ValueError, OSError, BadZipFile) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(report, indent=2))
        return
    if args.topic == "team-share":
        from .team_share import display

        display(report)
        return
    if args.topic == "finishing":
        from .finishing import display_finishing

        display_finishing(report)
        return
    if args.topic == "collapse":
        from .collapse import display_collapses

        display_collapses(report)
        return
    if scoring:
        from .scoring import display_scoring

        display_scoring(report)
        return
    if not pressure:
        from .responses import display as display_responses

        display_responses(report)
        return
    print(
        f"{report['label']} | {report['eligible_chases']}/{report['fixtures']} matches included | {report['qualified']} candidates | {report['reviewed_count']} reviewed | Cricsheet"
    )
    print(
        "Strike rate at 8 to under 10 vs 12+ required (balls). Difference after removing one match at a time."
    )
    for c in report["candidates"]:
        a, b = c["required_8_to_under_10"], c["required_12_plus"]
        print(
            f"{c['player']}  {a['strike_rate']} ({a['balls']}) -> {b['strike_rate']} ({b['balls']})  {c['leave_one_out_range']}"
        )

        print(f"  {'Reviewed' if c['reviewed'] else 'New'} {c['review_key']}")
        if args.archive:
            m = c["matched"]
            if not m:
                print("  No shared contexts")
                continue
            print(
                f"  Matched SR {m['sr_8_to_under_10']} -> {m['sr_12_plus']} | gap {m['gap']} | overlap weight {m['overlap_weight']} | leave-one-out {m['leave_one_out_range']}"
            )
            if not m["meets_minimum_weight"] or not m["stable_direction"]:
                print("  Caution: low overlap or unstable direction")


if __name__ == "__main__":
    main()
