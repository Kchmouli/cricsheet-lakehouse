"""Build a new local Delta snapshot from one Bronze version and four registers."""
import argparse
import json
import uuid
from collections import Counter, defaultdict
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from .registers import PAIRS, read_snapshot

SCHEMAS = {
    "dim_match": """match_id STRING, revision LONG, data_version STRING, start_date DATE,
        end_date DATE, season STRING, match_type STRING, gender STRING, event_name STRING,
        team_1 STRING, team_2 STRING, venue_id STRING, venue_name STRING, city STRING,
        balls_per_over INT, scheduled_overs INT, toss_winner STRING, toss_decision STRING,
        winner STRING, result STRING, method STRING, eliminator STRING,
        margin_runs INT, margin_wickets INT, source_run STRING""",
    "match_registry": """match_id STRING, source_name STRING, source_person_id STRING,
        person_id STRING, status STRING""",
    "match_player": """match_id STRING, team STRING, squad_position INT, source_name STRING,
        source_person_id STRING, person_id STRING, status STRING""",
    "dim_person": "person_id STRING, name STRING, unique_name STRING, aliases ARRAY<STRING>, external_ids MAP<STRING,STRING>",
    "dim_player": "person_id STRING, name STRING, unique_name STRING, aliases ARRAY<STRING>, external_ids MAP<STRING,STRING>",
    "dim_venue": "venue_id STRING, name STRING, unique_name STRING, aliases ARRAY<STRING>, external_ids MAP<STRING,STRING>",
    "dim_team": "team_name STRING, matches INT",
}


def entities(tables, master, id_field):
    aliases = defaultdict(set)
    for row in tables[PAIRS[master]]:
        aliases[row["identifier"]].add(row["name"].strip())
    result = {}
    for row in tables[master]:
        key = row["identifier"]
        result[key] = {id_field: key, "name": row["name"], "unique_name": row["unique_name"],
                       "aliases": sorted(aliases[key]),
                       "external_ids": {k: v for k, v in row.items() if k.startswith("key_") and v}}
    return result


def match_rows(row, people, venues):
    info = json.loads(row["info"])
    mid = row["match_id"]
    registry = info["registry"]["people"]
    venue = info["registry"].get("venues", {}).get(info["venue"])
    if venue not in venues or not set(registry.values()).issubset(people):
        raise ValueError(f"Unregistered identity in {mid}")
    teams = info["teams"]
    if len(set(teams)) != 2 or set(info["players"]) != set(teams):
        raise ValueError(f"Inconsistent teams in {mid}")
    squad = [(team, pos, name, registry[name]) for team, names in info["players"].items()
             for pos, name in enumerate(names, 1)]
    frequency = Counter(pid for _, _, _, pid in squad)

    def identity(name, pid):
        conflict = frequency[pid] > 1
        return dict(match_id=mid, source_name=name, source_person_id=pid,
                    person_id=None if conflict else pid,
                    status="ambiguous_squad" if conflict else "resolved")

    outcome = info["outcome"]
    margin = outcome.get("by", {})
    yield "dim_match", dict(match_id=mid, revision=row["revision"], data_version=row["data_version"],
        start_date=info["dates"][0], end_date=info["dates"][-1], season=str(info["season"]),
        match_type=info["match_type"], gender=info["gender"], event_name=info.get("event", {}).get("name"),
        team_1=teams[0], team_2=teams[1], venue_id=venue, venue_name=info["venue"], city=info.get("city"),
        balls_per_over=info["balls_per_over"], scheduled_overs=info.get("overs"),
        toss_winner=info["toss"].get("winner"), toss_decision=info["toss"].get("decision"),
        winner=outcome.get("winner"), result=outcome.get("result"), method=outcome.get("method"),
        eliminator=outcome.get("eliminator"), margin_runs=margin.get("runs"),
        margin_wickets=margin.get("wickets"), source_run=row["run_id"])
    for name, pid in registry.items():
        yield "match_registry", identity(name, pid)
    for team, pos, name, pid in squad:
        yield "match_player", dict(identity(name, pid), team=team, squad_position=pos)


def stage(rows, tables, tmp):
    people = entities(tables, "people", "person_id")
    venues = entities(tables, "venues", "venue_id")
    seen, players = set(), set()
    counts, teams = Counter(), Counter()
    review = []
    with ExitStack() as stack:
        files = {name: stack.enter_context((tmp / name).open("w", encoding="utf-8"))
                 for name in SCHEMAS}

        def emit(name, record):
            files[name].write(json.dumps(record, ensure_ascii=False) + "\n")
            counts[name] += 1

        for row in rows:
            mid = row["match_id"]
            if not mid or mid in seen:
                raise ValueError(f"Invalid match ID {mid}")
            seen.add(mid)
            for name, record in match_rows(row, people, venues):
                if name == "dim_match":
                    teams.update([record["team_1"], record["team_2"]])
                elif name == "match_player":
                    if record["person_id"]:
                        players.add(record["person_id"])
                    else:
                        review.append(record)
                emit(name, record)
        if not seen:
            raise ValueError("Empty Bronze snapshot")
        for key, person in people.items():
            emit("dim_person", person)
            if key in players:
                emit("dim_player", person)
        for venue in venues.values():
            emit("dim_venue", venue)
        for team, matches in teams.items():
            emit("dim_team", dict(team_name=team, matches=matches))
    return counts, review


def build(spark, bronze, registers, root):
    from delta.tables import DeltaTable
    from pyspark.sql import functions as F

    tables = read_snapshot(registers)
    uri = bronze.resolve().as_uri()
    version = DeltaTable.forPath(spark, uri).history(1).first().version
    df = spark.read.format("delta").option("versionAsOf", version).load(uri)
    source = df.select("match_id", "revision", "data_version", "run_id",
                       F.get_json_object("raw_json", "$.info").alias("info"))
    dest = root / uuid.uuid4().hex
    with TemporaryDirectory() as folder:
        tmp = Path(folder)
        counts, review = stage(source.toLocalIterator(), tables, tmp)
        print("Staged", counts, "review", len(review), flush=True)
        dest.mkdir(parents=True)
        for name, schema in SCHEMAS.items():
            target = (dest / name).resolve().as_uri()
            data = spark.read.schema(schema).option("mode", "FAILFAST").json((tmp / name).as_uri())
            data.write.format("delta").save(target)
            actual = spark.read.format("delta").load(target).count()
            if actual != counts[name]:
                raise ValueError(f"Count mismatch for {name}")
            print(name, actual, flush=True)
    from .innings import write_innings
    summary = write_innings(spark, df, dest)
    counts["dim_innings"] = summary["slots"]
    print("dim_innings", summary, flush=True)
    report = dict(innings=summary, bronze=str(bronze), version=version, registers=str(registers),
                  counts=counts, review=review)
    pending = dest / "pending.json"
    pending.write_text(json.dumps(report, indent=2), encoding="utf-8")
    pending.rename(dest / "manifest.json")
    return dest


if __name__ == "__main__":
    from .spark import session

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("registers", type=Path)
    parser.add_argument("--bronze", type=Path, default=Path("data/bronze/historical"))
    parser.add_argument("--root", type=Path, default=Path("data/silver"))
    args = parser.parse_args()
    spark = session()
    try:
        print(build(spark, args.bronze, args.registers, args.root))
    finally:
        spark.stop()
