import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.context import context
from cricsheet_lakehouse.pressure import sequences


class Pressure(unittest.TestCase):
    def test_streak(self):
        dot = {"bowler": "A", "runs": {"total": 0}}
        other = {"bowler": "B", "runs": {"total": 4}}
        for extra in ("wides", "noballs", "byes", "legbyes"):
            run = {"bowler": "A", "runs": {"total": 1}, "extras": {extra: 1}}
            result = sequences(
                {
                    "overs": [
                        {"deliveries": [dot, other]},
                        {"deliveries": [dot, run, dot]},
                    ]
                }
            )
            self.assertEqual(
                result["A"],
                {"pressure": 2, "dots": 3, "balls": 3 + int(extra.endswith("byes"))},
            )
            self.assertEqual(result["B"]["pressure"], 0)

    def test_modes(self):
        with self.assertRaisesRegex(ValueError, "archive"):
            context(None, test_bowling="pressure")
        with self.assertRaisesRegex(ValueError, "one Test"):
            context(None, test_bowling="pressure", test_recovery=True, archives=["a"])

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"), "needs catalog and archive"
    )
    def test_known_bowlers(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            for mid, name, team, mode, value in [
                ("995451", "Herath", "Sri Lanka", "pressure", "76"),
                ("1336073", "Ecclestone", "England", "workload", "278"),
            ]:
                report = context(
                    db,
                    test_bowling=mode,
                    match_id=mid,
                    player=name,
                    team=team,
                    opponent="Australia",
                    archives=[Path(os.environ["IPL_RUN"]) / "source.zip"],
                )
                self.assertEqual(report["candidates"][0]["value"], value)
