import hashlib
import json
import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cricsheet_lakehouse import approval, catalog, critical_draft


def _ball(runs=0, batter="Bat1", non_striker="Bat2", bowler="Bowl1", wickets=None):
    d = {
        "batter": batter,
        "non_striker": non_striker,
        "bowler": bowler,
        "runs": {"batter": runs, "extras": 0, "total": runs},
    }
    if wickets:
        d["wickets"] = wickets
    return d


class CriticalDraftTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(catalog.SCHEMA)
        for i in range(60):
            mid = f"tr-{i}"
            day = f"2024-{(i % 12) + 1:02d}-{(i % 25) + 1:02d}"
            runs1 = 145 + (i % 5) * 12
            runs2 = runs1 + 4 if i % 2 == 0 else runs1 - 12
            winner = "T2" if runs2 > runs1 else "T1"
            self.db.execute(
                "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, day, 2024, "2024", "League", "club", "T20", "male", 6, "Park",
                 "T1", "T2", winner, "win", hashlib.sha256(mid.encode()).hexdigest()),
            )
            self.db.execute("INSERT INTO match_context VALUES (?,?,?,?,?,?,?,?)", (mid, "Park", "C", "T1", "bat", 0, None, "T20"))
            self.db.execute("INSERT INTO match_dates VALUES (?,?)", (mid, day))
            self.db.execute("INSERT INTO chase_targets VALUES (?,?,?,?,?)", (mid, 20, 20, runs1 + 1, None))
            self.db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", (mid, 1, "T1", "T2", runs1, 5, 120, 0))
            self.db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", (mid, 2, "T2", "T1", runs2, 6, 120, 0))
            for ov in range(1, 21):
                self.db.execute("INSERT INTO progression VALUES (?,?,?,?,?,?)", (mid, 1, ov, round(runs1 * ov / 20), min(5, ov // 4), ov * 6))
                self.db.execute("INSERT INTO progression VALUES (?,?,?,?,?,?)", (mid, 2, ov, round(runs2 * ov / 20), min(6, ov // 3), ov * 6))
            self.db.execute("INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (mid, 1, "T1", "T2", f"b{i}", f"Bat{i}", 1, 25 + (i % 20), 22, 1, 0, 0, 0, 0, 0, 0))
            self.db.execute("INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (mid, 1, "T2", "T1", f"w{i}", f"Bowl{i}", 0, 0, 0, 0, 24, 28 + (i % 10), i % 3, 0, 0, 0))

    def test_compose_thread_and_single_respects_x_budget_and_throwback(self):
        inn1 = [{"over": i, "deliveries": [_ball(r, batter="OppC", non_striker="OppB", bowler="Sup") for r in (2, 1, 2, 1, 1, 1)]} for i in range(20)]
        inn2 = []
        for i in range(20):
            if i < 16:
                balls = [_ball(1, batter="Anchor", non_striker="Helper", bowler="Def1") for _ in range(6)]
                if i in (3, 7, 11, 15):
                    balls[0]["wickets"] = [{"player_out": "Anchor", "kind": "caught"}]
            elif i in (16, 17):
                balls = [_ball(r, batter="Star", non_striker="Helper", bowler="Def1") for r in (4, 2, 4, 2, 1, 1)]
            elif i == 18:
                balls = [_ball(r, batter="Star", non_striker="Helper", bowler="Def2") for r in (6, 6, 4, 6, 6, 0)]
            else:
                balls = [_ball(1, batter="Star", non_striker="Helper", bowler="Def1") for _ in range(6)]
            inn2.append({"over": i, "deliveries": balls})
        doc = {
            "info": {
                "teams": ["T1", "T2"], "dates": ["2025-05-10"], "season": "2025", "venue": "Park",
                "event": {"name": "League"}, "gender": "male", "team_type": "club", "overs": 20,
                "match_type": "T20", "balls_per_over": 6, "outcome": {"winner": "T2"},
                "toss": {"winner": "T1", "decision": "bat"},
                "players": {"T1": ["OppC", "OppB", "Def1", "Def2"], "T2": ["Sup", "Anchor", "Helper", "Star"]},
                "registry": {"people": {n: n.lower() for n in ("OppC", "OppB", "Def1", "Def2", "Sup", "Anchor", "Helper", "Star")}},
            },
            "innings": [
                {"team": "T1", "overs": inn1},
                {"team": "T2", "overs": inn2, "target": {"runs": 161, "overs": 20}},
            ],
        }
        raw = json.dumps(doc).encode()
        digest = hashlib.sha256(raw).hexdigest()
        catalog.insert(self.db, "m-cd", raw, digest)

        with TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "source.zip"
            with ZipFile(zpath, "w") as zf:
                zf.writestr("m-cd.json", raw)

            story = critical_draft.compose(self.db, "m-cd", [zpath], today=date(2025, 8, 1))
            self.assertIn("Throwback (2025)", story["competition"])
            self.assertGreaterEqual(len(story["slides"]), 3)
            self.assertEqual(len(story["slides"]), len(story["posts"]))
            for post in story["posts"]:
                self.assertLessEqual(critical_draft._x_weight(post), 280)
            self.assertIn("2025-05-10", " ".join(story["posts"]))
            self.assertIn("2025-05-10", story["instagram"])
            self.assertLessEqual(len(story["instagram"]), 2200)

            # Verify provenance slide has distinct title, score value, and margin unit (no duplication)
            last_slide = story["slides"][-1]
            self.assertNotEqual(last_slide["title"], last_slide["value"])
            self.assertNotEqual(last_slide["value"], last_slide["unit"])
            self.assertNotEqual(last_slide["title"], last_slide["unit"])

            single = critical_draft.compose(self.db, "m-cd", [zpath], today=date(2025, 5, 15), single=True)
            self.assertNotIn("Throwback", single["competition"])
            self.assertEqual(len(single["slides"]), 1)
            self.assertLessEqual(critical_draft._x_weight(single["posts"][0]), 280)

            # Verify approval.insight_keys works on critical_draft story.json
            folder = Path(tmp) / "draft"
            folder.mkdir()
            (folder / "story.json").write_text(json.dumps(single), encoding="utf-8")
            self.assertEqual(len(approval.insight_keys(folder)), 1)

    def test_unbeaten_chase_final_fallback_story(self):
        # Seed a 10-wicket chase Final where no flagship model/state-par triggers
        inn1 = [{"over": i, "deliveries": [_ball(r, batter="G1", non_striker="G2", bowler="B1") for r in (2, 1, 1, 1, 1, 1)]} for i in range(20)]
        inn2 = [{"over": i, "deliveries": [_ball(r, batter="OpenA" if i % 2 == 0 else "OpenB", non_striker="OpenB" if i % 2 == 0 else "OpenA", bowler="G3") for r in (2, 2, 1, 2, 1, 1)]} for i in range(16)]
        # 16 overs * 9 = 144 > 140 (needs 141) -> 10-wicket win with 24 balls left!
        doc = {
            "info": {
                "teams": ["Giants", "Riders"], "dates": ["2026-12-20"], "season": "2026/27", "venue": "Dubai",
                "event": {"name": "International League T20", "stage": "Final"},
                "gender": "male", "team_type": "club", "overs": 20, "match_type": "T20",
                "balls_per_over": 6, "outcome": {"winner": "Riders"},
                "toss": {"winner": "Riders", "decision": "field"},
                "players": {"Giants": ["G1", "G2", "G3"], "Riders": ["B1", "OpenA", "OpenB"]},
                "registry": {"people": {n: n.lower() for n in ("G1", "G2", "G3", "B1", "OpenA", "OpenB")}},
            },
            "innings": [
                {"team": "Giants", "overs": inn1},
                {"team": "Riders", "overs": inn2, "target": {"runs": 141, "overs": 20}},
            ],
        }
        raw = json.dumps(doc).encode()
        catalog.insert(self.db, "m-final", raw, hashlib.sha256(raw).hexdigest())
        with TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "source.zip"
            with ZipFile(zpath, "w") as zf:
                zf.writestr("m-final.json", raw)
            story = critical_draft.compose(self.db, "m-final", [zpath], today=date(2026, 12, 29))
            self.assertEqual(story["critical_draft"]["topic"], "unbeaten_chase")
            self.assertIn("Final", story["competition"])
            self.assertIn("by 10 wickets with 24 balls left", story["posts"][0])
            self.assertIn("72*", story["posts"][0])
            self.assertLessEqual(critical_draft._x_weight(story["posts"][0]), 280)


if __name__ == "__main__":
    unittest.main()
