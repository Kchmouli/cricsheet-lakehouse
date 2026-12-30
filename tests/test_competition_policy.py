"""Tests for competition scope policy, coverage completeness profiling, and accuracy guardrails."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from cricsheet_lakehouse import (
    api,
    catalog,
    daily,
    insight_rank,
    insight_store,
    strategic_editorial,
    strategic_mart,
)
from cricsheet_lakehouse.competition_policy import (
    TIER_BILATERAL,
    TIER_ICC,
    TIER_LEAGUE,
    BilateralAllowlist,
    load_policy,
)
from cricsheet_lakehouse.coverage_guardrails import (
    evaluate_insight,
    filter_achieved_milestones,
    filter_milestones,
)
from cricsheet_lakehouse.coverage_profile import (
    STATUS_COMPLETE,
    STATUS_IN_PROGRESS,
    STATUS_PARTIAL,
    CoverageIndex,
    build_coverage_profiles,
)


def _init_catalog(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(catalog.SCHEMA)
    db.execute("PRAGMA user_version = 9")
    db.execute("INSERT INTO checkpoint VALUES (0, 'test', '[]')")
    db.commit()
    return db


def _make_t20_doc(
    *,
    day: str,
    season: str,
    comp: str,
    level: str = "club",
    gender: str = "male",
    fmt: str = "T20",
    team1: str = "Alpha",
    team2: str = "Beta",
    winner: str = "Alpha",
    match_number: int | None = None,
    stage: str | None = None,
    star_runs: int = 85,
) -> dict:
    """Create a minimal valid Cricsheet JSON match document."""
    event: dict = {"name": comp}
    if match_number is not None:
        event["match_number"] = match_number
    if stage is not None:
        event["stage"] = stage

    def _over(over_no: int, batter: str, partner: str, bowler: str, runs_per_ball: int, wicket: bool = False):
        balls = []
        for idx in range(6):
            d: dict = {
                "batter": batter,
                "non_striker": partner,
                "bowler": bowler,
                "runs": {"batter": runs_per_ball, "extras": 0, "total": runs_per_ball},
            }
            if wicket and idx == 5:
                d["wickets"] = [{"kind": "bowled", "player_out": batter}]
            balls.append(d)
        return {"over": over_no, "deliveries": balls}

    # Build a 20-over first innings where Star scores star_runs (or near it)
    star_overs = min(14, max(1, star_runs // 6))
    inn1_overs = [
        _over(o, "StarA", "PartnerA", "BowlB1", 1 if o < star_overs else 1)
        for o in range(20)
    ]
    # Boost StarA runs in over 0 to reach star_runs cleanly
    extra_needed = max(0, star_runs - 120)
    if star_runs >= 6:
        inn1_overs[0]["deliveries"] = [
            {
                "batter": "StarA",
                "non_striker": "PartnerA",
                "bowler": "BowlB1",
                "runs": {"batter": 4, "extras": 0, "total": 4},
            }
            for _ in range(6)
        ]
        if extra_needed:
            inn1_overs[1]["deliveries"][0]["runs"] = {"batter": 6, "extras": 0, "total": 6}
    inn2_overs = [_over(o, "BatB1", "BatB2", "BowlA1", 1 if o < 15 else 0, wicket=(o == 18)) for o in range(20)]
    inn1_total = sum(d["runs"]["total"] for ov in inn1_overs for d in ov["deliveries"])
    return {
        "meta": {"data_version": "1.1.0", "created": day, "revision": 1},
        "info": {
            "balls_per_over": 6,
            "city": "City",
            "dates": [day],
            "event": event,
            "gender": gender,
            "match_type": fmt,
            "outcome": {"winner": winner, "by": {"runs": 15}},
            "overs": 20,
            "players": {
                team1: ["StarA", "PartnerA", "BowlA1", "A4", "A5", "A6", "A7", "A8", "A9", "A10", "A11"],
                team2: ["BatB1", "BatB2", "BowlB1", "B4", "B5", "B6", "B7", "B8", "B9", "B10", "B11"],
            },
            "registry": {
                "people": {
                    p: p.lower()
                    for p in (
                        "StarA", "PartnerA", "BowlA1", "A4", "A5", "A6", "A7", "A8", "A9", "A10", "A11",
                        "BatB1", "BatB2", "BowlB1", "B4", "B5", "B6", "B7", "B8", "B9", "B10", "B11",
                    )
                }
            },
            "season": season,
            "team_type": level,
            "teams": [team1, team2],
            "toss": {"decision": "bat", "winner": team1},
            "venue": "Main Oval",
        },
        "innings": [
            {"team": team1, "overs": inn1_overs},
            {"team": team2, "overs": inn2_overs, "target": {"overs": 20, "runs": inn1_total + 1}},
        ],
    }


class CompetitionPolicyTests(unittest.TestCase):
    def test_registry_tiers_leagues_icc_and_bilaterals(self):
        policy = load_policy()

        # 1. All club leagues (known and newly added) are always-on
        for comp in (
            "Indian Premier League",
            "Big Bash League",
            "Pakistan Super League",
            "SA20",
            "International League T20",
            "The Hundred Men's Competition",
            "Women's Premier League",
            "Women's Big Bash League",
            "Vitality Blast",
            "Super Smash",
            "Major League Cricket",
            "Brand New Cricsheet Domestic T20",
        ):
            ok, tier, _ = policy.is_allowed(competition=comp, level="club", gender="male", fmt="T20")
            self.assertTrue(ok, comp)
            self.assertEqual(tier, TIER_LEAGUE)

        # 2. Marquee ICC tournaments (all Cricsheet naming variants) are always-on
        for comp, gender, fmt in (
            ("ICC Men's T20 World Cup", "male", "T20"),
            ("ICC World Twenty20", "male", "T20"),
            ("World T20", "male", "T20"),
            ("ICC Women's T20 World Cup", "female", "T20"),
            ("ICC Women's World Twenty20", "female", "T20"),
            ("Women's World T20", "female", "T20"),
            ("ICC Cricket World Cup", "male", "ODI"),
            ("ICC World Cup", "male", "ODI"),
            ("World Cup", "male", "ODI"),
            ("ICC Women's World Cup", "female", "ODI"),
            ("ICC World Test Championship", "male", "Test"),
        ):
            ok, tier, _ = policy.is_allowed(competition=comp, level="international", gender=gender, fmt=fmt)
            self.assertTrue(ok, comp)
            self.assertEqual(tier, TIER_ICC)

        # 3. Qualifiers and bilateral series are NOT always-on (blocked by default)
        for comp, gender, fmt in (
            ("India tour of Australia", "male", "Test"),
            ("England tour of India", "male", "ODI"),
            ("India Women tour of South Africa", "female", "T20"),
            ("ICC Men's Cricket World Cup League 2", "male", "ODI"),
            ("ICC Men's T20 World Cup Qualifier", "male", "T20"),
        ):
            ok, tier, reason = policy.is_allowed(competition=comp, level="international", gender=gender, fmt=fmt)
            self.assertFalse(ok, comp)
            self.assertEqual(tier, TIER_BILATERAL)
            self.assertEqual(reason, "excluded_on_demand_bilateral")

    def test_bilateral_allowlist_by_series_teams_and_window(self):
        base = load_policy()
        # By series name
        p_series = base.with_allowlist({"series": ["India tour of Australia"]})
        self.assertTrue(
            p_series.is_allowed(
                competition="India tour of Australia", level="international", gender="male", fmt="Test"
            )[0]
        )
        self.assertFalse(
            p_series.is_allowed(
                competition="England tour of New Zealand", level="international", gender="male", fmt="Test"
            )[0]
        )

        # By unordered team pair
        p_pair = base.with_allowlist({"team_pairs": [["South Africa", "India"]]})
        ok, tier, reason = p_pair.is_allowed(
            competition="India Women tour of South Africa",
            level="international",
            gender="female",
            fmt="T20",
            team1="India",
            team2="South Africa",
        )
        self.assertTrue(ok)
        self.assertEqual(tier, TIER_BILATERAL)
        self.assertIn("allowlist:team_pair", reason)
        self.assertFalse(
            p_pair.is_allowed(
                competition="Australia tour of England",
                level="international",
                gender="male",
                fmt="ODI",
                team1="Australia",
                team2="England",
            )[0]
        )

        # By date window
        p_win = base.with_allowlist({"date_windows": [{"start": "2026-04-01", "end": "2026-04-30"}]})
        self.assertTrue(
            p_win.is_allowed(
                competition="Any Tour", level="international", gender="male", fmt="ODI", match_date="2026-04-15"
            )[0]
        )
        self.assertFalse(
            p_win.is_allowed(
                competition="Any Tour", level="international", gender="male", fmt="ODI", match_date="2026-05-02"
            )[0]
        )

    def test_coverage_profiler_tags_complete_partial_and_in_progress(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = _init_catalog(root / "analytics.sqlite")
            zip_path = root / "landing" / "run-1" / "source.zip"
            zip_path.parent.mkdir(parents=True)

            docs: dict[str, dict] = {}
            # 1. Complete league: Clean League 2024 (matches 1..4 + Final)
            for idx in range(1, 5):
                docs[f"cl_{idx}"] = _make_t20_doc(
                    day=f"2024-05-0{idx}", season="2024", comp="Clean League", match_number=idx
                )
            docs["cl_final"] = _make_t20_doc(
                day="2024-05-10", season="2024", comp="Clean League", stage="Final"
            )

            # 2. Partial historical league: Gappy League 2023 (matches 1, 8, 9 + Final -> 6 missing numbers!)
            for idx, mnum in ((1, 1), (2, 8), (3, 9)):
                docs[f"gl_{idx}"] = _make_t20_doc(
                    day=f"2023-05-0{idx}", season="2023", comp="Gappy League", match_number=mnum
                )
            docs["gl_final"] = _make_t20_doc(
                day="2023-05-12", season="2023", comp="Gappy League", stage="Final"
            )

            # 3. In-progress league: Live League 2025 (3 recent matches, no Final)
            for idx in range(1, 4):
                docs[f"ll_{idx}"] = _make_t20_doc(
                    day=f"2025-05-0{idx}", season="2025", comp="Live League", match_number=idx
                )

            # 4. ICC Men's ODI World Cup 2023/24 (Afghanistan withholding -> partial_historical)
            docs["wc23_1"] = _make_t20_doc(
                day="2023-11-19", season="2023/24", comp="ICC Cricket World Cup",
                level="international", gender="male", fmt="ODI", stage="Final",
            )
            # 5. ICC World Test Championship (structurally partial -> partial_historical)
            docs["wtc_1"] = _make_t20_doc(
                day="2025-06-11", season="2025", comp="ICC World Test Championship",
                level="international", gender="male", fmt="Test", stage="Final",
            )

            with ZipFile(zip_path, "w") as zf:
                for mid, doc in docs.items():
                    raw = json.dumps(doc).encode("utf-8")
                    zf.writestr(f"{mid}.json", raw)
                    catalog.insert(db, mid, raw, hashlib.sha256(raw).hexdigest())
            db.commit()

            profiles = build_coverage_profiles(db, archives=[zip_path], as_of=date(2025, 5, 10))
            idx = CoverageIndex(profiles)

            p_clean = idx.lookup(competition="Clean League", season="2024", gender="male", level="club", fmt="T20")
            self.assertEqual(p_clean["coverage_status"], STATUS_COMPLETE)
            self.assertTrue(p_clean["continuity_verified"])

            p_gappy = idx.lookup(competition="Gappy League", season="2023", gender="male", level="club", fmt="T20")
            self.assertEqual(p_gappy["coverage_status"], STATUS_PARTIAL)
            self.assertFalse(p_gappy["continuity_verified"])
            self.assertEqual(p_gappy["missing_match_count"], 6)

            p_live = idx.lookup(competition="Live League", season="2025", gender="male", level="club", fmt="T20")
            self.assertEqual(p_live["coverage_status"], STATUS_IN_PROGRESS)
            self.assertFalse(p_live["continuity_verified"])

            p_wc23 = idx.lookup(competition="ICC Cricket World Cup", season="2023/24", gender="male", level="international", fmt="ODI")
            self.assertEqual(p_wc23["coverage_status"], STATUS_PARTIAL)
            self.assertEqual(p_wc23["competition_tier"], TIER_ICC)
            self.assertIn("cricsheet_afghanistan_withholding", p_wc23["known_gaps"])

            # API route /v1/coverage-profiles works read-only on analytics.sqlite
            db.execute("UPDATE checkpoint SET version=1")
            db.commit()
            db.close()
            resp = api.fetch(root / "analytics.sqlite", "/v1/coverage-profiles", {"competition": "Clean League", "season": "2024"})
            self.assertEqual(len(resp["rows"]), 1)
            self.assertEqual(resp["rows"][0]["coverage_status"], STATUS_COMPLETE)

    def test_guardrails_suppress_streaks_and_milestones_but_allow_single_match(self):
        policy = load_policy()
        profiles = [
            {
                "competition": "Partial League",
                "season": "__ALL__",
                "gender": "male",
                "level": "club",
                "format": "T20",
                "balls_per_over": 6,
                "competition_tier": TIER_LEAGUE,
                "first_match_date": "2021-01-01",
                "last_match_date": "2025-05-01",
                "match_count": 40,
                "max_match_number": None,
                "missing_match_count": 12,
                "missing_match_numbers": [],
                "has_final": True,
                "season_state": "partial",
                "coverage_status": STATUS_PARTIAL,
                "continuity_verified": False,
                "known_gaps": ["partial_seasons:2021,2022"],
                "provenance_note": "Partial historical coverage across 5 seasons (missing 12 matches).",
                "as_of_date": "2025-05-10",
            },
            {
                "competition": "Complete League",
                "season": "__ALL__",
                "gender": "male",
                "level": "club",
                "format": "T20",
                "balls_per_over": 6,
                "competition_tier": TIER_LEAGUE,
                "first_match_date": "2023-01-01",
                "last_match_date": "2025-05-01",
                "match_count": 66,
                "max_match_number": None,
                "missing_match_count": 0,
                "missing_match_numbers": [],
                "has_final": True,
                "season_state": "complete",
                "coverage_status": STATUS_COMPLETE,
                "continuity_verified": True,
                "known_gaps": [],
                "provenance_note": "Complete across 3 seasons (66 matches).",
                "as_of_date": "2025-05-10",
            },
        ]
        cov = CoverageIndex(profiles)

        # 1. Unsafe streak / milestone / all-time ranking insights MUST be blocked on Partial League
        for bad_item in (
            {"kind": "critical", "topic": "repeat_pattern", "competition": "Partial League", "level": "club", "gender": "male", "format": "T20", "date": "2025-05-01", "summary": "Team scored above par in 6 consecutive matches."},
            {"kind": "archive", "topic": "drought_comeback", "competition": "Partial League", "level": "club", "gender": "male", "format": "T20", "date": "2025-05-01", "summary": "Fifty after 30-innings drought."},
            {"kind": "milestone", "topic": "milestone", "competition": "Partial League", "level": "club", "gender": "male", "format": "T20", "date": "2025-05-01", "summary": "Player crossed 1,000 runs."},
            {"kind": "critical", "topic": "form_cycle", "competition": "Partial League", "level": "club", "gender": "male", "format": "T20", "date": "2025-05-01", "summary": "Last 10 innings surge."},
            {"kind": "archive", "topic": "all_time_ranking", "competition": "Partial League", "level": "club", "gender": "male", "format": "T20", "date": "2025-05-01", "summary": "All-time league record."},
        ):
            ok, res, reason = evaluate_insight(bad_item, policy=policy, coverage_index=cov, catalog_lag_days=1)
            self.assertFalse(ok, f"Expected suppression for {bad_item['topic']}")
            self.assertIsNone(res)
            self.assertIn("partial_historical", reason)

        # 2. Safe single-match & in-match tactical insights MUST PASS on Partial League with full provenance
        for good_item in (
            {"kind": "match", "topic": "wicketless_control", "competition": "Partial League", "level": "club", "gender": "male", "format": "T20", "date": "2025-05-01", "summary": "Bowler conceded 12 in 24 balls vs 8.50 by the rest of the attack."},
            {"kind": "critical", "topic": "turning_point_wpa", "competition": "Partial League", "level": "club", "gender": "male", "format": "T20", "date": "2025-05-01", "summary": "Over 19 swung win probability by 41 points."},
            {"kind": "critical", "topic": "return_spell_impact", "competition": "Partial League", "level": "club", "gender": "male", "format": "T20", "date": "2025-05-01", "summary": "Return spell took 2/9 in overs 17 and 19."},
        ):
            ok, res, reason = evaluate_insight(good_item, policy=policy, coverage_index=cov, catalog_lag_days=1)
            self.assertTrue(ok, f"Expected pass for {good_item['topic']}: {reason}")
            self.assertEqual(res["coverage"]["coverage_status"], STATUS_PARTIAL)
            self.assertEqual(res["coverage"]["competition_tier"], TIER_LEAGUE)
            self.assertEqual(res["coverage"]["sample_size"], 40)
            self.assertEqual(res["coverage"]["date_range"], {"first": "2021-01-01", "last": "2025-05-01"})

        # 3. Single-match feat with unqualified "highest ever" / "all-time" on Partial League gets downgraded & re-scoped
        record_item = {
            "kind": "archive",
            "topic": "individual_score",
            "is_record": True,
            "competition": "Partial League",
            "level": "club",
            "gender": "male",
            "format": "T20",
            "date": "2025-05-01",
            "headline": "StarA hit 154*, the highest ever score in Partial League history",
            "summary": "All-time league record 154* off 64 balls.",
        }
        ok, res, _ = evaluate_insight(record_item, policy=policy, coverage_index=cov, catalog_lag_days=1)
        self.assertTrue(ok)
        self.assertFalse(res["is_record"])
        self.assertTrue(res["coverage"]["qualification_applied"])
        self.assertIn("recorded Cricsheet", res["headline"])
        self.assertNotIn("highest ever", res["headline"].lower())
        self.assertIn("recorded Cricsheet", res["summary"])

        # 4. Upcoming & achieved milestones blocked on Partial League, allowed on Complete League
        raw_ms = {
            "milestones": [
                {"player": "P1", "competition": "Partial League", "level": "club", "gender": "male", "format": "T20"},
                {"player": "P2", "competition": "Complete League", "level": "club", "gender": "male", "format": "T20"},
            ],
            "all_rounder_milestones": [],
            "record_watch": [],
        }
        kept_ms, supp_ms = filter_milestones(raw_ms, policy=policy, coverage_index=cov, catalog_lag_days=0)
        self.assertEqual([m["player"] for m in kept_ms["milestones"]], ["P2"])
        self.assertEqual(len(supp_ms), 1)
        self.assertIn("partial_historical", supp_ms[0]["reason"])

        kept_ach, supp_ach = filter_achieved_milestones(
            [
                {"player": "P1", "competition": "Partial League", "level": "club", "gender": "male", "format": "T20", "date": "2025-05-01"},
                {"player": "P2", "competition": "Complete League", "level": "club", "gender": "male", "format": "T20", "date": "2025-05-01"},
            ],
            policy=policy,
            coverage_index=cov,
        )
        self.assertEqual([a["player"] for a in kept_ach], ["P2"])
        self.assertEqual(len(supp_ach), 1)

        # 5. Strategic editorial brief carries coverage qualification on partial data
        brief = strategic_editorial.brief_from_hypothesis(
            {
                "category": "Historical evolution",
                "verdict": "Strong supported association",
                "research_question": "Did scoring rise?",
                "short_answer": "Highest ever scoring rate in Partial League history.",
                "competition": "Partial League",
                "subject": "Partial League scoring",
                "metrics": {},
                "comparison_groups": ["Early vs Recent"],
                "qualifying_population": "40 matches",
                "sample_check": {"status": "sufficient", "n": 40, "minimum_required": 20},
                "evidence": {"source_match_ids": []},
                "competing_explanations": ["Venue shift"],
                "suggested_visual": "Line chart",
            },
            coverage_profile=profiles[0],
        )
        self.assertEqual(brief["coverage"]["coverage_status"], STATUS_PARTIAL)
        self.assertTrue(brief["coverage"]["qualification_applied"])
        self.assertIn("recorded Cricsheet", brief["short_answer"])

    def test_end_to_end_daily_excludes_bilaterals_and_mart_builds_always_on(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = _init_catalog(root / "analytics.sqlite")
            zip_path = root / "landing" / "run-1" / "source.zip"
            zip_path.parent.mkdir(parents=True)

            docs = {
                "club_1": _make_t20_doc(
                    day="2025-05-01", season="2025", comp="Club Premier League",
                    level="club", team1="Red", team2="Blue", winner="Red", match_number=1, stage="Final", star_runs=110,
                ),
                "bilat_1": _make_t20_doc(
                    day="2025-05-02", season="2025", comp="India tour of England",
                    level="international", team1="India", team2="England", winner="India", match_number=1, star_runs=115,
                ),
                "icc_1": _make_t20_doc(
                    day="2025-05-03", season="2025", comp="ICC Women's T20 World Cup",
                    level="international", gender="female", fmt="T20",
                    team1="Australia", team2="India", winner="Australia", match_number=1, stage="Final", star_runs=105,
                ),
            }
            with ZipFile(zip_path, "w") as zf:
                for mid, doc in docs.items():
                    raw = json.dumps(doc).encode("utf-8")
                    zf.writestr(f"{mid}.json", raw)
                    catalog.insert(db, mid, raw, hashlib.sha256(raw).hexdigest())
            db.execute("UPDATE checkpoint SET version=1")
            db.commit()
            db.close()

            day = date(2025, 5, 5)
            with (
                patch.object(insight_store, "india_today", return_value=day),
                patch.object(daily, "india_today", return_value=day),
                patch.object(insight_rank, "india_today", return_value=day),
            ):
                insight_store.refresh(root)

                # Default shortlist: club + ICC tournament allowed, bilateral excluded!
                default_res = insight_rank.shortlist(root, limit=5)
                default_subjects = {p["subject"] for p in default_res["picks"]}
                self.assertIn("club_1", default_subjects)
                self.assertIn("icc_1", default_subjects)
                self.assertNotIn("bilat_1", default_subjects)
                self.assertGreater(default_res["coverage_suppressions"]["total"], 0)
                for p in default_res["picks"]:
                    self.assertIn("coverage", p)
                    self.assertIn("coverage_status", p["coverage"])

                # With explicit bilateral allowlist (by team pair): bilateral match is now included!
                allowed_res = insight_rank.shortlist(
                    root, limit=5, bilateral_allowlist={"team_pairs": [["England", "India"]]}
                )
                allowed_subjects = {p["subject"] for p in allowed_res["picks"]}
                self.assertIn("bilat_1", allowed_subjects)
                bilat_pick = next(p for p in allowed_res["picks"] if p["subject"] == "bilat_1")
                self.assertEqual(bilat_pick["coverage"]["competition_tier"], TIER_BILATERAL)
                self.assertIn("allowlist:team_pair", bilat_pick["coverage"]["activation_reason"])

                # Daily page renders transparent Coverage provenance
                daily_res = daily.daily(root, [], day, limit=5, archives=[zip_path])
                html = daily.page(daily_res)
                self.assertIn("Coverage:", html)

            # Strategic mart with competitions="always_on" loads club + ICC, excludes bilateral, persists coverage_profiles
            mart_out = root / "strategic" / "mart.sqlite"
            mart_res = strategic_mart.build_mart(root, mart_out, competitions="always_on", archives=[zip_path])
            self.assertEqual(set(mart_res["competitions"]), {"Club Premier League", "ICC Women's T20 World Cup"})
            self.assertGreater(mart_res["table_counts"]["coverage_profiles"], 0)

            with closing(sqlite3.connect(mart_out)) as mdb:
                rows = mdb.execute("SELECT competition, competition_tier, coverage_status FROM coverage_profiles WHERE season='__ALL__'").fetchall()
                by_c = {r[0]: (r[1], r[2]) for r in rows}
                self.assertEqual(by_c["Club Premier League"][0], TIER_LEAGUE)
                self.assertEqual(by_c["ICC Women's T20 World Cup"][0], TIER_ICC)
                self.assertEqual(by_c["India tour of England"][0], TIER_BILATERAL)

    @unittest.skipUnless(
        os.environ.get("CRICKET_RESEARCH_ROOT"),
        "Set CRICKET_RESEARCH_ROOT=data to verify live 23,660-match catalog coverage profiles",
    )
    def test_live_catalog_policy_and_coverage_profiles(self):
        root = Path(os.environ["CRICKET_RESEARCH_ROOT"])
        policy = load_policy(root)
        with closing(sqlite3.connect((root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as db:
            profiles = build_coverage_profiles(db, policy=policy)
        idx = CoverageIndex(profiles)
        summary = idx.summary()
        self.assertGreaterEqual(summary["by_tier_status"][TIER_LEAGUE].get(STATUS_COMPLETE, 0), 1)
        self.assertGreaterEqual(summary["by_tier_status"][TIER_ICC].get(STATUS_PARTIAL, 0), 1)

        # IPL 2026 & WPL 2025/26 complete; BBL 2026/27 in_progress_incomplete; WBBL 2015/16 partial_historical
        ipl26 = idx.lookup(competition="Indian Premier League", season="2026", gender="male", level="club", fmt="T20")
        self.assertEqual(ipl26["coverage_status"], STATUS_COMPLETE)
        self.assertTrue(ipl26["continuity_verified"])

        wpl26 = idx.lookup(competition="Women's Premier League", season="2025/26", gender="female", level="club", fmt="T20")
        self.assertEqual(wpl26["coverage_status"], STATUS_COMPLETE)

        bbl27 = idx.lookup(competition="Big Bash League", season="2026/27", gender="male", level="club", fmt="T20")
        self.assertEqual(bbl27["coverage_status"], STATUS_IN_PROGRESS)
        self.assertFalse(bbl27["continuity_verified"])

        wbbl16 = idx.lookup(competition="Women's Big Bash League", season="2015/16", gender="female", level="club", fmt="T20")
        self.assertEqual(wbbl16["coverage_status"], STATUS_PARTIAL)

        wc23 = idx.lookup(competition="ICC Cricket World Cup", season="2023/24", gender="male", level="international", fmt="ODI")
        self.assertEqual(wc23["coverage_status"], STATUS_PARTIAL)
        self.assertEqual(wc23["competition_tier"], TIER_ICC)

        wtc = idx.lookup(competition="ICC World Test Championship", season="__ALL__", gender="male", level="international", fmt="Test")
        self.assertEqual(wtc["coverage_status"], STATUS_PARTIAL)
        self.assertEqual(wtc["competition_tier"], TIER_ICC)


if __name__ == "__main__":
    unittest.main()
