"""Local single-writer incremental Silver with immutable Delta batches."""
import argparse
import hashlib
import json
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from . import bronze, deliveries, dimensions, phases, silver, wickets
from .acceptance import linked_paths
from .registers import read_snapshot

LOCAL = ("dim_match", "match_player", "match_registry", "dim_innings",
         "deliveries", "wicket", "wicket_fielder", "innings_phase",
         "innings_powerplay", "ball_phase")
SHARED = ("dim_person", "dim_venue", "dim_team", "dim_player", "dim_calendar", "dim_series")
TABLES = ("raw_matches",) + LOCAL + SHARED
RAW = """match_id STRING, data_version STRING, revision LONG, sha256 STRING,
         raw_json STRING, source_file STRING, feed STRING, run_id STRING, ingested_at STRING"""


def classify(previous, incoming):
    counts = Counter()
    changed = {}
    for key, new in incoming.items():
        old = previous.get(key)
        action = bronze.classify(old, new)
        counts[action] += 1
        if action in ("conflict", "schema_change", "unsupported"):
            raise ValueError(f"Review {key}: {action}")
        if action in ("updated", "inserted"):
            changed[key] = dict(action=action, before=old, after=new)
    return dict(counts), changed


def current(root):
    commits = sorted(root.glob("commit-*.json"))
    if not commits:
        raise ValueError("Initialize a baseline first")
    return json.loads(commits[-1].read_text(encoding="utf-8"))


def publish(root, state):
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / (uuid.uuid4().hex + ".pending")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    # Hard link creates the commit atomically without clobbering another writer.
    path = root / f"commit-{state['version']:08d}.json"
    path.hardlink_to(tmp)
    tmp.unlink()


def delta(spark, path, version=0):
    return spark.read.format("delta").option("versionAsOf", version).load(
        Path(path).resolve().as_uri())


def initialize(spark, root, events, phase, dims):
    if list(root.glob("commit-*.json")):
        raise ValueError("Baseline already initialized")
    env = linked_paths(events, phase, dims)
    base = Path(env["SILVER_RUN"])
    manifest = json.loads((base / "manifest.json").read_text())
    mapping = {"raw_matches": env["IPL_DELTA"]}
    for path, names in [(base, tuple(silver.SCHEMAS) + ("dim_innings",)),
                        (Path(env["BALLS_RUN"]), ("deliveries",)),
                        (events, ("wicket", "wicket_fielder")),
                        (phase, ("innings_phase", "innings_powerplay", "ball_phase")),
                        (dims, ("dim_series", "dim_calendar"))]:
        for name in names:
            mapping[name] = str((path / name).resolve())
    mapping["raw_matches"] = str(Path(mapping["raw_matches"]).resolve())
    previous = {}
    for row in delta(spark, mapping["raw_matches"], manifest["version"]).select(
            "match_id", "revision", "data_version", "sha256").collect():
        item = row.asDict()
        previous[item.pop("match_id")] = item
    if previous != json.loads((Path(env["IPL_RUN"]) / "manifest.json").read_text())["matches"]:
        raise ValueError("Bronze differs from the accepted landing manifest")
    registers = Path(manifest["registers"]).resolve()
    read_snapshot(registers)
    publish(root, dict(version=0, base=mapping, bronze_version=manifest["version"],
                       registers=str(registers), matches=previous, batches=[]))


def read_table(spark, state, name):
    """Read all tables in a query using the same captured state dictionary."""
    if name not in TABLES:
        raise KeyError(name)
    if name in SHARED and state["batches"]:
        return delta(spark, Path(state["batches"][-1]["path"]) / name)
    version = state["bronze_version"] if name == "raw_matches" else 0
    data = delta(spark, state["base"][name], version)
    for batch in state["batches"]:
        ids = list(batch["ids"])
        if not ids:
            continue
        new = delta(spark, Path(batch["path"]) / name)
        data = data.where(~data.match_id.isin(ids)).unionByName(new)
    return data


def shared(spark, state, save):
    from pyspark.sql import functions as F
    matches = dimensions.keyed_matches(read_table(spark, state, "dim_match")).cache()
    try:
        start, end, n = matches.selectExpr("min(start_date)", "max(end_date)",
                                           "count(distinct match_id)").first()
        if n != len(state["matches"]) or matches.count() != n:
            raise ValueError("Match coverage failed")
        save("dim_calendar", dimensions.calendar(spark, start, end))
        save("dim_series", dimensions.series(matches))
        teams = matches.selectExpr("explode(array(team_1,team_2)) as team_name")
        save("dim_team", teams.groupBy("team_name").agg(F.count("*").cast("int").alias("matches")))
        ids = read_table(spark, state, "match_player").where("person_id is not null")
        people = read_table(spark, state, "dim_person")
        save("dim_player", people.join(ids.select("person_id").distinct(), "person_id", "left_semi"))
    finally:
        matches.unpersist()


