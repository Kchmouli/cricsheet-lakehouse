import os
import unittest
from pathlib import Path

from cricsheet_lakehouse.stats import KOHLI, aggregate, batting, compare, documents, discrepancies

REFERENCE = Path(__file__).with_name("kohli_ipl.csv")


class BattingTests(unittest.TestCase):
    def test_ball_rules(self):
        def ball(runs, extras=None, non_boundary=False, batter="VK"):
            return {"batter": batter, "runs": {"batter": runs, "non_boundary": non_boundary},
                    "extras": extras or {}}

        balls = [ball(0, {"wides": 2}), ball(4, {"noballs": 1}),
                 ball(4, non_boundary=True), ball(6), ball(1, batter="Other")]
        doc = {"info": {"registry": {"people": {"VK": KOHLI, "Other": "x"}},
                        "players": {"RCB": ["VK"]}},
               "innings": [{"overs": [{"deliveries": balls}]},
                           {"super_over": True, "overs": [{"deliveries": balls}]}]}
        stats = batting(doc, KOHLI)
        self.assertEqual((stats["runs"], stats["balls"], stats["fours"], stats["sixes"]),
                         (14, 3, 1, 1))

    def test_unexpected_difference_fails(self):
        self.assertTrue(discrepancies([("2012", "runs", 363, 364)]))
        self.assertTrue(discrepancies([("2012", "matches", 14, 16)]))

    def check_totals(self, records):
        actual = aggregate(records, KOHLI)
        self.assertEqual(len(actual), 20)
        self.assertEqual(actual["Career"]["runs"], 9336)
        self.assertEqual(discrepancies(compare(actual, REFERENCE)), [])

    @unittest.skipUnless(os.getenv("IPL_RUN"), "Set IPL_RUN to a full landing run")
    def test_archive(self):
        self.check_totals(documents(Path(os.environ["IPL_RUN"])))

    @unittest.skipUnless(os.getenv("IPL_DELTA"), "Set IPL_DELTA to historical Bronze")
    def test_bronze(self):
        import json
        from cricsheet_lakehouse.spark import session
        from pyspark.sql import functions as F

        spark = session()
        self.addCleanup(spark.stop)
        table = spark.read.format("delta").load(Path(os.environ["IPL_DELTA"]).resolve().as_uri())
        rows = table.where(F.col("raw_json").contains(KOHLI)).select("match_id", "raw_json")
        self.check_totals((row.match_id, json.loads(row.raw_json)) for row in rows.toLocalIterator())
