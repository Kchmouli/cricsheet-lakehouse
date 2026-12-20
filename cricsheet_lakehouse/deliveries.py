"""Build an isolated delivery snapshot from the Bronze version pinned by Silver."""
import argparse
import json
import uuid
from pathlib import Path

SCHEMA = """
struct<innings:array<struct<super_over:boolean,overs:array<struct<over:int,
 deliveries:array<struct<batter:string,non_striker:string,bowler:string,
 runs:struct<batter:int,extras:int,total:int,non_boundary:boolean>,
 extras:map<string,int>,wickets:array<struct<kind:string,player_out:string,
 fielders:array<struct<name:string,substitute:boolean>>>>>>> >>>>
""".replace(" ", "")


def flatten(source, registry):
    from pyspark.sql import functions as F

    # Group once per match. A null value represents an unresolved squad identity.
    people = registry.groupBy("match_id").agg(
        F.map_from_entries(F.collect_list(F.struct("source_name", "person_id"))).alias("people")
    )
    parsed = source.select("match_id", F.from_json("raw_json", SCHEMA, {"mode": "FAILFAST"}).alias("doc"))
    slots = parsed.join(F.broadcast(people), "match_id", "left").selectExpr(
        "match_id", "people", "posexplode(doc.innings) as (ip, inn)")
    overs = slots.selectExpr("match_id", "people", "ip + 1 as innings_number",
                             "coalesce(inn.super_over,false) as is_super_over",
                             "posexplode(inn.overs) as (op, ov)")
    balls = overs.selectExpr("match_id", "people", "innings_number", "is_super_over",
                             "op + 1 as over_position", "ov.over as over_number",
                             "posexplode(ov.deliveries) as (bp, ball)")
    return balls.selectExpr(
        "match_id", "innings_number", "is_super_over", "over_position", "over_number",
        "bp + 1 as ball_seq",
        *[f"ball.{role} as {role}_name" for role in ("batter", "non_striker", "bowler")],
        *[f"people[ball.{role}] as {role}_id" for role in ("batter", "non_striker", "bowler")],
        "ball.runs.batter as runs_batter", "ball.runs.extras as runs_extras",
        "ball.runs.total as runs_total", "coalesce(ball.runs.non_boundary,false) as non_boundary",
        "ball.extras as extras", "ball.wickets as wickets",
        "coalesce(size(ball.wickets),0) as wicket_entries",
        "coalesce(ball.extras['wides'],0) = 0 as is_ball_faced",
        "coalesce(ball.extras['wides'],0) = 0 and coalesce(ball.extras['noballs'],0) = 0 as is_legal_ball"
    )


def audit(balls, slots):
    from pyspark.sql import functions as F

    invalid = """runs_batter IS NULL OR runs_extras IS NULL OR runs_total IS NULL
        OR runs_total != runs_batter + runs_extras OR over_number IS NULL
        OR batter_name IS NULL OR bowler_name IS NULL OR non_striker_name IS NULL"""
    summary = balls.agg(
        F.count("*").alias("deliveries"), F.sum("runs_total").alias("delivery_runs"),
        F.sum("wicket_entries").alias("wicket_entries"),
        F.count_if(F.expr(invalid)).alias("invalid"),
        F.count_if("is_super_over").alias("super_over_entries"),
        F.count_if(F.expr("batter_id IS NULL OR bowler_id IS NULL OR non_striker_id IS NULL"))
         .alias("unresolved_deliveries"),
    ).first().asDict()
    actual = balls.groupBy("match_id", "innings_number", "is_super_over").agg(
        F.count("*").alias("n"), F.countDistinct("over_position", "ball_seq").alias("keys"))
    errors = slots.join(actual, ["match_id", "innings_number", "is_super_over"], "full").where(
        "delivery_entries IS NULL OR coalesce(n,0) != delivery_entries OR n != keys")
    summary["invalid_slots"] = errors.count()
    if not summary["deliveries"] or summary["invalid"] or summary["invalid_slots"]:
        raise ValueError(summary)
    return summary


def build(spark, parent):
    meta = json.loads((parent / "manifest.json").read_text())
    source = spark.read.format("delta").option("versionAsOf", meta["version"]).load(
        Path(meta["bronze"]).resolve().as_uri())
    reg = spark.read.format("delta").load((parent / "match_registry").resolve().as_uri())
    slots = spark.read.format("delta").load((parent / "dim_innings").resolve().as_uri())
    dest = parent.parent / ("balls-" + uuid.uuid4().hex)
    uri = (dest / "deliveries").resolve().as_uri()
    data = flatten(source, reg)
    print("Writing", dest, flush=True)
    data.write.format("delta").save(uri)
    print("Reopening for checks", flush=True)
    result = audit(spark.read.format("delta").load(uri), slots)
    if result["deliveries"] != meta["innings"]["entries"]:
        raise ValueError("Unexpected delivery count")
    result["silver_run"] = str(parent)
    pending = dest / "pending.json"
    pending.write_text(json.dumps(result, indent=2), encoding="utf-8")
    pending.rename(dest / "manifest.json")
    return result


if __name__ == "__main__":
    from .spark import session

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("silver", type=Path)
    spark = session()
    try:
        print(build(spark, parser.parse_args().silver))
    finally:
        spark.stop()
