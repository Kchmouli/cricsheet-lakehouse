"""IPL bowling aggregates from a committed incremental snapshot."""
import argparse
import csv
import json
import uuid
from pathlib import Path

from .incremental import current, read_table


def innings(balls, wickets):
    from pyspark.sql import functions as F
    key = ["match_id", "innings_number", "person_id"]
    deliveries = balls.where("not is_super_over").selectExpr(
        "match_id", "innings_number", "over_position", "bowler_id as person_id",
        "is_legal_ball", """runs_batter + coalesce(extras['wides'],0)
        + coalesce(extras['noballs'],0) as charged""")
    overs = deliveries.groupBy(*key, "over_position").agg(
        F.expr("count_if(is_legal_ball) as legal_balls"), F.sum("charged").alias("conceded"))
    from pyspark.sql.window import Window
    window = Window.partitionBy("match_id", "innings_number", "over_position")
    figures = overs.withColumn("bowlers", F.count("*").over(window)).groupBy(*key).agg(
        F.sum("legal_balls").alias("legal_balls"), F.sum("conceded").alias("conceded"),
        F.expr("count_if(bowlers=1 and legal_balls=6 and conceded=0) as maidens"))
    credit = wickets.where("not is_super_over and is_bowler_wicket").selectExpr(
        "match_id", "innings_number", "bowler_id as person_id").groupBy(*key).agg(
            F.count("*").alias("wickets"))
    return figures.join(credit, key, "full").fillna(0, subset=["wickets"])


def totals(frame, keys):
    from pyspark.sql import functions as F
    return frame.groupBy(*keys).agg(
        F.count("*").alias("innings"),
        *[F.sum(k).alias(k) for k in ("legal_balls", "conceded", "wickets", "maidens")],
        F.expr("count_if(wickets=4) as four_wicket_hauls"),
        F.expr("count_if(wickets>=5) as five_wicket_hauls"),
        F.expr("max(struct(wickets, -conceded as neg_runs)) as best")
    ).selectExpr("*", "best.wickets as best_wickets", "-best.neg_runs as best_runs",
                 "round(try_divide(6*conceded, legal_balls),2) as economy",
                 "round(try_divide(conceded, wickets),2) as average",
                 "round(try_divide(legal_balls, wickets),2) as strike_rate").drop("best")


def build(spark, root, output):
    from pyspark.sql import functions as F
    state = current(root)
    dest = (output / ("bowling-" + uuid.uuid4().hex)).resolve()

    def read(name):
        return read_table(spark, state, name)

    def save(frame, name):
        uri = (dest / name).as_uri()
        frame.write.format("delta").save(uri)
        return spark.read.format("delta").load(uri)

    matches = read("dim_match").where(
        "event_name='Indian Premier League' and match_id!='1473495'"
    ).selectExpr("match_id", "year(start_date) as year")
    ids = F.broadcast(matches.select("match_id"))
    figures = innings(read("deliveries").join(ids, "match_id"),
                      read("wicket").join(ids, "match_id")).join(matches, "match_id")
    figures = save(figures, "ipl_bowling_innings")
    n, unique, bad = figures.selectExpr(
        "count(*)", "count(distinct match_id, innings_number, person_id)",
        "count_if(person_id is null or legal_balls is null or conceded is null)").first()
    if not n or n != unique or bad:
        raise ValueError(f"Invalid bowling figures: {n}, {unique}, {bad}")
    save(totals(figures, ["person_id", "year"]), "ipl_bowling_season")
    save(totals(figures, ["person_id"]), "ipl_bowling_career")
    report = dict(root=str(root.resolve()), version=state["version"], innings=n)
    (dest / "manifest.json").write_text(json.dumps(report), encoding="utf-8")
    return dest


def validate(spark, dest):
    with Path("tests/ipl_panel.csv").open(encoding="utf-8") as stream:
        refs = list(csv.DictReader(stream))
    actual = {}
    for name in ("ipl_bowling_season", "ipl_bowling_career"):
        frame = spark.read.format("delta").load((dest / name).as_uri())
        for row in frame.where(frame.person_id.isin(sorted({r["person_id"] for r in refs}))).collect():
            item = row.asDict()
            actual[item["person_id"], str(item.get("year", "Career"))] = item
    differences = []
    fields = ("legal_balls", "conceded", "wickets")
    for ref in refs:
        key = ref["person_id"], ref["year"]
        for field in fields:
            value = actual.get(key, {}).get(field, 0)
            if value != int(ref[field]):
                differences.append([*key, field, value, int(ref[field])])
    return dict(checked=len(refs)*len(fields), differences=differences)


if __name__ == "__main__":
    from .spark import session
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("data/incremental"))
    parser.add_argument("--output", type=Path, default=Path("data/gold"))
    parser.add_argument("--validate", action="store_true")
    args = parser.parse_args()
    spark = session()
    try:
        path = build(spark, args.root, args.output)
        print(path)
        if args.validate:
            print(json.dumps(validate(spark, path)))
    finally:
        spark.stop()
