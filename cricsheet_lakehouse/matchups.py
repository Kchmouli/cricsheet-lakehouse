"""IPL batter versus bowler records at innings, season and career level."""
import argparse
import json
import uuid
from pathlib import Path

from .incremental import current, read_table
from .benchmarks import CREDIT

PAIR = ["batter_id", "bowler_id"]
METRICS = ["runs", "balls", "dismissals", "dots", "fours", "sixes"]


def innings(balls, dimensions=()):
    from pyspark.sql import functions as F
    credit = F.exists("wickets", lambda w: (w.player_out == F.col("batter_name")) &
                      w.kind.isin(sorted(CREDIT)))
    return (balls.where("not is_super_over").withColumn("credit", credit)
            .groupBy("year", "match_id", "innings_number", *PAIR, *dimensions).agg(
                F.sum("runs_batter").alias("runs"),
                F.expr("count_if(is_ball_faced) as balls"),
                F.expr("count_if(credit) as dismissals"),
                F.expr("count_if(is_ball_faced and runs_total=0) as dots"),
                F.expr("count_if(runs_batter=4 and not non_boundary) as fours"),
                F.expr("count_if(runs_batter=6 and not non_boundary) as sixes")))


def totals(frame, keys):
    from pyspark.sql import functions as F
    return frame.groupBy(*keys).agg(
        F.count("*").alias("innings"), *[F.sum(k).alias(k) for k in METRICS]
    ).selectExpr("*", "round(try_divide(100*runs,balls),2) as strike_rate",
                 "round(try_divide(runs,dismissals),2) as average")


def build(spark, root, output):
    from pyspark.sql import functions as F
    state = current(root)
    dest = (output / ("matchups-" + uuid.uuid4().hex)).resolve()

    def save(frame, name):
        uri = (dest / ("ipl_matchup_" + name)).as_uri()
        frame.write.format("delta").save(uri)
        return spark.read.format("delta").load(uri)

    matches = read_table(spark, state, "dim_match").where(
        "event_name='Indian Premier League' and match_id!='1473495'"
    ).selectExpr("match_id", "year(start_date) as year")
    balls = read_table(spark, state, "deliveries").join(F.broadcast(matches), "match_id")
    rows = save(innings(balls), "innings")
    n, invalid = rows.selectExpr("count(*)", """count_if(batter_id is null or bowler_id is null
        or batter_id=bowler_id or dismissals>1 or dots>balls)""").first()
    if not n or invalid:
        raise ValueError(f"Invalid matchups: {n} rows, {invalid} invalid")
    season = save(totals(rows, ["year", *PAIR]), "season")
    career = save(totals(rows, PAIR), "career")
    report = dict(root=str(root.resolve()), version=state["version"], innings_pairs=n,
                  season_pairs=season.count(), career_pairs=career.count())
    (dest / "manifest.json").write_text(json.dumps(report), encoding="utf-8")
    print(dest, report)
    pair = "batter_id='ba607b88' and bowler_id='462411b3'"
    career.where(pair).show()
    season.where(pair).orderBy("year").show()
    return dest


if __name__ == "__main__":
    from .spark import session
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("data/incremental"))
    parser.add_argument("--output", type=Path, default=Path("data/gold"))
    args = parser.parse_args()
    spark = session()
    try:
        build(spark, args.root, args.output)
    finally:
        spark.stop()
