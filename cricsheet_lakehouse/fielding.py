"""IPL fielding contributions from a committed Silver snapshot."""
import argparse
import csv
import json
import uuid
from pathlib import Path

from .incremental import current, read_table
from .wickets import WICKET


def contributions(wickets, fielders):
    regular = wickets.where("not is_super_over")
    explicit = regular.where("kind in ('caught','stumped','run out')").join(
        fielders, WICKET, "left").selectExpr(
            *WICKET, "kind", "fielder_count", "fielder_seq", "fielder_id as person_id",
            "is_substitute", "coalesce(fielder_status,'no_entry') as status")
    returned = regular.where("kind='caught and bowled'").selectExpr(
        *WICKET, "kind", "fielder_count", "0 as fielder_seq", "bowler_id as person_id",
        "false as is_substitute", "'bowler' as status")
    return explicit.unionByName(returned)


def totals(events, keys):
    from pyspark.sql import functions as F
    metrics = {
        "catches": "kind in ('caught','caught and bowled')",
        "caught_and_bowled": "kind='caught and bowled'",
        "stumpings": "kind='stumped'",
        "run_out_contributions": "kind='run out'",
        "shared_run_outs": "kind='run out' and fielder_count>1",
        "substitute_catches": "is_substitute and kind='caught'",
        "substitute_contributions": "is_substitute",
    }
    return events.where("person_id is not null").groupBy(*keys).agg(
        *[F.expr(f"count_if({condition}) as {name}") for name, condition in metrics.items()])


def build(spark, root, output):
    state = current(root)
    dest = (output / ("fielding-" + uuid.uuid4().hex)).resolve()

    def read(name):
        return read_table(spark, state, name)

    def save(frame, name):
        uri = (dest / name).as_uri()
        frame.write.format("delta").save(uri)
        return spark.read.format("delta").load(uri)

    matches = read("dim_match").where(
        "event_name='Indian Premier League' and match_id!='1473495'"
    ).selectExpr("match_id", "year(start_date) as year")
    wickets = read("wicket").join(matches.select("match_id"), "match_id")
    rows = contributions(wickets, read("wicket_fielder")).join(matches, "match_id")
    events = save(rows, "ipl_fielding_events")
    expected = wickets.where(
        "not is_super_over and kind in ('caught','caught and bowled','stumped','run out')"
    ).selectExpr("sum(if(kind='caught and bowled',1,greatest(fielder_count,1)))").first()[0]
    n, unresolved = events.selectExpr("count(*)", "count_if(person_id is null)").first()
    duplicate = events.where("person_id is not null").groupBy(
        *WICKET, "person_id").count().where("count > 1").limit(1).count()
    if not n or n != expected or duplicate:
        raise ValueError(f"Invalid fielding coverage: {n}, {expected}, {duplicate}")
    for suffix, keys in (("innings", ["match_id", "innings_number", "person_id"]),
                         ("season", ["year", "person_id"]), ("career", ["person_id"])):
        save(totals(events, keys), "ipl_fielding_" + suffix)
    report = dict(root=str(root.resolve()), version=state["version"], event_rows=n,
                  unattributed_rows=unresolved)
    (dest / "manifest.json").write_text(json.dumps(report), encoding="utf-8")
    return dest


def validate(spark, dest):
    season = spark.read.format("delta").load((dest / "ipl_fielding_season").as_uri())
    career = spark.read.format("delta").load((dest / "ipl_fielding_career").as_uri())
    rows = season.where("person_id='4a8a2e3b' and year between 2008 and 2025").collect()
    actual = {str(r.year): (r.catches, r.stumpings) for r in rows}
    actual["Career"] = tuple(sum(pair[i] for pair in actual.values()) for i in range(2))
    if not season.where("year>2025 and person_id='4a8a2e3b'").count():
        r = career.where("person_id='4a8a2e3b'").first()
        actual["Career"] = (r.catches, r.stumpings)
    with Path("tests/dhoni_fielding.csv").open(encoding="utf-8") as stream:
        refs = list(csv.DictReader(stream))
    differences = []
    for ref in refs:
        for i, field in enumerate(("caught", "stumped")):
            value = actual.get(ref["year"], (None, None))[i]
            if value != int(ref[field]):
                differences.append([ref["year"], field, value, int(ref[field])])
    return dict(checked=len(refs)*2, differences=differences, dhoni_through_2025=actual["Career"])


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
