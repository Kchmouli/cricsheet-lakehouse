import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.collapse import assess
from cricsheet_lakehouse.discover import response_report


def ball(runs=0, kind=None, **extras):
    return {
        "runs": {"total": runs},
        "wickets": [{"kind": kind}] if kind else [],
        "extras": extras,
    }


def status(balls):
    return assess(
        {"overs": [{"deliveries": balls[i : i + 6]} for i in range(0, len(balls), 6)]}
    )


out = ball(kind="run out")
dot = ball()
single = ball(1)


class Collapse(unittest.TestCase):
    def test_window_edges(self):
        self.assertEqual(
            status([out, out] + [dot] * 10 + [out] + [single] * 12)["status"], "none"
        )
        event = status([out, out] + [dot] * 9 + [out] + [single] * 12)
        self.assertEqual(
            (event["status"], event["trigger_position"]), ("recovered", 12)
        )
        self.assertEqual(
            status([dot] * 105 + [out] * 3 + [single] * 12)["status"], "recovered"
        )
        self.assertEqual(status([dot] * 106 + [out] * 3)["status"], "late")

    def test_extras_and_retirement(self):
        self.assertEqual(
            status([out, out, ball(kind="retired hurt")])["status"], "none"
        )
        event = status(
            [out, out, ball(1, "stumped", wides=1), ball(1, noballs=1)]
            + [single] * 11
            + [dot]
        )
        self.assertEqual(
            (event["legal_at_trigger"], event["runs"], event["status"]),
            (2, 12, "recovered"),
        )

    def test_recovery(self):
        self.assertEqual(status([out] * 3 + [single] * 11)["status"], "incomplete")
        self.assertEqual(status([out] * 3 + [single] * 11 + [dot])["status"], "failed")
        self.assertEqual(
            status([out] * 3 + [single] * 11 + [ball(1, "run out")])["status"], "failed"
        )
        self.assertEqual(status([out] * 10)["status"], "failed")
        self.assertEqual(
            status([out] * 3 + [single] * 12 + [out] * 3)["status"], "recovered"
        )

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"),
        "requires historical catalog and source",
    )
    def test_history(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            report = response_report(
                db, "collapse", [Path(os.environ["IPL_RUN"]) / "source.zip"], 10
            )
        self.assertEqual(
            report["coverage"],
            {
                "excluded_format": 39,
                "late": 211,
                "incomplete": 0,
                "none": 768,
                "failed": 160,
                "recovered": 64,
            },
        )
        leader = report["candidates"][0]
        self.assertEqual(
            (leader["team"], leader["recovered"], leader["assessed"]),
            ("Royal Challengers Bengaluru", 15, 30),
        )
        self.assertEqual(leader["leave_one_out_pct"], [48.28, 51.72])
