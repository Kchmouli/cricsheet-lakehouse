import os
import unittest
from pathlib import Path

from cricsheet_lakehouse.benchmarks import benchmark, figures
from cricsheet_lakehouse.stats import documents


# Compare exact differences as well as totals. A change in either direction
# requires a review of the snapshot and the published scorecards.
OBSERVED = {
    ("Rohit Sharma", "2024", "fours", 45, 44),
    ("Rohit Sharma", "Career", "fours", 661, 660),
    ("MS Dhoni", "2012", "matches", 18, 19),
    ("MS Dhoni", "Career", "matches", 277, 278),
    ("Jasprit Bumrah", "2017", "conceded", 440, 441),
    ("Jasprit Bumrah", "Career", "conceded", 4441, 4442),
    ("Jasprit Bumrah", "2016", "not_outs", 1, 2),
    ("Jasprit Bumrah", "Career", "not_outs", 25, 26),
    ("Sunil Narine", "2024", "matches", 14, 15),
    ("Sunil Narine", "Career", "matches", 201, 202),
}


class PanelTests(unittest.TestCase):
    def test_bowling_rules(self):
        def ball(extra, wickets=()):
            return dict(batter="A", non_striker="B", bowler="C", extras=extra,
                        runs={"batter": 0}, wickets=[dict(player_out="A", kind=k) for k in wickets])

        balls = [ball({"wides": 2}, ["stumped"]), ball({"noballs": 1}, ["run out"]),
                 ball({"legbyes": 4}), ball({"byes": 1}), ball({"penalty": 5}),
                 ball({}, ["caught", "retired hurt"])]
        doc = {"info": {"registry": {"people": {"A": "a", "B": "b", "C": "c"}},
                        "players": {"team": ["A", "B", "C"]}},
               "innings": [{"overs": [{"deliveries": balls}]},
                           {"super_over": True, "overs": [{"deliveries": balls}]}]}
        result = figures(doc, "c")
        self.assertEqual((result["legal_balls"], result["conceded"], result["wickets"]),
                         (4, 3, 2))
        self.assertEqual(figures(doc, "b")["not_outs"], 1)
        self.assertEqual(figures(doc, "a")["not_outs"], 0)

    def check_panel(self, records):
        count, diff = benchmark(records, Path(__file__).with_name("ipl_panel.csv"))
        self.assertEqual(count, 1199)
        self.assertCountEqual(diff, OBSERVED)

    @unittest.skipUnless(os.getenv("IPL_RUN"), "Requires a full landing snapshot")
    def test_archive_panel(self):
        self.check_panel(documents(Path(os.environ["IPL_RUN"])))

    @unittest.skipUnless(os.getenv("IPL_DELTA"), "Requires historical Bronze")
    def test_delta_panel(self):
        import json
        from cricsheet_lakehouse.spark import session
        from pyspark.sql import functions as F

        spark = session()
        self.addCleanup(spark.stop)
        table = spark.read.format("delta").load(Path(os.environ["IPL_DELTA"]).resolve().as_uri())
        rows = table.where(F.col("raw_json").contains("Indian Premier League"))
        self.check_panel((row.match_id, json.loads(row.raw_json))
                         for row in rows.select("match_id", "raw_json").toLocalIterator())
