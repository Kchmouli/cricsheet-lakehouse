import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse.catalog import pressure_rows
from cricsheet_lakehouse.discover import (
    add_context,
    compare,
    discover,
    matched,
    shortlist,
)


def sample():
    return [
        {"match_id": str(i), "band": band, "balls": 10, "runs": band, "dismissals": 0}
        for i in range(10)
        for band in (8, 12)
    ]


class Discovery(unittest.TestCase):
    def test_review_history(self):
        def report(digest="a"):
            return {
                "candidates": [
                    {"id": name, "evidence": [{"match_id": "1", "sha256": digest}]}
                    for name in ("one", "two")
                ]
            }

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "reviews.sqlite"
            preview = report()
            shortlist(preview, path, 1, fresh=True)
            key = preview["candidates"][0]["review_key"]
            self.assertFalse(path.exists())
            with self.assertRaisesRegex(ValueError, "stale"):
                shortlist(report("b"), path, 1, reviewed=key)
            self.assertFalse(path.exists())
            for _ in range(2):
                shortlist(report(), path, 1, reviewed=key)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(
                    db.execute("select count(*) from story_reviews").fetchone()[0], 1
                )
            new = report("b")
            shortlist(new, path, 1, fresh=True)
            self.assertEqual(new["reviewed_count"], 1)
            self.assertEqual(new["candidates"][0]["id"], "two")
            shortlist(report("b"), path, 1, reviewed=new["candidates"][0]["review_key"])
            empty = report()
            shortlist(empty, path, 1, fresh=True)
            self.assertEqual(empty["candidates"], [])

    def test_weighting(self):
        rows = [
            ("a", 8, 12, 5, 10, 10),
            ("b", 12, 12, 5, 4, 2),
            ("a", 8, 13, 5, 3, 3),
            ("c", 12, 13, 5, 10, 10),
            ("d", 8, 12, 4, 60, 10),
        ]
        result = matched(rows)
        self.assertEqual(result["overlap_weight"], 5)
        self.assertEqual(result["gap"], 40)
        self.assertEqual(matched(rows, "b")["gap"], 0)
        self.assertIsNone(matched(rows, "a"))

    def test_wicket_before_ball(self):
        ball = {"batter": "A", "runs": {"total": 0, "batter": 0}}
        chase = {
            "overs": [
                {
                    "over": 0,
                    "deliveries": [
                        {**ball, "wickets": [{"player_out": "B", "kind": "run out"}]},
                        {
                            **ball,
                            "wickets": [{"player_out": "C", "kind": "retired hurt"}],
                        },
                        ball,
                    ],
                }
            ]
        }
        self.assertEqual(
            pressure_rows(chase, 240, 20, by_context=True),
            {("A", 12, 1, 10): [0, 1, 0], ("A", 12, 1, 9): [0, 2, 0]},
        )

    def test_missing_archive(self):
        with self.assertRaisesRegex(ValueError, "Missing matching source"):
            add_context(
                {"candidates": [{"evidence": [{"match_id": "1", "sha256": "x"}]}]}, []
            )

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
        if os.getenv("IPL_RUN"):
            add_context(report, [Path(os.environ["IPL_RUN"]) / "source.zip"])
            self.assertEqual(leader["matched"]["gap"], 47.61)
            self.assertEqual(leader["matched"]["overlap_weight"], 183)
            self.assertEqual(leader["matched"]["leave_one_out_range"], [42.05, 51.28])
            self.assertEqual(
                sum(
                    c["matched"]["meets_minimum_weight"]
                    and c["matched"]["stable_direction"]
                    for c in report["candidates"]
                ),
                11,
            )
        self.assertEqual(leader["leave_one_out_range"], [76.73, 83.16])
        for band, key, runs, balls in [
            (8, "required_8_to_under_10", 320, 343),
            (12, "required_12_plus", 1206, 698),
        ]:
            self.assertEqual((leader[key]["runs"], leader[key]["balls"]), (runs, balls))
            self.assertEqual(
                sum(r["runs"] for r in leader["evidence"] if r["band"] == band), runs
            )
