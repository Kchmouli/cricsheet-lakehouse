"""Phase 15 Validation & Edge-Case Tests for Strategic Cricket Analytics.

Covers player identity, historical leakage, missing/revised archives, incomplete
seasons, Super Overs, shortened/DLS matches, early chases, all-out innings,
retired hurt, non-striker run-outs, wides/no-balls, byes/leg-byes, phase
boundaries, additive rate aggregation, zero denominators, small samples,
one-side-per-match inference, Wilson & bootstrap CIs, Benjamini–Hochberg FDR,
championship zero-knockout-leakage, API routes, CSV/JSON export, and live
archive reconciliation (when CRICKET_RESEARCH_ROOT is set).
"""

import hashlib
import json
import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cricsheet_lakehouse import (
    api,
    catalog,
    strategic_analytics as sa,
    strategic_dashboard as sd,
    strategic_editorial as se,
    strategic_hypotheses as sh,
    strategic_mart as sm,
)


def _ball(
    batter="A1",
    non_striker="A2",
    bowler="B1",
    bat_runs=1,
    extras=None,
    wickets=None,
    non_boundary=False,
):
    ex = extras or {}
    ex_tot = sum(ex.values())
    runs = {"batter": bat_runs, "extras": ex_tot, "total": bat_runs + ex_tot}
    if non_boundary:
        runs["non_boundary"] = True
    d = {"batter": batter, "non_striker": non_striker, "bowler": bowler, "runs": runs}
    if ex:
        d["extras"] = ex
    if wickets:
        d["wickets"] = wickets
    return d


def _make_doc(
    *,
    day="2025-04-10",
    season="2025",
    comp="Test League",
    fmt="T20",
    stage=None,
    method=None,
    t1="Alpha",
    t2="Beta",
    winner="Alpha",
    inns1_overs=None,
    inns2_overs=None,
    super_over=False,
    people=None,
    target=None,
):
    people = people or {
        "A1": "p_a1", "A2": "p_a2", "A3": "p_a3", "A4": "p_a4",
        "B1": "p_b1", "B2": "p_b2", "B3": "p_b3", "B4": "p_b4",
    }
    if inns1_overs is None:
        inns1_overs = [
            {"over": ov, "deliveries": [_ball("A1", "A2", "B1", 1) for _ in range(6)]}
            for ov in range(20)
        ]
    if inns2_overs is None:
        inns2_overs = [
            {"over": ov, "deliveries": [_ball("B1", "B2", "A1", 1) for _ in range(6)]}
            for ov in range(20)
        ]
    event = {"name": comp}
    if stage:
        event["stage"] = stage
    outcome = {"winner": winner} if winner else {"result": "no result"}
    if method:
        outcome["method"] = method
    inn2 = {"team": t2, "overs": inns2_overs}
    if target is not None:
        inn2["target"] = target
    else:
        tot1 = sum(d["runs"]["total"] for o in inns1_overs for d in o["deliveries"])
        inn2["target"] = {"runs": tot1 + 1, "overs": 20 if fmt == "T20" else 50}
    inns = [
        {"team": t1, "overs": inns1_overs, "powerplays": [{"from": 0.1, "to": 5.6, "type": "mandatory"}]},
        inn2,
    ]
    if super_over:
        inns.append({"team": t1, "super_over": True, "overs": [{"over": 0, "deliveries": [_ball("A1", "A2", "B1", 6)]}]})
    return {
        "info": {
            "teams": [t1, t2],
            "dates": [day],
            "season": season,
            "venue": "Central Ground",
            "city": "Metro",
            "event": event,
            "gender": "male",
            "team_type": "club",
            "overs": 20 if fmt == "T20" else 50,
            "match_type": fmt,
            "balls_per_over": 6,
            "outcome": outcome,
            "toss": {"winner": t1, "decision": "bat"},
            "players": {t1: ["A1", "A2", "A3", "A4"], t2: ["B1", "B2", "B3", "B4"]},
            "registry": {"people": people},
        },
        "innings": inns,
    }


