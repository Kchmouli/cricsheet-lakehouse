"""Run the repository's full snapshot acceptance suite, disallowing skips."""
import argparse
import json
import os
import time
import unittest
from pathlib import Path


def manifest(path):
    return json.loads((path / "manifest.json").read_text(encoding="utf-8"))


def linked_paths(events, phases, dimensions):
    event, phase, dims = map(manifest, (events, phases, dimensions))
    balls = Path(event["balls_run"])
    if balls.resolve() != Path(phase["balls_run"]).resolve():
        raise ValueError("Phase and event snapshots use different deliveries")
    ball = manifest(balls)
    silver = Path(ball["silver_run"])
    if silver.resolve() != Path(dims["silver_run"]).resolve():
        raise ValueError("Dimensions and deliveries use different Silver runs")
    base = manifest(silver)
    landing = Path(phase["landing"])
    if not (manifest(landing)["match_count"] == dims["matches"] == base["counts"]["dim_match"]):
        raise ValueError("Match counts differ across snapshots")
    if not (event["entries"] == ball["wicket_entries"] and
            base["innings"]["entries"] == ball["deliveries"] == sum(phase["phases"].values())):
        raise ValueError("Event or phase counts differ across snapshots")
    return dict(SILVER_RUN=str(silver), BALLS_RUN=str(balls), IPL_RUN=str(landing),
                IPL_DELTA=base["bronze"], EVENTS_RUN=str(events), PHASE_RUN=str(phases),
                DIMENSIONS_RUN=str(dimensions), TEST_SPARK="1")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for table in ("events", "phases", "dimensions"):
        parser.add_argument(table, type=Path)
    args = parser.parse_args()
    paths = linked_paths(args.events, args.phases, args.dimensions)
    os.environ.update(paths)
    start = time.monotonic()
    suite = unittest.defaultTestLoader.discover("tests")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    passed = bool(result.testsRun and result.wasSuccessful() and not result.skipped)
    report = dict(passed=passed, tests=result.testsRun, skipped=len(result.skipped),
                  failures=len(result.failures), errors=len(result.errors), inputs=paths,
                  seconds=round(time.monotonic()-start, 2))
    out = Path("data") / f"acceptance-{time.time_ns()}.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(out, report, flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
