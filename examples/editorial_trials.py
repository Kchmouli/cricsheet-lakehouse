"""Replay fixture-only editorial selection from the local snapshot, without owner state."""

import argparse
import json
import sqlite3
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from datetime import date
from pathlib import Path

from cricsheet_lakehouse import editorial_rank, insight_rank

# Strata use only fixture metadata. Do not select on scores, winners or editorial results.
GROUPS = {
    "IPL": "competition='Indian Premier League'",
    "BBL": "competition='Big Bash League'",
    "WPL": "competition='Women''s Premier League'",
    "women T20I": "gender='female' AND level='international' AND format IN ('T20','IT20')",
    "men T20I": "gender='male' AND level='international' AND format IN ('T20','IT20')",
    "Tests": "format='Test'",
    "ODI": "format='ODI'",
    "associate": "level='international' AND (team1 IN ('Nepal','Scotland','Namibia','Netherlands','United Arab Emirates') OR team2 IN ('Nepal','Scotland','Namibia','Netherlands','United Arab Emirates'))",
    "domestic": "level='club' AND format IN ('MDM','ODM')",
    "knockout": "stage IN ('Final','Semi Final','Qualifier 2','Eliminator')",
    "sparse": "day_count=1",
}


def sample(db):
    chosen = {}
    for label, predicate in GROUPS.items():
        query = f"""WITH calendar AS (
        SELECT m.*,c.stage,count(*) OVER(PARTITION BY date) day_count FROM matches m
        JOIN match_context c USING(match_id) WHERE date BETWEEN '2025-01-01' AND '2026-12-15')
        SELECT date,competition,gender,level,format,balls_per_over,team1,team2
        FROM calendar WHERE {predicate} ORDER BY date,match_id"""
        available = {}
        for dt, comp, g, level, fmt, balls, a, b in db.execute(query):
            if dt not in chosen:
                available.setdefault(
                    dt,
                    {
                        "date": dt,
                        "competition": comp,
                        "gender": g,
                        "level": level,
                        "format": fmt,
                        "balls_per_over": balls,
                        "team": a,
                        "opponent": b,
                    },
                )
        candidates = list(available)
        take = 2 if label in ("men T20I", "women T20I", "domestic") else 3
        if len(candidates) < take:
            raise ValueError(f"Insufficient dates for {label}")
        for i in range(take):
            d = candidates[(2 * i + 1) * len(candidates) // (2 * take)]
            chosen[d] = (label, available[d])
    return [chosen[k] for k in sorted(chosen)]


def connect(root):
    return sqlite3.connect(
        (root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True
    )


def checked_sources(db, c, cutoff):
    ids = set(c.get("matches", [])) | set(c.get("peer_match_ids", []))
    ids.update((c.get("comparison") or {}).get("evidence_ids", []))
    for e in c.get("evidence", []):
        if "match_id" in e:
            ids.add(e["match_id"])
        ids.update(key.split("/")[0] for key in e.get("recent_ids", []))
        for key in ("streak_ids", "meeting_ids", "matches_in_scope"):
            ids.update(e.get(key, []))
        ids.update(e.get("peer_scan", {}).get("matches", []))
        for key in ("lower_pairs", "higher_ranked"):
            ids.update(row["match_id"] for row in e.get(key, []))
    ends = dict(
        db.execute(
            "SELECT match_id,end_date FROM match_dates WHERE match_id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(ids)),),
        )
    )
    if (
        not ids
        or set(ends) != ids
        or any(not d or d >= cutoff for d in ends.values())
        or c["date"] >= cutoff
    ):
        raise ValueError(f"Source cutoff failure on {cutoff} for {c['subject']}")
    return len(ids)


def replay(task):
    root, folder, batch = task
    archives = sorted(
        (root / "landing").glob("*/source.zip"), key=lambda p: -p.stat().st_size
    )
    models = {}
    for label, fixture in batch:
        day = date.fromisoformat(fixture["date"])
        start = time.monotonic()
        report = insight_rank.shortlist(
            root,
            limit=5,
            mix=True,
            fixtures=[fixture],
            archives=archives,
            replay_day=day,
            review_day=day,
            model_cache=models,
        )
        picks = report["picks"]
        with closing(connect(root)) as db:
            for c in picks:
                c["checked_sources"] = checked_sources(db, c, fixture["date"])
                c["narrative"] = editorial_rank.narrative(c)
        result = {
            "stratum": label,
            "fixture": fixture,
            "picks": picks,
            "seconds": round(time.monotonic() - start, 2),
            "catalog_version": report["catalog_version"],
            "latest": report["latest_catalog_date"],
            "diagnostics": report["advanced_diagnostics"],
            "holds": report["editorial_holds"],
        }
        (folder / f"{day}.json").write_text(
            json.dumps(result, ensure_ascii=True), encoding="utf8"
        )
        print(day, label, len(picks), result["seconds"], flush=True)


def report_summary(reports):
    picks = [c for r in reports for c in r["picks"]]
    freq = Counter(insight_rank.story_subject(c) for c in picks)
    repeated = sum(
        len(r["picks"]) - len({insight_rank.story_subject(c) for c in r["picks"]})
        for r in reports
    )
    return {
        "dates": len(reports),
        "slots": len(picks),
        "complete_days": sum(len(r["picks"]) == 5 for r in reports),
        "advanced_days": sum(
            any(c["series"] == editorial_rank.SERIES[2] for c in r["picks"])
            for r in reports
        ),
        "unique_subjects": len(freq),
        "same_day_duplicates": repeated,
        "unique_headlines": len({c.get("headline") or c["summary"] for c in picks}),
        "named_fixture": sum(bool(c.get("matchup")) for c in picks),
        "numeric_hook": sum(
            any(ch.isdigit() for ch in (c.get("headline") or c["summary"]))
            for c in picks
        ),
        **{
            k: Counter(c.get(k) for c in picks)
            for k in ("series", "topic", "format", "gender")
        },
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--out", type=Path, default=Path("data/editorial-trials/history"))
    p.add_argument("--workers", type=int, choices=(1, 2), default=1)
    p.add_argument(
        "--resume",
        action="store_true",
        help="Reuse completed dates only for unchanged code and data",
    )
    args = p.parse_args()
    with closing(connect(args.root)) as db:
        chosen = sample(db)
    args.out.mkdir(exist_ok=True, parents=True)
    paths = [args.out / (f["date"] + ".json") for _, f in chosen]
    work = [
        item
        for item, path in zip(chosen, paths, strict=True)
        if not args.resume or not path.exists()
    ]
    tasks = [
        (args.root, args.out, work[i :: args.workers]) for i in range(args.workers)
    ]
    if args.workers == 1:
        replay(tasks[0])
    else:
        with ProcessPoolExecutor(max_workers=args.workers) as workers:
            list(workers.map(replay, tasks))
    reports = [json.loads(path.read_text(encoding="utf8")) for path in paths]
    print(json.dumps(report_summary(reports), indent=2))


if __name__ == "__main__":
    main()
