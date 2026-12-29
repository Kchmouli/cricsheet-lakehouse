import hashlib
import json
import sqlite3
import unittest
from datetime import date

from cricsheet_lakehouse import catalog, critical_insights as ci, flagship_insights as fi, win_model as wm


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


class FlagshipInsightsTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(catalog.SCHEMA)

    def _seed_training(self, n=60):
        """Seed 60 training T20s with figures + progression + team_phases."""
        for i in range(n):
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
            self.db.execute(
                "INSERT INTO match_context VALUES (?,?,?,?,?,?,?,?)",
                (mid, "Park", "City", "T1", "bat", 0, None, "T20"),
            )
            self.db.execute("INSERT INTO chase_targets VALUES (?,?,?,?,?)", (mid, 20, 20, runs1 + 1, None))
            self.db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", (mid, 1, "T1", "T2", runs1, 5, 120, 0))
            self.db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", (mid, 2, "T2", "T1", runs2, 6, 120, 0))
            for ov in range(1, 21):
                self.db.execute(
                    "INSERT INTO progression VALUES (?,?,?,?,?,?)",
                    (mid, 1, ov, round(runs1 * ov / 20), min(5, ov // 4), ov * 6),
                )
                self.db.execute(
                    "INSERT INTO progression VALUES (?,?,?,?,?,?)",
                    (mid, 2, ov, round(runs2 * ov / 20), min(6, ov // 3), ov * 6),
                )
            # Historical batting & bowling distributions
            self.db.execute(
                "INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, 1, "T1", "T2", f"b{i}", f"Bat{i}", 1, 25 + (i % 20), 22, 1, 0, 0, 0, 0, 0, 0),
            )
            self.db.execute(
                "INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, 1, "T2", "T1", f"w{i}", f"Bowl{i}", 0, 0, 0, 0, 24, 28 + (i % 10), i % 3, 0, 0, 0),
            )
            # Baseline post-powerplay (overs 7-9): 2+ wickets only 15% of the time, avg ~22 runs
            wkts_pp = 2 if i % 7 == 0 else 0
            self.db.execute(
                "INSERT INTO team_phases VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, 1, "post_powerplay", 7, 9, "OtherA", "OtherB", 48, 1, 22, wkts_pp, 18, 6, 2, 0, 1),
            )

    def test_turning_point_and_impact_above_expected(self):
        self._seed_training(60)
        # Build a tight T20 where Over 19 of chase flips the match (+22 runs off over 19),
        # Star makes 68* off 24 balls (massive batting RAE), and Ace takes 4/12 off 4 overs (massive bowling impact).
        inn1_overs = []
        for idx in range(20):
            if idx < 4:
                bowler = "Ace"
                # Ace takes 1 wicket in each of overs 1-4 conceding 3 runs/over -> 4/12 off 24 balls
                balls = [
                    _ball(0, batter="OppA", non_striker="OppB", bowler=bowler,
                          wickets=[{"player_out": "OppA", "kind": "bowled"}]),
                    _ball(1, batter="OppC", non_striker="OppB", bowler=bowler),
                    _ball(0, batter="OppC", non_striker="OppB", bowler=bowler),
                    _ball(1, batter="OppC", non_striker="OppB", bowler=bowler),
                    _ball(1, batter="OppC", non_striker="OppB", bowler=bowler),
                    _ball(0, batter="OppC", non_striker="OppB", bowler=bowler),
                ]
            else:
                bowler = "Support"
                # 16 overs * 9 runs = 144 -> total 156/4
                balls = [_ball(r, batter="OppC", non_striker="OppB", bowler=bowler) for r in (2, 1, 2, 1, 2, 1)]
            inn1_overs.append({"over": idx, "deliveries": balls})

        inn2_overs = []
        for idx in range(20):
            if idx < 16:
                # 16 overs * 6 = 96/4 -> needs 61 off 24
                balls = [_ball(1, batter="Anchor", non_striker="Helper", bowler="Def1") for _ in range(6)]
                if idx in (3, 7, 11, 15):
                    balls[0]["wickets"] = [{"player_out": "Anchor", "kind": "caught"}]
            elif idx in (16, 17):
                # Overs 17-18: Star hits 14 per over -> 124/4, needs 33 off 12
                balls = [_ball(r, batter="Star", non_striker="Helper", bowler="Def1") for r in (4, 2, 4, 2, 1, 1)]
            elif idx == 18:
                # Over 19 (Turning Point): Star blasts 28 runs (6,6,4,6,6,0) -> 152/4, needs 5 off 6!
                balls = [_ball(r, batter="Star", non_striker="Helper", bowler="Def2") for r in (6, 6, 4, 6, 6, 0)]
            else:
                # Over 20: 6 runs -> 158/4 (Star finishes 62* off 24 balls -> +28 RAE!)
                balls = [_ball(1, batter="Star", non_striker="Helper", bowler="Def1") for _ in range(6)]
            inn2_overs.append({"over": idx, "deliveries": balls})

        doc = {
            "info": {
                "teams": ["T1", "T2"],
                "dates": ["2025-05-10"],
                "season": "2025",
                "venue": "Park",
                "event": {"name": "League"},
                "gender": "male",
                "team_type": "club",
                "overs": 20,
                "match_type": "T20",
                "balls_per_over": 6,
                "outcome": {"winner": "T2"},
                "toss": {"winner": "T1", "decision": "bat"},
                "players": {
                    "T1": ["OppA", "OppB", "OppC", "Def1", "Def2"],
                    "T2": ["Ace", "Support", "Anchor", "Helper", "Star"],
                },
                "registry": {
                    "people": {
                        n: n.lower()
                        for n in ("OppA", "OppB", "OppC", "Def1", "Def2", "Ace", "Support", "Anchor", "Helper", "Star")
                    }
                },
            },
            "innings": [
                {"team": "T1", "overs": inn1_overs},
                {"team": "T2", "overs": inn2_overs, "target": {"runs": 157, "overs": 20}},
            ],
        }
        raw = json.dumps(doc).encode()
        catalog.insert(self.db, "m-flag", raw, hashlib.sha256(raw).hexdigest())

        model = wm.fit(self.db, "T20", "male", "2025-01-01", train_years=5)
        meta = ci.load_match_meta(self.db, "m-flag")

        tp = fi.detect_turning_point_wpa(self.db, meta, model, doc=doc)
        self.assertEqual(len(tp), 1)
        self.assertEqual(tp[0]["calculation"]["turning_point"]["innings"], 2)
        self.assertEqual(tp[0]["calculation"]["turning_point"]["over"], 19)
        self.assertGreater(tp[0]["calculation"]["turning_point"]["abs_wpa"], 0.20)
        self.assertEqual(tp[0]["calculation"]["actors"]["bowler"], "Def2")
        self.assertEqual(tp[0]["calculation"]["actors"]["top_batter"], "Star")

        impacts = fi.detect_impact_above_expected(self.db, meta, model, doc)
        roles = {f["role"]: f for f in impacts}
        self.assertIn("batting", roles)
        self.assertIn("bowling", roles)
        self.assertEqual(roles["batting"]["player"], "Star")
        self.assertGreater(roles["batting"]["calculation"]["rae"], 18.0)
        self.assertEqual(roles["bowling"]["player"], "Ace")
        self.assertGreater(roles["bowling"]["calculation"]["impact"], 25.0)

        # Compound bundle must prefer flagship topics as lead hook and pass copy hygiene.
        bundle = ci.bundle_match(self.db, meta, ci.CriticalRules(min_peers=5), doc=doc, model=model)
        self.assertIn(bundle["quick_post"]["topic"], ci.FLAGSHIP_TOPICS)
        self.assertTrue(bundle["copy_hygiene"]["ok"])
        # No sentence in the lead hook should exceed storycraft's 28-word lint threshold.
        import re
        self.assertFalse(
            any(len(s.split()) > 28 for s in re.split(r"[.!?]\s", bundle["quick_post"]["text"]))
        )

    def test_repeat_patterns_post_powerplay_collapse(self):
        self._seed_training(60)
        # Seed 8 recent games for "Strikers" where they lose 2+ wickets in overs 7-9 in 6 of 8 (75% vs ~15% baseline)
        for i in range(8):
            mid = f"rp-{i}"
            day = f"2025-03-0{i + 1}"
            wkts = 2 if i < 6 else 0
            winner = "Rival" if i < 5 else "Strikers"
            self.db.execute(
                "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, day, 2025, "2025", "League", "club", "T20", "male", 6, "Park",
                 "Strikers", "Rival", winner, "win", hashlib.sha256(mid.encode()).hexdigest()),
            )
            self.db.execute(
                "INSERT INTO match_context VALUES (?,?,?,?,?,?,?,?)",
                (mid, "Park", "City", "Strikers", "bat", 0, None, "T20"),
            )
            self.db.execute(
                "INSERT INTO team_phases VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, 1, "post_powerplay", 7, 9, "Strikers", "Rival", 50, 1, 16, wkts, 18, 9, 1, 0, 1),
            )

        patterns = fi.detect_repeat_patterns(self.db, date(2025, 4, 1), min_games=6)
        strikers = [p for p in patterns if p["team"] == "Strikers" and p["phase"] == "post_powerplay"]
        self.assertTrue(strikers)
        calc = strikers[0]["calculation"]
        self.assertEqual(calc["games"], 8)
        self.assertEqual(calc["hits"], 6)
        self.assertGreaterEqual(calc["hit_rate"] - calc["baseline_rate"], 0.45)
        self.assertIn("overs 7-9", strikers[0]["headline"])
        self.assertIn("lost 5 of the 6", strikers[0]["summary"])

    def test_blank_thread_card_blocked_and_final_story_wording(self):
        from cricsheet_lakehouse import insight_rank, storycraft

        item = {
            "kind": "critical",
            "subject": "m1",
            "topic": "turning_point_wpa",
            "summary": "Valid summary text.",
            "why_selected": "Valid reason.",
            "competition": "League",
            "date": "2025-05-01",
            "deep_thread": {
                "eligible": True,
                "card_count": 3,
                "cards": [
                    {"card": 1, "role": "Lead", "title": "Hook", "body": "Body"},
                    {"card": 2, "role": "Support", "title": "", "body": ""},
                    {"card": 3, "role": "Scope", "title": "Scope", "body": "Source"},
                ],
            },
        }
        audit = storycraft.critique(item, [], {})
        self.assertEqual(audit["decision"], "hold")
        self.assertTrue(any("blank" in a.lower() for a in audit["actions"]))

        data = {
            "competition": "ILT20",
            "format": "T20",
            "result": "win",
            "winner": "ADKR",
            "teams": ["GG", "ADKR"],
            "innings": [
                {"team": "GG", "runs": 144, "wickets": 4, "balls": 120},
                {"team": "ADKR", "runs": 145, "wickets": 0, "balls": 97},
            ],
        }
        lead = {
            "topic": "partnership",
            "team": "ADKR",
            "batters": ["Fletcher", "Allen"],
            "runs": 145,
            "team_runs": 145,
            "legal_balls": 97,
            "summary": "Fletcher and Allen added 145.",
        }
        text, pts = insight_rank.daily_story(
            data, lead, stage="Final", scores={"Fletcher": "71*", "Allen": "68*"}
        )
        self.assertEqual(pts, 12)
        self.assertIn("Fletcher (71*) and Allen (68*) chased 145 to win the ILT20 final and the title by 10 wickets with 23 balls left", text)
        self.assertNotIn("without loss", text)

    def test_turning_point_headlines_for_shared_over_and_bowling_defence(self):
        self._seed_training(60)
        # Innings 1: T1 makes 150/5. Innings 2: T2 needs 9 off over 20; Bowl1 holds them to 6/2 -> T1 wins by 2!
        inn1_overs = [
            {"over": idx, "deliveries": [_ball(r, batter="BatA", non_striker="BatB", bowler="Def") for r in (2, 1, 2, 1, 1, 1 if idx < 10 else 0)]}
            for idx in range(20)
        ]
        # Total inn1 = 10*8 + 10*7 = 150/0
        inn2_overs = []
        for idx in range(19):
            # 19 overs * 7.5 = 142 (10*8 + 9*7 = 143 -> needs 8 off 6!)
            per = (2, 1, 2, 1, 1, 1) if idx < 10 else (2, 1, 1, 1, 1, 1)
            inn2_overs.append({"over": idx, "deliveries": [_ball(r, batter="ChaseA", non_striker="ChaseB", bowler="Sup") for r in per]})
        inn2_overs.append({
            "over": 19,
            "deliveries": [
                _ball(1, batter="ChaseA", non_striker="ChaseB", bowler="Closer"),
                _ball(0, batter="ChaseB", non_striker="ChaseA", bowler="Closer", wickets=[{"player_out": "ChaseB", "kind": "bowled"}]),
                _ball(2, batter="ChaseC", non_striker="ChaseA", bowler="Closer"),
                _ball(0, batter="ChaseC", non_striker="ChaseA", bowler="Closer", wickets=[{"player_out": "ChaseC", "kind": "caught"}]),
                _ball(1, batter="ChaseD", non_striker="ChaseA", bowler="Closer"),
                _ball(1, batter="ChaseA", non_striker="ChaseD", bowler="Closer"),
            ],
        })
        doc = {
            "info": {
                "teams": ["T1", "T2"], "dates": ["2025-06-01"], "season": "2025", "venue": "Park",
                "event": {"name": "League"}, "gender": "male", "team_type": "club", "overs": 20,
                "match_type": "T20", "balls_per_over": 6, "outcome": {"winner": "T1"},
                "toss": {"winner": "T1", "decision": "bat"},
                "players": {"T1": ["BatA", "BatB", "Sup", "Closer"], "T2": ["Def", "ChaseA", "ChaseB", "ChaseC", "ChaseD"]},
                "registry": {"people": {n: n.lower() for n in ("BatA", "BatB", "Sup", "Closer", "Def", "ChaseA", "ChaseB", "ChaseC", "ChaseD")}},
            },
            "innings": [
                {"team": "T1", "overs": inn1_overs},
                {"team": "T2", "overs": inn2_overs, "target": {"runs": 151, "overs": 20}},
            ],
        }
        raw = json.dumps(doc).encode()
        catalog.insert(self.db, "m-def", raw, hashlib.sha256(raw).hexdigest())
        model = wm.fit(self.db, "T20", "male", "2025-01-01", train_years=5)
        tp = fi.detect_turning_point_wpa(self.db, ci.load_match_meta(self.db, "m-def"), model, doc=doc)
        self.assertEqual(len(tp), 1)
        self.assertIn("8 needed off 6, then Closer held T2 to 5/2 in over 20", tp[0]["headline"])

    def test_v071_descriptive_insights_toss_knockout_and_form(self):
        # Seed 45 League T20 matches: 22 at ChasePark (chase wins 18/22 = 81.8%) and 23 at EvenPark (chase wins 11/23 = 47.8%),
        # including 6 knockout games for Alpha (5/6 wins = 83.3%) vs 16 group games (8/16 wins = 50.0%) and 25 innings for StarForm.
        for i in range(45):
            mid = f"d-{i}"
            day = f"2025-{(i // 20) + 1:02d}-{(i % 20) + 1:02d}"
            venue = "ChasePark" if i < 22 else "EvenPark"
            is_ko = i >= 39  # 6 knockout games
            stage = "Final" if i == 44 else ("Semi Final" if is_ko else None)
            if i < 22:
                winner = "T2" if i < 18 else "Alpha"
            else:
                winner = "Alpha" if (i >= 39 and i < 44) or (22 <= i < 30) else "T2"
            team1 = "Alpha" if i < 39 else ("Alpha" if i % 2 == 0 else "T2")
            team2 = "T2" if team1 == "Alpha" else "Alpha"
            self.db.execute(
                "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, day, 2025, "2025", "League", "club", "T20", "male", 6,
                 venue, team1, team2, winner, "win", hashlib.sha256(mid.encode()).hexdigest()),
            )
            self.db.execute(
                "INSERT INTO match_context VALUES (?,?,?,?,?,?,?,?)",
                (mid, venue, "City", team2, "field", 0, stage, "T20"),
            )
            self.db.execute("INSERT INTO match_dates VALUES (?,?)", (mid, day))
            self.db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", (mid, 1, team1, team2, 155, 5, 120, 0))
            self.db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", (mid, 2, team2, team1, 156 if winner == team2 else 145, 5, 120, 0))
            self.db.execute("INSERT INTO chase_targets VALUES (?,?,?,?,?)", (mid, 20, 20, 156, None))
            if i < 25:
                runs = 20 if i < 15 else 55  # 10-innings surge: 55 vs 20 prior -> +35 rpi!
                self.db.execute(
                    "INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (mid, 1, "Alpha", "T2", "sf1", "StarForm", 1, runs, 30, 1, 0, 0, 0, 0, 0, 0),
                )
        fixtures = [
            dict(date="2025-04-10", competition="League", level="club", format="T20", gender="male",
                 balls_per_over=6, team="Alpha", opponent="T2")
        ]
        found = fi.detect_descriptive_insights(self.db, date(2025, 4, 10), fixtures=fixtures)
        topics = {f["topic"] for f in found}
        self.assertIn("toss_bias", topics)
        self.assertIn("knockout_split", topics)
        self.assertIn("form_cycle", topics)
        for f in found:
            self.assertEqual(ci.check_copy_hygiene([f["headline"], f["summary"], f["why"]]), [])


if __name__ == "__main__":
    unittest.main()
