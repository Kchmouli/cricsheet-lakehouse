import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cricsheet_lakehouse.catalog import SCHEMA
from cricsheet_lakehouse.preview import preview, schedule
from cricsheet_lakehouse.social import scoped_story

TODAY = date(2025, 1, 2)
ROW = {
    "date": "2025-01-02",
    "competition": "Cup",
    "gender": "female",
    "level": "club",
    "format": "T20",
    "balls_per_over": 6,
    "metric": "runs",
}


class Preview(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT INTO checkpoint VALUES(0,'','')")
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.history = Path(tmp.name) / "history.db"
        for day in (1, 2, 3):
            self.db.execute(
                "INSERT INTO matches VALUES(?,?,2025,'2025','Cup','club','T20','female',6,'Ground','A','B','A','win','hash')",
                (str(day), f"2025-01-0{day}"),
            )
            self.db.execute(
                "INSERT INTO figures VALUES(?,1,'A','B','p','A Test',1,10,6,0,0,0,0,0,0,0)",
                (str(day),),
            )

    def test_window(self):
        rows = [{**ROW, "date": f"2025-01-0{i}"} for i in (9, 8, 2, 1, 2)]
        self.assertEqual([day.day for day, _ in schedule(rows, TODAY, 7)], [2, 8])
        for bad in (
            {"unknown": 1},
            {"last_seasons": 0},
            {"opponent": "B"},
            {"metric": "bogus"},
        ):
            with self.assertRaises(ValueError):
                schedule([{**ROW, **bad}], TODAY, 7)

    def test_history(self):
        r = preview(
            self.db,
            {**ROW, "team": "A", "opponent": "B", "player": "p"},
            TODAY,
            None,
            1,
            self.history,
        )
        c = r["candidates"][0]
        self.assertEqual(c["total"], 10)
        self.assertIn("A vs B", scoped_story(c, r["scope"])[-1])
        self.assertFalse(self.history.exists())

    def test_overlap(self):
        self.db.execute("UPDATE matches SET format='MDM'")
        row = {**ROW, "format": "MDM"}
        with self.assertRaisesRegex(ValueError, "archive"):
            preview(self.db, row, TODAY, None, 1, self.history)
        with (
            patch(
                "cricsheet_lakehouse.preview.sources",
                return_value=[("1", {"info": {"dates": ["2025-01-01", "2025-01-02"]}})],
            ),
            self.assertRaisesRegex(ValueError, "overlaps"),
        ):
            preview(self.db, row, TODAY, ["archive"], 1, self.history)
