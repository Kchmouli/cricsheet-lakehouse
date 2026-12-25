import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.discover import response_report
from cricsheet_lakehouse.finishing import final_overs, summary


def ball(runs=0, **extras):
    return {
        "batter": "A",
        "runs": {"batter": runs, "total": runs + sum(extras.values())},
        "extras": extras,
    }


def chase(last):
    overs = [{"over": i, "deliveries": [ball()] * 6} for i in range(18)]
    overs.append({"over": 18, "deliveries": last})
    return {"target": {"runs": 24}, "overs": overs}


class Finishing(unittest.TestCase):
    def test_before_delivery(self):
        # Exactly 12 required, then below, then back to 12 after two dots.
        self.assertEqual(
            final_overs(chase([ball(6), ball(), ball(), ball(1)]))["A"], [7, 2, 0]
        )
        self.assertEqual(
            final_overs(chase([ball(1, noballs=1), ball(4)]))["A"], [1, 1, 0]
        )

    def test_wide_dismissal(self):
        wide = ball(wides=1)
        wide["wickets"] = [{"player_out": "A", "kind": "stumped"}]
        self.assertEqual(final_overs(chase([wide]))["A"], [0, 0, 1])

    def test_samples(self):
        rows = [
            {"balls": 5, "runs": 10, "outs": 0, "team_won": True} for _ in range(10)
        ]
        rows.append({"balls": 0, "runs": 0, "outs": 1, "team_won": True})
        self.assertIsNone(summary(rows[1:], 1))
        self.assertIsNone(summary(rows, 51))
        stats = summary(rows, 50)
        self.assertEqual((stats["team_wins"], stats["striker_outs"]), (10, 1))
        self.assertEqual(stats["leave_one_out_sr"], [200, 200])

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"),
        "requires historical catalog and archive",
    )
    def test_history(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            report = response_report(
                db, "finishing", [Path(os.environ["IPL_RUN"]) / "source.zip"]
            )
        self.assertEqual(
            (report["eligible_chases"], report["pressure_chases"], report["qualified"]),
            (1181, 584, 16),
        )
        first, second = report["candidates"][:2]
        fields = (
            "player",
            "runs",
            "balls",
            "striker_outs",
            "team_wins",
            "matches_faced",
        )
        self.assertEqual(
            tuple(first[k] for k in fields), ("MS Dhoni", 512, 211, 13, 14, 36)
        )
        self.assertEqual(
            tuple(second[k] for k in fields), ("DA Miller", 173, 70, 2, 5, 13)
        )
        self.assertEqual(first["leave_one_out_sr"], [238.83, 246.38])
