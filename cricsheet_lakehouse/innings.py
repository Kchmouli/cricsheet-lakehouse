"""One row per source innings slot, including tie-breaks and forfeitures."""
from pyspark.sql import functions as F


SCHEMA = """
struct<innings:array<struct<
    team:string, declared:boolean, forfeited:boolean, super_over:boolean,
    target:struct<overs:decimal(8,2),runs:int>,
    penalty_runs:struct<pre:int,post:int>,
    powerplays:array<struct<type:string,from:decimal(8,2),to:decimal(8,2)>>,
    overs:array<struct<deliveries:array<struct<batter:string>>>>
>>>
"""


def innings(source):
    parsed = F.from_json("raw_json", SCHEMA, {"mode": "FAILFAST"})
    slots = source.select("match_id", F.posexplode(parsed.innings).alias("pos", "inn"))
    return slots.select(
        "match_id", (F.col("pos") + 1).alias("innings_number"),
        F.col("inn.team").alias("batting_team"),
        *[F.coalesce(F.col("inn." + flag), F.lit(False)).alias("is_" + flag)
          for flag in ("declared", "forfeited", "super_over")],
        F.col("inn.target.overs").alias("target_overs"),
        F.col("inn.target.runs").alias("target_runs"),
        F.col("inn.powerplays").alias("powerplays"),
        *[F.coalesce(F.col("inn.penalty_runs." + key), F.lit(0)).alias("penalty_" + key)
          for key in ("pre", "post")],
        F.when(F.col("inn.overs").isNull() & F.col("inn.forfeited"), F.lit(0))
         .otherwise(F.expr("aggregate(inn.overs, 0, (n, o) -> n + size(o.deliveries))"))
         .alias("delivery_entries"),
    )


def write_innings(spark, source, dest):
    target = (dest / "dim_innings").resolve().as_uri()
    innings(source).write.format("delta").save(target)
    stored = spark.read.format("delta").load(target)
    summary = stored.agg(
        F.count("*").alias("slots"), F.countDistinct("match_id", "innings_number").alias("keys"),
        F.sum("delivery_entries").alias("entries"),
        F.count_if("is_super_over").alias("super_overs"),
        F.count_if("is_forfeited").alias("forfeitures"),
        F.count_if(F.expr("delivery_entries IS NULL OR batting_team IS NULL OR "
                          "(is_forfeited AND delivery_entries != 0)")).alias("invalid")
    ).first().asDict()
    matches = spark.read.format("delta").load((dest / "dim_match").resolve().as_uri())
    joined = stored.join(matches, "match_id", "full")
    invalid = joined.where("innings_number IS NULL OR team_1 IS NULL OR "
                           "batting_team NOT IN (team_1, team_2)").limit(1).count()
    if invalid or summary["invalid"] or summary["keys"] != summary["slots"]:
        raise ValueError(f"Innings validation failed: {summary}")
    return summary
