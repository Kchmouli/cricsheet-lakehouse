"""IPL matchup and player splits using the Silver analytical phases."""
import argparse
import json
from pathlib import Path
import uuid

from .incremental import read_table
from .matchups import PAIR, METRICS, innings, totals
from .wickets import BALL


def attach(balls, phases):
    return balls.where("not is_super_over").join(
        phases.select(*BALL, "over_phase"), BALL, "left")


def reconcile(frame, reference, keys):
    from pyspark.sql import functions as F
    combined = frame.groupBy(*keys).agg(*[F.sum(k).alias(k) for k in METRICS])
    expected = reference.select(*keys, *METRICS)
    # One row per key on each side. Include missing rows in the comparison.
    differences = combined.alias("a").join(expected.alias("b"), keys, "full").where(
        " or ".join(f"not (a.{k} <=> b.{k})" for k in METRICS))
    if differences.limit(1).count():
        raise ValueError(f"Phase totals differ for {keys}")


def build(spark, parent, output):
    from pyspark.sql import functions as F
    parent = parent.resolve()
    meta = json.loads((parent / "manifest.json").read_text(encoding="utf-8"))
    commit = Path(meta["root"]) / f"commit-{meta['version']:08d}.json"
    state = json.loads(commit.read_text(encoding="utf-8"))
    dest = (output / ("phase-matchups-" + uuid.uuid4().hex)).resolve()
    report = dict(root=meta["root"], version=meta["version"], matchups=str(parent), counts={})

    def save(frame, name):
        uri = (dest / ("ipl_phase_" + name)).as_uri()
        frame.write.format("delta").save(uri)
        return spark.read.format("delta").load(uri)

    matches = read_table(spark,state,"dim_match").where(
        "event_name='Indian Premier League' and match_id!='1473495'"
    ).selectExpr("match_id", "year(start_date) as year")
    balls = read_table(spark,state,"deliveries").join(F.broadcast(matches), "match_id")
    from pyspark import StorageLevel
    phases = read_table(spark,state,"ball_phase").join(
        F.broadcast(matches.select("match_id")), "match_id", "left_semi")
    projection = [*BALL, "year", "batter_id", "bowler_id", "batter_name", "wickets",
                  "runs_batter", "runs_total", "is_ball_faced", "non_boundary", "extras",
                  "is_legal_ball", "over_phase"]
    data = attach(balls, F.broadcast(phases)).select(
        *projection, "is_super_over").persist(StorageLevel.DISK_ONLY)
    try:
        n, unique, bad = data.selectExpr("count(*)", "count(distinct " + ",".join(BALL) + ")",
            """count_if(over_phase is null or over_phase not in
               ('powerplay','middle','death','unknown'))""").first()
        if not n or n != unique or bad:
            raise ValueError(f"Invalid phase coverage: {n}, {unique}, {bad}")
        report["deliveries"] = n
        rows = save(innings(data, ["over_phase"]), "matchup_innings")
        batting = data.groupBy("batter_id","over_phase").agg(
            F.sum("runs_batter").alias("runs"), F.expr("count_if(is_ball_faced) as balls"))
        save(batting.selectExpr("*","round(try_divide(100*runs,balls),2) as strike_rate"),
             "batting")
        bowling = data.groupBy("bowler_id","over_phase").agg(
            F.expr("count_if(is_legal_ball) as legal_balls"),
            F.expr("""sum(runs_batter+coalesce(extras['wides'],0)
                       +coalesce(extras['noballs'],0)) as conceded"""))
        save(bowling.selectExpr("*","round(try_divide(6*conceded,legal_balls),2) as economy"),
             "bowling")
    finally:
        data.unpersist()
    for level, keys in [("innings",["year","match_id","innings_number",*PAIR]),
                        ("season",["year",*PAIR]), ("career",PAIR)]:
        frame = rows if level == "innings" else save(
            totals(rows, [*keys,"over_phase"]), "matchup_" + level)
        ref = spark.read.format("delta").load((parent / ("ipl_matchup_" + level)).as_uri())
        reconcile(frame, ref, keys)
        report["counts"][level] = frame.count()
    (dest/"manifest.json").write_text(json.dumps(report),encoding="utf-8")
    print(dest, report)
    frame.where("batter_id='ba607b88' and bowler_id='462411b3'").show()
    return dest


if __name__ == "__main__":
    from .spark import session
    parser = argparse.ArgumentParser()
    parser.add_argument("matchups", type=Path)
    parser.add_argument("--output", type=Path, default=Path("data/gold"))
    args = parser.parse_args()
    spark = session()
    try:
        build(spark, args.matchups, args.output)
    finally:
        spark.stop()
