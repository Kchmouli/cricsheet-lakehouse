import os
import unittest
from pathlib import Path

from cricsheet_lakehouse.bowling import innings, totals, validate


@unittest.skipUnless(os.getenv("TEST_SPARK"), "requires Spark")
class GoldBowling(unittest.TestCase):
    def test_bowling(self):
        from cricsheet_lakehouse.spark import session
        spark = session()
        self.addCleanup(spark.stop)
        balls = spark.sql("""
            SELECT '1' match_id, 1 innings_number, pos over_position, extra is_super_over,
                   id bowler_id, legal is_legal_ball, runs runs_batter, map(kind,n) extras
            FROM VALUES
              (1,false,'a',true,0,'byes',1,6),
              (2,false,'a',false,0,'wides',2,1),
              (2,false,'a',false,4,'noballs',1,1),
              (2,false,'a',true,0,'legbyes',1,6),
              (3,false,'a',true,0,'byes',0,5),
              (4,false,'a',true,0,'byes',0,3),
              (4,false,'b',true,0,'byes',0,3),
              (5,true,'a',true,6,'byes',0,1)
            AS t(pos,extra,id,legal,runs,kind,n,reps)
            LATERAL VIEW explode(sequence(1,reps)) r AS i""")
        wickets = spark.sql("""
            SELECT * FROM VALUES ('1',1,false,'a',true), ('1',1,false,'a',false),
                ('1',1,true,'a',true)
            AS t(match_id,innings_number,is_super_over,bowler_id,is_bowler_wicket)""")
        result = totals(innings(balls, wickets), ["person_id"])
        rows = {r.person_id: r for r in result.collect()}
        a, b = rows["a"], rows["b"]
        self.assertEqual((a.legal_balls, a.conceded, a.wickets, a.maidens), (20, 7, 1, 1))
        self.assertEqual((a.economy, a.average, a.strike_rate), (2.1, 7, 20))
        self.assertEqual((b.maidens, b.average, b.strike_rate), (0, None, None))
        sample = spark.sql("""SELECT * FROM VALUES ('a',24,11,4,0), ('a',24,29,5,0),
            ('a',24,16,5,0) AS t(person_id,legal_balls,conceded,wickets,maidens)""")
        best = totals(sample, ["person_id"]).first()
        self.assertEqual((best.best_wickets, best.best_runs), (5, 16))
        self.assertEqual((best.four_wicket_hauls, best.five_wicket_hauls), (1, 2))
        if os.getenv("BOWLING_RUN"):
            report = validate(spark, Path(os.environ["BOWLING_RUN"]).resolve())
            self.assertEqual(report["checked"], 327)
            self.assertEqual(report["differences"], [
                ["462411b3", "2017", "conceded", 440, 441],
                ["462411b3", "Career", "conceded", 4441, 4442]])

