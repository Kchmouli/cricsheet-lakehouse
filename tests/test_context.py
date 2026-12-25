import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.catalog import SCHEMA
from cricsheet_lakehouse.context import context
from cricsheet_lakehouse.coverage import inventory, page
from cricsheet_lakehouse.social import card, scoped_story


class Context(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT INTO checkpoint VALUES(0,'','')")
        for mid, y, gender, bpo, event in [
            ("a", 2024, "female", 6, "Cup"),
            ("b", 2025, "female", 6, "Cup"),
            ("c", 2025, "male", 6, "Cup"),
            ("d", 2025, "female", 5, None),
        ]:
            self.db.execute(
                "INSERT INTO matches VALUES(?,?,?,?,?,'club','T20',?,?,'Ground','A','B','A','win','hash')",
                (mid, f"{y}-01-01", y, str(y), event, gender, bpo),
            )
            self.db.execute(
                "INSERT INTO figures VALUES(?,1,'A','B','p','A Test',1,10,6,0,0,0,0,0,0,0)",
                (mid,),
            )

    def test_separation(self):
        for params in (
            {"competition": "Cup"},
            {"gender": "female"},
            {"gender": "female", "competition": "Cup", "last_seasons": 3},
        ):
            with self.assertRaises(ValueError):
                context(self.db, **params)
        report = context(
            self.db,
            competition="Cup",
            gender="female",
            last_seasons=1,
            as_of="2024-12-31",
        )
        self.assertEqual(report["scope"]["first"], "2024-01-01")
        self.assertEqual(report["candidates"][0]["total"], 10)
        info = inventory(self.db)
        self.assertEqual((info["scope_count"], info["unnamed"]), (3, 1))
        self.assertIn("Unnamed event", page(info))

    def test_player_team_and_card(self):
        report = context(
            self.db,
            competition="Cup",
            gender="female",
            player="Test",
            team="A",
            opponent="B",
        )
        c = report["candidates"][0]
        self.assertEqual((c["total"], c["best"]), (20, 10))
        parts = scoped_story(c, report["scope"])
        self.assertNotIn("IPL", card(parts, "2024-2025", "Women"))
        self.assertIn("Cup", parts[-1])
        self.db.execute(
            "INSERT INTO figures VALUES('a',1,'B','A','p','A Test',0,0,0,0,0,0,1,0,0,0)"
        )
        with self.assertRaisesRegex(ValueError, "both sides"):
            context(self.db, competition="Cup", gender="female", player="p")
        self.db.execute(
            "INSERT INTO figures VALUES('b',1,'B','A','q','B Test',0,0,0,0,0,0,1,0,0,0)"
        )
        with self.assertRaisesRegex(ValueError, "Choose an ID"):
            context(self.db, competition="Cup", gender="female", player="Test")

    @unittest.skipUnless(os.getenv("CATALOG_DB"), "historical snapshot")
    def test_history(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            report = context(db, competition="Women's Premier League", last_seasons=2)
            self.assertEqual(report["scope"]["fixtures"], 44)
            self.assertEqual(report["candidates"][0]["total"], 844)
            report = context(
                db, competition="The Hundred Men's Competition", last_seasons=1
            )
            self.assertEqual(report["scope"]["balls_per_over"], 5)
            report = context(
                db,
                level="international",
                format="Test",
                gender="male",
                team="India",
                opponent="Australia",
                player="Kohli",
                since="2020-01-01",
            )
            self.assertEqual(report["candidates"][0]["total"], 628)
