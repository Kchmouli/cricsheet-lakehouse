"""Independent scorecard checks from landed JSON before Silver modelling."""
import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile

KOHLI = "ba607b88"
FIELDS = ("matches", "runs", "balls", "hundreds", "fifties", "fours", "sixes")


def batting(doc, person_id):
    info = doc["info"]
    ids = info["registry"]["people"]
    if not any(ids.get(n) == person_id for team in info["players"].values() for n in team):
        return None
    result = Counter(matches=1)
    for inn in doc["innings"]:
        if inn.get("super_over"):
            continue
        score = 0
        for over in inn.get("overs", []):
            for delivery in over["deliveries"]:
                if ids[delivery["batter"]] != person_id:
                    continue
                runs = delivery["runs"]
                score += runs["batter"]
                result["balls"] += "wides" not in delivery.get("extras", {})
                if not runs.get("non_boundary"):
                    result["fours"] += runs["batter"] == 4
                    result["sixes"] += runs["batter"] == 6
        result["runs"] += score
        result["hundreds"] += score >= 100
        result["fifties"] += 50 <= score < 100
    return result


def aggregate(documents, person_id):
    totals = defaultdict(Counter)
    for match_id, doc in documents:
        info = doc["info"]
        if info.get("event", {}).get("name") != "Indian Premier League":
            continue
        year = info["dates"][0][:4]
        if not "2008" <= year <= "2026" or match_id == "1473495":
            continue
        result = batting(doc, person_id)
        if result:
            totals[year].update(result)
            totals["Career"].update(result)
    return {year: {key: stats[key] for key in FIELDS} for year, stats in totals.items()}


def documents(run):
    with ZipFile(run / "source.zip") as archive:
        for name in archive.namelist():
            if name.endswith(".json"):
                raw = archive.read(name)
                if b"Indian Premier League" in raw:
                    yield name[:-5], json.loads(raw)


def compare(actual, reference):
    with reference.open(encoding="utf-8") as src:
        expected = {row["year"]: {k: int(row[k]) for k in FIELDS} for row in csv.DictReader(src)}
    if not expected or set(actual) != set(expected):
        raise ValueError(f"Season mismatch: {set(actual) ^ set(expected)}")
    return [(year, key, stats[key], expected[year][key])
            for year, stats in actual.items() for key in FIELDS
            if stats[key] != expected[year][key]]


def discrepancies(errors):
    # IPL Match 34, 25 April 2012: Kohli captained at the toss but no ball
    # was bowled. Preserve both source and official counts without inventing a row.
    known = {("2012", "matches", 15, 16), ("Career", "matches", 282, 283)}
    return [item for item in errors if item not in known]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    actual = aggregate(documents(args.run), KOHLI)
    errors = compare(actual, Path("tests/kohli_ipl.csv"))
    print(json.dumps(dict(actual=actual, differences=errors), sort_keys=True))
    raise SystemExit(bool(discrepancies(errors)))
