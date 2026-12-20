import os
import unittest
from pathlib import Path

from cricsheet_lakehouse.teams import sides, summary


@unittest.skipUnless(os.getenv("TEST_SPARK"), "requires Spark")
class TeamResults(unittest.TestCase):
    def test_results(self):
        from cricsheet_lakehouse.spark import session
        spark = session()
        self.addCleanup(spark.stop)
        data = spark.sql("""select id match_id, 2020 year, null stage, 1 num, 'v' venue_id,
            'Kings XI Punjab' team_1, 'Mumbai Indians' team_2, result, winner, eliminator
            from values ('1','tie',null,'Kings XI Punjab'),('2','tie',null,null),
            ('3','no result',null,null),('4',null,'Mumbai Indians',null)
            as t(id,result,winner,eliminator)""")
        row = summary(sides(data), ["team"]).where("team='Punjab Kings'").first()
        self.assertEqual((row.played,row.wins,row.losses,row.unresolved_ties,row.no_results),
                         (4,1,1,1,1))
        self.assertEqual((row.regulation_ties,row.tie_break_wins,row.win_pct), (2,1,33.33))
        if os.getenv("TEAM_RUN"):
            self.historical(spark, Path(os.environ["TEAM_RUN"]).resolve())

    def historical(self, spark, root):
        def read(name):
            return spark.read.format("delta").load((root / ("ipl_" + name)).as_uri())
        results = read("team_results").collect()
        self.assertEqual(len(results), 2484)
        self.assertEqual(len({(r.match_id, r.team) for r in results}), 2484)
        self.assertNotIn("1473495", {r.match_id for r in results})
        for name in ("team_venue","team_season","team_career"):
            self.assertEqual(sum(r.played for r in read(name).collect()), len(results))
        pairs = {(r.team,r.opponent):r for r in read("head_to_head").collect()}
        for (a,b), row in pairs.items():
            reverse = pairs[b,a]
            self.assertEqual((row.played,row.wins,row.losses,row.no_results),
                             (reverse.played,reverse.losses,reverse.wins,reverse.no_results))
        supplements = read("league_supplements").collect()
        self.assertEqual(len(supplements), 12)
        self.assertEqual({(r.year,r.num) for r in supplements}, {
            (2008,47),(2009,7),(2009,13),(2011,20),(2012,32),(2012,34),
            (2015,25),(2017,29),(2024,63),(2024,66),(2024,70),(2025,58)})
        for r in read("league_points").collect():
            self.assertEqual(r.played, 16 if r.year in (2012,2013) else 14, r)
            self.assertEqual(r.points, 2*r.wins+r.no_results+r.unresolved_ties, r)
        league = read("league_points").where("year=2024").collect()
        self.assertEqual(len(league), 10)
        self.assertTrue(all(r.played == 14 for r in league))
        self.assertEqual({r.team:r.points for r in league}, {
            "Kolkata Knight Riders":20, "Sunrisers Hyderabad":17, "Rajasthan Royals":17,
            "Royal Challengers Bengaluru":14, "Chennai Super Kings":14, "Delhi Capitals":14,
            "Lucknow Super Giants":14, "Gujarat Titans":12, "Punjab Kings":10, "Mumbai Indians":8})
        finals = {r.year:r for r in read("champions").collect()}
        self.assertEqual(set(finals), set(range(2008,2027)))
        self.assertEqual((finals[2024].champion,finals[2024].runner_up),
                         ("Kolkata Knight Riders","Sunrisers Hyderabad"))

