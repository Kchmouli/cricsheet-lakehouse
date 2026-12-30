"""Paired, source-pinned fixture replay. Run each arm/date in a fresh process."""

import argparse
import gzip
import hashlib
import json
import os
import runpy
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from unittest.mock import patch

from examples.benchmark_plan import BASELINE, DEFAULT, digest, write_once

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "cricsheet_lakehouse"
FIELDS = (
    "date",
    "team",
    "opponent",
    "level",
    "gender",
    "format",
    "balls_per_over",
    "competition",
)


def peak_mib():
    if os.name == "nt":
        import ctypes as ct
        from ctypes import wintypes as wt

        class Memory(ct.Structure):
            _fields_ = [
                ("size", wt.DWORD),
                ("faults", wt.DWORD),
                ("peak", ct.c_size_t),
                ("rest", ct.c_size_t * 7),
            ]

        memory = Memory()
        memory.size = ct.sizeof(memory)
        current = ct.WinDLL("kernel32").GetCurrentProcess
        current.restype = wt.HANDLE
        read = ct.WinDLL("psapi").GetProcessMemoryInfo
        read.argtypes = [wt.HANDLE, ct.POINTER(Memory), wt.DWORD]
        if not read(current(), ct.byref(memory), memory.size):
            raise OSError("Cannot read peak working set")
        size = memory.peak
    else:
        import resource

        size = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform != "darwin":
            size *= 1024
    return round(size / 2**20, 2)


