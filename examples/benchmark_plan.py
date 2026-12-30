"""Pre-register a deterministic fixture-only trial without importing the ranker."""

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

REFERENCE = "1b740e02539f9cb1498351598a434513839b8f30"
BASELINE = "312a1ba2f0c012d126e86e1f0deabc26e487386f"
SEED = "cbn-independent-v1"
DEFAULT = Path("data/blind-benchmark-final")
ASSOCIATES = {
    "Scotland",
    "Netherlands",
    "Nepal",
    "Namibia",
    "United Arab Emirates",
    "Uganda",
    "Canada",
    "Hong Kong",
    "Thailand",
}
STRATA = (
    "Test",
    "women ODI",
    "men ODI",
    "associate",
    "women T20I",
    "men T20I",
    "domestic long",
    "women club T20",
    "men club T20",
    "sparse",
)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def database(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def exclusions(db):
    examples = subprocess.check_output(
        [
            "git",
            "grep",
            "-h",
            "-o",
            "-E",
            r"20[0-9]{2}-[0-9]{2}-[0-9]{2}|[0-9]{6,7}",
            REFERENCE,
            "--",
            "tests",
            "examples",
            "*.md",
        ]
    )
    keys = set(examples.decode("utf8").splitlines())
    days = {key for key in keys if re.fullmatch(r"20\d\d-\d\d-\d\d", key)}
    days.update(
        d for mid, d in db.execute("SELECT match_id,date FROM matches") if mid in keys
    )
    return days


def classify(f):
    group = f["gender"].replace("female", "women").replace("male", "men")
    if f["level"] == "international":
        if f["format"] == "Test":
            yield "Test"
        if f["format"] == "ODI":
            yield group + " ODI"
        if f["format"] in ("T20", "IT20"):
            yield group + " T20I"
        if {f["team"], f["opponent"]} & ASSOCIATES:
            yield "associate"
    elif f["level"] == "club":
        if f["format"] == "T20":
            yield group + " club T20"
        if f["format"] in ("MDM", "ODM"):
            yield "domestic long"
    if f["starts"] == 1:
        yield "sparse"


def choose(db, excluded):
    cursor = db.execute("""SELECT date,match_id,team1 team,team2 opponent,gender,level,format,
               competition,balls_per_over,count(*) OVER(PARTITION BY date) starts
               FROM matches WHERE date BETWEEN '2021-01-01' AND '2024-12-31'
               ORDER BY date,match_id""")
    keys = [col[0] for col in cursor.description]
    rows = [dict(zip(keys, r, strict=True)) for r in cursor if r[0] not in excluded]
    taken = set()
    chosen = []
    for year in range(2021, 2025):
        for group in STRATA:

            def order(f):
                return hashlib.sha256(
                    f"{SEED}/{group}/{f['date']}/{f['match_id']}".encode()
                ).digest()

            options = [
                f
                for f in rows
                if f["date"].startswith(str(year))
                and f["date"] not in taken
                and group in classify(f)
            ]
            if not options:
                raise ValueError(f"No unused fixture for {year} {group}")
            pick = min(options, key=order)
            taken.add(pick["date"])
            chosen.append(
                dict(
                    split="holdout" if year == 2024 else "benchmark",
                    stratum=group,
                    **pick,
                )
            )
    return sorted(chosen, key=lambda x: x["date"])


def write_once(path, data):
    content = json.dumps(data, sort_keys=True, indent=2) + "\n"
    if path.exists():
        if path.read_text(encoding="utf8") != content:
            raise ValueError(
                f"Existing {path.name} differs. Use a fresh output directory."
            )
        return
    with path.open("x", encoding="utf8") as stream:
        stream.write(content)


def freeze(root, out):
    out.mkdir(exist_ok=True, parents=True)
    inputs = out / "inputs"
    inputs.mkdir(exist_ok=True)
    for filename in ("analytics.sqlite", "insights.sqlite"):
        copy = inputs / filename
        if not copy.exists():
            with (
                closing(database(root / filename)) as src,
                closing(sqlite3.connect(copy)) as dst,
            ):
                src.backup(dst)
    with closing(database(inputs / "analytics.sqlite")) as db:
        excluded = exclusions(db)
        fixtures = choose(db, excluded)
        archives = sorted(
            (root / "landing").glob("*/source.zip"),
            key=lambda p: (-p.stat().st_size, p.parent.name),
        )
        if not archives:
            raise ValueError("No source archives")
        info = {
            "seed": SEED,
            "excluded_dates": len(excluded),
            "baseline": BASELINE,
            "reference": REFERENCE,
            "catalog": dict(
                db.execute(
                    "SELECT version,max(date) FROM checkpoint CROSS JOIN matches"
                ).fetchall()
            ),
            "inputs": {p.name: digest(p) for p in sorted(inputs.glob("*.sqlite"))},
            "archives": {p.parent.name: digest(p) for p in archives},
            "fixtures": fixtures,
        }
    write_once(out / "plan.json", info)
    if not (out / "baseline.zip").exists():
        subprocess.run(
            [
                "git",
                "archive",
                "--format=zip",
                "-o",
                str(out / "baseline.zip"),
                BASELINE,
                "cricsheet_lakehouse",
            ],
            check=True,
        )
    print("plan", digest(out / "plan.json"), len(fixtures), len(excluded))
    print(
        [
            (f["date"], f["stratum"], f["format"])
            for f in fixtures
            if f["split"] == "benchmark"
        ]
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path, default=DEFAULT)
    args = parser.parse_args()
    freeze(args.root, args.out)
