"""Read-only shortlist benchmark. Run with python -m examples.benchmark_editorial."""

import argparse
import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from cricsheet_lakehouse import insight_rank


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--schedule", type=Path)
    parser.add_argument("--day", type=date.fromisoformat, default=date(2026, 12, 29))
    args = parser.parse_args()
    path = args.schedule or args.root / "fixture-week2.json"
    days = {args.day.isoformat(), (args.day + timedelta(days=1)).isoformat()}
    fixtures = [
        r for r in json.loads(path.read_text(encoding="utf-8-sig")) if r["date"] in days
    ]
    archives = sorted(
        (args.root / "landing").glob("*/source.zip"), key=lambda p: -p.stat().st_size
    )
    if not fixtures or not archives:
        parser.error("Provide scheduled fixtures for this window and source archives")
    with patch.object(insight_rank, "india_today", return_value=args.day):
        start = perf_counter()
        report = insight_rank.shortlist(
            args.root,
            limit=10,
            mix=True,
            fixtures=fixtures,
            archives=archives,
            review_day=args.day,
        )
        seconds = perf_counter() - start
    picks = report["picks"]
    print(
        json.dumps(
            {
                "as_of": report["as_of"],
                "latest": report["latest_catalog_date"],
                "version": report["catalog_version"],
                "fixtures": [
                    [r["date"], r.get("team"), r.get("opponent"), r["gender"]]
                    for r in fixtures
                ],
                "elapsed_seconds": round(seconds, 2),
                "sources": report["source_counts"],
                "holds": report["editorial_holds"],
                "duplicate_subjects": len(picks)
                - len({insight_rank.story_subject(c) for c in picks}),
                "mix": {
                    field: Counter(c.get(field) for c in picks)
                    for field in (
                        "analysis_level",
                        "gender",
                        "format",
                        "competition",
                        "topic",
                    )
                },
                "picks": [
                    [
                        c["subject"],
                        c["topic"],
                        c["selection_score"],
                        c.get("headline") or c["summary"],
                    ]
                    for c in picks
                ],
                "library": [
                    [c["subject"], c["topic"]]
                    for c in report.get("research_library", [])
                ],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
