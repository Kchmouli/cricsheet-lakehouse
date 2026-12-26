import sqlite3
import unittest
from datetime import date, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cricsheet_lakehouse.catalog import SCHEMA
from cricsheet_lakehouse.fixtures import calendar, events, requests
from cricsheet_lakehouse.preview import preview, schedule


class Fixtures(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT INTO checkpoint VALUES(0,'','')")
        self.db.execute(
            "INSERT INTO matches VALUES('1','2025-01-01',2025,'2025','Tour','international','T20','female',6,'Ground','A','B','A','win','hash')"
        )
        self.db.execute(
            "INSERT INTO figures VALUES('1',1,'A','B','p','Player',1,15,6,0,0,0,0,0,0,0)"
        )
        self.today = date(2025, 1, 2)
        self.event = "BEGIN:VEVENT\r\nUID:1\r\nDTSTART:20250101T200000Z\r\nSUMMARY:A Women v B Women\r\nDESCRIPTION:Series\\nFirst T20\r\n I\\nGround\r\nEND:VEVENT\r\n"

    def rows(self, body):
        data = events("BEGIN:VCALENDAR\r\n" + body + "END:VCALENDAR\r\n")
        return list(
            requests(
                self.db,
                "womens-internationals",
                data,
                self.today,
                1,
                timezone(timedelta(minutes=330)),
            )
        )

    def test_preview(self):
        rows = self.rows(self.event * 2)
        self.assertEqual(len(schedule(rows, self.today, 1)), 1)
        self.assertEqual(rows[0]["team"], "A")
        with TemporaryDirectory() as tmp:
            report = preview(
                self.db, rows[0], self.today, None, 1, Path(tmp) / "history"
            )
            self.assertEqual(report["candidates"][0]["total"], 15)

    def test_changes(self):
        self.assertFalse(
            self.rows(
                self.event + self.event.replace("UID:1", "UID:1\r\nSTATUS:CANCELLED")
            )
        )
        self.assertFalse(self.rows(self.event.replace("20250101", "20250102")))
        self.assertEqual(
            len(
                self.rows(
                    self.event.replace(
                        "DTSTART:20250101T200000Z", "DTSTART;VALUE=DATE:20250102"
                    )
                )
            ),
            1,
        )
        with self.assertRaises(ValueError):
            events("invalid")

    def test_cache(self):
        with (
            TemporaryDirectory() as tmp,
            patch("cricsheet_lakehouse.fixtures.urlopen") as fetch,
        ):
            fetch.return_value.__enter__.return_value.read.return_value = (
                "BEGIN:VCALENDAR\r\n" + self.event + "END:VCALENDAR\r\n"
            ).encode()
            a = calendar("wpl", Path(tmp))
            self.assertEqual(a, calendar("wpl", Path(tmp)))
            fetch.assert_called_once()
