import hashlib
import json
import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cricsheet_lakehouse.calendar import pairing
from cricsheet_lakehouse.catalog import SCHEMA
from cricsheet_lakehouse.context import context
from cricsheet_lakehouse.eligibility import franchise_names, team_key
from cricsheet_lakehouse.insight_rank import competition_links
from cricsheet_lakehouse.on_demand import export_selected, query
from cricsheet_lakehouse.preview import preview
from cricsheet_lakehouse.edition_checks import Edition, edition_inventory
from cricsheet_lakehouse.social import render, scoped_story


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

    def test_rate_thresholds_and_research_only(self):
        self.add("a", "2025-01-01", IPL, NEW, "A", 134, 5)
        self.add("b", "2025-01-02", IPL, NEW, "B", 99, 4)
        self.db.execute("UPDATE figures SET balls=100,outs=5,legal_balls=60,conceded=70")
        self.db.execute(
            "UPDATE figures SET balls=99,outs=4,legal_balls=59,conceded=1 WHERE player_id='B'"
        )
        self.db.commit()
        for metric, value in [
            ("strike_rate", 134), ("batting_average", 26.8), ("economy", 7),
            ("bowling_average", 14), ("bowling_strike_rate", 12),
        ]:
            with self.subTest(metric=metric):
                result = query(self.root, competition=IPL, season="2025", metric=metric)
                self.assertEqual(result["scope"]["qualification"]["below_minimum"], 1)
                self.assertEqual(len(result["candidates"]), 1)
                row = result["candidates"][0]
                self.assertEqual((row["player"], row["value"]), ("A", value))
                self.assertNotIn("selection", row)
                pooled = query(self.root, competition=IPL, metric=metric)
                self.assertEqual(pooled["candidates"], [])
        out = self.root / "unapproved"
        with self.assertRaisesRegex(ValueError, "research only"):
            export_selected(self.root, competition=IPL, last_seasons=1,
                            metric="economy", out=out, select="invented")
        self.assertFalse(out.exists())

    def test_rates_rank_exact_ratios_and_filter_small_samples(self):
        for pid, runs, balls in [("a", 500, 500), ("b", 600, 600),
                                 ("c", 30001, 30000), ("d", 8, 2)]:
            self.add(pid, "2025-01-01", WPL, OLD, pid, runs, 25)
            self.db.execute(
                "UPDATE figures SET balls=?,legal_balls=300,conceded=? WHERE player_id=?",
                (balls, runs, pid),
            )
        self.db.commit()
        args = dict(competition=WPL, team=NEW, metric="strike_rate")
        report = query(self.root, **args)
        self.assertEqual(report["scope"]["qualification"]["minimum"], 500)
        rows = report["candidates"]
        self.assertEqual([r["value"] for r in rows], [100, 100, 100])
        self.assertEqual([r["sample_rank"] for r in rows], [1, 2, 2])
        self.assertEqual([r["tied"] for r in rows], [False, True, True])
        self.assertEqual(query(self.root, **args, player="d")["candidates"], [])
        self.assertNotIn("sample_rank", query(self.root, **args, player="a")["candidates"][0])
        for metric in ("economy", "bowling_average"):
            first = query(self.root, competition=WPL, metric=metric, limit=1)["candidates"][0]
            self.assertEqual(first["player"], "d")
        tied = query(self.root, competition=WPL, metric="bowling_strike_rate", limit=1)
        self.assertEqual(tied["candidates"][0]["joint_leaders"], 4)

    def test_rate_rules_do_not_apply_to_other_formats(self):
        self.add("a", "2025-01-01", "Tour", "India", "A", 134)
        with self.assertRaisesRegex(ValueError, "six-ball club"):
            query(self.root, competition="Tour", metric="strike_rate")

    def test_edition_leads_require_matching_evidence_and_all_tied_players(self):
        self.add("a", "2025-01-01", WPL, NEW, "A", 30, 4)
        self.add("b", "2025-01-02", WPL, NEW, "B", 10, 4)
        digest = hashlib.sha256(json.dumps([["a", "hash"], ["b", "hash"]]).encode()).hexdigest()
        entry = Edition(2025, "2025", 2, digest, (30, ("A",)), (4, ("A", "B")))
        args = dict(competition=WPL, year=2025, metric="wickets")
        with patch("cricsheet_lakehouse.edition_checks.EDITIONS", {WPL: (entry,)}):
            report = context(self.db, **args)
            self.assertEqual(edition_inventory(self.db)["held"], 0)
            for candidate in report["candidates"]:
                parts = scoped_story(candidate, report["scope"])
                self.assertIn("joint leading wicket-taker", parts[0])
                self.assertNotIn("Purple Cap", parts[-1])
                other = "A" if candidate["player"] == "B" else "B"
                self.assertIn(f"Level with {other}.", parts[4])
            for extra in (dict(player="A"), dict(team=NEW)):
                subset = context(self.db, **args, **extra)
                self.assertNotIn("edition_check", subset["scope"])
                self.assertNotIn("edition_lead", subset["candidates"][0])
            self.db.execute("UPDATE figures SET wickets=3 WHERE player_id='B'")
            self.db.commit()
            failed = query(self.root, **args)
            self.assertIn("research_only", failed["scope"])
            self.assertNotIn("edition_lead", failed["candidates"][0])
            self.assertEqual(edition_inventory(self.db)["held"], 1)
            with self.assertRaisesRegex(ValueError, "Recheck"):
                export_selected(self.root, select=failed["candidates"][0]["selection"],
                                out=self.root / "no-draft", **args)
            self.assertNotIn("research_only", context(
                self.db, competition=WPL, season="2025", metric="runs"
            )["scope"])
            self.db.execute("UPDATE matches SET sha256='changed' WHERE match_id='a'")
            check = context(self.db, **args)["scope"]["edition_check"]
            self.assertFalse(check["fixture_hashes_match"])
            self.db.execute("DELETE FROM matches WHERE match_id='a'")
            self.assertIn("research_only", context(self.db, **args)["scope"])
            self.db.execute("DELETE FROM matches")
            self.assertEqual(edition_inventory(self.db)["held"], 1)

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
