import os
import unittest
from pathlib import Path

from cricsheet_lakehouse.gold import innings, totals, validate


@unittest.skipUnless(os.getenv("TEST_SPARK"), "requires Spark")
class GoldBatting(unittest.TestCase):
    def test_batting(self):
        from cricsheet_lakehouse.spark import session
        spark = session()
        self.addCleanup(spark.stop)
        balls = spark.sql("""
            SELECT * FROM VALUES
            ('1', 1, false, 'a', 'b', 4, true, true),
            ('1', 1, false, 'a', 'b', 0, false, false),
            ('1', 2, true, 'a', 'b', 6, true, false)
            AS t(match_id, innings_number, is_super_over, batter_id, non_striker_id,
                 runs_batter, is_ball_faced, non_boundary)""")
        wickets = spark.sql("""
            SELECT * FROM VALUES ('1', 1, false, 'b', true), ('1', 1, false, 'a', false)
            AS t(match_id, innings_number, is_super_over, player_out_id, is_dismissal)""")
        result = totals(innings(balls, wickets), ["person_id"])
        rows = {r.person_id: r for r in result.collect()}
        a, b = rows["a"], rows["b"]
        self.assertEqual((a.runs, a.balls, a.fours, a.not_outs, a.average), (4, 1, 0, 1, None))
        self.assertEqual((b.balls, b.not_outs, b.strike_rate), (0, 0, None))
        if os.getenv("GOLD_RUN"):
            report = validate(spark, Path(os.environ["GOLD_RUN"]).resolve())
            self.assertEqual(report["checked"], 883)
            self.assertEqual(report["differences"], [
                ["740742ef", "2024", "fours", 45, 44],
                ["740742ef", "Career", "fours", 661, 660],
                ["462411b3", "2016", "not_outs", 1, 2],
                ["462411b3", "Career", "not_outs", 25, 26]])

