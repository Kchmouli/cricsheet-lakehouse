import sqlite3
import unittest
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cricsheet_lakehouse.freshness import assess, changes, coverage


class Freshness(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = sqlite3.connect(self.root / "analytics.sqlite")
        self.addCleanup(self.db.close)
        self.db.executescript("""CREATE TABLE checkpoint(version);
        INSERT INTO checkpoint VALUES(1);
        CREATE TABLE matches(date,team1,team2,format,level,gender,competition,winner,match_id);
        INSERT INTO matches VALUES('2026-12-25','A','B','T20','club','female','Cup','A','1');""")
        self.row = {
            "date": "2026-12-25",
            "team": "B",
            "opponent": "A",
            "gender": "female",
            "level": "club",
            "format": "T20",
            "competition": "Cup",
        }

    def test_fixture_scope(self):
        today = date(2026, 12, 26)
        self.assertEqual(coverage(self.db, today, [self.row])["issues"], [])
        for field, value in [
            ("gender", "male"),
            ("competition", "Other"),
            ("format", "ODI"),
            ("team", "C"),
        ]:
            row = {**self.row, field: value}
            self.assertEqual(coverage(self.db, today, [row])["unmatched"], [row])
        self.assertTrue(
            coverage(self.db, today, [{**self.row, "date": "2026-12-26"}])["issues"]
        )
        self.assertTrue(coverage(self.db, date(2026, 12, 27), [])["issues"])

    def test_changes(self):
        old = {"revision": 2, "sha256": "a"}
        known = dict.fromkeys("12345", old)
        diff = changes(
            known,
            {
                "1": old,
                "2": {**old, "revision": 3},
                "3": {**old, "revision": 1},
                "4": {**old, "sha256": "b"},
                "6": old,
            },
        )
        self.assertEqual(
            diff, {"new": ["6"], "revised": ["2"], "conflict": ["4"], "older": ["3"]}
        )

    @patch("cricsheet_lakehouse.freshness.operations.health")
    def test_refresh_age_and_ist(self, health):
        health.return_value = {
            "version": 1,
            "started": "2026-12-25T18:00:00+00:00",
            "feed": "added-2",
        }
        at = datetime(2026, 12, 25, 19, tzinfo=UTC)
        result = assess(self.root, at, [self.row])
        self.assertEqual(result["today_ist"], "2026-12-26")
        self.assertEqual(result["status"], "PASS")
        health.return_value["started"] = "2026-12-24T19:00:00+00:00"
        self.assertEqual(assess(self.root, at, [])["status"], "HOLD")
        health.return_value["version"] = 2
        with self.assertRaisesRegex(ValueError, "version"):
            assess(self.root, at, [])

    def test_completed_today(self):
        today = date(2026, 12, 25)
        row = {
            **self.row,
            "result_url": "https://example.org/result",
            "expected_winner": "A",
        }

        def compare(r):
            return coverage(self.db, today, [r])["result_checks"][0]["comparison"]

        self.assertEqual(compare(row), "matched")
        self.assertEqual(compare({**row, "expected_winner": "B"}), "conflict")
        self.assertTrue(
            coverage(self.db, today, [{**row, "expected_winner": "B"}])["issues"]
        )
        self.assertEqual(compare({**row, "date": "2026-12-24"}), "missing")
        self.db.execute("INSERT INTO matches SELECT * FROM matches")
        self.assertEqual(compare(row), "ambiguous")
        for change in [
            {"expected_winner": "C"},
            {"date": "2026-12-26"},
            {"result_url": "file:///private"},
        ]:
            with self.assertRaises(ValueError):
                compare({**row, **change})

    def test_drawn_test(self):
        self.db.executescript("""ALTER TABLE matches ADD COLUMN result;
        UPDATE matches SET format='Test',winner=NULL,result='draw';
        CREATE TABLE innings(match_id,number,team,runs,wickets,legal_balls,forfeited);
        CREATE TABLE figures(match_id,number,team,player,batted,runs,balls,legal_balls,conceded,wickets);
        INSERT INTO figures VALUES('1',3,'A','P',0,0,0,24,20,2);""")
        card = []
        for n, team in enumerate("ABBA", 1):
            self.db.execute(
                "INSERT INTO innings VALUES('1',?,?,100,5,120,0)", (n, team)
            )
            card.append({"team": team, "runs": 100, "wickets": 5, "legal_balls": 120})
        card[2]["bowling"] = {"P": {"legal_balls": 24, "conceded": 20, "wickets": 2}}
        row = {
            **self.row,
            "format": "Test",
            "expected_result": "draw",
            "result_url": "https://example.org/draw",
            "scorecard": card,
        }

        def check():
            return coverage(self.db, date(2026, 12, 26), [row])["result_checks"][0][
                "comparison"
            ]

        self.assertEqual(check(), "matched")
        self.db.execute("UPDATE matches SET result='tie'")
        self.assertEqual(check(), "conflict")
        self.db.execute("UPDATE matches SET result='draw'")
        card.pop()
        self.assertEqual(check(), "conflict")
        row["expected_winner"] = "A"
        with self.assertRaises(ValueError):
            check()

    def test_scorecard(self):
        self.db.executescript("""CREATE TABLE innings(match_id,number,team,runs,wickets,legal_balls,forfeited);
        INSERT INTO innings VALUES('1',1,'A',152,5,120,0),('1',2,'B',149,7,120,0);
        CREATE TABLE figures(match_id,number,team,player,batted,runs,balls,legal_balls,conceded,wickets);
        INSERT INTO figures VALUES('1',1,'A','P',1,70,44,0,0,0),('1',1,'B','Q',0,0,0,24,28,2);""")
        row = {
            **self.row,
            "expected_winner": "A",
            "result_url": "https://example.org/report",
            "scorecard": [
                {
                    "team": "A",
                    "runs": 152,
                    "wickets": 5,
                    "legal_balls": 120,
                    "batting": {"P": {"runs": 70, "balls": 44}},
                    "bowling": {"Q": {"legal_balls": 24, "conceded": 28, "wickets": 2}},
                },
                {"team": "B", "runs": 149, "wickets": 7, "legal_balls": 120},
            ],
        }

        def check():
            return coverage(self.db, date(2026, 12, 25), [row])["result_checks"][0]

        self.assertEqual(check()["comparison"], "matched")
        first = row["scorecard"][0]
        first["batting"]["P"]["balls"] = 43
        first["bowling"]["Q"]["conceded"] = 30
        first["runs"] = 151
        self.assertEqual(check()["comparison"], "conflict")
        self.assertEqual(len(check()["differences"]), 3)
        first["batting"] = {"Unknown": {"runs": 0, "balls": 0}}
        self.assertIn("Unknown", str(check()["differences"]))
        first["legal_balls"] = 19.5
        with self.assertRaises(ValueError):
            check()
