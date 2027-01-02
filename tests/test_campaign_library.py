import json
import os
import unittest
from pathlib import Path

from cricsheet_lakehouse.campaign_copy import revise
from cricsheet_lakehouse.campaign_library import library, player_proof, team_ideas
from cricsheet_lakehouse.league_strategy import PHASES
from cricsheet_lakehouse.phase_stories import league_cards
from cricsheet_lakehouse.review import restricted_story


class LibraryTests(unittest.TestCase):
    @unittest.skipUnless(os.getenv("CRICKET_RESEARCH_ROOT"), "Local production library")
    def test_alternative_production_copy(self):
        drafts = library(Path(os.environ["CRICKET_RESEARCH_ROOT"]), as_of="2026-12-31")
        selected = {
            41: ("8.44", "same 7 games"),
            45: ("85 off 34", "all 8 league games"),
            28: ("75.0%", "50.0%"),
            4: ("1.56", "2.25"),
        }
        for rank, facts in selected.items():
            d = drafts[rank - 1]
            old = d["posts"][0]
            revise(d)
            self.assertNotEqual(d["posts"][0], old)
            for text in [d["posts"][0], d["instagram"]]:
                for fact in (*facts, "WPL 2027 preview", "2026", "Cricsheet.org"):
                    self.assertIn(fact, text)

    def test_production_selection(self):
        original = {
            "rank": 2,
            "name": "A lead",
            "series": "History",
            "slides": [],
            "wpl_draft": {
                "deck_id": "abc",
                "first_date": "2023-01-01",
                "last_date": "2026-01-01",
            },
            "dependency": "Historical",
        }
        row = [
            2,
            "abc",
            "A lead",
            "2027-01-07",
            "A fact from 2023 to 2026.",
            "Context.",
        ]
        for i in range(3):
            changed = row.copy()
            changed[i] = "changed"
            with self.assertRaises(ValueError):
                revise(original.copy(), changed)
        draft = revise(original.copy(), row)
        self.assertEqual(draft["series"], "History")
        self.assertEqual(draft["public_series"], "Behind the Numbers")
        self.assertIn("WPL 2027 preview", draft["posts"][0])
        self.assertIn("2023-01-01 to 2026-01-01", draft["instagram"])
        row[-1] = "New context."
        self.assertNotEqual(
            draft["production"], revise(original.copy(), row)["production"]
        )

    def test_matched(self):
        view = {
            "matches": ["a"],
            "eligible": True,
            "player": {"runs": 51, "balls": 30, "rate": 170},
            "rest": {"runs": 50, "balls": 50, "rate": 100},
        }
        comp = {"matched": view, "season": dict(view, matches=["a", "b"])}
        item = {"id": "p", "last": {"name": "Player", "comparisons": comp}}
        slide, _text, scope = player_proof(item, "bat", "death", "2026")
        self.assertIn("outscored", slide["title"])
        self.assertEqual(scope, "Matched appearances")
        comp["season"] = view
        self.assertEqual(
            player_proof(item, "bat", "death", "2026")[2], "Full league season"
        )
        view["eligible"] = False
        with self.assertRaises(ValueError):
            player_proof(item, "bat", "death", "2026")

    def test_shared_lead_and_rounding(self):
        rows = [
            {
                "team": t,
                "season": "s",
                "phase": p,
                "Net": -0.0001,
                "rank": {"Net": 1},
                "faced": 90,
                "bowled": 90,
            }
            for t in "ABC"
            for p in [*PHASES, "overall"]
        ]
        c = league_cards(rows, PHASES, "s")[0]
        self.assertFalse(c["angles"])
        self.assertEqual(c["cells"][0][1:], ["0.00"] * 4)

    @unittest.skipUnless(os.getenv("CRICKET_RESEARCH_ROOT"), "Local reports")
    def test_both_leagues(self):
        root = Path(os.environ["CRICKET_RESEARCH_ROOT"])
        ds = library(root)
        self.assertEqual(len(ds), len({d["wpl_draft"]["deck_id"] for d in ds}))
        self.assertEqual(
            {d["dependency"] for d in ds}, {"Historical", "Fixture", "Squad"}
        )
        for d in ds:
            self.assertFalse(restricted_story(d))
            self.assertTrue(d["revisions"])
            self.assertNotIn(d["rank"], d["related"])
            for rank in d["related"]:
                self.assertIn(d["rank"], ds[rank - 1]["related"])
        r = root / "editorial-reports/ipl"
        data = json.loads((r / "research.json").read_text(encoding="utf8"))
        ideas = [i for team in data.values() for i in team_ideas(team)]
        self.assertTrue(any(i[1] == "Player comparison" for i in ideas))
        for _, _, scope, cards, copy, proof, ids in ideas:
            self.assertTrue(scope and cards and copy and proof and ids)
        table = json.loads((r / "evidence.json").read_text(encoding="utf8"))["matrix"]
        pages = league_cards(table, PHASES, max(x["season"] for x in table))
        self.assertGreater(len(pages), 1)
        self.assertEqual(len({p["peak"] for p in pages}), 1)
        self.assertTrue(all(len(row) == 5 for p in pages for row in p["cells"]))