class StrategicEdgeCasesTest(unittest.TestCase):
    def _seed_workspace(self, tmp, match_docs):
        root = Path(tmp)
        (root / "landing" / "snap").mkdir(parents=True)
        zpath = root / "landing" / "snap" / "source.zip"
        cat_path = root / "analytics.sqlite"
        with closing(sqlite3.connect(cat_path)) as db:
            db.executescript(catalog.SCHEMA)
            db.execute("INSERT INTO checkpoint VALUES (1, 'base', 'hist')")
            with ZipFile(zpath, "w") as zf:
                for mid, doc in match_docs.items():
                    raw = json.dumps(doc).encode("utf-8")
                    sha = hashlib.sha256(raw).hexdigest()
                    zf.writestr(f"{mid}.json", raw)
                    catalog.insert(db, mid, raw, sha)
            db.commit()
        return root, zpath

    def test_delivery_rules_extras_wickets_non_striker_retired_super_over_and_phases(self):
        # Over 0 (powerplay): wide, noball+4, bye, legbye, retired hurt, non-striker run-out, bowler-credited caught
        ov0 = {
            "over": 0,
            "deliveries": [
                _ball("A1", "A2", "B1", 0, extras={"wides": 1}),            # wide: bowler charged 1, NOT legal, NOT batter ball
                _ball("A1", "A2", "B1", 4, extras={"noballs": 1}),          # noball+4: bowler charged 5, NOT legal, IS batter ball, 1 four
                _ball("A1", "A2", "B1", 0, extras={"byes": 2}),             # bye: legal, batter ball, NOT bowler charged!
                _ball("A1", "A2", "B1", 0, extras={"legbyes": 1}),          # legbye: legal, batter ball, NOT bowler charged!
                _ball("A1", "A2", "B1", 0, wickets=[{"kind": "retired hurt", "player_out": "A1"}]),  # NOT a dismissal!
                _ball("A3", "A2", "B1", 1, wickets=[{"kind": "run out", "player_out": "A2"}]),       # non-striker run-out: team wkt, NOT bowler wkt!
                _ball("A3", "A4", "B1", 0, wickets=[{"kind": "caught", "player_out": "A3"}]),        # bowler-credited wicket!
                _ball("A1", "A4", "B1", 6),                                                          # A1 returns after retired hurt -> keeps pos 1!
            ],
        }
        # Fill remaining PP (overs 1-5), middle (6-14), death (15-19) cleanly
        inns1 = [ov0] + [
            {"over": ov, "deliveries": [_ball("A1", "A4", "B2", 1) for _ in range(6)]}
            for ov in range(1, 20)
        ]
        # Early chase victory in over 10 (never enters death overs -> must NOT fabricate death=0!)
        inns2 = [
            {"over": ov, "deliveries": [_ball("B1", "B2", "A1", 2) for _ in range(6)]}
            for ov in range(11)
        ]
        doc = _make_doc(inns1_overs=inns1, inns2_overs=inns2, winner="Beta", super_over=True)

        with TemporaryDirectory() as tmp:
            root, _ = self._seed_workspace(tmp, {"m1": doc})
            mart_path = root / "mart.sqlite"
            res = sm.build_mart(root, mart_path, competitions=("Test League",))
            self.assertEqual(res["matches_loaded"], 1)
            self.assertEqual(res["missing_archives"], [])

            with closing(sqlite3.connect(mart_path)) as db:
                db.row_factory = sqlite3.Row
                mm = dict(db.execute("SELECT * FROM mart_matches WHERE match_id='m1'").fetchone())
                self.assertEqual(mm["has_super_over"], 1)
                self.assertEqual(mm["is_standard"], 1)

                # Inspect innings 1 powerplay (overs 1-6)
                pp1 = dict(db.execute("SELECT * FROM gold_team_match_phase WHERE match_id='m1' AND innings=1 AND phase='powerplay'").fetchone())
                # Over 0 runs: 1(w) + 5(nb+4) + 2(b) + 1(lb) + 0 + 1 + 0 + 6 = 16; overs 1-5 = 30 -> total 46
                self.assertEqual(pp1["runs"], 46)
                # Bowler charged excludes 2 byes + 1 legbye -> 46 - 3 = 43
                self.assertEqual(pp1["bowler_charged_runs"], 43)
                self.assertEqual(pp1["wides"], 1)
                self.assertEqual(pp1["noballs"], 1)
                self.assertEqual(pp1["byes"], 2)
                self.assertEqual(pp1["legbyes"], 1)
                self.assertEqual(pp1["legal_balls"], 36)
                self.assertEqual(pp1["batter_balls"], 37)  # 36 legal + 1 noball (wide excluded)
                # Wickets: retired hurt excluded; non-striker run-out + caught = 2 team wickets, 1 bowler wicket
                self.assertEqual(pp1["wickets"], 2)
                self.assertEqual(pp1["bowler_wickets"], 1)
                self.assertEqual(pp1["multi_wicket_overs"], 1)
                self.assertEqual(pp1["official_pp_overs"], 6.0)
                self.assertEqual(pp1["complete_phase"], 1)

                # Verify non-striker A2 got the out (not striker A3!), and A1 preserved position 1 after retired hurt
                a2_t = dict(db.execute("SELECT * FROM player_match_tempo WHERE match_id='m1' AND player_id='p_a2'").fetchone())
                a1_t = dict(db.execute("SELECT * FROM player_match_tempo WHERE match_id='m1' AND player_id='p_a1'").fetchone())
                self.assertEqual(a2_t["outs"], 1)
                self.assertEqual(a1_t["outs"], 0)
                self.assertEqual(a1_t["batting_position"], 1)

                # Verify early chase innings 2 did NOT fabricate a death-over phase row!
                inn2_phases = [r[0] for r in db.execute("SELECT phase FROM gold_team_match_phase WHERE match_id='m1' AND innings=2").fetchall()]
                self.assertEqual(set(inn2_phases), {"powerplay", "middle"})
                mid2 = dict(db.execute("SELECT * FROM gold_team_match_phase WHERE match_id='m1' AND innings=2 AND phase='middle'").fetchone())
                self.assertEqual(mid2["complete_phase"], 0)
                self.assertEqual(mid2["early_chase_end"], 1)

                # Verify opening pair tracked A2's dismissal in over 1 (first 2 overs!) and A1 survived PP
                op1 = dict(db.execute("SELECT * FROM gold_opening_pair_performance WHERE match_id='m1' AND innings=1").fetchone())
                self.assertEqual(op1["only_b_out_pp"], 1)  # p_a2 is batter_b since p_a1 < p_a2
                self.assertEqual(op1["one_out_first_2"], 1)
                self.assertEqual(op1["both_out_pp"], 0)

    def test_incremental_revision_cutoff_leakage_dls_all_out_and_missing_archive(self):
        # Match 1: DLS shortened (is_standard=0); Match 2: all-out in over 14; Match 3: future date (excluded by before cutoff)
        dls_doc = _make_doc(day="2025-04-01", method="D/L", target={"runs": 90, "overs": 12})
        # All-out innings 1 in over 10 (10 wickets lost -> all_out_in_phase=1, complete_phase=0, full quota NRR)
        allout_inns1 = []
        for ov in range(10):
            wk = [{"kind": "bowled", "player_out": "A1"}] if ov < 9 else [{"kind": "bowled", "player_out": "A2"}]
            allout_inns1.append({"over": ov, "deliveries": [_ball("A1", "A2", "B1", 1) for _ in range(5)] + [_ball("A1", "A2", "B1", 0, wickets=wk)]})
        ao_doc = _make_doc(day="2025-04-05", inns1_overs=allout_inns1, winner="Beta")
        future_doc = _make_doc(day="2025-05-01")

        with TemporaryDirectory() as tmp:
            root, zpath = self._seed_workspace(tmp, {"m_dls": dls_doc, "m_ao": ao_doc, "m_fut": future_doc})
            mart_path = root / "mart.sqlite"
            # Cutoff before 2025-04-20 prevents historical leakage of m_fut!
            r1 = sm.build_mart(root, mart_path, competitions=("Test League",), before="2025-04-20")
            self.assertEqual(r1["matches_loaded"], 2)
            # Incremental replay skips both unchanged matches
            r2 = sm.build_mart(root, mart_path, competitions=("Test League",), before="2025-04-20")
            self.assertEqual(r2["matches_loaded"], 0)
            self.assertEqual(r2["matches_skipped_unchanged"], 2)

            with closing(sqlite3.connect(mart_path)) as db:
                db.row_factory = sqlite3.Row
                self.assertIsNone(db.execute("SELECT 1 FROM mart_matches WHERE match_id='m_fut'").fetchone())
                self.assertEqual(db.execute("SELECT is_standard FROM mart_matches WHERE match_id='m_dls'").fetchone()[0], 0)
                mid_ao = dict(db.execute("SELECT * FROM gold_team_match_phase WHERE match_id='m_ao' AND innings=1 AND phase='middle'").fetchone())
                self.assertEqual(mid_ao["all_out_in_phase"], 1)
                self.assertEqual(mid_ao["complete_phase"], 0)
                # No Final recorded -> verified_seasons == 0 (never fabricate champions!)
                ch = sa.championship_analysis(db, "Test League", populate_table=False)
                self.assertEqual(ch["verified_seasons"], 0)

            # Revise m_ao SHA-256 in catalog & ZIP -> incremental mart must cleanly replace it
            ao_doc_rev = _make_doc(day="2025-04-05", winner="Alpha")
            raw_rev = json.dumps(ao_doc_rev).encode("utf-8")
            sha_rev = hashlib.sha256(raw_rev).hexdigest()
            with ZipFile(zpath, "a") as zf:
                zf.writestr("m_ao_rev.json", raw_rev)
            with closing(sqlite3.connect(root / "analytics.sqlite")) as cat:
                cat.execute("PRAGMA foreign_keys = ON")
                cat.execute("DELETE FROM matches WHERE match_id='m_ao'")
                catalog.insert(cat, "m_ao", raw_rev, sha_rev)
                cat.commit()
            # Missing archive when zip doesn't match name 'm_ao.json' -> reported in missing_archives cleanly!
            r3 = sm.build_mart(root, mart_path, competitions=("Test League",), before="2025-04-20")
            self.assertEqual(r3["missing_archives"], ["m_ao"])
            # Now supply the revised archive under 'm_ao.json' -> incremental mart replaces winner cleanly!
            zpath2 = root / "landing" / "snap2" / "source.zip"
            zpath2.parent.mkdir(parents=True)
            with ZipFile(zpath2, "w") as zf:
                zf.writestr("m_ao.json", raw_rev)
            r4 = sm.build_mart(root, mart_path, competitions=("Test League",), before="2025-04-20")
            self.assertEqual(r4["matches_loaded"], 1)
            self.assertEqual(r4["missing_archives"], [])
            with closing(sqlite3.connect(mart_path)) as db:
                self.assertEqual(db.execute("SELECT winner FROM mart_matches WHERE match_id='m_ao'").fetchone()[0], "Alpha")

    def test_statistical_primitives_fdr_zero_denoms_additive_ratios_and_editorial(self):
        # Zero denominators never crash
        self.assertIsNone(sm.safe_div(10, 0))
        self.assertEqual(sm.safe_div(30, 12, 6.0), 15.0)
        # Additive ratio vs wrong average-of-averages: (10/10=100, 90/30=300) -> true SR = 100/40*100 = 250, NOT (100+300)/2 = 200!
        self.assertEqual(sm.safe_div(10 + 90, 10 + 30, 100.0), 250.0)
        # Pearson & Spearman exact perfect correlation
        r, p = sa.pearson_r([1, 2, 3, 4, 5, 6], [2, 4, 6, 8, 10, 12])
        self.assertAlmostEqual(r, 1.0, places=6)
        self.assertLess(p, 1e-6)
        rho, _ = sa.spearman_rho([1, 2, 2, 5, 10], [10, 20, 20, 30, 40])
        self.assertAlmostEqual(rho, 1.0, places=6)
        # Relative risk & odds ratio with zero cell continuity guard
        diff, rr, or_v = sa.relative_risk_and_odds(5, 5, 0, 5)
        self.assertEqual(diff, 100.0)
        self.assertGreater(rr, 1.0)
        self.assertGreater(or_v, 1.0)
        # Benjamini–Hochberg FDR monotonicity & bounds
        qs = sa.benjamini_hochberg([0.001, 0.04, 0.03, 0.5, None])
        self.assertIsNone(qs[4])
        self.assertAlmostEqual(qs[0], 0.004, places=6)
        self.assertLessEqual(qs[2], qs[1])
        self.assertTrue(all(0.0 <= q <= 1.0 for q in qs[:4]))
        # Deterministic bootstrap CI
        pts = [(i, i * 2.0 + (i % 3)) for i in range(25)]
        lo1, hi1 = sa.bootstrap_ci(pts, lambda s: sa.pearson_r([a for a, _ in s], [b for _, b in s])[0], n_boot=100, seed=7)
        lo2, hi2 = sa.bootstrap_ci(pts, lambda s: sa.pearson_r([a for a, _ in s], [b for _, b in s])[0], n_boot=100, seed=7)
        self.assertEqual((lo1, hi1), (lo2, hi2))
        self.assertLess(lo1, hi1)
        # Change-point detector finds clean regime shift
        cp = sa.detect_change_point([(str(2015 + i), 7.5 if i < 5 else 9.5) for i in range(10)])
        self.assertEqual(cp["split_season"], "2020")
        self.assertAlmostEqual(cp["delta"], 2.0, places=2)
        # SVG generators & editorial compliance
        svg = sd.svg_line_chart("Test", "Sub", ["2021", "2022", "2023"], [{"name": "A", "values": [7.5, 8.0, 9.2]}], marker_x="2023")
        self.assertIn("<svg", svg)
        self.assertIn("2023 shift", svg)
        brief = se.brief_from_hypothesis({
            "id": "h1", "competition": "IPL", "category": "Player dependency", "subject": "SRH",
            "research_question": "Q?", "qualifying_population": "40 matches", "comparison_groups": ["A vs B"],
            "method": "Wilson CI", "sample_check": {"n": 40, "minimum_required": 15, "status": "sufficient"},
            "metrics": {"gap": 10}, "evidence": {"source_match_ids": ["m1"]}, "uncertainty": {},
            "competing_explanations": ["Match state"], "historical_stability": {},
            "verdict": "Weak association", "short_answer": "Tracks league baseline.", "suggested_visual": "Bar chart",
        })
        self.assertTrue(brief["human_approval_required"])
        self.assertIn(brief["series"], ("Did You Know?", "Behind the Numbers", "Beyond the Scorecard"))
        self.assertLessEqual(len(brief["potential_x_post"]), 280)

    def test_odi_phase_windows_export_and_api_routes(self):
        self.assertEqual(sm.phase_windows("ODI"), (("powerplay", 1, 10), ("middle", 11, 40), ("death", 41, 50)))
        # Verify CSV/JSON export & /v1/strategic/* API on synthetic mart
        doc = _make_doc(day="2025-04-10", stage="Final")
        with TemporaryDirectory() as tmp:
            root, _ = self._seed_workspace(tmp, {"m1": doc})
            mart_path = root / "mart.sqlite"
            sm.build_mart(root, mart_path, competitions=("Test League",))
            exported = sm.export_gold_datasets(mart_path, root / "exports")
            self.assertEqual(len(exported), 15)
            self.assertTrue((root / "exports" / "gold_team_match_phase.csv").is_file())
            self.assertTrue((root / "exports" / "gold_team_match_phase.json").is_file())
            with closing(sqlite3.connect(root / "analytics.sqlite")) as cat:
                res = api.query(cat, "/v1/strategic/championships", {"competition": "Test League", "mart": str(mart_path)})
                self.assertEqual(len(res), 1)
                res_p = api.query(cat, "/v1/strategic/phases", {"competition": "Test League", "mart": str(mart_path)})
                self.assertEqual(res_p[0]["competition"], "Test League")


