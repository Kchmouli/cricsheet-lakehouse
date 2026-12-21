import os
import unittest
from pathlib import Path

from cricsheet_lakehouse.matchups import innings, totals, PAIR
from cricsheet_lakehouse.phase_matchups import attach, reconcile


@unittest.skipUnless(os.getenv("TEST_SPARK"), "requires Spark")
class PhaseMatchups(unittest.TestCase):
    def test_phase_split(self):
        from cricsheet_lakehouse.spark import session
        spark = session()
        self.addCleanup(spark.stop)
        balls = spark.sql("""select 'm' match_id, 2024 year, 1 innings_number,
            1 over_position, seq ball_seq, 'a' batter_id, 'b' bowler_id, 'A' batter_name,
            so is_super_over, true is_ball_faced, false non_boundary, runs runs_batter,
            runs runs_total, cast(null as array<struct<player_out:string,kind:string>>) wickets
            from values (1,0,false),(2,6,false),(3,4,true) as t(seq,runs,so)""")
        phases = spark.sql("""select 'm' match_id, 1 innings_number, 1 over_position,
            seq ball_seq, phase over_phase from values (1,'unknown'),(2,'middle') as t(seq,phase)""")
        rows = innings(attach(balls, phases), ["over_phase"])
        split = totals(rows, [*PAIR,"over_phase"])
        self.assertEqual({r.over_phase:r.runs for r in split.collect()}, {"unknown":0,"middle":6})
        reference = totals(innings(balls), PAIR)
        reconcile(split,reference,PAIR)
        with self.assertRaises(ValueError):
            reconcile(split.where("over_phase='middle'"),reference,PAIR)
        if os.getenv("PHASE_MATCHUP_RUN"):
            self.snapshot(spark)

    def snapshot(self, spark):
        def read(root, name):
            uri = (Path(os.environ[root])/name).resolve().as_uri()
            return spark.read.format("delta").load(uri)

        for role, metric, table, root, base, rate, scale in [
            ("batter_id","runs","batting","GOLD_RUN","ipl_career","strike_rate",100),
            ("bowler_id","conceded","bowling","BOWLING_RUN","ipl_bowling_career","economy",6),
        ]:
            balls = "balls" if role=="batter_id" else "legal_balls"
            frame = read("PHASE_MATCHUP_RUN","ipl_phase_"+table)
            self.assertTrue(frame.where(
                f"not ({rate} <=> round(try_divide({scale}*{metric},{balls}),2))").isEmpty())
            actual = frame.groupBy(role).sum(metric, balls)
            expected = read(root,base).select("person_id",metric,balls)
            self.assertTrue(actual.exceptAll(expected).isEmpty())
            # Batters recorded solely as non-strikers can be absent from matchups.
            self.assertTrue(expected.exceptAll(actual).where(f"{metric}!=0 or {balls}!=0").isEmpty())
        pair = read("PHASE_MATCHUP_RUN","ipl_phase_matchup_career").where(
            "batter_id='ba607b88' and bowler_id='462411b3'")
        self.assertEqual({r.over_phase:(r.runs,r.balls,r.dismissals) for r in pair.collect()},
                         {"powerplay":(76,44,2), "middle":(50,47,3), "death":(33,17,0)})
