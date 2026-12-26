import os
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
        self.assertEqual([day.day for day, _ in schedule(rows, TODAY, 7, away=())], [2])
        self.assertEqual(
            [
                day.day
                for day, _ in schedule(rows, TODAY, 7, away=[TODAY.replace(day=8)])
            ],
            [2, 8],
        )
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

    def test_profile_validation(self):
        base = {k: v for k, v in ROW.items() if k != "metric"}
        for invalid in (
            {"profile": "bogus"},
            {"profile": "pressure", "team": "A"},
            {"profile": "collapse", "player": "x"},
            {"profile": "pressure", "metric": "runs"},
        ):
            with self.assertRaises(ValueError):
                schedule([{**base, **invalid}], TODAY, 7)
        with self.assertRaisesRegex(ValueError, "archive"):
            preview(
                self.db, {**base, "profile": "pressure"}, TODAY, None, 1, self.history
            )

    def test_tournament_cutoff_before_season_selection(self):
        self.db.execute("UPDATE matches SET season='2026' WHERE date>='2025-01-02'")
        row = {k: v for k, v in ROW.items() if k != "metric"}
        r = preview(
            self.db,
            {**row, "profile": "team-share", "last_seasons": 1},
            TODAY,
            None,
            1,
            self.history,
        )
        self.assertEqual(r["scope"]["seasons"], ["2025"])
        self.assertEqual(r["scope"]["last"], "2025-01-01")
        self.assertFalse(r["candidates"])

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"), "needs historical archive"
    )
    def test_advanced_replay(self):
        db = sqlite3.connect(
            Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro", uri=True
        )
        self.addCleanup(db.close)
        row = {
            **ROW,
            "competition": "Indian Premier League",
            "gender": "male",
            "date": "2025-03-22",
            "profile": "dependency",
            "player": "Kohli",
            "last_seasons": 5,
        }
        del row["metric"]
        r = preview(
            db,
            row,
            date(2025, 3, 22),
            [Path(os.environ["IPL_RUN"]) / "source.zip"],
            1,
            self.history,
        )
        c = r["candidates"][0]
        self.assertEqual((c["numerator"], c["denominator"]), (1392, 2592))
        self.assertEqual(r["scope"]["last"], "2024-05-26")
        self.assertIn("Preview for 2025-03-22", scoped_story(c, r["scope"])[-1])
