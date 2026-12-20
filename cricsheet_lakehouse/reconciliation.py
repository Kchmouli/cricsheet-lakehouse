"""Compare Gold standings to the historical season references."""
import csv
from pathlib import Path

from .teams import ALIASES


def reconcile(frame, reference=Path("tests/ipl_standings.csv")):
    aliases = {**ALIASES, "Pune Warriors India": "Pune Warriors"}
    with reference.open(encoding="utf-8") as stream:
        refs = list(csv.DictReader(stream))
    years = {int(r["year"]) for r in refs}
    actual = {(r.year, r.team): r for r in frame.collect() if r.year in years}
    differences = []
    for ref in refs:
        key = int(ref["year"]), aliases.get(ref["team"], ref["team"])
        row = actual.pop(key)
        for metric in ("played","wins","losses","no_results","points","standing","nrr"):
            target = float(ref[metric]) if metric == "nrr" else int(ref[metric])
            if row[metric] != target:
                differences.append((*key,metric,row[metric],target))
    if actual:
        raise ValueError(f"Unexpected teams: {list(actual)}")
    return differences
