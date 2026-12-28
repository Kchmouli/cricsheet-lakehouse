import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse.calendar import pairing
from cricsheet_lakehouse.catalog import SCHEMA
from cricsheet_lakehouse.context import context
from cricsheet_lakehouse.eligibility import franchise_names, team_key
from cricsheet_lakehouse.insight_rank import competition_links
from cricsheet_lakehouse.on_demand import export_selected, query
from cricsheet_lakehouse.preview import preview
from cricsheet_lakehouse.social import render


IPL = "Indian Premier League"
WPL = "Women's Premier League"
OLD = "Royal Challengers Bangalore"
NEW = "Royal Challengers Bengaluru"


class Eligibility(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = sqlite3.connect(self.root / "analytics.sqlite")
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT INTO checkpoint VALUES(1,'','')")

    def add(self, mid, day, event, team, player, runs, wickets=0):
        club = event in (IPL, WPL)
        self.db.execute(
            "INSERT INTO matches VALUES(?,?,?,?,?,?,?,?,6,'Ground',?,'Zimbabwe',?,'win','hash')",
            (mid, day, int(day[:4]), day[:4], event, "club" if club else "international",
             "T20" if club else "ODI", "female" if event == WPL else "male", team, team),
        )
        self.db.execute(
            "INSERT INTO figures VALUES(?,1,?,'Zimbabwe',?,?,1,?,6,0,0,0,?,0,0,0)",
            (mid, team, player, player, runs, wickets),
        )
        self.db.commit()

    def test_franchise_history_and_scheduling(self):
        self.add("a", "2023-05-01", IPL, OLD, "Kohli", 12)
        self.add("b", "2024-05-01", IPL, NEW, "Kohli", 17)
        self.add("c", "2024-05-01", WPL, OLD, "Other", 20)
        for name in (OLD.lower(), NEW):
            result = context(self.db, competition=IPL, team=name, opponent="Zimbabwe")
            self.assertEqual(result["scope"]["fixtures"], 2)
            c = result["candidates"][0]
            self.assertEqual(c["total"], 29)
            self.assertEqual([r["team"] for r in c["evidence"]], [OLD, NEW])
        self.assertEqual(context(self.db, competition=WPL, team=NEW)["scope"]["fixtures"], 1)
        with self.assertRaisesRegex(ValueError, "distinct teams"):
            context(self.db, competition=IPL, team=OLD, opponent=NEW)
        self.assertEqual(franchise_names(WPL, "Delhi Capitals"), ("Delhi Capitals",))
        self.assertNotEqual(team_key(IPL, "Gujarat Lions"), team_key(IPL, "Gujarat Titans"))
        row = dict(team=NEW, competition=IPL, gender="male", level="club", format="T20", balls_per_over=6)
        self.assertEqual(pairing(row), pairing(dict(row, team=OLD)))
        links = competition_links(self.db, [row], date(2023, 5, 2))
        self.assertIn(NEW.lower(), links["a"])

    def test_incomplete_odi_totals_stay_in_research(self):
        for mid in ("1", "2"):
            self.add(mid, "2015-07-1" + mid, "Tour", "India", "Rayudu", 20)
        filters = dict(team="India", opponent="Zimbabwe", gender="male", format="ODI",
                       level="international", balls_per_over=6)
        report = query(self.root, **filters)
        self.assertIn("research_only", report["scope"])
        card = report["candidates"][0]
        self.assertEqual(card["total"], 40)
        out = self.root / "blocked"
        with self.assertRaisesRegex(ValueError, "Research only"):
            export_selected(self.root, select=card["selection"], out=out, **filters)
        with self.assertRaisesRegex(ValueError, "Research only"):
            render(context(self.db, **filters), "2015", out, "msedge")
        row = dict(filters, competition="International head-to-head", date="2025-01-01")
        with self.assertRaisesRegex(ValueError, "Research only"):
            preview(self.db, row, date(2025, 1, 1), [], 1, self.root / "history")
        self.assertFalse(out.exists())
        single = context(self.db, **filters, as_of="2015-07-11")
        self.assertNotIn("research_only", single["scope"])

    def test_world_cup_and_tied_wickets(self):
        for mid in ("1", "2"):
            self.add(mid, "2023-10-1" + mid, "ICC Cricket World Cup", "India", "Kohli", 50)
        report = query(self.root, competition="ICC Cricket World Cup", year=2023)
        self.assertIn("Afghanistan", report["scope"]["research_only"])
        for pid, wickets in [("a", 17), ("b", 17), ("c", 12)]:
            self.add(pid, "2025-01-01", WPL, NEW, pid, 0, wickets)
        def leaders(limit):
            return query(self.root, competition=WPL, metric="wickets", limit=limit)["candidates"]
        self.assertEqual(leaders(1)[0]["joint_leaders"], 2)
        self.assertEqual([r["sample_rank"] for r in leaders(3)], [1, 1, 3])
        self.assertTrue(leaders(1)[0]["tied"])
        player = query(self.root, competition=WPL, metric="wickets", player="c")
        self.assertNotIn("sample_rank", player["candidates"][0])