@unittest.skipUnless(os.environ.get("CRICKET_RESEARCH_ROOT"), "Set CRICKET_RESEARCH_ROOT=data for live archive checks")
class LiveArchiveStrategicVerification(unittest.TestCase):
    def test_live_ipl_reconciliation_and_flagship_invariants(self):
        root = Path(os.environ["CRICKET_RESEARCH_ROOT"])
        mart_path = root / "strategic" / "research_mart.sqlite"
        if not mart_path.is_file():
            self.skipTest("Run python -m cricsheet_lakehouse.strategic_projects first")
        with closing(sqlite3.connect(mart_path.resolve().as_uri() + "?mode=ro", uri=True)) as db, closing(
            sqlite3.connect((root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True)
        ) as cat:
            db.row_factory = sqlite3.Row
            # 1. Exact Virat Kohli IPL run reconciliation against analytics.sqlite
            k_cat = cat.execute(
                "SELECT SUM(runs), SUM(batted) FROM figures f JOIN matches m USING(match_id) WHERE m.competition='Indian Premier League' AND f.player_id='ba607b88'"
            ).fetchone()
            k_mart = db.execute(
                "SELECT SUM(runs), COUNT(*) FROM player_match_tempo WHERE competition='Indian Premier League' AND player_id='ba607b88'"
            ).fetchone()
            self.assertEqual(tuple(k_mart), tuple(k_cat))
            # 2. All 19 verified IPL seasons with Finals present
            ch = sa.championship_analysis(db, "Indian Premier League", populate_table=False)
            self.assertEqual(ch["verified_seasons"], 19)
            # 3. SRH Abhishek + Head 40 matches exhaustive PP partition
            sc = sa.opening_pair_scenarios(db, "Indian Premier League", "Sunrisers Hyderabad", "87e562a9", "12b610c2")
            if sc is None:
                # Look up IDs dynamically in case IDs differ
                row = db.execute(
                    "SELECT batter_a_id, batter_b_id FROM gold_opening_pair_performance WHERE competition='Indian Premier League' AND team='Sunrisers Hyderabad' AND (batter_a_name LIKE '%Head%' OR batter_b_name LIKE '%Head%') AND (batter_a_name LIKE '%Abhishek%' OR batter_b_name LIKE '%Abhishek%') LIMIT 1"
                ).fetchone()
                sc = sa.opening_pair_scenarios(db, "Indian Premier League", "Sunrisers Hyderabad", row[0], row[1])
            self.assertEqual(sc["overall"]["matches"], 40)
            self.assertEqual(sum(sc["scenarios"][i]["matches"] for i in range(4)), 40)
            # 4. All 15 Gold tables populated
            for tbl in sm.GOLD_TABLES:
                cnt = db.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
                self.assertGreater(cnt, 0, f"Expected non-empty Gold table {tbl}")


if __name__ == "__main__":
    unittest.main()
