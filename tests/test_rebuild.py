import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.context import context
from cricsheet_lakehouse.rebuild import recovery


def ball(runs=0, kind=None, **extras):
    return {
        "batter": "A",
        "non_striker": "B",
        "runs": {"total": runs},
        "extras": extras,
        "wickets": [{"kind": kind}] if kind else [],
    }


def innings(*tail, pre=2):
    deliveries = [
        ball(16, "caught"),
        ball(16, "bowled"),
        ball(0, "retired hurt"),
        ball(16, "run out"),
        *tail,
    ]
    return {"penalty_runs": {"pre": pre}, "overs": [{"deliveries": deliveries}]}


class Recovery(unittest.TestCase):
    def test_boundary(self):
        self.assertIsNone(recovery(innings(ball(), pre=3)))
        self.assertIsNone(recovery(innings())["pair"])
        r = recovery(
            innings(
                ball(2, wides=2), ball(5, noballs=1), ball(1, "retired hurt"), ball(6)
            )
        )
        self.assertEqual(r, {"start": 50, "pair": ["A", "B"], "runs": 8, "balls": 1})

    def test_changed_pair_and_wicket(self):
        for end in (dict(ball(6), batter="C"), ball(1, "run out")):
            r = recovery(innings(ball(4), end, ball(6)))
            self.assertEqual(r["runs"], 4 if not end["wickets"] else 5)

    def test_archive_required(self):
        with self.assertRaisesRegex(ValueError, "archive"):
            context(None, test_recovery=True)

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"), "needs catalog and archive"
    )
    def test_known_pairs(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            for mid, name, start, runs, balls in [
                ("1263571", "Lanning", 43, 169, 305),
                ("1145001", "TM Head", 28, 308, 386),
            ]:
                report = context(
                    db,
                    test_recovery=True,
                    match_id=mid,
                    player=name,
                    team="Australia",
                    archives=[Path(os.environ["IPL_RUN"]) / "source.zip"],
                )
                r = report["candidates"][0]["evidence"][0]
                self.assertEqual(
                    (r["start"], r["runs"], r["balls"]), (start, runs, balls)
                )
