"""Build source powerplay intervals and one phase row per Silver delivery."""
import argparse
import hashlib
import json
import re
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

SLOT = ["match_id", "innings_number"]
CONTEXT = """match_id STRING, innings_number INT, missing_types ARRAY<STRING>,
    ranges ARRAY<STRUCT<seq:INT,kind:STRING,start_over:INT,start_ball:INT,end_over:INT,end_ball:INT>>"""


def position(token):
    # JSON numbers 5.10 and 5.1 are distinct cricket positions.
    if not isinstance(token, str) or not re.fullmatch(r"[0-9]+\.[0-9]+", token):
        raise ValueError(f"Expected original over.ball token: {token!r}")
    return tuple(map(int, token.split(".")))


def contexts(mid, raw):
    doc = json.loads(raw, parse_float=str)
    missing = {}
    for item in doc["info"].get("missing", []):
        if isinstance(item, dict):
            for key, kinds in item.get("powerplays", {}).items():
                missing.setdefault(int(key), set()).update(kinds)
    if not missing.keys() <= set(range(1, len(doc["innings"]) + 1)):
        raise ValueError(f"Unknown missing interval innings: {mid}")
    for num, inn in enumerate(doc["innings"], 1):
        ranges = []
        prev = (-1, 0)
        for seq, pp in enumerate(inn.get("powerplays", []), 1):
            lo, hi = position(pp["from"]), position(pp["to"])
            if lo > hi or lo <= prev:
                raise ValueError(f"Overlapping or reversed intervals: {mid}, {num}")
            ranges.append(dict(seq=seq, kind=pp["type"], start_over=lo[0], start_ball=lo[1],
                               end_over=hi[0], end_ball=hi[1]))
            prev = hi
        yield dict(match_id=mid, innings_number=num, missing_types=sorted(missing.get(num, [])),
                   ranges=ranges)


def stage(archive, hashes, out):
    seen = set()
    with ZipFile(archive) as z, out.open("w", encoding="utf-8") as stream:
        for name in z.namelist():
            if not name.endswith(".json"):
                continue
            mid = name[:-5]
            raw = z.read(name)
            if mid in seen or hashes.get(mid) != hashlib.sha256(raw).hexdigest():
                raise ValueError(f"Archive differs from pinned Bronze: {mid}")
            seen.add(mid)
            for row in contexts(mid, raw):
                stream.write(json.dumps(row) + "\n")
    if seen != hashes.keys():
        raise ValueError("Archive missing Bronze matches")


def rules(source, slots, matches):
    from pyspark.sql import functions as F

    joined = (source.join(slots.select(*SLOT, "is_super_over", "is_forfeited", "target_overs",
                                       "delivery_entries"), SLOT)
              .join(matches.select("match_id", "match_type", "scheduled_overs"), "match_id"))
    full = F.expr("case when match_type in ('T20','IT20') then 20 "
                  "when match_type in ('ODI','ODM') then 50 end")
    return (joined.withColumn("full_length", full)
            .withColumn("limit_overs", F.expr("""
                case when full_length is null or is_super_over or is_forfeited then null
                     when target_overs > 0 and target_overs <= full_length then int(ceil(target_overs))
                     when scheduled_overs between 1 and full_length then scheduled_overs
                     else full_length end"""))
            .withColumn("death_start", F.expr("""
                int(limit_overs - ceil(limit_overs / if(full_length=20,4,5)))"""))
            .withColumn("coverage", F.expr("""
                case when limit_overs is null then 'not_applicable'
                     when size(ranges)=0 then 'absent'
                     when size(missing_types)>0 then 'partial'
                     else 'recorded' end""")))


def classify(balls, policy):
    from pyspark.sql import functions as F

    base = balls.select(*SLOT, "over_position", "over_number", "ball_seq")
    hit = """try_element_at(filter(ranges, p ->
        (over_number > p.start_over or (over_number = p.start_over and ball_seq >= p.start_ball))
        and (over_number < p.end_over or (over_number = p.end_over and ball_seq <= p.end_ball))
        ), 1)"""
    return (base.join(F.broadcast(policy.select(*SLOT, "ranges", "coverage", "death_start")), SLOT)
            .withColumn("hit", F.expr(hit))
            .selectExpr(*SLOT, "over_position", "ball_seq", "hit.seq as powerplay_seq",
                        "hit.kind as powerplay_type", "coverage",
                        """case when coverage='not_applicable' then 'N/A'
                            when over_number >= death_start then 'death'
                            when hit is not null then 'powerplay'
                            when coverage in ('absent','partial') then 'unknown'
                            else 'middle' end as over_phase"""))


def build(spark, root, landing):
    from pyspark.sql import functions as F

    def read(path):
        return spark.read.format("delta").load(path.resolve().as_uri())

    meta = json.loads((root / "manifest.json").read_text())
    parent = Path(meta["silver_run"])
    silver = json.loads((parent / "manifest.json").read_text())
    bronze = spark.read.format("delta").option("versionAsOf", silver["version"]).load(
        Path(silver["bronze"]).resolve().as_uri())
    hashes = dict(bronze.select("match_id", "sha256").collect())
    dest = root.parent / ("phases-" + uuid.uuid4().hex)
    print("Building", dest, flush=True)

    def save(frame, name):
        path = dest / name
        frame.write.format("delta").save(path.resolve().as_uri())
        return read(path)

    with TemporaryDirectory() as folder:
        path = Path(folder) / "rules.jsonl"
        stage(landing / "source.zip", hashes, path)
        raw = spark.read.schema(CONTEXT).option("mode", "FAILFAST").json(path.as_uri())
        policy = save(rules(raw, read(parent / "dim_innings"), read(parent / "dim_match")),
                      "innings_phase")
    n = policy.select(*SLOT).distinct().count()
    if n != silver["counts"]["dim_innings"] or n != policy.count():
        raise ValueError("Incomplete innings policies")
    intervals = save(policy.selectExpr(*SLOT, "explode(ranges) as p")
                     .selectExpr(*SLOT, "p.*"), "innings_powerplay")
    interval_count = intervals.count()
    print("Intervals", interval_count, flush=True)
    phase = save(classify(read(root / "deliveries"), policy), "ball_phase")
    totals = {r.over_phase: r["count"] for r in phase.groupBy("over_phase").count().collect()}
    actual = phase.groupBy(*SLOT).agg(F.count("*").alias("n"),
                                     F.countDistinct("over_position", "ball_seq").alias("keys"))
    bad = policy.join(actual, SLOT, "full").where(
        "delivery_entries IS NULL OR coalesce(n,0) != delivery_entries OR n != keys")
    if sum(totals.values()) != meta["deliveries"] or bad.limit(1).count():
        raise ValueError("Phase row counts or keys differ from deliveries")
    report = dict(balls_run=str(root), landing=str(landing), innings=n, intervals=interval_count,
                  missing_matches=policy.where("size(missing_types)>0").select("match_id").distinct().count(),
                  phases=totals)
    pending = dest / "pending.json"
    pending.write_text(json.dumps(report, indent=2), encoding="utf-8")
    pending.rename(dest / "manifest.json")
    return report


if __name__ == "__main__":
    from .spark import session

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("balls_run", type=Path)
    parser.add_argument("landing", type=Path)
    args = parser.parse_args()
    spark = session()
    try:
        print(build(spark, args.balls_run, args.landing))
    finally:
        spark.stop()
