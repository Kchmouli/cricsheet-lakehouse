"""Publish wicket and fielder relations for a completed delivery snapshot."""
import argparse
import json
import uuid
from pathlib import Path

from .benchmarks import CREDIT

BALL = ["match_id", "innings_number", "over_position", "ball_seq"]
WICKET = BALL + ["wicket_seq"]
FIELDER = WICKET + ["fielder_seq"]
NOT_OUT = {"retired hurt", "retired not out"}
OTHER_OUT = {"run out", "retired out", "obstructing the field", "handled the ball",
             "timed out", "hit the ball twice"}


def resolve(events, registry, role):
    from pyspark.sql import functions as F

    name = role + "_name"
    ids = registry.select("match_id", F.col("source_name").alias(name),
                          F.col("person_id").alias(role + "_id"), "status")
    return (events.join(ids, ["match_id", name], "left")
            .withColumn(role + "_status", F.when(F.col(name).isNull(), "unnamed")
                        .otherwise(F.coalesce("status", F.lit("unregistered"))))
            .drop("status"))


def transform(balls, registry):
    from pyspark.sql import functions as F

    exploded = balls.where("wicket_entries > 0").selectExpr(
        *BALL, "is_super_over", "bowler_id", "bowler_name",
        "posexplode(wickets) as (wp, w)").selectExpr(
            *BALL, "wp + 1 as wicket_seq", "is_super_over", "bowler_id", "bowler_name",
            "w.kind as kind", "w.player_out as player_out_name", "w.fielders as fielders")
    wickets = (resolve(exploded, registry, "player_out")
               .withColumn("is_dismissal", ~F.col("kind").isin(sorted(NOT_OUT)))
               .withColumn("is_bowler_wicket", F.col("kind").isin(sorted(CREDIT)))
               .withColumn("fielder_count", F.coalesce(F.array_size("fielders"), F.lit(0)))
               .drop("fielders"))
    fielders = exploded.selectExpr(*WICKET, "posexplode(fielders) as (fp, f)").selectExpr(
        *WICKET, "fp + 1 as fielder_seq", "f.name as fielder_name",
        "coalesce(f.substitute, false) as is_substitute")
    return wickets, resolve(fielders, registry, "fielder")


def validate(w, f, expected):
    from pyspark.sql import functions as F

    kinds = {r.kind: r["count"] for r in w.groupBy("kind").count().collect()}
    unknown = set(kinds) - CREDIT - NOT_OUT - OTHER_OUT
    if unknown:
        raise ValueError(f"Review new dismissal kinds: {unknown}")
    a = w.selectExpr("count(*) as entries", "count_if(is_dismissal) as dismissals",
                     "count_if(is_bowler_wicket) as bowler_wickets",
                     "count_if(is_super_over) as super_over_entries",
                     "count_if(player_out_id is null) as unresolved_players",
                     "count_if(player_out_status in ('unnamed','unregistered')) as missing_players"
                     ).first().asDict()
    b = f.selectExpr("count(*) as fielders", "count_if(is_substitute) as substitutes",
                     "count_if(fielder_status='unnamed') as unnamed",
                     "count_if(fielder_status='ambiguous_squad') as ambiguous_fielders",
                     "count_if(fielder_status='unregistered') as unregistered"
                     ).first().asDict()
    child = f.groupBy(*WICKET).agg(F.count("*").alias("n"),
                                   F.countDistinct("fielder_seq").alias("unique_n"))
    mismatch = w.join(child, WICKET, "full").where(
        "fielder_count IS NULL OR fielder_count != coalesce(n,0) OR n != unique_n")
    if (a["entries"] != expected or w.select(*WICKET).distinct().count() != expected
            or mismatch.limit(1).count() or a["missing_players"] or b["unregistered"]):
        raise ValueError(f"Event reconciliation failed: {a}, {b}")
    return {**a, **b, "kinds": kinds}


def build(spark, root):
    meta = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    parent = Path(meta["silver_run"])
    dest = root.parent / ("events-" + uuid.uuid4().hex)

    def read(path):
        return spark.read.format("delta").load(path.resolve().as_uri())

    tables = transform(read(root / "deliveries"), read(parent / "match_registry"))
    for name, table in zip(("wicket", "wicket_fielder"), tables):
        table.write.format("delta").save((dest / name).resolve().as_uri())
        print(dest, name, flush=True)
    report = validate(read(dest / "wicket"), read(dest / "wicket_fielder"), meta["wicket_entries"])
    report["balls_run"] = str(root)
    pending = dest / "pending.json"
    pending.write_text(json.dumps(report, indent=2), encoding="utf-8")
    pending.rename(dest / "manifest.json")
    return report


if __name__ == "__main__":
    from .spark import session

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("balls_run", type=Path)
    args = parser.parse_args()
    spark = session()
    try:
        print(build(spark, args.balls_run))
    finally:
        spark.stop()
