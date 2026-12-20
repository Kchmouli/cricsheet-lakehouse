"""Capture and validate the four linked Cricsheet identity CSVs."""
import argparse
import csv
import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from .landing import download

BASE = "https://cricsheet.org/register/"
PAIRS = {"people": "names", "venues": "venue_names"}
FILES = (*PAIRS, *PAIRS.values())


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_csv(path, master):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames or []
        required = {"identifier", "name"} | ({"unique_name"} if master else set())
        if not required.issubset(fields) or len(fields) != len(set(fields)):
            raise ValueError(f"Invalid columns in {path.name}")
        rows = list(reader)
    if not rows:
        raise ValueError(f"Empty register: {path.name}")
    seen = set()
    for row in rows:
        if (None in row or None in row.values() or not row["name"].strip()
                or not re.fullmatch("[a-f0-9]{8}", row["identifier"])):
            raise ValueError(f"Malformed row in {path.name}: {row}")
        if master and (row["identifier"] in seen or not row["unique_name"].strip()):
            raise ValueError(f"Invalid master identity in {path.name}: {row}")
        seen.add(row["identifier"])
    return rows


def validate(folder):
    tables = {name: read_csv(folder / f"{name}.csv", name in PAIRS) for name in FILES}
    for master, aliases in PAIRS.items():
        ids = {r["identifier"] for r in tables[master]}
        unknown = {r["identifier"] for r in tables[aliases]} - ids
        if unknown:
            raise ValueError(f"{aliases} missing master IDs: {sorted(unknown)[:10]}")
    return tables


def read_snapshot(folder):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for name in FILES:
        if digest(folder / f"{name}.csv") != manifest["files"][name]["sha256"]:
            raise ValueError(f"Checksum mismatch: {name}")
    tables = validate(folder)
    if any(len(rows) != manifest["files"][name]["rows"] for name, rows in tables.items()):
        raise ValueError("Register counts differ from manifest")
    return tables


def capture(root):
    root.mkdir(exist_ok=True, parents=True)
    now = datetime.now(UTC)
    run = now.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex
    with TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "snapshot"
        stage.mkdir()
        for name in FILES:
            download(BASE + name + ".csv", stage / f"{name}.csv")
        tables = validate(stage)
        files = {name: dict(url=BASE + name + ".csv", rows=len(rows),
                            sha256=digest(stage / f"{name}.csv"))
                 for name, rows in tables.items()}
        manifest = dict(run_id=run, started_at=now.isoformat(), files=files)
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        stage.rename(root / run)
    return root / run


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data/registers"))
    snapshot = capture(parser.parse_args().root)
    print(snapshot)
    print({k: len(v) for k, v in read_snapshot(snapshot).items()})
