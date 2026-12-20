"""Build IPL batting tables from one committed incremental snapshot."""
import argparse
import csv
import json
import uuid
from pathlib import Path

from .incremental import current, read_table
from .stats import KOHLI


def innings(balls, wickets):
    from pyspark.sql import functions as F
    key = ["match_id", "innings_number", "person_id"]
    players = balls.where("not is_super_over").selectExpr(
        "match_id", "innings_number", "runs_batter", "is_ball_faced", "non_boundary",
        "posexplode(array(batter_id,non_striker_id)) as (role,person_id)")
    scores = players.groupBy(*key).agg(
        F.expr("sum(if(role=0,runs_batter,0)) as runs"),
        F.expr("count_if(role=0 and is_ball_faced) as balls"),
        F.expr("count_if(role=0 and runs_batter=4 and not non_boundary) as fours"),
        F.expr("count_if(role=0 and runs_batter=6 and not non_boundary) as sixes"))
    outs = wickets.where("not is_super_over and is_dismissal").selectExpr(
        "match_id", "innings_number", "player_out_id as person_id", "1 as dismissed")
    return scores.join(outs, key, "full").fillna(
        0, subset=["runs", "balls", "fours", "sixes", "dismissed"])


def totals(frame, keys):
    from pyspark.sql import functions as F
    return frame.groupBy(*keys).agg(
        F.count("*").alias("innings"),
        *[F.sum(k).alias(k) for k in ("runs", "balls", "fours", "sixes")],
        F.expr("count_if(dismissed=0) as not_outs"),
        F.expr("count_if(runs>=100) as hundreds"),
        F.expr("count_if(runs between 50 and 99) as fifties"),
        F.max("runs").alias("highest")).selectExpr(
            "*", "round(try_divide(100*runs,balls),2) as strike_rate",
            "round(try_divide(runs,innings-not_outs),2) as average")


def build(spark, root, output):
    from pyspark.sql import functions as F
    state = current(root)
    dest = (output / uuid.uuid4().hex).resolve()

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
    scores = innings(read("deliveries").join(ids, "match_id"),
                     read("wicket").join(ids, "match_id")).join(matches, "match_id")
    scores = save(scores, "ipl_innings")
    n, unique, missing = scores.selectExpr(
        "count(*)", "count(distinct match_id, innings_number, person_id)",
        "count_if(person_id is null)").first()
    if not n or missing or n != unique:
        raise ValueError(f"Invalid batting keys: {n}, {unique}, {missing}")
    save(totals(scores, ["person_id", "year"]), "ipl_season")
    save(totals(scores, ["person_id"]), "ipl_career")
    report = dict(root=str(root.resolve()), version=state["version"], innings=n)
    (dest / "manifest.json").write_text(json.dumps(report), encoding="utf-8")
    return dest


def validate(spark, dest):
    refs = []
    for filename in ("kohli_ipl.csv", "ipl_panel.csv"):
        with (Path("tests") / filename).open(encoding="utf-8") as stream:
            refs.extend(csv.DictReader(stream))
    people = {r.get("person_id", KOHLI) for r in refs}
    actual = {}
    for name in ("ipl_season", "ipl_career"):
        frame = spark.read.format("delta").load((dest / name).as_uri())
        for row in frame.where(frame.person_id.isin(sorted(people))).collect():
            item = row.asDict()
            actual[item["person_id"], str(item.get("year", "Career"))] = item
    differences = []
    checked = 0
    for ref in refs:
        key = ref.get("person_id", KOHLI), ref["year"]
        for field in ("runs", "balls", "hundreds", "fifties", "fours", "sixes", "not_outs"):
            if field in ref:
                checked += 1
                value = actual.get(key, {}).get(field, 0)
                if value != int(ref[field]):
                    differences.append([*key, field, value, int(ref[field])])
    return dict(checked=checked, differences=differences, kohli=actual[KOHLI, "Career"])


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
