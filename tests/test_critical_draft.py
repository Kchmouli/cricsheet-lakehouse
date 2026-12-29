import hashlib
import json
import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cricsheet_lakehouse import approval, catalog, critical_draft, series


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
            self.assertIn("May 2025", story["competition"])
            self.assertTrue(story["posts"][0].startswith("Back in May 2025:"))
            self.assertGreaterEqual(len(story["slides"]), 3)
            # Prior-year match uses Throwback (YYYY)
            prior_yr = critical_draft.compose(self.db, "m-cd", [zpath], today=date(2026, 8, 1))
            self.assertIn("Throwback (2025)", prior_yr["competition"])
            self.assertTrue(prior_yr["posts"][0].startswith("Throwback to 2025:"))
            # Result slide footer matches Cards 1-3 and omits duplicate date/period
            res_slide = story["slides"][-1]
            self.assertEqual(res_slide["scope_label"], story["slides"][0]["scope_label"])
            self.assertNotIn("2025-05-10", res_slide["detail"])
            self.assertFalse(res_slide["detail"].endswith("."))
            self.assertIn("(20)", res_slide["value"])
            self.assertEqual(len(story["slides"]), len(story["posts"]))
            self.assertEqual(
                [s["page"] for s in story["slides"]],
                list(range(1, len(story["slides"]) + 1)),
            )
            for post in story["posts"]:
                self.assertLessEqual(critical_draft._x_weight(post), 280)
            self.assertIn("2025", " ".join(story["posts"]))
            self.assertIn("2025-05-10", story["instagram"])
            self.assertLessEqual(len(story["instagram"]), 2200)

            # Non-final matches must use "Result:" instead of "Final:" and omit methodology notes
            last_slide = story["slides"][-1]
            self.assertNotEqual(last_slide["title"], last_slide["value"])
            self.assertNotEqual(last_slide["value"], last_slide["unit"])
            self.assertNotEqual(last_slide["title"], last_slide["unit"])
            self.assertNotIn("Baselines use", last_slide["detail"])
            self.assertNotIn("Descriptive historical evidence only", last_slide["detail"])
            self.assertTrue(story["posts"][-1].startswith("Result: "))
            self.assertNotIn("Final:", story["posts"][-1])

            single = critical_draft.compose(self.db, "m-cd", [zpath], today=date(2025, 5, 15), single=True)
            self.assertNotIn("Throwback", single["competition"])
            self.assertEqual(len(single["slides"]), 1)
            self.assertEqual(single["slides"][0]["page"], 1)
            self.assertLessEqual(critical_draft._x_weight(single["posts"][0]), 280)

            # Verify approval.insight_keys works on critical_draft story.json
            folder = Path(tmp) / "draft"
            folder.mkdir()
            (folder / "story.json").write_text(json.dumps(single), encoding="utf-8")
            self.assertEqual(len(approval.insight_keys(folder)), 1)

    def test_validate_slides_blocks_duplicate_or_missing_page_numbers(self):
        with self.assertRaisesRegex(ValueError, "Duplicate slide page numbers"):
            series.validate_slides({
                "slides": [{"page": 1, "title": "A"}, {"page": 1, "title": "B"}, {"page": 3, "title": "C"}],
                "posts": ["p1", "p2", "p3"],
            })
        with self.assertRaisesRegex(ValueError, "missing or invalid page number"):
            series.validate_slides({
                "slides": [{"page": 1, "title": "A"}, {"title": "B"}],
                "posts": ["p1", "p2"],
            })
        with self.assertRaisesRegex(ValueError, "sequential"):
            series.validate_slides({
                "slides": [{"page": 1, "title": "A"}, {"page": 3, "title": "C"}],
                "posts": ["p1", "p2"],
            })

    def test_full_names_and_matched_or_beat_wording(self):
        verified = {
            "b681e71e": {
                "cricsheet_name": "GJ Maxwell",
                "full_name": "Glenn Maxwell",
                "source": "https://www.wikidata.org/wiki/Q5568989",
            }
        }
        used = {}
        self.assertEqual(critical_draft._display_name("GJ Maxwell", "b681e71e", verified, used), "Glenn Maxwell")
        self.assertIn("b681e71e", used)
        # Unknown player_id falls back cleanly to Cricsheet's exact recorded label
        self.assertEqual(critical_draft._display_name("M Kapp", "63e3b6b3", verified, used), "M Kapp")
        self.assertEqual(critical_draft._venue_prose("Melbourne Cricket Ground"), "the MCG")
        meta = {
            "match_id": "1269693", "date": "2022-01-19", "competition": "Big Bash League",
            "level": "club", "format": "T20", "gender": "male", "venue": "Melbourne Cricket Ground",
            "team1": "Melbourne Stars", "team2": "Hobart Hurricanes", "winner": "Melbourne Stars",
            "result": "win", "stage": None,
            "innings": [
                {"team": "Melbourne Stars", "runs": 273, "wickets": 2},
                {"team": "Hobart Hurricanes", "runs": 167, "wickets": 6},
            ],
        }
        bundle = {"competition": "Big Bash League", "date": "2022-01-19", "scoreline": "Melbourne Stars 273/2 vs Hobart Hurricanes 167/6"}
        card2 = {"topic": "state_par_phase", "role": "Supporting mechanism", "title": "Melbourne Stars surged past death par"}
        finding2 = {
            "calculation": {
                "team": "Melbourne Stars", "start_over": 16, "end_over": 20,
                "runs": 77, "wickets": 0, "median_par": 52.5, "runs_vs_median": 24.5,
                "hits": 1, "peer_count": 50, "start_score": 196, "start_wickets": 2,
                "scope": "Big Bash League (male T20)",
            }
        }
        s2 = critical_draft._slide_from_card(card2, finding2, bundle, meta, "Melbourne Stars won by 106 runs", "", {})
        self.assertEqual(s2["title"], "Melbourne Stars exploded in the last five overs")
        self.assertEqual(s2["unit"], "24.5 runs above the median of 52.5")
        self.assertIn("matched or beat it", s2["detail"])
        self.assertIn("BBL innings", s2["detail"])
        self.assertNotIn("male T20", s2["detail"])
        self.assertNotIn("went higher", s2["detail"])
        self.assertEqual(
            s2["text"],
            "Melbourne Stars scored 77 without loss in overs 16-20. The median was 52.5, and only 1 of 50 comparable earlier innings matched or beat 77.",
        )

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

    def test_archive_opposing_spells_draft_export_compose(self):
        # Seed a low-scoring match with two opposing 4-over economical spells (<=24 combined runs)
        inn1 = [{"over": i, "deliveries": [_ball(0 if i < 4 else 2, batter="A1", non_striker="A2", bowler="SpinA" if i < 4 else "PaceA") for _ in range(6)]} for i in range(20)]
        inn2 = [{"over": i, "deliveries": [_ball(1 if (i < 4 and b == 0) else (0 if i < 4 else 2), batter="B1", non_striker="B2", bowler="SpinB" if i < 4 else "PaceB") for b in range(6)]} for i in range(20)]
        # SpinA: 4 ov 0 runs; SpinB: 4 ov 4 runs -> 8 overs, 4 runs combined!
        doc = {
            "info": {
                "teams": ["T1", "T2"], "dates": ["2025-06-15"], "season": "2025", "venue": "Park",
                "event": {"name": "League"}, "gender": "male", "team_type": "club", "overs": 20,
                "match_type": "T20", "balls_per_over": 6, "outcome": {"winner": "T2"},
                "toss": {"winner": "T1", "decision": "bat"},
                "players": {"T1": ["A1", "A2", "SpinB", "PaceB"], "T2": ["B1", "B2", "SpinA", "PaceA"]},
                "registry": {"people": {n: n.lower() for n in ("A1", "A2", "SpinB", "PaceB", "B1", "B2", "SpinA", "PaceA")}},
            },
            "innings": [
                {"team": "T1", "overs": inn1},
                {"team": "T2", "overs": inn2, "target": {"runs": 193, "overs": 20}},
            ],
        }
        raw = json.dumps(doc).encode()
        catalog.insert(self.db, "m-opp", raw, hashlib.sha256(raw).hexdigest())
        with TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "source.zip"
            with ZipFile(zpath, "w") as zf:
                zf.writestr("m-opp.json", raw)
            story = critical_draft.compose(self.db, "m-opp", [zpath], today=date(2025, 6, 20), topic="opposing_spells")
            self.assertEqual(story["critical_draft"]["topic"], "opposing_spells")
            self.assertEqual(story["critical_draft"]["source_kind"], "archive")
            self.assertEqual(len(story["slides"]), 3)
            self.assertEqual([s["page"] for s in story["slides"]], [1, 2, 3])
            self.assertIn("8 ov · 4 runs", story["slides"][0]["value"])
            self.assertIn("matched or beat 4 runs", story["slides"][1]["unit"])
            self.assertIn("no boundaries", story["slides"][1]["detail"])
            for p in story["posts"]:
                self.assertLessEqual(critical_draft._x_weight(p), 280)

    def test_all_out_score_short_team_and_surname_helpers(self):
        self.assertEqual(
            critical_draft._innings_score({"runs": 96, "wickets": 10, "legal_balls": 169}, include_overs=True, fmt="ODI"),
            "96 (28.1)",
        )
        self.assertEqual(
            critical_draft._innings_score({"runs": 101, "wickets": 1, "legal_balls": 81}, include_overs=True, fmt="ODI"),
            "101/1 (13.3)",
        )
        self.assertEqual(critical_draft._short_team("United Arab Emirates"), "UAE")
        self.assertEqual(critical_draft._short_comp("ICC Cricket World Cup Qualifier Play-off"), "CWC Qualifier Play-off")
        self.assertEqual(critical_draft._short_surname("Ashton Agar", "Tanveer Sangha"), "Agar")
        self.assertEqual(critical_draft._short_surname("Mitchell Marsh", "Shaun Marsh"), "Mitchell Marsh")

    def test_compose_matchup_two_card_draft_and_baseline(self):
        # Seed 4 meetings with 24 balls faced vs W1 (4 outs) + baseline vs W2 (60 off 32, 0 outs)
        db = sqlite3.connect(":memory:")
        db.executescript(
            """
            CREATE TABLE matches(match_id TEXT, date TEXT, competition TEXT, level TEXT, format TEXT, gender TEXT, balls_per_over INTEGER, sha256 TEXT);
            CREATE TABLE innings(match_id TEXT, number INTEGER, forfeited INTEGER);
            CREATE TABLE figures(match_id TEXT, number INTEGER, team TEXT, opponent TEXT, player_id TEXT, player TEXT);
            CREATE TABLE duels(match_id TEXT, number INTEGER, batter_id TEXT, bowler_id TEXT, bowler TEXT, runs INTEGER, balls INTEGER, dismissals INTEGER);
            CREATE TABLE lineup_conflicts(match_id TEXT, player_id TEXT);
            """
        )
        for idx, day in enumerate(("2025-05-01", "2025-08-10", "2026-04-20", "2026-06-15"), 1):
            mid = f"m{idx}"
            db.execute("INSERT INTO matches VALUES (?,?,?,?,?,?,6,?)", (mid, day, "Series", "international", "T20", "female", f"h{idx}"))
            db.execute("INSERT INTO innings VALUES (?,1,0)", (mid,))
            db.execute("INSERT INTO figures VALUES (?,1,'South Africa','India','b1','L Wolvaardt')", (mid,))
            db.execute("INSERT INTO duels VALUES (?,1,'b1','w1','SR Patil',7,6,1)", (mid,))
            db.execute("INSERT INTO duels VALUES (?,1,'b1','w2','R Singh',15,8,0)", (mid,))
        names = {
            "b1": {"cricsheet_name": "L Wolvaardt", "full_name": "Laura Wolvaardt", "source": "https://www.wikidata.org/wiki/Q1"},
            "w1": {"cricsheet_name": "SR Patil", "full_name": "Shreyanka Patil", "source": "https://www.wikidata.org/wiki/Q2"},
        }
        story = critical_draft.compose_matchup(
            db, "b1", "w1", gender="female", fmt="T20", level="international",
            today=date(2026, 12, 30), player_names=names,
        )
        self.assertEqual(story["critical_draft"]["source_kind"], "matchup")
        self.assertEqual(story["critical_draft"]["topic"], "player_matchup")
        self.assertEqual(len(story["slides"]), 2)
        self.assertEqual([s["page"] for s in story["slides"]], [1, 2])
        self.assertEqual(story["slides"][0]["title"], "Shreyanka Patil vs Laura Wolvaardt")
        self.assertEqual(story["slides"][0]["value"], "4 outs · 24 balls")
        self.assertEqual(story["slides"][1]["value"], "60 off 32")
        self.assertEqual(story["critical_draft"]["player_names"]["b1"]["full_name"], "Laura Wolvaardt")
        for p in story["posts"]:
            self.assertLessEqual(critical_draft._x_weight(p), 280)


if __name__ == "__main__":
    unittest.main()
