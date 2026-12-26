import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cricsheet_lakehouse.story_week import reviewed, week


class WeekTest(unittest.TestCase):
    def test_history(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "decisions.sqlite"
            self.assertEqual(reviewed(path), set())
            self.assertFalse(path.exists())
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE decisions(folder TEXT)")
                db.execute(
                    "INSERT INTO decisions VALUES ('drafts/123'),('week/preview')"
                )
            self.assertEqual(reviewed(path), {"123"})

    @patch("cricsheet_lakehouse.story_week.scout")
    def test_rotation(self, scout):
        base = {
            "format": "ODI",
            "gender": "female",
            "level": "international",
            "team": "A",
            "opponent": "B",
            "balls_per_over": 6,
        }
        requests = [{**base, "date": f"2027-01-0{i}"} for i in range(1, 6)]
        plan = {
            "start": "2027-01-01",
            "days": {"2027-01-06": "kit/1"},
            "reserves": ["kit/2"],
        }
        scout.return_value = {
            "teams": ["A", "B"],
            "format": "ODI",
            "gender": "female",
            "eligible_matches": 20,
            "catalog_matches": 22,
            "candidates": [
                {
                    "match_id": str(i),
                    "pick": name,
                    "equal_or_higher": i,
                    "value": i,
                    "eligible_innings": 100,
                }
                for i, name in enumerate(
                    ["bat:R", "bat:S", "bat:T", "dots:D", "dots:D", "dots:E", "bat:F"],
                    1,
                )
            ],
        }
        result = week(None, [], requests, plan, {"3"})
        self.assertEqual(
            [r["suggestion"]["match_id"] if r["suggestion"] else None for r in result],
            ["4", "7", "6", None, None, None, None],
        )
        self.assertEqual(result[3]["reason"], "no fresh candidate")
        self.assertEqual(result[5]["existing_draft"], "kit/1")
        scout.assert_called_once()
        self.assertEqual(scout.call_args.kwargs["before"], plan["start"])
