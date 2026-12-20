"""League net run rates for a completed Gold team snapshot."""
import argparse
import json
import uuid
from pathlib import Path

from .incremental import read_table


def credits(rows, slots, balls, wickets, matches):
    from pyspark.sql import functions as F
    keys = ["match_id", "innings_number"]
    eligible = rows.where("stage is null and outcome!='NR'")
    ids = F.broadcast(eligible.select("match_id").distinct())
    # An umpire's completed over advances the scorecard even if miscounted.
    overs = balls.where("not is_super_over").join(ids, "match_id").groupBy(
        *keys, "over_position").agg(F.sum("runs_total").alias("score"),
                                    F.expr("count_if(is_legal_ball) as n"))
    counts = overs.groupBy(*keys).agg(
        F.sum("score").alias("score"), F.sum("n").alias("legal"),
        F.expr("6*(max(over_position)-1)+max_by(n,over_position) as elapsed"))
    outs = wickets.where("is_dismissal and not is_super_over").groupBy(*keys).agg(
        F.count("*").alias("outs"))
    detail = (slots.join(counts, keys).join(outs, keys, "left")
              .join(matches.select("match_id", "method", "scheduled_overs", "winner", "margin_runs"), "match_id")
              .selectExpr("*", "score+penalty_pre+penalty_post as runs",
                          """coalesce(cast(floor(target_overs)*6 + (target_overs-floor(target_overs))*10
                             as int),scheduled_overs*6) as quota"""))
    chase = detail.where("innings_number=2").selectExpr(
        "match_id", "target_runs as target", "quota as allocation", "elapsed as faced",
        """method in ('D/L','DLS') and elapsed<quota and coalesce(outs,0)<10
           and margin_runs is not null as stopped""",
        "runs+if(winner=batting_team,-margin_runs,margin_runs) as par")
    adjusted = detail.join(chase, "match_id").selectExpr(
        "match_id", "batting_team as source_team", "innings_number", "runs", "legal",
        "elapsed", "method", "outs", "allocation", "target", "stopped",
        """case when innings_number=1 and stopped then par
                when innings_number=1 and method in ('D/L','DLS') then target-1
                else runs end as credited_runs""",
        """case when innings_number=1 and stopped then faced
                when innings_number=1 or outs>=10 then allocation
                when method is null and margin_runs>0 and winner<>batting_team
                     and elapsed<allocation then allocation
                else elapsed end as credited_balls""")
    return eligible.select("match_id","source_team","year","team","opponent").join(
        adjusted, ["match_id","source_team"], "left")


def standings(frame, points):
    from pyspark.sql import functions as F
    from pyspark.sql.window import Window
    def aggregate(side, label):
        return frame.groupBy("year", F.col(side).alias("team")).agg(
            F.sum("credited_runs").alias("runs_" + label),
            F.sum("credited_balls").alias("balls_" + label))
    keys = ["year","team"]
    data = points.join(aggregate("team","for"), keys,"left").join(
        aggregate("opponent","against"), keys,"left").selectExpr("*",
        "try_divide(6*runs_for,balls_for)-try_divide(6*runs_against,balls_against) as rate")
    order = Window.partitionBy("year").orderBy(F.desc("points"),F.desc("wins"),F.desc("rate"))
    return data.withColumn("standing", F.rank().over(order)).withColumn(
        "nrr",F.round("rate",3)).drop("rate")


def build(spark, teams, validate=False):
    meta = json.loads((teams / "manifest.json").read_text())
    root = Path(meta["root"])
    state = json.loads((root / f"commit-{meta['version']:08d}.json").read_text(encoding="utf-8"))
    dest = teams.parent / ("nrr-" + uuid.uuid4().hex)

    def gold(name):
        return spark.read.format("delta").load((teams / name).as_uri())

    def save(frame, name):
        uri = (dest / name).as_uri()
        frame.write.format("delta").save(uri)
        return spark.read.format("delta").load(uri)

    rows = gold("ipl_team_results")
    detail = save(credits(rows, *(read_table(spark,state,name) for name in
        ("dim_innings","deliveries","wicket","dim_match"))), "ipl_nrr_credits")
    n, unique, bad = detail.selectExpr("count(*)","count(distinct match_id,team)",
        """count_if(credited_runs is null or credited_balls is null or credited_balls<=0
        or method not in ('D/L','DLS'))""").first()
    if bad or n != unique or n != rows.where("stage is null and outcome!='NR'").count():
        raise ValueError(f"Check NRR inputs: {n}, {unique}, {bad}")
    result = save(standings(detail, gold("ipl_league_points")), "ipl_standings")
    meta.update(teams=str(teams), credited_innings=n)
    (dest/"manifest.json").write_text(json.dumps(meta),encoding="utf-8")
    print(dest)
    if validate:
        from .reconciliation import reconcile
        print(reconcile(result))
    result.where("year in (2023,2024)").orderBy("year","standing").select(
        "year","team","points","nrr","standing").show(20,False)
    detail.where("method is not null and innings_number=1").select(
        "match_id","year","runs","credited_runs","credited_balls","stopped").show(60,False)
    return dest


if __name__ == "__main__":
    from .spark import session
    parser = argparse.ArgumentParser()
    parser.add_argument("teams", type=Path)
    parser.add_argument("--validate", action="store_true")
    args = parser.parse_args()
    spark = session()
    try:
        build(spark, args.teams.resolve(), args.validate)
    finally:
        spark.stop()
