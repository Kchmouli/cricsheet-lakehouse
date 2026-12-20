"""IPL team results and league points from one committed Silver version."""
import argparse
import json
import uuid
from pathlib import Path

from .incremental import current, read_table

ALIASES = {"Delhi Daredevils": "Delhi Capitals", "Kings XI Punjab": "Punjab Kings",
           "Royal Challengers Bangalore": "Royal Challengers Bengaluru",
           "Rising Pune Supergiants": "Rising Pune Supergiant"}

# Zero-delivery league fixtures confirmed by IPL reports.
WASHOUTS = [
    (2008, 47, "Delhi Capitals", "Kolkata Knight Riders",
     "https://www.rediff.com/cricket/report/delay/20080522.htm"),
    (2009, 7, "Mumbai Indians", "Rajasthan Royals",
     "https://www.indiatoday.in/ipl-2010/story/jaipur-mumbai-match-abandoned-due-to-rain-45150-2009-04-20"),
    (2009, 13, "Chennai Super Kings", "Kolkata Knight Riders",
     "https://www.indiatoday.in/ipl-2010/story/chennai-kolkata-match-abandoned-due-to-rain-45636-2009-04-24"),
    (2011, 20, "Royal Challengers Bengaluru", "Rajasthan Royals",
     "https://www.cricbuzz.com/live-cricket-scorecard/9917/rcb-vs-rr-20th-match-indian-premier-league-2011"),
    (2012, 32, "Kolkata Knight Riders", "Deccan Chargers",
     "https://www.iplt20.com/news/article/report-match-32-kkr-vs-dc"),
    (2012, 34, "Royal Challengers Bengaluru", "Chennai Super Kings",
     "https://www.iplt20.com/news/article/report-match-34-rcb-v-csk"),
    (2015, 25, "Kolkata Knight Riders", "Rajasthan Royals",
     "https://www.cricbuzz.com/cricket-news/71941/ipl-2015-eden-gardens-wash-out-takes-rajsathan-royals-to-the-top-cricbuzzcom"),
    (2017, 29, "Royal Challengers Bengaluru", "Sunrisers Hyderabad",
     "https://www.iplt20.com/news/article/washout-forces-rcb-srh-to-split-points"),
    (2025, 58, "Royal Challengers Bengaluru", "Kolkata Knight Riders",
     "https://www.iplt20.com/news/article/tata-ipl-2025-match-58-rcb-vs-kkr-match-report"),
    (2024, 63, "Gujarat Titans", "Kolkata Knight Riders", "https://www.iplt20.com/news/article/tata-ipl-2024-match-63-gt-vs-kkr-match-report"),
    (2024, 66, "Sunrisers Hyderabad", "Gujarat Titans", "https://www.iplt20.com/news/article/tata-ipl-2024-match-66-srh-vs-gt-match-report"),
    (2024, 70, "Rajasthan Royals", "Kolkata Knight Riders", "https://www.iplt20.com/news/article/tata-ipl-2024-match-70-rr-vs-kkr-match-report"),
]


def sides(matches):
    expanded = matches.selectExpr("*", "stack(2,team_1,team_2,team_2,team_1) as (team,opponent)",
                                  "coalesce(eliminator,winner) as decided_by")
    rows = expanded.selectExpr("match_id", "year", "stage", "num", "venue_id",
        "team as source_team", "team", "opponent", "coalesce(result='tie',false) as tied",
        "eliminator is not null as tie_break",
        """case when decided_by=team then 'W' when decided_by=opponent then 'L'
        when decided_by is null and result='tie' then 'T'
        when decided_by is null and result='no result' then 'NR' end as outcome""")
    return rows.replace(ALIASES, subset=["team", "opponent"])


def summary(rows, keys):
    from pyspark.sql import functions as F
    return rows.groupBy(*keys).agg(
        F.count("*").alias("played"),
        F.expr("count_if(outcome='W') as wins"), F.expr("count_if(outcome='L') as losses"),
        F.expr("count_if(outcome='NR') as no_results"), F.expr("count_if(outcome='T') as unresolved_ties"),
        F.expr("count_if(tied) as regulation_ties"),
        F.expr("count_if(tie_break and outcome='W') as tie_break_wins")
    ).selectExpr("*", "round(try_divide(100*wins,played-no_results),2) as win_pct")


def league(spark, rows):
    from pyspark.sql.window import Window
    from pyspark.sql import functions as F
    regular = rows.where("stage is null")
    sql = ",".join(f"({yr},{num},'{a}','{b}','{url}')" for yr,num,a,b,url in WASHOUTS)
    supplements = spark.sql(f"select * from values {sql} as t(year,num,a,b,source)")
    missing = supplements.join(regular.select("year","num"), ["year","num"], "left_anti")
    extras = missing.selectExpr("year","num","source","stack(2,a,b,b,a) as (team,opponent)",
                                "'NR' as outcome","false as tied","false as tie_break")
    combined = regular.unionByName(extras, allowMissingColumns=True)
    table = summary(combined, ["year","team"]).selectExpr("*",
        "2*wins+no_results+unresolved_ties as points")
    ranking = Window.partitionBy("year").orderBy(F.desc("points"))
    return missing, table.withColumn("points_rank", F.rank().over(ranking))


def build(spark, root, output):
    state = current(root)
    dest = (output / ("teams-" + uuid.uuid4().hex)).resolve()

    def save(frame, name):
        uri = (dest / ("ipl_" + name)).as_uri()
        frame.write.format("delta").save(uri)
        return spark.read.format("delta").load(uri)

    raw = read_table(spark, state, "raw_matches").selectExpr(
        "match_id", "get_json_object(raw_json,'$.info.event.stage') as stage",
        "cast(get_json_object(raw_json,'$.info.event.match_number') as int) as num")
    matches = read_table(spark, state, "dim_match").where(
        "event_name='Indian Premier League' and match_id!='1473495'"
    ).selectExpr("*","year(start_date) as year").join(raw,"match_id","left")
    rows = save(sides(matches), "team_results")
    n, unique, bad = rows.selectExpr("count(*)", "count(distinct match_id, team)",
        "count_if(outcome is null or team=opponent or (stage is null and num is null))").first()
    if not n or n != unique or bad or n != 2*matches.count():
        raise ValueError(f"Team coverage failed: {n}, {unique}, {bad}")
    for name, keys in [("team_career", ["team"]), ("team_season", ["year","team"]),
                       ("head_to_head", ["team","opponent"]), ("team_venue", ["team","venue_id"])]:
        save(summary(rows, keys), name)
    finals = rows.where("stage='Final' and outcome='W'").selectExpr(
        "year", "match_id", "team as champion", "opponent as runner_up")
    if finals.groupBy("year").count().where("count>1").count():
        raise ValueError("Multiple finals in one season")
    champions = save(finals, "champions")
    missing, standings = league(spark, rows)
    supplements = save(missing, "league_supplements")
    table = save(standings, "league_points")
    report = dict(root=str(root.resolve()), version=state["version"], matches=n//2,
                  finals=champions.count(), supplements=supplements.count())
    (dest / "manifest.json").write_text(json.dumps(report), encoding="utf-8")
    print(report)
    table.where("year=2024").orderBy("points_rank").show(truncate=False)
    champions.orderBy("year").show(truncate=False)
    return dest


if __name__ == "__main__":
    from .spark import session
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("data/incremental"))
    parser.add_argument("--output", type=Path, default=Path("data/gold"))
    args = parser.parse_args()
    spark = session()
    try:
        print(build(spark, args.root, args.output))
    finally:
        spark.stop()
