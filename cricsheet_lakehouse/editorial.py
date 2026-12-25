"""Produce a local, topic-balanced T20 review queue."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from zipfile import BadZipFile

from . import tournament
from .discover import add_context, analyze, shortlist

MINIMUM = {
    "pressure": 100,
    "finishing": 50,
    "dots": 50,
    "boundaries": 50,
    "rotation": 500,
    "dependency": 500,
    "team-share": 10,
    "collapse": 10,
}


UNITS = {
    "pressure": "overlap weight",
    "dots": "smaller group attempts",
    "boundaries": "smaller group attempts",
    "finishing": "balls faced",
    "dependency": "balls faced",
    "rotation": "opportunities",
    "team-share": "team innings",
    "collapse": "assessed collapses",
}


def describe(topic, c):
    """Return the exposure used for scoring and a factual preview."""
    if topic == "pressure":
        m = c["matched"]
        return (
            m["overlap_weight"],
            f"Matched SR {m['sr_8_to_under_10']} at 8 to under 10 required vs {m['sr_12_plus']} at 12+",
        )
    if topic == "finishing":
        return (
            c["balls"],
            f"{c['runs']} off {c['balls']} at 12+ required in overs 19-20, {c['striker_outs']} striker outs",
        )
    if topic in ("dots", "boundaries"):
        n, a, m, b = c["counts"]
        label = (
            "after one vs three dots"
            if topic == "dots"
            else "conceded after a non-boundary vs a boundary"
        )
        return min(
            n, m
        ), f"Next-ball boundary rate {label} in the same over: {a}/{n} vs {b}/{m}"
    if topic == "collapse":
        return (
            c["assessed"],
            f"{c['recovered']}/{c['assessed']} first-innings collapses followed by 12+ runs without loss in 12 balls",
        )
    if topic == "team-share":
        return (
            c["team_innings"],
            f"{c['share_pct']}% of {c['team']} runs in {c['season']} ({c['runs']}/{c['team_runs']})",
        )
    if topic == "rotation":
        return (
            c["denominator"],
            f"Changed strike on {c['numerator']}/{c['denominator']} eligible non-boundary deliveries",
        )
    return c["counts"][
        "balls"
    ], f"{c['rate_pct']}% of runs in boundaries ({c['numerator']}/{c['denominator']})"


def rank_topic(topic, items):
    if topic == "pressure":
        items = [
            c
            for c in items
            if c["matched"]
            and c["matched"]["stable_direction"]
            and c["matched"]["meets_minimum_weight"]
        ]
        items.sort(
            key=lambda c: (-min(map(abs, c["matched"]["leave_one_out_range"])), c["id"])
        )
    for i, c in enumerate(items):
        sample, preview = describe(topic, c)
        position = 80 * (1 - i / max(1, len(items) - 1))
        support = 20 * min(1, sample / (2 * MINIMUM[topic]))
        yield {
            **c,
            "topic": topic,
            "preview": preview,
            "topic_rank": i + 1,
            "topic_size": len(items),
            "sample": sample,
            "sample_unit": UNITS[topic],
            "minimum": MINIMUM[topic],
            "rank_points": round(position, 2),
            "sample_points": round(support, 2),
            "priority": round(position + support, 2),
        }


def select(items, limit):
    """One pick per topic per pass. Avoid repeating a player or franchise."""
    ranked = sorted(items, key=lambda c: (-c["priority"], c["topic_rank"], c["id"]))
    selected = []
    seen = set()
    while len(selected) < limit:
        topics = set()
        for c in ranked:
            subjects = {(k, c[k]) for k in ("team", "player_id") if k in c}
            subjects.add(("id", c["id"]))
            if c["topic"] in topics or subjects & seen:
                continue
            selected.append(c)
            topics.add(c["topic"])
            seen.update(subjects)
            if len(selected) == limit:
                break
        if not topics:
            break
    return selected


def queue(db, archives, history, limit, selection=None):
    selection = selection or tournament.resolve(db)
    if limit < 1:
        raise ValueError("Limit must be positive")
    report = {
        "source": "Cricsheet https://cricsheet.org/",
        "topics": {},
        "candidates": [],
    }
    report["competition"] = selection["info"]
    report["label"] = selection["label"]
    for topic, minimum in MINIMUM.items():
        data = analyze(db, topic, archives, minimum, selection)
        if topic == "pressure":
            report["catalog_version"] = data["catalog_version"]
            add_context(data, archives)
        ranked = list(rank_topic(topic, data.pop("candidates")))
        report["topics"][topic] = {**data, "eligible": len(ranked)}
        report["candidates"].extend(ranked)
    shortlist(report, history, max(1, len(report["candidates"])), fresh=True)
    report["available"] = len(report["candidates"])
    report["candidates"] = select(report["candidates"], limit)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument(
        "--history", type=Path, default=Path("data/story-reviews.sqlite")
    )
    parser.add_argument("--archive", type=Path, action="append", required=True)
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--json", action="store_true")
    tournament.arguments(parser)
    args = parser.parse_args()
    try:
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("BEGIN")
            report = queue(
                db,
                args.archive,
                args.history,
                args.limit,
                tournament.from_args(db, args),
            )
    except (ValueError, OSError, sqlite3.Error, BadZipFile) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(report, indent=2))
        return
    print(
        f"{report['label']} | {report['available']} eligible unreviewed | Cricsheet | editorial priorities only"
    )
    for i, c in enumerate(report["candidates"], 1):
        print(f"{i}. {c['topic']} | {c.get('player') or c['team']} | {c['preview']}")
        print(
            f"   {c['priority']} points | topic rank {c['topic_rank']}/{c['topic_size']} | {c['sample_unit']} {c['sample']} (minimum {c['minimum']})"
        )
        print(f"   {c['review_key']}")


if __name__ == "__main__":
    main()
