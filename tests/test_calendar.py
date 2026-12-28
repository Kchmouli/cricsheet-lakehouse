import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse.calendar import plan, publish_local
from cricsheet_lakehouse.catalog import SCHEMA


class Calendar(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT INTO checkpoint VALUES(0,'','')")
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        for i, (gender, opponent) in enumerate(
            [("male", "B"), ("female", "B"), ("male", "C")]
        ):
            self.db.execute(
                "INSERT INTO matches VALUES(?, '2025-01-01',2025,'2025','Cup','club','T20',?,6,'Ground','A',?,'A','win','hash')",
                (str(i), gender, opponent),
            )
            for pid, runs, wickets in [("p", 25, 0), ("q", 0, 3)]:
                self.db.execute(
                    "INSERT INTO figures VALUES(?,1,'A',?,?,?,1,?,6,0,0,0,?,0,0,0)",
                    (str(i), opponent, pid + gender, pid, runs, wickets),
                )

    def row(self, day, gender="male", opponent="B"):
        return {
            "date": f"2026-02-0{day}",
            "competition": "Cup",
            "team": "A",
            "opponent": opponent,
            "gender": gender,
            "format": "T20",
            "level": "club",
            "balls_per_over": 6,
        }

    def run_plan(self, rows, limit=3):
        return plan(
            self.db,
            rows,
            date(2026, 2, 1),
            3,
            limit,
            self.path / "history",
            away=[date(2026, 2, 3)],
        )

    def test_recent_fixture_and_evergreen(self):
        from cricsheet_lakehouse.approval import claim_keys

        for kind in ("fixture", "evergreen"):
            row = self.row(1)
            if kind == "evergreen":
                row["kind"] = kind

            def choose(recent):
                return plan(
                    self.db, [row], date(2026, 2, 1), 1, 1,
                    self.path / "history", recent=recent,
                )[0]["drafts"][0]

            first = choose(set())
            recent = claim_keys([first["story"]])
            alternative = choose(recent)
            self.assertNotEqual(first["story"], alternative["story"])
            self.assertNotIn("recent_publication", alternative)
            from cricsheet_lakehouse.preview import preview

            report = preview(
                self.db, row, date(2026, 2, 1), None, 30, self.path / "history", fresh=True
            )
            alternative = choose(claim_keys(report["candidates"]))
            self.assertTrue(alternative["recent_publication"])
            self.assertEqual(first["story"], alternative["story"])

    def test_match_day_history(self):
        fixture = self.row(1)
        history = {**self.row(1, "female"), "kind": "evergreen"}
        other = self.row(1, opponent="C")
        rows = [history, fixture, other]
        picks = self.run_plan(rows, 2)[0]["drafts"]
        self.assertEqual(len(picks), 2)
        self.assertNotIn("kind", picks[0]["request"])
        self.assertEqual(picks[1]["request"], history)
        self.assertIn("Cricket history", picks[1]["caption"])
        self.assertNotIn("Preview for", picks[1]["caption"])
        self.assertNotIn("kind", self.run_plan(rows, 1)[0]["drafts"][0]["request"])

    def test_history_only(self):
        rows = [
            {**self.row(1, gender), "kind": "evergreen"}
            for gender in ("male", "female")
        ]
        day = self.run_plan(rows)[0]
        self.assertEqual(len(day["drafts"]), 1)
        self.assertEqual(day["skipped"][0]["reason"], "Evergreen slot filled")
        with self.assertRaisesRegex(ValueError, "editorial kind"):
            self.run_plan([{**self.row(1), "kind": "typo"}])

    def test_repeat(self):
        calendar = self.run_plan([self.row(i) for i in (1, 2, 3)])
        self.assertEqual([len(d["drafts"]) for d in calendar], [1, 1, 0])
        self.assertEqual(
            {d["drafts"][0]["story"]["topic"] for d in calendar[:2]},
            {"runs", "wickets"},
        )
        self.assertIn("Repeated", calendar[-1]["skipped"][0]["reason"])
        self.assertIn("From the archives", calendar[0]["drafts"][0]["caption"])

    def test_balance(self):
        rows = [self.row(1), self.row(2, opponent="C"), self.row(2, "female")]
        plan = self.run_plan(rows, 1)
        self.assertEqual(plan[1]["drafts"][0]["request"]["gender"], "female")
        self.assertEqual(plan[1]["skipped"][0]["reason"], "Daily limit")
        self.assertEqual(plan, self.run_plan(rows, 1))

    def test_skip_and_escape(self):
        plan = self.run_plan(
            [
                self.row(1),
                {**self.row(1), "metric": "wickets"},
                self.row(2, opponent="<script>"),
            ]
        )
        self.assertEqual(len(plan[0]["drafts"]), 1)
        self.assertEqual(len(plan[1]["skipped"]), 1)
        out = self.path / "calendar"
        publish_local(plan, out, False, "")
        self.assertIn(
            "&lt;script&gt;", (out / "index.html").read_text(encoding="utf-8")
        )
        self.assertFalse((self.path / "history").exists())
