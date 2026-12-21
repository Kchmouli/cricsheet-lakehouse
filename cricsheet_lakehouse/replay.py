"""Rebuild the historical IPL dashboard and Explorer from local raw inputs."""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from . import api
from .acceptance import linked_paths, manifest

ARCHIVE_SHA256 = "525475c3570c8b9905dbd215d6cc15bd51307ef0497b0af5e7fe5942c28c8ff2"


def single(root, pattern):
    paths = list(root.glob(pattern))
    if len(paths) != 1:
        raise ValueError(f"Expected one {pattern} under {root}, found {len(paths)}")
    return paths[0]


def run(archive, registers, root):
    root = root.resolve()
    archive, registers = archive.resolve(strict=True), registers.resolve(strict=True)
    logs = root / "logs"
    root.mkdir(parents=True, exist_ok=False)
    logs.mkdir(exist_ok=True)
    landing = root / "landing"
    silver = root / "silver"
    bronze = root / "bronze/historical"
    state = root / "incremental"
    live = root / "gold/live"
    dashboard = root / "dashboards"

    def stage(name, *args):
        print("Starting", name, flush=True)
        start = time.monotonic()
        with (logs / (name + ".log")).open("w", encoding="utf-8") as stream:
            subprocess.run(
                [sys.executable, "-m", "cricsheet_lakehouse." + name, *map(str, args)],
                check=True,
                stdout=stream,
                stderr=subprocess.STDOUT,
            )
        print(name, round(time.monotonic() - start, 1), "seconds", flush=True)

    stage("__main__", "--archive", archive, "--root", landing)
    if manifest(single(landing, "*"))["sha256"] != ARCHIVE_SHA256:
        raise ValueError(
            "Expected the December 2026 regression archive. See REPLAY.md."
        )
    stage("bronze", single(landing, "*"), "--target", bronze)
    stage("silver", registers, "--bronze", bronze, "--root", silver)
    source = single(landing, "*")
    base = single(silver, "?" * 32)
    if (
        manifest(source)["source"] != archive.as_uri()
        or Path(manifest(base)["registers"]).resolve() != registers
    ):
        raise ValueError("Replay inputs differ")
    stage("deliveries", base)
    balls = single(silver, "balls-*")
    stage("wickets", balls)
    stage("phases", balls, source)
    stage("dimensions", base)
    deps = [single(silver, name + "-*") for name in ("events", "phases", "dimensions")]
    linked_paths(*deps)
    stage("incremental", source, "--root", state, "--baseline", *deps)
    stage("live", "--source", state, "--root", live)
    stage("dashboard", "--root", live, "--output", dashboard)
    stage("catalog", "--root", root)
    return check(root)


def check(root):
    source = manifest(single(root / "landing", "*"))
    db = root / "analytics.sqlite"
    payload = json.JSONDecoder().raw_decode(
        single(root / "dashboards", "ipl-*.html")
        .read_text(encoding="utf-8")
        .split("const D=", 1)[1]
    )[0]
    exported_runs = sum(r[7] for r in payload["batting"] if r[6] == "ba607b88")

    def rows(route, **params):
        return api.fetch(db, "/v1/" + route, params)["rows"]

    output = single(root / "dashboards", "ipl-*.html")
    player = rows("players", competition="Indian Premier League", player_id="ba607b88")[
        0
    ]
    scores = rows("innings", match_id="1384439")
    report = {
        "archive_sha256": source["sha256"],
        "landed": source["match_count"],
        "deliveries": manifest(single(root / "silver", "balls-*"))["deliveries"],
        "catalog_matches": sum(row["matches"] for row in rows("scopes", limit=500)),
        "ipl_runs": player["runs"],
        "final_scores": [row["runs"] for row in scores],
        "dashboard_bytes": output.stat().st_size,
        "dashboard_ipl_runs": exported_runs,
        "finals": len(payload["champions"]),
    }
    if (
        report["archive_sha256"] != ARCHIVE_SHA256
        or report["landed"] != 23646
        or report["deliveries"] != 11894730
        or report["finals"] != 19
        or exported_runs != report["ipl_runs"]
        or report["catalog_matches"]
        != report["landed"] - int("1473495" in source["matches"])
        or report["final_scores"] != [240, 241]
        or report["ipl_runs"] != 9336
        or not report["dashboard_bytes"]
    ):
        raise ValueError(f"Historical snapshot mismatch: {report}")
    (root / "replay.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("registers", type=Path)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    print(run(args.archive, args.registers, args.root))
