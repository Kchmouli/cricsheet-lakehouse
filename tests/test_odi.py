import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.context import context
from cricsheet_lakehouse.odi import summarize
from cricsheet_lakehouse.social import scoped_story


class ODI(unittest.TestCase):
    def test_scope(self):
        for option in (
            {"format": "T20"},
            {"balls_per_over": 5},
            {"match_id": "123"},
            {"metric": "runs"},
            {"level": "club"},
        ):
            with self.assertRaises(ValueError):
                context(None, odi="control", **option)

    def test_domestic_scope(self):
        for option in (
            {"competition": None},
            {"level": "international"},
            {"format": "ODI"},
            {"odi": "chase"},
            {"test_bowling": "pressure", "archives": ["a"]},
        ):
            args = {"competition": "One-Day Cup", **option}
            with self.assertRaises(ValueError):
                context(None, domestic_one_day="control", **args)

    @unittest.skipUnless(os.getenv("CATALOG_DB"), "requires historical snapshot")
    def test_domestic_history(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            report = context(
                db,
                competition="Rachael Heyhoe Flint Trophy",
                domestic_one_day="control",
                player="S Glenn",
            )
            c = report["candidates"][0]
            self.assertEqual(
                (c["topic"], c["value"], c["matches"]), ("odm-control", "3.30", 11)
            )
            self.assertIn("Domestic", scoped_story(c, report["scope"])[-1])
            empty = context(
                db, competition="ECB Women's One-Day Cup", domestic_one_day="control"
            )
            self.assertEqual(empty["scope"]["eligible_matches"], 0)
            self.assertFalse(empty["candidates"])

    def test_samples(self):
        rows = [
            {"stats": {"legal": 30, "conceded": 20, "wickets": 1}} for _ in range(10)
        ]
        self.assertEqual(summarize("control", rows)["value"], "4.00")
        rows[0]["stats"]["legal"] = 29
        self.assertIsNone(summarize("control", rows))
        rows = [{"stats": {"runs": 15, "balls": 10, "outs": 0}} for _ in range(10)]
        rows.append({"stats": {"runs": 0, "balls": 0, "outs": 1}})
        self.assertEqual(summarize("chase", rows)["totals"]["outs"], 1)
        self.assertIsNone(summarize("chase", rows[1:]))

    def test_acceleration(self):
        rows = [
            {
                "stats": {
                    "middle_runs": 8,
                    "middle_balls": 10,
                    "late_runs": 12,
                    "late_balls": 10,
                }
            }
            for _ in range(10)
        ]
        self.assertEqual(summarize("acceleration", rows)["leave_one_out"], [40, 40])
        for r in rows[1:]:
            r["stats"]["late_runs"] = 8
        self.assertIsNone(summarize("acceleration", rows))

    @unittest.skipUnless(os.getenv("CATALOG_DB"), "requires historical snapshot")
    def test_history(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            for gender, mode, player, value in [
                ("female", "acceleration", "CL Tryon", "69.62"),
                ("female", "control", "P Siaka", "2.84"),
                ("male", "chase", "Shahid Afridi", "161.70"),
            ]:
                report = context(db, gender=gender, odi=mode, player=player)
                c = report["candidates"][0]
                self.assertEqual(c["value"], value)
                self.assertEqual(c["player"], player)
                self.assertEqual(
                    len({r["match_id"] for r in c["evidence"]}), len(c["evidence"])
                )
                self.assertIn("ODI", scoped_story(c, report["scope"])[-1])
                self.assertNotIn("IPL", scoped_story(c, report["scope"])[-1])
