import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.discover import response_report
from cricsheet_lakehouse.scoring import over_counts, profile, scoring


def ball(n=0, reverse=False, **kwargs):
    striker, partner = ("B", "A") if reverse else ("A", "B")
    return {"batter": striker, "non_striker": partner, "runs": {"batter": n}, **kwargs}


class Scoring(unittest.TestCase):
    def test_observed_rotation(self):
        rows = over_counts([ball(), ball(1), ball(2, True), ball(3, True), ball(1)])
        self.assertEqual((rows["A"]["opportunities"], rows["A"]["rotations"]), (2, 1))
        self.assertEqual((rows["B"]["opportunities"], rows["B"]["rotations"]), (2, 1))
        for first in (
            ball(4),
            ball(extras={"byes": 1}),
            ball(wickets=[{}]),
            ball(1, extras={"noballs": 1}),
        ):
            self.assertEqual(
                over_counts([first, ball(reverse=True)])["A"]["opportunities"], 0
            )
        self.assertEqual(
            over_counts([ball(1), ball(non_striker="C")])["A"]["opportunities"], 0
        )

    def test_boundaries(self):
        ran = ball(4)
        ran["runs"]["non_boundary"] = True
        row = over_counts(
            [ran, ball(6, extras={"noballs": 1}), ball(extras={"wides": 1}), ball(4)]
        )["A"]
        self.assertEqual((row["boundary_runs"], row["runs"], row["balls"]), (10, 14, 3))

    def test_limits(self):
        rows = [
            {"counts": {"balls": 50, "runs": 20, "boundary_runs": 12}}
            for _ in range(10)
        ]
        self.assertIsNone(profile("dependency", rows[:9], 1))
        self.assertIsNone(profile("dependency", rows, 501))
        self.assertEqual(
            profile("dependency", rows, 500)["leave_one_out_pct"], [60, 60]
        )
        for row in rows[1:]:
            row["counts"]["runs"] = 0
        self.assertIsNone(profile("dependency", rows, 500))

    def test_over_break_and_super_over(self):
        doc = {
            "info": {"registry": {"people": {"A": "a", "B": "b"}}},
            "innings": [
                {
                    "overs": [
                        {"deliveries": [ball(1)]},
                        {"deliveries": [ball(reverse=True)]},
                    ]
                },
                {"super_over": True, "overs": [{"deliveries": [ball(6)]}]},
            ],
        }
        docs = [(str(i), doc) for i in range(10)]
        needed = {k: "hash" for k, _ in docs}
        self.assertEqual(scoring("rotation", 1, needed, docs)["qualified"], 0)
        self.assertEqual(
            scoring("dependency", 1, needed, docs)["candidates"][0]["numerator"], 0
        )

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"),
        "requires historical catalog and source",
    )
    def test_history(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            for topic, player, n, d, size in [
                ("dependency", "SP Narine", 1484, 1820, 140),
                ("rotation", "AK Markram", 489, 804, 103),
            ]:
                report = response_report(
                    db, topic, [Path(os.environ["IPL_RUN"]) / "source.zip"], 500
                )
                self.assertEqual(report["qualified"], size)
                leader = report["candidates"][0]
                self.assertEqual(
                    (leader["player"], leader["numerator"], leader["denominator"]),
                    (player, n, d),
                )
