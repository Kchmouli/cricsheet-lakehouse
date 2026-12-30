"""Validation & reconciliation tests for the WPL 2027 research and tournament sprint."""

from __future__ import annotations

import json
import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse import wpl_operations as wops
from cricsheet_lakehouse import wpl_research as wr


class WplResearchUnitTests(unittest.TestCase):
    def test_milestone_refuses_to_fabricate_unplayed_matches(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            db_path = out / "wpl.sqlite"
            with closing(sqlite3.connect(db_path)) as db:
                db.execute("CREATE TABLE mart_matches(match_id TEXT, competition TEXT, season TEXT)")
                db.commit()
                db.row_factory = sqlite3.Row
                res = wops.generate_milestone_report(db, {}, "mid_tournament", out / "milestones")
                self.assertEqual(res["status"], "awaiting_data")
                self.assertEqual(res["recorded_2027"], 0)
                self.assertEqual(res["required"], 10)
                text = Path(res["file"]).read_text(encoding="utf-8")
                self.assertIn("never fabricated", text)
                self.assertIn("awaiting_data", text)

    def test_playoff_packets_stay_templated_until_teams_qualify(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            reg = {
                "matches": [],
                "playoffs": [
                    {"id": "21", "date": "2027-02-05", "time": "19:30 IST", "teams": [], "stage": "Eliminator", "venue": "Wankhede Stadium, Mumbai", "status": "scheduled"},
                    {"id": "22", "date": "2027-02-07", "time": "19:30 IST", "teams": [], "stage": "Final", "venue": "Wankhede Stadium, Mumbai", "status": "scheduled"},
                ],
            }
            with closing(sqlite3.connect(":memory:")) as db:
                manifest = wops.build_all_match_packets(
                    db, db, reg, [], [], lambda pid, fb=None: fb or pid, {"by_team": {}, "by_pid": {}}, out / "packets"
                )
            self.assertEqual(len(manifest), 2)
            self.assertTrue(all(m["state"] == "template" for m in manifest))
            self.assertIn("awaiting_qualification", (out / "packets" / "match_21.md").read_text(encoding="utf-8"))
            self.assertIn("awaiting_qualification", (out / "packets" / "match_22.md").read_text(encoding="utf-8"))

    @unittest.skipUnless(
        os.environ.get("CRICKET_RESEARCH_ROOT"),
        "Set CRICKET_RESEARCH_ROOT=data to verify full WPL 2027 sprint against live 88-match archive",
    )
    def test_live_wpl_sprint_end_to_end_reconciliation(self):
        root = Path(os.environ["CRICKET_RESEARCH_ROOT"])
        out_dir = root / "wpl-2027"
        res = wr.run_wpl_sprint(root, out_dir, sync_desk=True)

        # 1. Exact 88-match historical reconciliation
        self.assertTrue(res["readiness"]["reconciled"])
        self.assertEqual(res["readiness"]["matches"], 88)
        self.assertEqual(res["readiness"]["editions_verified"], 4)
        self.assertEqual(res["readiness"]["lineup_conflicts"], 0)

        # 2. All 6 reports + data readiness + 5 franchise profiles + 5 SVG charts exist
        self.assertTrue(Path(res["reports"]["00_data_readiness"]).is_file())
        self.assertTrue(Path(res["reports"]["01_evolution"]).is_file())
        self.assertTrue(Path(res["reports"]["02_champions"]).is_file())
        self.assertTrue(Path(res["reports"]["03_five_team_comparison"]).is_file())
        self.assertEqual(len(res["reports"]["04_franchise_profiles"]), 5)
        self.assertTrue(all(Path(p).is_file() for p in res["reports"]["04_franchise_profiles"].values()))
        self.assertTrue(Path(res["reports"]["05_player_intelligence"]).is_file())
        self.assertTrue(Path(res["reports"]["06_venue_intelligence"]).is_file())
        self.assertEqual(len(res["charts"]), 5)

        # 3. All 22 match packets generated (20 populated + 2 playoff templates)
        self.assertEqual(res["packets_count"], 22)
        for i in range(1, 23):
            self.assertTrue((out_dir / "packets" / f"match_{i:02d}.md").is_file())
        m1_text = (out_dir / "packets" / "match_01.md").read_text(encoding="utf-8")
        self.assertIn("Royal Challengers Bengaluru", m1_text)
        self.assertIn("Mumbai Indians", m1_text)
        self.assertIn("Kotambi Stadium, Vadodara", m1_text)

        # 4. Editorial library has >= 20 pieces and strictly enforces human approval
        self.assertGreaterEqual(res["editorial_items"], 20)
        ed_json = json.loads((out_dir / "editorial" / "content_library.json").read_text(encoding="utf-8"))
        self.assertTrue(all(item["human_approval_required"] is True for item in ed_json["items"]))
        self.assertTrue(all(item["status"] == "research_recommendation_only" for item in ed_json["items"]))

        # 5. Milestones refuse to fabricate unplayed 2027 matches
        self.assertTrue(all(m["status"] == "awaiting_data" for m in res["milestones"]))

        # 6. Tournament desk synced & index HTML rendered
        self.assertEqual(res["tournament_desk"]["ingested_fixtures"], 20)
        self.assertTrue(Path(res["tournament_desk"]["desk_html"]).is_file())
        self.assertTrue(Path(res["index_html"]).is_file())

        # 7. Pre-tournament A2.2 card decks compose cleanly within X/Instagram limits
        from cricsheet_lakehouse import wpl_cards

        for deck_id in wpl_cards.DECK_SLUGS:
            deck = wpl_cards.compose(deck_id, root=root, as_of="2026-12-30")
            self.assertEqual(len(deck["slides"]), len(deck["posts"]))
            self.assertTrue(all(len(p) <= 280 for p in deck["posts"]))
            self.assertLessEqual(len(deck["instagram"]), 2200)
            self.assertEqual(deck["wpl_draft"]["deck_id"], deck_id)


if __name__ == "__main__":
    unittest.main()
