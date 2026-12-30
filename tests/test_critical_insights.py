import hashlib
import json
import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from cricsheet_lakehouse import catalog, critical_insights as ci, daily, insight_rank, insight_store


def _insert_white_ball_match(
    db,
    mid,
    day,
    *,
    fmt="IT20",
    level="international",
    comp="Series",
    gender="male",
    team1="Alpha",
    team2="Beta",
    winner="Alpha",
    inn1_prog,
    inn2_prog,
):
    """Seed one complete standard white-ball match into analytics.sqlite."""
    digest = hashlib.sha256(mid.encode()).hexdigest()
    quota = 20 if fmt in ("T20", "IT20") else 50
    r1, w1, b1 = inn1_prog[-1][1:]
    r2, w2, b2 = inn2_prog[-1][1:]
    db.execute(
        "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (mid, day, int(day[:4]), day[:4], comp, level, fmt, gender, 6, "Ground",
         team1, team2, winner, "win", digest),
    )
    db.execute("INSERT INTO chase_targets VALUES (?,?,?,?,?)", (mid, quota, quota, r1 + 1, None))
    db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", (mid, 1, team1, team2, r1, w1, b1, 0))
    db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", (mid, 2, team2, team1, r2, w2, b2, 0))
    db.executemany(
        "INSERT INTO progression VALUES (?,?,?,?,?,?)",
        [(mid, 1, ov, sc, wk, lg) for ov, sc, wk, lg in inn1_prog],
    )
    db.executemany(
        "INSERT INTO progression VALUES (?,?,?,?,?,?)",
        [(mid, 2, ov, sc, wk, lg) for ov, sc, wk, lg in inn2_prog],
    )


def _ball(runs=0, batter="Ann", non_striker="Kay", bowler="Bea", wickets=None):
    d = {
        "batter": batter,
        "non_striker": non_striker,
        "bowler": bowler,
        "runs": {"batter": runs, "extras": 0, "total": runs},
    }
    if wickets:
        d["wickets"] = wickets
    return d


class CriticalInsightsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = sqlite3.connect(self.root / "analytics.sqlite", isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.executescript(catalog.SCHEMA)
        self.db.execute("INSERT INTO checkpoint VALUES (1, '', '')")

    def test_state_par_phase_it20_and_no_future_leakage(self):
        # Seed 6 strictly earlier IT20 peers averaging ~42 in overs 16-20 from 115/3
        for i in range(6):
            day = f"2025-01-0{i + 1}"
            end_runs = 155 + (i % 3) * 2  # 40, 42, 44 in death overs
            _insert_white_ball_match(
                self.db,
                f"peer-{i}",
                day,
                inn1_prog=[(6, 48, 1, 36), (15, 115, 3, 90), (20, end_runs, 6, 120)],
                inn2_prog=[(6, 45, 1, 36), (15, 110, 4, 90), (20, end_runs - 5, 7, 120)],
            )
        # Seed one future match that must NEVER leak into the peer set.
        _insert_white_ball_match(
            self.db,
            "future-1",
            "2025-02-10",
            inn1_prog=[(6, 50, 1, 36), (15, 115, 3, 90), (20, 220, 4, 120)],
            inn2_prog=[(6, 45, 1, 36), (15, 110, 4, 90), (20, 160, 7, 120)],
        )
        # Target IT20: surges for 70 runs in overs 16-20 (+28 vs par)
        _insert_white_ball_match(
            self.db,
            "target-it20",
            "2025-01-20",
            inn1_prog=[(6, 48, 1, 36), (15, 115, 3, 90), (20, 185, 4, 120)],
            inn2_prog=[(6, 46, 1, 36), (15, 112, 4, 90), (20, 158, 7, 120)],
        )

        meta = ci.load_match_meta(self.db, "target-it20")
        findings = ci.detect_state_par_phases(self.db, meta, ci.CriticalRules(min_peers=5))
        death = [f for f in findings if f["innings"] == 1 and f["phase"] == "death"]
        self.assertEqual(len(death), 1)
        calc = death[0]["calculation"]
        self.assertEqual(calc["peer_count"], 6)
        self.assertEqual(calc["runs"], 70)
        self.assertEqual(calc["median_par"], 42.0)
        self.assertEqual(calc["runs_vs_median"], 28.0)
        self.assertEqual(calc["hits"], 0)
        self.assertNotIn("future-1", {p["match_id"] for p in death[0]["peers"]})
        self.assertTrue(all(p["date"] < "2025-01-20" for p in death[0]["peers"]))
        self.assertTrue(0 <= death[0]["score"] <= 100)

        # Minimum peer gate withholds comparison when fewer than min_peers exist.
        strict = ci.detect_state_par_phases(self.db, meta, ci.CriticalRules(min_peers=10))
        self.assertEqual(strict, [])

    def test_checkpoint_reversal_t20(self):
        # Beta led by 15 after 15 overs (130/2 vs 115/4), then lost by 15 (30-run swing)
        _insert_white_ball_match(
            self.db,
            "rev-1",
            "2025-03-10",
            fmt="T20",
            level="club",
            comp="League",
            inn1_prog=[(6, 45, 2, 36), (10, 76, 3, 60), (15, 115, 4, 90), (20, 175, 6, 120)],
            inn2_prog=[(6, 52, 1, 36), (10, 88, 1, 60), (15, 130, 2, 90), (20, 160, 8, 120)],
        )
        meta = ci.load_match_meta(self.db, "rev-1")
        findings = ci.detect_checkpoint_reversals(self.db, meta, ci.CriticalRules())
        self.assertEqual(len(findings), 1)
        calc = findings[0]["calculation"]
        self.assertEqual(calc["checkpoint_over"], 15)
        self.assertEqual(calc["loser_lead"], 15)
        self.assertEqual(calc["swing"], 30)
        self.assertEqual(calc["winner"], "Alpha")
        self.assertIn("led after 15 overs and lost", findings[0]["headline"])
        self.assertEqual(ci.check_copy_hygiene([findings[0]["headline"], findings[0]["summary"]]), [])

    def test_pitch_relative_knock_acceleration_and_pressure_thread(self):
        # Seed strictly earlier batter_pressure rows for player p1 (plus 1 future row)
        for i, day in enumerate(("2024-05-01", "2024-06-01", "2025-05-01")):
            mid = f"bp-{i}"
            self.db.execute(
                "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, day, int(day[:4]), day[:4], "League", "club", "T20", "male", 6, "Ground",
                 "Alpha", "Beta", "Alpha", "win", hashlib.sha256(mid.encode()).hexdigest()),
            )
            self.db.execute("INSERT INTO batter_pressure VALUES (?,?,?,?,?,?)", (mid, "p1", 6, 20, 20, 0))
            self.db.execute("INSERT INTO batter_pressure VALUES (?,?,?,?,?,?)", (mid, "p1", 10, 35, 20, 1))

        # Target low-scoring match: p1 makes 56* off 34 in a chase (innings 2) while rest of match goes at 88.9 SR
        _insert_white_ball_match(
            self.db,
            "knock-1",
            "2025-01-15",
            fmt="T20",
            level="club",
            comp="League",
            winner="Beta",
            inn1_prog=[(6, 32, 2, 36), (15, 80, 6, 90), (20, 118, 9, 120)],
            inn2_prog=[(6, 35, 2, 36), (15, 92, 4, 90), (20, 120, 6, 120)],
        )
        # Figures: p1 in innings 2 (56 off 34, not out) + teammates (64 off 86) + opponents (106 off 120)
        self.db.executemany(
            "INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                ("knock-1", 2, "Beta", "Alpha", "p1", "Star Batter", 1, 56, 34, 0, 0, 0, 0, 0, 0, 0),
                ("knock-1", 2, "Beta", "Alpha", "p2", "Other B", 1, 64, 86, 6, 0, 0, 0, 0, 0, 0),
                ("knock-1", 1, "Alpha", "Beta", "p3", "Other A", 1, 106, 120, 9, 0, 0, 0, 0, 0, 0),
            ],
        )
        # Acceleration bands for p1 in innings 2: slow start (10 off 10), explosive finish (46 off 24)
        self.db.executemany(
            "INSERT INTO acceleration VALUES (?,?,?,?,?,?,?)",
            [
                ("knock-1", 2, "p1", 1, 4, 5, 34),
                ("knock-1", 2, "p1", 6, 6, 5, 34),
                ("knock-1", 2, "p1", 11, 18, 10, 34),
                ("knock-1", 2, "p1", 21, 20, 10, 34),
                ("knock-1", 2, "p1", 31, 8, 4, 34),
            ],
        )
        meta = ci.load_match_meta(self.db, "knock-1")
        bundle = ci.bundle_match(self.db, meta, ci.CriticalRules(min_pressure_balls=30))
        self.assertIsNotNone(bundle)
        self.assertEqual(bundle["quick_post"]["topic"], "pitch_relative_knock")
        calc = bundle["findings"][0]["calculation"]
        self.assertGreater(calc["sr_gap"], 70)
        self.assertEqual(calc["pacing"]["early_sr"], 100.0)
        self.assertEqual(round(calc["pacing"]["late_sr"], 1), 191.7)
        # Pressure context attaches for chase knocks and excludes 2025-05-01 future match
        self.assertIsNotNone(bundle["pressure_context"])
        self.assertEqual(bundle["pressure_context"]["calm_rrr_6_to_10"]["balls"], 40)
        self.assertEqual(bundle["pressure_context"]["high_rrr_10_plus"]["balls"], 40)
        self.assertEqual(bundle["pressure_context"]["high_rrr_10_plus"]["sr"], 175.0)
        self.assertTrue(bundle["deep_thread"]["eligible"])
        self.assertTrue(bundle["copy_hygiene"]["ok"])

        # First-innings knocks must NOT attach chase-pressure context.
        self.db.execute("UPDATE figures SET number=1, team='Alpha', opponent='Beta' WHERE match_id='knock-1' AND player_id='p1'")
        self.db.execute("UPDATE figures SET number=2, team='Beta', opponent='Alpha' WHERE match_id='knock-1' AND player_id='p3'")
        first_bundle = ci.bundle_match(self.db, ci.load_match_meta(self.db, "knock-1"), ci.CriticalRules(min_pressure_balls=30))
        self.assertIsNone(first_bundle["pressure_context"])

    def test_test_block_swing_second_new_ball(self):
        # Seed 6 strictly earlier Tests averaging ~56 runs and ~1.5 wickets in overs 81-100
        for i in range(6):
            mid = f"test-peer-{i}"
            day = f"2023-0{i + 1}-10"
            self.db.execute(
                "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, day, 2023, "2023", "Test Series", "international", "Test", "male", 6, "Oval",
                 "Eng", "Aus", "Eng", "win", hashlib.sha256(mid.encode()).hexdigest()),
            )
            self.db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", (mid, 1, "Eng", "Aus", 340, 6, 600, 0))
            self.db.executemany(
                "INSERT INTO progression VALUES (?,?,?,?,?,?)",
                [(mid, 1, 80, 260, 4, 480), (mid, 1, 100, 316 + i, 5 + (i % 2), 600)],
            )
        # Target Test collapses for 5/35 against the second new ball (overs 81-100)
        self.db.execute(
            "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("test-target", "2025-07-01", 2025, "2025", "Test Series", "international", "Test", "male", 6, "Lords",
             "Eng", "Aus", "Aus", "win", hashlib.sha256(b"test-target").hexdigest()),
        )
        self.db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", ("test-target", 1, "Eng", "Aus", 295, 9, 600, 0))
        self.db.executemany(
            "INSERT INTO progression VALUES (?,?,?,?,?,?)",
            [("test-target", 1, 80, 260, 4, 480), ("test-target", 1, 100, 295, 9, 600)],
        )
        meta = ci.load_match_meta(self.db, "test-target")
        findings = ci.detect_test_block_swings(self.db, meta, ci.CriticalRules(min_peers=5))
        self.assertEqual(len(findings), 1)
        calc = findings[0]["calculation"]
        self.assertEqual(calc["block_label"], "second new ball")
        self.assertEqual(calc["mode"], "collapse")
        self.assertEqual(calc["wickets"], 5)
        self.assertGreaterEqual(calc["wickets_vs_par"], 3.0)
        self.assertEqual(calc["peer_count"], 6)

    def test_discrete_return_spell_and_compound_bundle_from_archive(self):
        # Build a valid full T20 JSON doc where:
        # - Team A scores 170/4 (60 in last 5 overs; Star makes 72 off 36)
        # - Team B leads after 15 overs (126/2 vs 110/3)
        # - Bowler Bea bowls spell #1 in overs 1 & 3, then returns for spell #2 in overs 16 & 18
        #   conceding 8 runs and taking 2 wickets; Team B finishes 158/7 (checkpoint reversal + return spell + knock)
        inn1_overs = []
        for idx in range(20):
            # Overs 1-15: 110 runs (7 or 8 per over); Overs 16-20: 60 runs (12 per over)
            if idx < 15:
                per_ball = [1, 1, 2, 1, 1, 1] if idx % 3 else [2, 1, 2, 1, 1, 1]
                batter = "OpenerA"
            else:
                per_ball = [2, 2, 2, 2, 2, 2]
                batter = "Star"
            inn1_overs.append({
                "over": idx,
                "deliveries": [_ball(r, batter=batter, non_striker="PartnerA", bowler="BowlerB1" if idx % 2 else "BowlerB2")
                               for r in per_ball],
            })
        inn2_overs = []
        for idx in range(20):
            over_no = idx + 1
            if over_no in (1, 3):
                bowler = "Bea"
                balls = [_ball(1, batter="OpenerB", non_striker="PartnerB", bowler=bowler) for _ in range(6)]
            elif over_no in (16, 18):
                bowler = "Bea"
                # Return spell: 4 runs + 1 wicket in each over -> 2/8 off 12 balls
                balls = [
                    _ball(0, batter="OpenerB", non_striker="PartnerB", bowler=bowler),
                    _ball(1, batter="OpenerB", non_striker="PartnerB", bowler=bowler),
                    _ball(0, batter="OpenerB", non_striker="PartnerB", bowler=bowler,
                          wickets=[{"player_out": "OpenerB", "kind": "bowled"}]),
                    _ball(1, batter="MidB", non_striker="PartnerB", bowler=bowler),
                    _ball(2, batter="MidB", non_striker="PartnerB", bowler=bowler),
                    _ball(0, batter="MidB", non_striker="PartnerB", bowler=bowler),
                ]
            elif over_no <= 15:
                bowler = "TeammateA"
                # Make Team B reach > 110 by over 15 (9 runs per over for 13 overs + 12 from Bea = 129)
                per_ball = [2, 1, 2, 1, 2, 1]
                balls = [_ball(r, batter="OpenerB", non_striker="PartnerB", bowler=bowler) for r in per_ball]
            else:
                bowler = "TeammateA"
                # Overs 17, 19, 20: 7 runs each -> total 129 + 8 + 21 = 158 (loses by 12, swing = 19 + 12 = 31)
                per_ball = [1, 2, 1, 1, 1, 1]
                balls = [_ball(r, batter="MidB", non_striker="PartnerB", bowler=bowler) for r in per_ball]
            inn2_overs.append({"over": idx, "deliveries": balls})

        doc = {
            "info": {
                "teams": ["Alpha", "Beta"],
                "dates": ["2025-04-10"],
                "season": "2025",
                "venue": "Arena",
                "event": {"name": "League"},
                "gender": "female",
                "team_type": "club",
                "overs": 20,
                "match_type": "T20",
                "balls_per_over": 6,
                "outcome": {"winner": "Alpha"},
                "players": {
                    "Alpha": ["OpenerA", "Star", "PartnerA", "Bea", "TeammateA"],
                    "Beta": ["OpenerB", "PartnerB", "MidB", "BowlerB1", "BowlerB2"],
                },
                "registry": {
                    "people": {
                        name: name.lower()
                        for name in ("OpenerA", "Star", "PartnerA", "Bea", "TeammateA",
                                     "OpenerB", "PartnerB", "MidB", "BowlerB1", "BowlerB2")
                    }
                },
            },
            "innings": [
                {"team": "Alpha", "overs": inn1_overs},
                {"team": "Beta", "overs": inn2_overs, "target": {"runs": 171, "overs": 20}},
            ],
        }
        raw = json.dumps(doc).encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        catalog.insert(self.db, "900001", raw, digest)

        archive_dir = self.root / "landing" / "run-1"
        archive_dir.mkdir(parents=True)
        with ZipFile(archive_dir / "source.zip", "w") as zf:
            zf.writestr("900001.json", raw)

        report = ci.analyze_matches(
            self.root, ["900001"], cutoff=date(2025, 4, 15), rules=ci.CriticalRules(min_peers=5)
        )
        self.assertEqual(report["bundled"], 1)
        bundle = report["bundles"][0]
        self.assertIn("checkpoint_reversal", bundle["topics"])
        self.assertIn("return_spell_impact", bundle["topics"])
        self.assertIn("pitch_relative_knock", bundle["topics"])
        spell_finding = next(f for f in bundle["findings"] if f["topic"] == "return_spell_impact")
        self.assertEqual(spell_finding["calculation"]["spell_number"], 2)
        self.assertEqual(spell_finding["calculation"]["overs"], [16, 18])
        self.assertEqual(spell_finding["calculation"]["wickets"], 2)
        self.assertTrue(bundle["deep_thread"]["eligible"])
        self.assertGreaterEqual(bundle["deep_thread"]["card_count"], 4)
        self.assertTrue(bundle["copy_hygiene"]["ok"])
        md = ci.render_markdown(report)
        self.assertIn("Deep research thread", md)
        self.assertIn("Bea's return spell", md)

    def test_copy_hygiene_blocks_banned_claims(self):
        self.assertEqual(ci.check_copy_hygiene(["Clean descriptive evidence from 20 peers."]), [])
        self.assertEqual(ci.check_copy_hygiene(["Model win probability moved from 56.4% to 1.4%."]), [])
        self.assertTrue(ci.check_copy_hygiene(["This over proved they choked under pressure."]))
        self.assertTrue(ci.check_copy_hygiene(["That boundary caused the victory."]))
        self.assertTrue(ci.check_copy_hygiene(["An all-time world record chase."]))

    def test_daily_integration_and_html_thread(self):
        # Seed 900001 (with archive: competes across match/discovery/critical for one slot)
        # plus rev-2 (recent match with checkpoint_reversal + pitch_relative_knock -> 3-card thread).
        self.test_discrete_return_spell_and_compound_bundle_from_archive()
        _insert_white_ball_match(
            self.db,
            "rev-2",
            "2025-04-12",
            fmt="IT20",
            level="international",
            comp="Bilateral",
            inn1_prog=[(6, 45, 2, 36), (10, 76, 3, 60), (15, 115, 4, 90), (20, 175, 6, 120)],
            inn2_prog=[(6, 52, 1, 36), (10, 88, 1, 60), (15, 130, 2, 90), (20, 155, 8, 120)],
        )
        self.db.executemany(
            "INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                ("rev-2", 1, "Alpha", "Beta", "p1", "Finisher", 1, 62, 30, 0, 0, 0, 0, 0, 0, 0),
                ("rev-2", 1, "Alpha", "Beta", "p2", "Other A", 1, 108, 90, 6, 0, 0, 0, 0, 0, 0),
                ("rev-2", 2, "Beta", "Alpha", "p3", "Other B", 1, 150, 120, 8, 0, 0, 0, 0, 0, 0),
            ],
        )
        day = date(2025, 4, 15)
        with (
            patch.object(insight_store, "india_today", return_value=day),
            patch.object(daily, "india_today", return_value=day),
            patch.object(insight_rank, "india_today", return_value=day),
        ):
            insight_store.refresh(self.root)
            # Without a bilateral allowlist, rev-2 ("Bilateral") is excluded by default policy.
            default_report = daily.daily(self.root, [], day, limit=5)
            self.assertNotIn("rev-2", [p["subject"] for p in default_report["picks"]])
            # With explicit on-demand bilateral activation, both League (900001) and Bilateral (rev-2) qualify.
            report = daily.daily(
                self.root, [], day, limit=5, bilateral_allowlist={"series": ["Bilateral"]}
            )
        counts = report["source_counts"]
        self.assertGreaterEqual(counts["candidates"].get("critical", 0), 2)
        self.assertEqual(sum(counts["candidates"].values()), report["candidates"])
        self.assertEqual(sum(counts["eligible"].values()), report["eligible"])
        # Each match can win at most one slot across match/discovery/critical/bowling.
        subjects = [insight_rank.story_subject(p) for p in report["picks"]]
        self.assertEqual(len(subjects), len(set(subjects)))
        crit = next((p for p in report["picks"] if p["kind"] == "critical"), None)
        self.assertIsNotNone(crit)
        self.assertLessEqual(crit["score"], 75)
        self.assertEqual(crit["score"], sum(crit["points"].values()))
        self.assertEqual(crit["selection_score"], crit["score"] + sum(crit["adjustments"].values()))
        self.assertIn("compound thread", crit["adjustments"])
        html = daily.page(report)
        self.assertIn("Critical score", html)
        self.assertIn("Deep research thread", html)


if __name__ == "__main__":
    unittest.main()