def package_digest():
    h = hashlib.sha256()
    for p in sorted(PACKAGE.rglob("*.py")):
        h.update(p.relative_to(PACKAGE).as_posix().encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def pin(root, out):
    plan = json.loads((out / "plan.json").read_text())
    if plan["baseline"] != BASELINE:
        raise ValueError("Wrong baseline")
    for name, sha in plan["inputs"].items():
        if digest(out / "inputs" / name) != sha:
            raise ValueError(f"{name} changed")
    for name, sha in plan["archives"].items():
        if digest(root / "landing" / name / "source.zip") != sha:
            raise ValueError("Source drift")
    if any(p.name not in plan["inputs"] for p in (out / "inputs").iterdir()):
        raise ValueError(
            "Keep owner state, configurations and extra inputs outside replay"
        )
    lock = {
        "plan": digest(out / "plan.json"),
        "current": package_digest(),
        "baseline": digest(out / "baseline.zip"),
        "driver": digest(Path(__file__)),
        "python": sys.version.split()[0],
    }
    write_once(out / "locked.json", lock)
    return plan, lock


def old_connections(cutoff):
    # The earlier release predates replay_day. Install the identical visibility
    # boundary on its two connections before its first catalogue query.
    restrict = runpy.run_path(str(PACKAGE / "research_cutoff.py"))["restrict"]
    original = sqlite3.connect
    stores = []

    class OldCatalog(sqlite3.Connection):
        def execute(self, sql, *args, **kw):
            cursor = super().execute(sql, *args, **kw)
            if sql == "BEGIN":
                restrict(self, stores[0], cutoff)
            return cursor

    def connect(path, *args, **kw):
        if "analytics.sqlite" in str(path):
            kw["factory"] = OldCatalog
        db = original(path, *args, **kw)
        if "insights.sqlite" in str(path):
            stores.append(db)
        return db

    return connect


def run_day(root, out, arm, fixture, lock):
    from contextlib import ExitStack

    day = date.fromisoformat(fixture["date"])
    part = fixture["split"]
    folder = out / part / arm
    folder.mkdir(exist_ok=True, parents=True)
    prior = arm == "baseline"
    if prior:
        sys.path.insert(0, str((out / "baseline.zip").resolve()))
    from cricsheet_lakehouse import editorial_rank, insight_rank

    if ("baseline.zip" in insight_rank.__file__) != prior:
        raise RuntimeError("Wrong ranking package loaded")
    plan = json.loads((out / "plan.json").read_text())
    zips = sorted(
        (root / "landing" / name / "source.zip" for name in plan["archives"]),
        key=lambda p: (-p.stat().st_size, p.parent.name),
    )
    path = folder / (day.isoformat() + ".json")
    poolfile = folder / (day.isoformat() + ".jsonl.gz")
    observed = {}
    compatibility = Counter()
    prepare = editorial_rank.prepare

    def capture(pool, *args, **kw):
        eligible = prepare(pool, *args, **kw)
        observed["eligible"] = list(eligible)
        kept = {id(c) for c in eligible}
        observed["rejected"] = Counter(
            c["kind"] + "/" + c["topic"] for c in pool if id(c) not in kept
        )
        return eligible

    with ExitStack() as stack:
        stack.enter_context(patch.object(editorial_rank, "prepare", capture))
        stack.enter_context(patch.object(insight_rank, "india_today", return_value=day))
        if prior:
            stack.enter_context(
                patch.object(sqlite3, "connect", old_connections(day.isoformat()))
            )
            # The old release raises KeyError when a rotation phase has zero
            # boundary runs. Count native failures before retrying that fact.
            original = insight_rank.storycraft.compose

            def compatible(fact, pair):
                try:
                    return original(fact, pair)
                except KeyError as error:
                    if fact["topic"] != "rotation" or error.args != ("boundary_runs",):
                        raise
                    compatibility["rotation_zero_boundary"] += 1
                    return original({**fact, "boundary_runs": 0}, pair)

            stack.enter_context(
                patch.object(insight_rank.storycraft, "compose", compatible)
            )
        start = time.perf_counter()
        report = insight_rank.shortlist(
            out / "inputs",
            limit=5,
            mix=True,
            fixtures=[{k: fixture[k] for k in FIELDS}],
            archives=zips,
            review_day=day,
            recent=set(),
            **({} if prior else {"replay_day": day}),
        )
        seconds = time.perf_counter() - start
        memory = peak_mib()
    if (
        report["latest_catalog_date"] >= fixture["date"]
        or len(observed["eligible"]) != report["eligible"]
    ):
        raise ValueError("Replay scope or pool count mismatch")
    with gzip.open(poolfile, "wt", encoding="utf8", compresslevel=1) as stream:
        for c in observed["eligible"]:
            stream.write(json.dumps(c, separators=(",", ":")) + "\n")
    report.pop("research_library", None)
    report.update(
        compatibility=compatibility,
        arm=arm,
        fixture=fixture,
        seconds=round(seconds, 4),
        peak_mib=memory,
        lock=lock,
        rejected_by_topic=observed["rejected"],
        pool_sha256=digest(poolfile),
    )
    write_once(path, report)
    print(
        day,
        arm,
        len(report["picks"]),
        len(observed["eligible"]),
        round(seconds, 2),
        memory,
        flush=True,
    )


def complete(out, f, arm, lock):
    path = out / f["split"] / arm / (f["date"] + ".json")
    if not path.exists():
        return False
    r = json.loads(path.read_text())
    if (
        r["lock"] != lock
        or r["fixture"] != f
        or r["arm"] != arm
        or r["pool_sha256"] != digest(path.with_suffix(".jsonl.gz"))
    ):
        raise ValueError("Replay result or candidate pool changed")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path, default=DEFAULT)
    parser.add_argument(
        "--split", choices=["benchmark", "holdout"], default="benchmark"
    )
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=3)
    parser.add_argument("--job", nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.job:
        arm, dt = args.job
        plan = json.loads((args.out / "plan.json").read_text())
        lock = json.loads((args.out / "locked.json").read_text())
        if package_digest() != lock["current"]:
            raise ValueError("Scoring code changed")
        f = next(f for f in plan["fixtures"] if f["date"] == dt)
        if f["split"] == "holdout" and any(
            not complete(args.out, row, version, lock)
            for row in plan["fixtures"]
            if row["split"] == "benchmark"
            for version in ("current", "baseline")
        ):
            raise ValueError("Finish the benchmark before opening the holdout")
        run_day(args.root, args.out, arm, f, lock)
        return
    plan, lock = pin(args.root, args.out)
    work = []
    for i, f in enumerate(plan["fixtures"]):
        for arm in ("baseline", "current") if i % 2 else ("current", "baseline"):
            if f["split"] != args.split:
                if args.split == "holdout" and not complete(args.out, f, arm, lock):
                    raise ValueError("Finish the benchmark before opening the holdout")
                continue
            if not complete(args.out, f, arm, lock):
                work.append((arm, f["date"]))

    def launch(task):
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "examples.independent_benchmark",
                "--root",
                str(args.root),
                "--out",
                str(args.out),
                "--job",
                *task,
            ],
            check=True,
        )

    with ThreadPoolExecutor(args.workers) as workers:
        for start in range(0, len(work), args.workers):
            list(workers.map(launch, work[start : start + args.workers]))


if __name__ == "__main__":
    main()
