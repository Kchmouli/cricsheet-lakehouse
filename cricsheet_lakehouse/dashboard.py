"""Export a local, server-free IPL dashboard from one live Gold commit."""

import argparse
import hashlib
import json
import uuid
from pathlib import Path

from . import live
from .incremental import current, read_table


def template_hash():
    return hashlib.sha256(
        Path(__file__).with_name("dashboard.html").read_bytes()
    ).hexdigest()


def champions(results):
    winners = {}
    for year, team in results:
        if year in winners:
            raise ValueError(f"Multiple IPL final winners for {year}")
        winners[year] = team
    return winners


def render(data):
    template = Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")
    encoded = json.dumps(data, separators=(",", ":"), allow_nan=False).replace(
        "<", r"\u003c"
    )
    return template.replace("/*DATA*/null", encoded)


def export(spark, root, output):
    state = current(root)
    source = Path(state["source"]) / f"commit-{state['version']:08d}.json"
    silver = json.loads(source.read_text(encoding="utf-8"))
    if silver["base"] != state["base"] or silver["batches"] != state["history"]:
        raise ValueError("Gold and Silver snapshots disagree")
    data = {"version": state["version"]}
    people, venues = set(), set()
    for name, columns in {
        "batting": "person_id runs balls dismissed fours sixes",
        "bowling": "person_id wickets legal_balls conceded maidens",
        "fielding": "person_id kind is_substitute fielder_count",
        "matchups": "batter_id bowler_id over_phase runs balls dismissals fours sixes dots",
    }.items():
        rows = live.read(spark, state, name)
        keys = ["year", "venue_id", "opponent", "innings_role", "team", "match_id"]
        records = []
        for row in rows.select(*keys, *columns.split()).toLocalIterator():
            if row[6] is None:
                continue
            people.add(row[6])
            if name == "matchups":
                people.add(row[7])
            venues.add(row[1])
            records.append(tuple(row))
        data[name] = records
    for name, table, key, ids in [
        ("people", "dim_person", "person_id", people),
        ("venues", "dim_venue", "venue_id", venues),
    ]:
        labels = read_table(spark, silver, table).select(key, "unique_name", "name")
        data[name] = {r[0]: r[1] or r[2] for r in labels.collect() if r[0] in ids}
    finals = live.read(spark, state, "results").where("stage='Final' and outcome='W'")
    data["champions"] = champions(finals.select("year", "team").collect())
    data["league"] = [r.asDict() for r in live.standings(spark, state).collect()]
    if not data["batting"] or not data["league"]:
        raise ValueError("No IPL matches in this snapshot")
    output.mkdir(exist_ok=True, parents=True)
    file = output / f"ipl-v{state['version']}-{uuid.uuid4().hex[:10]}.html"
    file.write_text(render(data), encoding="utf-8")
    print(file.resolve())
    return file


if __name__ == "__main__":
    from .spark import session

    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("data/gold/live"))
    parser.add_argument("--output", type=Path, default=Path("data/dashboards"))
    args = parser.parse_args()
    spark = session()
    try:
        export(spark, args.root, args.output)
    finally:
        spark.stop()
