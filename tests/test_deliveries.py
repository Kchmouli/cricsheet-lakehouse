import csv
import json
import os
import unittest
from collections import Counter, defaultdict
from pathlib import Path


@unittest.skipUnless(os.getenv("BALLS_RUN"), "Requires completed Silver delivery snapshot")
class DeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cricsheet_lakehouse.spark import session
        from pyspark.sql import functions as F

        root = Path(os.environ["BALLS_RUN"])
        meta = json.loads((root / "manifest.json").read_text())
        parent = Path(meta["silver_run"])
        spark = session()
        cls.addClassCleanup(spark.stop)
        cls.balls = spark.read.format("delta").load((root / "deliveries").resolve().as_uri())
        cls.matches = spark.read.format("delta").load((parent / "dim_match").resolve().as_uri())
        years = cls.matches.where(
            "event_name = 'Indian Premier League' AND match_id <> '1473495' "
            "AND year(start_date) BETWEEN 2008 AND 2026"
        ).selectExpr("match_id", "year(start_date) as yr")
        cls.ipl = cls.balls.where("not is_super_over").join(F.broadcast(years), "match_id").cache()
        cls.addClassCleanup(cls.ipl.unpersist)

    def test_snapshot(self):
        counts = self.balls.selectExpr(
            "count(*)", "sum(runs_total)", "sum(wicket_entries)",
            "count_if(runs_batter + runs_extras != runs_total)",
            "count_if(aggregate(map_values(extras), 0, (n,x) -> n+x) != runs_extras)",
            "count_if(extras IS NULL AND runs_extras != 0)"
        ).first()
        self.assertEqual(tuple(counts), (11894730, 9628057, 364896, 0, 0, 0))
        missing = self.balls.where("batter_id IS NULL OR non_striker_id IS NULL OR bowler_id IS NULL")
        self.assertEqual({r.match_id for r in missing.select("match_id").distinct().collect()},
                         {"1130677", "1229824"})

    def test_ipl_season_stats(self):
        from pyspark.sql import functions as F

        base = Path(__file__).parent
        with (base / "ipl_panel.csv").open() as src:
            panel = list(csv.DictReader(src))
        with (base / "kohli_ipl.csv").open() as src:
            kohli = [dict(row, person_id="ba607b88") for row in csv.DictReader(src)]
        players = {r["person_id"] for r in panel + kohli}
        bat = self.ipl.where(F.col("batter_id").isin(list(players))).groupBy(
            "yr", "match_id", "innings_number", "batter_id").agg(
                F.sum("runs_batter").alias("runs"), F.count_if("is_ball_faced").alias("balls"),
                F.count_if(F.expr("runs_batter=6 AND NOT non_boundary")).alias("sixes"))
        totals = defaultdict(Counter)
        for r in bat.collect():
            for yr in (str(r.yr), "Career"):
                totals[r.batter_id, yr].update(runs=r.runs, balls=r.balls, sixes=r.sixes,
                                              hundreds=int(r.runs >= 100), fifties=int(50 <= r.runs < 100))
        bowled = self.ipl.where(F.col("bowler_id").isin(list(players))).groupBy("yr", "bowler_id").agg(
            F.count_if("is_legal_ball").alias("legal_balls"),
            F.expr("""sum(coalesce(size(filter(wickets, w -> w.kind in
                   ('bowled','caught','caught and bowled','lbw','stumped','hit wicket'))),0))""").alias("wk"))
        for r in bowled.collect():
            for yr in (str(r.yr), "Career"):
                totals[r.bowler_id, yr].update(legal_balls=r.legal_balls, wickets=r.wk)
        self.assertEqual(len(panel + kohli), 129)
        for row in panel + kohli:
            key = row["person_id"], row["year"]
            for field in ("runs", "balls", "sixes", "hundreds", "fifties", "legal_balls", "wickets"):
                if field in row:
                    self.assertEqual(totals[key][field], int(row[field]), (key, field))
