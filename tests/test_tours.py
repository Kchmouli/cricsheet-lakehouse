import sqlite3
import unittest
from datetime import date

from cricsheet_lakehouse import catalog, recaps


class Tours(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(catalog.SCHEMA)
        self.editions = []
        for i, fmt in enumerate(["ODI", "T20"], 1):
            day = f"2025-01-0{i}"
            row = {
                "team": "A",
                "opponent": "B",
                "competition": "International head-to-head",
                "date": day,
                "level": "international",
                "format": fmt,
                "gender": "female",
            }
            self.editions.append(
                {
                    "id": fmt,
                    "complete": True,
                    "fixtures": [row],
                    "tour": "Visit",
                    "tour_complete": True,
                }
            )
            self.db.execute(
                "INSERT INTO matches VALUES(?,?,2025,'2025',NULL,'international',?,'female',6,'Ground','A','B',?,'win','hash')",
                (fmt, day, fmt, "A" if i == 1 else "B"),
            )
            self.db.execute(
                "INSERT INTO innings VALUES(?,1,'A','B',100,2,60,0)", (fmt,)
            )
            self.db.execute(
                "INSERT INTO figures VALUES(?,1,'A','B','id','Alice',1,?,30,0,0,0,0,0,0,0)",
                (fmt, i * 30),
            )
            self.db.execute(
                "INSERT INTO figures VALUES(?,1,'B','A','bowler','Bea',0,0,0,0,18,14,?,0,0,0)",
                (fmt, i),
            )

    def queue(self, previous=None):
        return recaps.build(self.db, self.editions, date(2025, 2, 1), previous)

    def test_unlinked_format_blocks_tour(self):
        self.db.execute("UPDATE matches SET competition='Visit'")
        self.db.execute(
            "INSERT INTO matches VALUES('3','2025-01-03',2025,'2025','Visit','international','Test','female',6,'Ground','B','A',NULL,'draw','hash')"
        )
        tour = self.queue()["tours"]["Visit"]
        self.assertIn("3", tour["unlinked"])
        self.assertEqual(tour["state"], "hold")
        self.db.execute("UPDATE matches SET season='2024' WHERE match_id='3'")
        self.assertEqual(self.queue()["tours"]["Visit"]["state"], "ready")

    def test_split_and_replay(self):
        q = self.queue()
        t = q["tours"]["Visit"]
        self.assertEqual(t["state"], "ready")
        self.assertEqual([i["value"] for i in t["insights"][:2]], ["1–0", "1–0"])
        self.assertEqual([i["team"] for i in t["insights"][:2]], ["A", "B"])
        batting, bowling = t["insights"][2:]
        self.assertEqual([s["value"] for s in batting["stats"].values()], [30, 60])
        self.assertEqual(bowling["metric"], "wickets")
        self.assertFalse(self.queue(q)["changed_tours"])
        self.db.execute(
            "UPDATE figures SET player_id='other' WHERE match_id='ODI' AND player_id='id'"
        )
        revised = self.queue(q)
        self.assertEqual(revised["changed_tours"], ["Visit"])
        self.assertEqual(len(revised["tours"]["Visit"]["insights"]), 3)

    def test_holds(self):
        self.editions[1]["tour_complete"] = False
        self.assertEqual(self.queue()["tours"]["Visit"]["state"], "hold")
        self.editions[1]["tour_complete"] = True
        self.db.execute("DELETE FROM matches WHERE match_id='T20'")
        q = self.queue()
        self.assertEqual(q["series"]["ODI"]["state"], "ready")
        self.assertEqual(q["tours"]["Visit"]["waiting"], ["T20"])
        self.assertFalse(q["tours"]["Visit"]["insights"])
        self.editions[1]["fixtures"][0]["gender"] = "male"
        with self.assertRaises(ValueError):
            self.queue()

    def test_missing_or_duplicate_formats(self):
        self.editions[1]["fixtures"][0].update(format="ODI")
        with self.assertRaises(ValueError):
            self.queue()
        self.editions.pop()
        with self.assertRaises(ValueError):
            self.queue()