def apply_run(spark, root, landing, registers=None):
    state = current(root)
    meta = bronze.verify(landing)
    counts, changed = classify(state["matches"], meta["matches"])
    ref = Path(registers or state["registers"]).resolve()
    refresh = str(ref) != state["registers"]
    if not changed and not refresh:
        return dict(version=state["version"], actions=counts)
    masters = read_snapshot(ref)
    dest = (root / "batches" / uuid.uuid4().hex).resolve()
    at = datetime.now(UTC).isoformat()
    state["version"] += 1
    state["registers"] = str(ref)
    state["batches"].append(dict(path=str(dest), ids=sorted(changed)))
    state["matches"].update({key: v["after"] for key, v in changed.items()})
    report = dict(version=state["version"], actions=counts, changes=changed,
                  source=str(landing.resolve()), at=at, register_snapshot=str(ref))

    def save(name, frame):
        frame.write.format("delta").save((dest / name).as_uri())
        return delta(spark, dest / name)

    with TemporaryDirectory() as tmp:
        tmp = Path(tmp)

        def lines(path, schema):
            return spark.read.schema(schema).option("mode", "FAILFAST").json(path.as_uri())

        if changed:
            with ZipFile(landing / "source.zip") as z, (tmp / "raw").open("w", encoding="utf-8") as raw, (
                    tmp / "phase").open("w", encoding="utf-8") as intervals:
                for mid, change in changed.items():
                    name = mid + ".json"
                    payload = z.read(name)
                    if hashlib.sha256(payload).hexdigest() != change["after"]["sha256"]:
                        raise ValueError(f"Changed payload for {mid}")
                    row = dict(match_id=mid, **change["after"], raw_json=payload.decode("utf-8-sig"),
                               source_file=name, feed=meta["feed"], run_id=meta["run_id"], ingested_at=at)
                    raw.write(json.dumps(row) + "\n")
                    for ctx in phases.contexts(mid, payload):
                        intervals.write(json.dumps(ctx) + "\n")
            source = save("raw_matches", lines(tmp / "raw", RAW))
            info = source.selectExpr("match_id", "revision", "data_version", "run_id",
                                     "get_json_object(raw_json, '$.info') as info")
            _, review = silver.stage(info.toLocalIterator(), masters, tmp)
            report["review"] = review
            for name in ("dim_match", "match_registry", "match_player"):
                save(name, lines(tmp / name, silver.SCHEMAS[name]))
            from .innings import innings
            slots = save("dim_innings", innings(source))
            reg = delta(spark, dest / "match_registry")
            balls = save("deliveries", deliveries.flatten(source, reg))
            if balls.isEmpty() and not slots.where("delivery_entries > 0").count():
                report["delivery_checks"] = dict(deliveries=0, wicket_entries=0, invalid_slots=0)
            else:
                report["delivery_checks"] = deliveries.audit(balls, slots)
            w, f = wickets.transform(balls, reg)
            report["event_checks"] = wickets.validate(save("wicket", w), save("wicket_fielder", f),
                                                      report["delivery_checks"]["wicket_entries"])
            policy = save("innings_phase", phases.rules(lines(tmp / "phase", phases.CONTEXT),
                          slots, delta(spark, dest / "dim_match")))
            save("innings_powerplay", policy.selectExpr(*phases.SLOT, "explode(ranges) as p")
                 .selectExpr(*phases.SLOT, "p.*"))
            bp = save("ball_phase", phases.classify(balls, policy))
            if bp.count() != report["delivery_checks"]["deliveries"] or policy.count() != slots.count():
                raise ValueError("Phase coverage failed")
        for name, master, key in [("dim_person", "people", "person_id"), ("dim_venue", "venues", "venue_id")]:
            path = tmp / name
            if not changed:
                with path.open("w", encoding="utf-8") as out:
                    for row in silver.entities(masters, master, key).values():
                        out.write(json.dumps(row) + "\n")
            frame = save(name, lines(path, silver.SCHEMAS[name]))
            if refresh:
                table, col = ("match_registry", "source_person_id") if master == "people" else ("dim_match", key)
                used = read_table(spark, state, table).selectExpr(f"{col} as {key}").distinct()
                if used.dropna().join(frame, key, "left_anti").limit(1).count():
                    raise ValueError(f"Register update would orphan {key}")
        shared(spark, state, save)
    (dest / "manifest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    publish(root, state)
    return dict(version=state["version"], actions=counts, manifest=str(dest / "manifest.json"))

def main():
    from .spark import session
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("landing", type=Path)
    parser.add_argument("--root", type=Path, default=Path("data/incremental"))
    parser.add_argument("--baseline", nargs=3, type=Path, metavar=("EVENTS", "PHASES", "DIMENSIONS"))
    parser.add_argument("--registers", type=Path)
    args = parser.parse_args()
    spark = session()
    try:
        if args.baseline:
            initialize(spark, args.root, *args.baseline)
        print(json.dumps(apply_run(spark, args.root, args.landing, args.registers)))
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
