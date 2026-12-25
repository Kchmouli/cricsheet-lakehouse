import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.discover import compare, discover


def sample():
    return [
        {"match_id": str(i), "band": band, "balls": 10, "runs": band, "dismissals": 0}
        for i in range(10)
        for band in (8, 12)
    ]


class Discovery(unittest.TestCase):
    def test_shared_matches(self):
        rows = sample()
        rows[0]["runs"] += 5
        rows[1]["runs"] += 5
        result = compare(rows, 100)
        self.assertEqual(result["leave_one_out_range"], [40, 40])
        self.assertIsNone(compare(rows, 101))
        self.assertIsNone(compare(rows[1:], 1))

    def test_reversal_and_duplicate(self):
        rows = sample()
        rows[0]["runs"] += 45
        self.assertIsNone(compare(rows, 100))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            compare(rows + rows[:1], 100)

    def test_decline(self):
        rows = sample()
        for r in rows:
            r["runs"] = 20 - r["runs"]
        self.assertEqual(compare(rows, 100)["strike_rate_difference"], -40)

    @unittest.skipUnless(os.getenv("CATALOG_DB"), "requires historical catalog")
    def test_history(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            report = discover(db, limit=100)
            self.assertEqual(
                discover(db, limit=1)["candidates"], report["candidates"][:1]
            )
        self.assertEqual((report["fixtures"], report["eligible_chases"]), (1242, 1181))
        self.assertEqual(len({r["id"] for r in report["candidates"]}), 38)
        leader = report["candidates"][0]
        self.assertEqual(leader["player"], "MS Dhoni")
        self.assertEqual(leader["leave_one_out_range"], [76.73, 83.16])
        for band, key, runs, balls in [
            (8, "required_8_to_under_10", 320, 343),
            (12, "required_12_plus", 1206, 698),
        ]:
            self.assertEqual((leader[key]["runs"], leader[key]["balls"]), (runs, balls))
            self.assertEqual(
                sum(r["runs"] for r in leader["evidence"] if r["band"] == band), runs
            )
