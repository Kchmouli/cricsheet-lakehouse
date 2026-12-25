import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.discover import response_report
from cricsheet_lakehouse.responses import comparison, observations, responses


def ball(runs=0, **changes):
    return {
        "batter": "A",
        "bowler": "B",
        "runs": {"total": runs, "batter": runs},
        **changes,
    }


class Responses(unittest.TestCase):
    def test_exact_streak(self):
        seq = [ball()] * 4 + [ball(6)]
        self.assertEqual(
            list(observations(seq, "dots")), [("A", False, False), ("A", True, False)]
        )
        for stop in (
            ball(wickets=[{}]),
            ball(extras={"wides": 1}),
            ball(batter="C"),
            ball(bowler="D"),
        ):
            self.assertFalse(
                any(
                    t
                    for _, t, _ in observations([ball(), stop, ball(), ball(4)], "dots")
                )
            )

    def test_next_attempt(self):
        seq = [ball(6), ball(runs=4), ball(0, extras={"wides": 1}), ball(4, bowler="X")]
        seq[1]["runs"]["non_boundary"] = True
        self.assertEqual(
            list(observations(seq, "boundaries")),
            [("B", True, False), ("B", False, False)],
        )

    def test_no_cross_over_or_super_over(self):
        over = {"deliveries": [ball(6)]}
        doc = {
            "info": {"registry": {"people": {"B": "id"}}},
            "innings": [
                {"overs": [over, over]},
                {"super_over": True, "overs": [{"deliveries": [ball(6), ball(4)]}]},
            ],
        }
        self.assertEqual(
            responses("boundaries", 1, {"1": "hash"}, [("1", doc)])[
                "fixtures_with_observations"
            ],
            0,
        )

    def test_samples_and_reversal(self):
        rows = [{"counts": [5, 1, 5, 1]} for _ in range(10)]
        self.assertIsNone(comparison(rows[:9], 1))
        rows[0] = {"counts": [5, 1, 5, 4]}
        self.assertIsNone(comparison(rows, 50))
        rows[1] = rows[0]
        self.assertIsNone(comparison(rows, 51))
        self.assertEqual(comparison(rows, 50)["gap_pp"], 12)

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"), "requires catalog and archive"
    )
    def test_history(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            for topic, player, counts in [
                ("dots", "DA Warner", [909, 176, 71, 6]),
                ("boundaries", "K Gowtham", [410, 55, 91, 30]),
            ]:
                report = response_report(
                    db, topic, [Path(os.environ["IPL_RUN"]) / "source.zip"]
                )
                self.assertEqual(report["fixtures_with_observations"], 1242)
                first = report["candidates"][0]
                self.assertEqual((first["player"], first["counts"]), (player, counts))
