"""Run the full historical unittest suite against isolated version-zero inputs."""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .acceptance import linked_paths, manifest
from .replay import ARCHIVE_SHA256


COMMIT = "commit-00000000.json"


def verify_catalog(path, state):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        checkpoint = db.execute("SELECT version,base,history FROM checkpoint").fetchone()
        if (not checkpoint or checkpoint[0] != 0 or json.loads(checkpoint[1]) != state["base"]
                or json.loads(checkpoint[2]) != []):
            raise ValueError("Expected a version-zero catalog from the selected Silver baseline")
        if db.execute("PRAGMA user_version").fetchone()[0] != 9:
            raise ValueError("Historical regression requires catalog schema 9")
        expected = {mid: row["sha256"] for mid, row in state["matches"].items() if mid != "1473495"}
        if dict(db.execute("SELECT match_id,sha256 FROM matches")) != expected:
            raise ValueError("Catalog match identities differ from Silver")
        if db.execute("SELECT 1 FROM matches LEFT JOIN match_dates USING(match_id) "
                      "WHERE end_date IS NULL OR end_date < date LIMIT 1").fetchone():
            raise ValueError("Missing or invalid match completion dates")


def latest(paths, label):
    candidates = sorted(paths, key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)
    if not candidates:
        raise ValueError(f"No matching historical {label}")
    return candidates[0]


def gold_inputs(root, source, work, isolated):
    gold = root / "gold"
    selected = {}
    for key, pattern in {
        "GOLD_RUN": "?" * 32, "BOWLING_RUN": "bowling-*", "FIELDING_RUN": "fielding-*",
        "NRR_RUN": "nrr-*", "PHASE_MATCHUP_RUN": "phase-matchups-*",
    }.items():
        candidates = []
        for file in gold.glob(pattern + "/manifest.json"):
            data = manifest(file.parent)
            if data["version"] == 0 and Path(data["root"]).resolve() == source:
                candidates.append(file)
        selected[key] = latest(candidates, key).parent
    for key, parent, field in (("MATCHUP_RUN", "PHASE_MATCHUP_RUN", "matchups"),
                               ("TEAM_RUN", "NRR_RUN", "teams")):
        path = Path(manifest(selected[parent])[field]).resolve()
        data = manifest(path)
        if data["version"] != 0 or Path(data["root"]).resolve() != source:
            raise ValueError(f"{key} belongs to a different Silver snapshot")
        selected[key] = path
    # These two archive checks follow the manifest root to the latest commit.
    for key in ("FIELDING_RUN", "MATCHUP_RUN"):
        dest = work / key
        shutil.copytree(selected[key], dest)
        data = manifest(dest)
        data["root"] = str(isolated)
        (dest / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
        selected[key] = dest
    return selected


def prepare(root, catalog, work):
    root = root.resolve()
    source = root / "incremental"
    state = json.loads((source / COMMIT).read_text(encoding="utf-8"))
    live = json.loads((root / "gold/live" / COMMIT).read_text(encoding="utf-8"))
    base = state["base"]
    if (state["version"] != 0 or state["batches"] or live["version"] != 0 or live["history"]
            or live["base"] != base or Path(live["source"]).resolve() != source):
        raise ValueError("Live Gold and Silver baselines disagree")
    paths = linked_paths(*(Path(base[k]).parent for k in ("wicket", "ball_phase", "dim_calendar")))
    landing = Path(paths["IPL_RUN"])
    if (manifest(landing)["matches"] != state["matches"]
            or Path(paths["IPL_DELTA"]).resolve() != Path(base["raw_matches"])
            or Path(paths["SILVER_RUN"]).resolve() != Path(base["dim_match"]).parent
            or Path(paths["BALLS_RUN"]).resolve() != Path(base["deliveries"]).parent):
        raise ValueError("Linked archives and tables differ from the Silver baseline")
    with (landing / "source.zip").open("rb") as archive:
        if hashlib.file_digest(archive, "sha256").hexdigest() != ARCHIVE_SHA256:
            raise ValueError("Unexpected historical archive")
    verify_catalog(catalog, state)
    isolated, gold = work / "incremental", work / "live"
    isolated.mkdir()
    gold.mkdir()
    shutil.copyfile(source / COMMIT, isolated / COMMIT)
    live["source"] = str(isolated)
    (gold / COMMIT).write_text(json.dumps(live), encoding="utf-8")
    paths.update(gold_inputs(root, source, work, isolated))
    paths.update(CATALOG_DB=catalog.resolve(), LIVE_RUN=gold, EXPLORER_LANDING=landing.resolve().parent,
                 DASHBOARD_FILE=latest((root / "dashboards").glob("ipl-v0-*.html"), "dashboard"))
    return {key: str(value) for key, value in paths.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--catalog", type=Path, help="Schema 9 version-zero catalog")
    parser.add_argument("--check", action="store_true", help="Validate and stage inputs without running tests")
    args = parser.parse_args(argv)
    historical = args.root / "historical-schema9/analytics.sqlite"
    catalog = args.catalog or (historical if historical.is_file() else args.root / "analytics.sqlite")
    with TemporaryDirectory() as tmp:
        try:
            paths = prepare(args.root, catalog, Path(tmp))
        except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
            parser.error(str(exc))
        print("Verified historical inputs and staged version-zero manifests.", flush=True)
        if args.check:
            return 0
        with patch.dict(os.environ, paths):
            loader = unittest.TestLoader()
            suite = loader.discover("tests")
            if loader.errors:
                parser.error("\n".join(loader.errors))
            result = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.testsRun and result.wasSuccessful() and not result.skipped else 1


if __name__ == "__main__":
    raise SystemExit(main())
