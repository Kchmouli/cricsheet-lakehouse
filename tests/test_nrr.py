import os
import unittest
from pathlib import Path

from cricsheet_lakehouse.nrr import credits


@unittest.skipUnless(os.getenv("TEST_SPARK"), "requires Spark")
class NetRate(unittest.TestCase):
    def test_rates(self):
        from cricsheet_lakehouse.spark import session
        spark = session()
        self.addCleanup(spark.stop)
        sql = spark.sql
        rows = sql("""select id match_id, team source_team, team, opponent, 2024 year,
            null stage, 'W' outcome from values (1),(2),(3) as m(id)
            cross join (values ('A','B'),('B','A')) as t(team,opponent)""")
        matches = sql("""select * from values (1,null,20,'A',30),(2,'D/L',20,'B',null),
            (3,'D/L',20,'A',5) as m(match_id,method,scheduled_overs,winner,margin_runs)""")
        slots = sql("""select id match_id, n innings_number, team batting_team, 0 penalty_pre,
            0 penalty_post, target_overs, target_runs from values
            (1,1,'A',null,null),(1,2,'B',20,151),(2,1,'A',null,null),(2,2,'B',9.2,81),
            (3,1,'A',null,null),(3,2,'B',20,151)
            as t(id,n,team,target_overs,target_runs)""")
        balls = sql("""select id match_id, n innings_number, false is_super_over,
            true is_legal_ball, 1+floor((i-1)/6) over_position, if(i=1,r,0) runs_total from values
            (1,1,150,100),(1,2,120,90),(2,1,150,120),(2,2,81,50),
            (3,1,150,120),(3,2,60,48) as t(id,n,r,b)
            lateral view explode(sequence(1,b)) v as i""")
        wickets = sql("""select 1 match_id,n innings_number,true is_dismissal,false is_super_over
            from values (1),(2) as t(n) lateral view explode(sequence(1,9)) v as i""")
        result = credits(rows,slots,balls,wickets,matches)
        actual = {(r.match_id,r.team):(r.credited_runs,r.credited_balls) for r in result.collect()}
        self.assertEqual(actual, {(1,'A'):(150,120),(1,'B'):(120,120),
            (2,'A'):(80,56),(2,'B'):(81,50),(3,'A'):(65,48),(3,'B'):(60,48)})
        if os.getenv("NRR_RUN"):
            root = Path(os.environ["NRR_RUN"]).resolve()
            table = spark.read.format("delta").load((root/"ipl_standings").as_uri())
            from cricsheet_lakehouse.reconciliation import reconcile
            self.assertEqual(table.count(), 166)
            self.assertEqual(reconcile(table), [])
            ledger = spark.read.format("delta").load((root/"ipl_nrr_credits").as_uri())
            examples = ledger.where("innings_number=2 and match_id in "
                "('1136564','501255','335994','336015','392198')").collect()
            self.assertEqual({r.match_id:(r.legal,r.credited_balls) for r in examples},
                {"1136564":(96,95),"501255":(74,75),"335994":(73,72),
                 "336015":(114,115),"392198":(112,111)})
            names = ["Gujarat Titans","Chennai Super Kings","Lucknow Super Giants",
                     "Mumbai Indians","Rajasthan Royals","Royal Challengers Bengaluru",
                     "Kolkata Knight Riders","Punjab Kings","Delhi Capitals","Sunrisers Hyderabad"]
            for year, order, points, rates in [
                (2023,range(10),[20,17,17,16,14,14,12,12,10,8],
                 [.809,.652,.284,-.044,.148,.135,-.239,-.304,-.808,-.590]),
                (2024,[6,9,4,5,1,8,2,0,7,3],[20,17,17,14,14,14,14,12,10,8],
                 [1.428,.414,.273,.459,.392,-.377,-.667,-1.063,-.353,-.318])]:
                expected = {names[i]:(rank,p,r) for rank,(i,p,r) in
                            enumerate(zip(order,points,rates),1)}
                records = table.where(table.year==year).collect()
                self.assertEqual(len(records),10)
                self.assertEqual({r.team:(r.standing,r.points,r.nrr) for r in records},expected)

