"""Reusable, incremental Strategic Research Mart (15 logical Gold tables).

Reads verified Cricsheet match archives (pinned by analytics.sqlite SHA-256)
without modifying analytics.sqlite Schema 9. Stores additive numerators and
denominators so ratios are always computed from aggregated sums, never averages
of averages. Format-aware and competition-agnostic (IPL, BBL, WPL, IT20, ODI).
"""

import argparse
import csv
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from .benchmarks import CREDIT
from .descriptive_analytics import classify_stage, reconstruct_batting_order
from .discover import sources
from .eligibility import canonical_format, canonical_venue, franchise_names
from .wickets import NOT_OUT

MART_SCHEMA_VERSION = 1

# Analytical phase windows by canonical format (1-indexed inclusive over bounds).
# Official field restrictions (e.g., BBL Power Surge, ODI 2012-2015 batting powerplay)
# are recorded separately from Cricsheet's inn["powerplays"] metadata.
PHASE_WINDOWS = {
    "T20": (("powerplay", 1, 6), ("middle", 7, 15), ("death", 16, 20)),
    "IT20": (("powerplay", 1, 6), ("middle", 7, 15), ("death", 16, 20)),
    "ODI": (("powerplay", 1, 10), ("middle", 11, 40), ("death", 41, 50)),
    "ODM": (("powerplay", 1, 10), ("middle", 11, 40), ("death", 41, 50)),
}

GOLD_TABLES = (
    "gold_team_match_phase",
    "gold_team_season_phase",
    "gold_player_match_phase",
    "gold_player_season_phase",
    "gold_team_match_outcome",
    "gold_team_season_performance",
    "gold_opening_pair_performance",
    "gold_batting_partnerships",
    "gold_player_dependency",
    "gold_player_evolution",
    "gold_phase_differential",
    "gold_scenario_outcomes",
    "gold_team_identity",
    "gold_metric_relationships",
    "gold_championship_characteristics",
)

MART_SCHEMA = """
CREATE TABLE IF NOT EXISTS mart_meta(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mart_matches(
    match_id TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL,
    date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    year INTEGER NOT NULL,
    season TEXT NOT NULL,
    competition TEXT NOT NULL,
    level TEXT NOT NULL,
    format TEXT NOT NULL,
    canonical_format TEXT NOT NULL,
    gender TEXT NOT NULL,
    balls_per_over INTEGER NOT NULL,
    venue TEXT NOT NULL,
    city TEXT,
    stage TEXT,
    stage_group TEXT NOT NULL,
    team1 TEXT NOT NULL,
    team2 TEXT NOT NULL,
    raw_team1 TEXT NOT NULL,
    raw_team2 TEXT NOT NULL,
    winner TEXT,
    result TEXT NOT NULL,
    toss_winner TEXT,
    toss_decision TEXT,
    method TEXT,
    scheduled_overs REAL,
    target_overs REAL,
    target_runs INTEGER,
    is_standard INTEGER NOT NULL,
    has_super_over INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mm_scope ON mart_matches(competition, season, gender, canonical_format);

-- 1. gold_team_match_phase (grain: match_id, innings, phase)
-- Stores both batting-team and bowling-team additive metrics per phase.
CREATE TABLE IF NOT EXISTS gold_team_match_phase(
    match_id TEXT NOT NULL REFERENCES mart_matches ON DELETE CASCADE,
    innings INTEGER NOT NULL,
    phase TEXT NOT NULL,
    start_over INTEGER NOT NULL,
    end_over INTEGER NOT NULL,
    official_pp_overs REAL,
    competition TEXT NOT NULL,
    season TEXT NOT NULL,
    date TEXT NOT NULL,
    gender TEXT NOT NULL,
    canonical_format TEXT NOT NULL,
    stage_group TEXT NOT NULL,
    venue TEXT NOT NULL,
    batting_team TEXT NOT NULL,
    bowling_team TEXT NOT NULL,
    batting_first INTEGER NOT NULL,
    is_standard INTEGER NOT NULL,
    start_score INTEGER NOT NULL,
    start_wickets INTEGER NOT NULL,
    end_score INTEGER NOT NULL,
    end_wickets INTEGER NOT NULL,
    runs INTEGER NOT NULL,
    batter_runs INTEGER NOT NULL,
    bowler_charged_runs INTEGER NOT NULL,
    extras_total INTEGER NOT NULL,
    wides INTEGER NOT NULL,
    noballs INTEGER NOT NULL,
    byes INTEGER NOT NULL,
    legbyes INTEGER NOT NULL,
    penalty_runs INTEGER NOT NULL,
    legal_balls INTEGER NOT NULL,
    batter_balls INTEGER NOT NULL,
    wickets INTEGER NOT NULL,
    bowler_wickets INTEGER NOT NULL,
    dots INTEGER NOT NULL,
    fours INTEGER NOT NULL,
    sixes INTEGER NOT NULL,
    boundary_runs INTEGER NOT NULL,
    non_boundary_runs INTEGER NOT NULL,
    non_boundary_balls INTEGER NOT NULL,
    rotation_balls INTEGER NOT NULL,
    overs_bowled INTEGER NOT NULL,
    boundary_free_overs INTEGER NOT NULL,
    multi_wicket_overs INTEGER NOT NULL,
    complete_phase INTEGER NOT NULL,
    all_out_in_phase INTEGER NOT NULL,
    early_chase_end INTEGER NOT NULL,
    won_batting INTEGER,
    PRIMARY KEY(match_id, innings, phase)
);
CREATE INDEX IF NOT EXISTS idx_gtmp_bat ON gold_team_match_phase(competition, season, batting_team, phase);
CREATE INDEX IF NOT EXISTS idx_gtmp_bowl ON gold_team_match_phase(competition, season, bowling_team, phase);

-- 2. gold_team_season_phase (grain: competition, season, team, phase, role, stage_filter)
CREATE TABLE IF NOT EXISTS gold_team_season_phase(
    competition TEXT NOT NULL,
    season TEXT NOT NULL,
    gender TEXT NOT NULL,
    canonical_format TEXT NOT NULL,
    team TEXT NOT NULL,
    phase TEXT NOT NULL,
    role TEXT NOT NULL,
    stage_filter TEXT NOT NULL,
    innings_count INTEGER NOT NULL,
    complete_innings INTEGER NOT NULL,
    wins INTEGER NOT NULL,
    decided INTEGER NOT NULL,
    runs INTEGER NOT NULL,
    bowler_charged_runs INTEGER NOT NULL,
    legal_balls INTEGER NOT NULL,
    batter_balls INTEGER NOT NULL,
    wickets INTEGER NOT NULL,
    bowler_wickets INTEGER NOT NULL,
    dots INTEGER NOT NULL,
    fours INTEGER NOT NULL,
    sixes INTEGER NOT NULL,
    boundary_runs INTEGER NOT NULL,
    non_boundary_runs INTEGER NOT NULL,
    non_boundary_balls INTEGER NOT NULL,
    rotation_balls INTEGER NOT NULL,
    extras_total INTEGER NOT NULL,
    wides INTEGER NOT NULL,
    noballs INTEGER NOT NULL,
    overs_bowled INTEGER NOT NULL,
    boundary_free_overs INTEGER NOT NULL,
    multi_wicket_overs INTEGER NOT NULL,
    run_rate REAL,
    bowler_economy REAL,
    runs_per_wicket REAL,
    bowling_average REAL,
    bowling_sr REAL,
    wickets_per_over REAL,
    dot_pct REAL,
    boundary_pct REAL,
    boundary_run_share REAL,
    four_freq REAL,
    six_freq REAL,
    strike_rotation_pct REAL,
    non_boundary_sr REAL,
    avg_phase_score REAL,
    median_phase_score REAL,
    std_phase_score REAL,
    league_baseline_rr REAL,
    rr_vs_league REAL,
    win_pct REAL,
    PRIMARY KEY(competition, season, team, phase, role, stage_filter)
);

-- 3. gold_player_match_phase (grain: match_id, innings, player_id, phase)
CREATE TABLE IF NOT EXISTS gold_player_match_phase(
    match_id TEXT NOT NULL REFERENCES mart_matches ON DELETE CASCADE,
    innings INTEGER NOT NULL,
    player_id TEXT NOT NULL,
    player TEXT NOT NULL,
    phase TEXT NOT NULL,
    competition TEXT NOT NULL,
    season TEXT NOT NULL,
    date TEXT NOT NULL,
    gender TEXT NOT NULL,
    canonical_format TEXT NOT NULL,
    stage_group TEXT NOT NULL,
    venue TEXT NOT NULL,
    team TEXT NOT NULL,
    opponent TEXT NOT NULL,
    batting_first INTEGER NOT NULL,
    is_standard INTEGER NOT NULL,
    batting_position INTEGER,
    batted INTEGER NOT NULL,
    bat_runs INTEGER NOT NULL,
    bat_balls INTEGER NOT NULL,
    bat_outs INTEGER NOT NULL,
    bat_dots INTEGER NOT NULL,
    bat_fours INTEGER NOT NULL,
    bat_sixes INTEGER NOT NULL,
    bat_non_boundary_runs INTEGER NOT NULL,
    bat_non_boundary_balls INTEGER NOT NULL,
    bat_rotation_balls INTEGER NOT NULL,
    team_runs_on_crease INTEGER NOT NULL,
    team_balls_on_crease INTEGER NOT NULL,
    bowled INTEGER NOT NULL,
    bowl_legal_balls INTEGER NOT NULL,
    bowl_runs INTEGER NOT NULL,
    bowl_wickets INTEGER NOT NULL,
    bowl_dots INTEGER NOT NULL,
    bowl_fours INTEGER NOT NULL,
    bowl_sixes INTEGER NOT NULL,
    bowl_wides INTEGER NOT NULL,
    bowl_noballs INTEGER NOT NULL,
    new_ball_over INTEGER NOT NULL,
    return_spell_over INTEGER NOT NULL,
    PRIMARY KEY(match_id, innings, player_id, phase)
);
CREATE INDEX IF NOT EXISTS idx_gpmp_player ON gold_player_match_phase(player_id, competition, season);

-- Supporting atomic table for per-innings player tempo (balls 1-10, 11-20, 21-30, 31+, post-50)
CREATE TABLE IF NOT EXISTS player_match_tempo(
    match_id TEXT NOT NULL REFERENCES mart_matches ON DELETE CASCADE,
    innings INTEGER NOT NULL,
    player_id TEXT NOT NULL,
    player TEXT NOT NULL,
    competition TEXT NOT NULL,
    season TEXT NOT NULL,
    date TEXT NOT NULL,
    gender TEXT NOT NULL,
    canonical_format TEXT NOT NULL,
    stage_group TEXT NOT NULL,
    venue TEXT NOT NULL,
    team TEXT NOT NULL,
    opponent TEXT NOT NULL,
    batting_first INTEGER NOT NULL,
    is_standard INTEGER NOT NULL,
    batting_position INTEGER,
    runs INTEGER NOT NULL,
    balls INTEGER NOT NULL,
    outs INTEGER NOT NULL,
    dots INTEGER NOT NULL,
    fours INTEGER NOT NULL,
    sixes INTEGER NOT NULL,
    rotation_balls INTEGER NOT NULL,
    b1_10_runs INTEGER NOT NULL,
    b1_10_balls INTEGER NOT NULL,
    b11_20_runs INTEGER NOT NULL,
    b11_20_balls INTEGER NOT NULL,
    b21_30_runs INTEGER NOT NULL,
    b21_30_balls INTEGER NOT NULL,
    b31p_runs INTEGER NOT NULL,
    b31p_balls INTEGER NOT NULL,
    post50_runs INTEGER NOT NULL,
    post50_balls INTEGER NOT NULL,
    team_runs_on_crease INTEGER NOT NULL,
    team_balls_on_crease INTEGER NOT NULL,
    innings_total_runs INTEGER NOT NULL,
    won INTEGER,
    PRIMARY KEY(match_id, innings, player_id)
);
CREATE INDEX IF NOT EXISTS idx_pmt_player ON player_match_tempo(player_id, competition, season);

-- 4. gold_player_season_phase (grain: competition, season, player_id, phase)
CREATE TABLE IF NOT EXISTS gold_player_season_phase(
    competition TEXT NOT NULL,
    season TEXT NOT NULL,
    gender TEXT NOT NULL,
    canonical_format TEXT NOT NULL,
    player_id TEXT NOT NULL,
    player TEXT NOT NULL,
    team TEXT NOT NULL,
    phase TEXT NOT NULL,
    bat_innings INTEGER NOT NULL,
    bat_runs INTEGER NOT NULL,
    bat_balls INTEGER NOT NULL,
    bat_outs INTEGER NOT NULL,
    bat_dots INTEGER NOT NULL,
    bat_fours INTEGER NOT NULL,
    bat_sixes INTEGER NOT NULL,
    bat_rotation_balls INTEGER NOT NULL,
    bat_sr REAL,
    bat_avg REAL,
    bat_dot_pct REAL,
    bat_boundary_pct REAL,
    bat_six_freq REAL,
    league_phase_sr REAL,
    sr_vs_league REAL,
    bowl_innings INTEGER NOT NULL,
    bowl_legal_balls INTEGER NOT NULL,
    bowl_runs INTEGER NOT NULL,
    bowl_wickets INTEGER NOT NULL,
    bowl_dots INTEGER NOT NULL,
    bowl_fours INTEGER NOT NULL,
    bowl_sixes INTEGER NOT NULL,
    bowl_economy REAL,
    bowl_avg REAL,
    bowl_sr REAL,
    bowl_dot_pct REAL,
    league_phase_econ REAL,
    econ_vs_league REAL,
    PRIMARY KEY(competition, season, player_id, phase)
);

-- 5. gold_team_match_outcome (grain: match_id, team)
CREATE TABLE IF NOT EXISTS gold_team_match_outcome(
    match_id TEXT NOT NULL REFERENCES mart_matches ON DELETE CASCADE,
    team TEXT NOT NULL,
    opponent TEXT NOT NULL,
    competition TEXT NOT NULL,
    season TEXT NOT NULL,
    date TEXT NOT NULL,
    gender TEXT NOT NULL,
    canonical_format TEXT NOT NULL,
    venue TEXT NOT NULL,
    stage TEXT,
    stage_group TEXT NOT NULL,
    innings INTEGER NOT NULL,
    batting_first INTEGER NOT NULL,
    won_toss INTEGER,
    toss_decision TEXT,
    is_standard INTEGER NOT NULL,
    result TEXT NOT NULL,
    won INTEGER,
    runs_for INTEGER NOT NULL,
    wickets_lost INTEGER NOT NULL,
    legal_balls_faced INTEGER NOT NULL,
    runs_against INTEGER NOT NULL,
    wickets_taken INTEGER NOT NULL,
    legal_balls_bowled INTEGER NOT NULL,
    bowler_runs_conceded INTEGER NOT NULL,
    bowler_wickets_taken INTEGER NOT NULL,
    extras_conceded INTEGER NOT NULL,
    pp_bat_runs INTEGER NOT NULL,
    pp_bat_balls INTEGER NOT NULL,
    pp_bat_wkts INTEGER NOT NULL,
    mid_bat_runs INTEGER NOT NULL,
    mid_bat_balls INTEGER NOT NULL,
    mid_bat_wkts INTEGER NOT NULL,
    death_bat_runs INTEGER NOT NULL,
    death_bat_balls INTEGER NOT NULL,
    death_bat_wkts INTEGER NOT NULL,
    pp_bowl_runs INTEGER NOT NULL,
    pp_bowl_balls INTEGER NOT NULL,
    pp_bowl_wkts INTEGER NOT NULL,
    mid_bowl_runs INTEGER NOT NULL,
    mid_bowl_balls INTEGER NOT NULL,
    mid_bowl_wkts INTEGER NOT NULL,
    death_bowl_runs INTEGER NOT NULL,
    death_bowl_balls INTEGER NOT NULL,
    death_bowl_wkts INTEGER NOT NULL,
    pp_rr_diff REAL,
    mid_rr_diff REAL,
    death_rr_diff REAL,
    phases_won INTEGER NOT NULL,
    phases_compared INTEGER NOT NULL,
    top1_bat_share REAL,
    top2_bat_share REAL,
    PRIMARY KEY(match_id, team)
);
CREATE INDEX IF NOT EXISTS idx_gtmo_scope ON gold_team_match_outcome(competition, season, team);

-- 6. gold_team_season_performance (grain: competition, season, team)
CREATE TABLE IF NOT EXISTS gold_team_season_performance(
    competition TEXT NOT NULL,
    season TEXT NOT NULL,
    gender TEXT NOT NULL,
    canonical_format TEXT NOT NULL,
    team TEXT NOT NULL,
    matches_total INTEGER NOT NULL,
    league_matches INTEGER NOT NULL,
    league_wins INTEGER NOT NULL,
    league_losses INTEGER NOT NULL,
    league_nr_ties INTEGER NOT NULL,
    league_win_pct REAL,
    league_nrr REAL,
    league_points_proxy INTEGER NOT NULL,
    league_table_rank INTEGER,
    playoff_qualified INTEGER NOT NULL,
    finalist INTEGER NOT NULL,
    champion INTEGER NOT NULL,
    has_verified_final INTEGER NOT NULL,
    bat_rr_league REAL,
    bowl_rr_league REAL,
    net_rr_league REAL,
    pp_rr_diff REAL,
    mid_rr_diff REAL,
    death_rr_diff REAL,
    top2_bat_concentration REAL,
    bat_rank_league INTEGER,
    bowl_rank_league INTEGER,
    PRIMARY KEY(competition, season, team)
);

-- 7. gold_opening_pair_performance (grain: match_id, innings)
CREATE TABLE IF NOT EXISTS gold_opening_pair_performance(
    match_id TEXT NOT NULL REFERENCES mart_matches ON DELETE CASCADE,
    innings INTEGER NOT NULL,
    competition TEXT NOT NULL,
    season TEXT NOT NULL,
    date TEXT NOT NULL,
    gender TEXT NOT NULL,
    canonical_format TEXT NOT NULL,
    stage_group TEXT NOT NULL,
    venue TEXT NOT NULL,
    team TEXT NOT NULL,
    opponent TEXT NOT NULL,
    batting_first INTEGER NOT NULL,
    is_standard INTEGER NOT NULL,
    pair_key TEXT NOT NULL,
    batter_a_id TEXT NOT NULL,
    batter_a_name TEXT NOT NULL,
    batter_b_id TEXT NOT NULL,
    batter_b_name TEXT NOT NULL,
    stand_runs INTEGER NOT NULL,
    stand_legal_balls INTEGER NOT NULL,
    stand_fours INTEGER NOT NULL,
    stand_sixes INTEGER NOT NULL,
    first_wicket_over INTEGER,
    first_wicket_ball INTEGER,
    a_dismissed INTEGER NOT NULL,
    a_out_over INTEGER,
    a_out_ball INTEGER,
    a_runs INTEGER NOT NULL,
    a_balls INTEGER NOT NULL,
    b_dismissed INTEGER NOT NULL,
    b_out_over INTEGER,
    b_out_ball INTEGER,
    b_runs INTEGER NOT NULL,
    b_balls INTEGER NOT NULL,
    both_survive_pp INTEGER NOT NULL,
    only_a_out_pp INTEGER NOT NULL,
    only_b_out_pp INTEGER NOT NULL,
    both_out_pp INTEGER NOT NULL,
    both_survive_10 INTEGER NOT NULL,
    one_out_first_2 INTEGER NOT NULL,
    both_out_first_3 INTEGER NOT NULL,
    team_pp_runs INTEGER NOT NULL,
    team_pp_wkts INTEGER NOT NULL,
    team_pp_balls INTEGER NOT NULL,
    team_mid_runs INTEGER NOT NULL,
    team_mid_balls INTEGER NOT NULL,
    team_death_runs INTEGER NOT NULL,
    team_death_balls INTEGER NOT NULL,
    team_total_runs INTEGER NOT NULL,
    team_total_wkts INTEGER NOT NULL,
    team_total_balls INTEGER NOT NULL,
    remaining_bat_runs INTEGER NOT NULL,
    target_runs INTEGER,
    won INTEGER,
    result TEXT NOT NULL,
    PRIMARY KEY(match_id, innings)
);
CREATE INDEX IF NOT EXISTS idx_gopp_pair ON gold_opening_pair_performance(competition, team, pair_key);

-- 8. gold_batting_partnerships (grain: match_id, innings, stand)
CREATE TABLE IF NOT EXISTS gold_batting_partnerships(
    match_id TEXT NOT NULL REFERENCES mart_matches ON DELETE CASCADE,
    innings INTEGER NOT NULL,
    stand INTEGER NOT NULL,
    competition TEXT NOT NULL,
    season TEXT NOT NULL,
    date TEXT NOT NULL,
    gender TEXT NOT NULL,
    canonical_format TEXT NOT NULL,
    team TEXT NOT NULL,
    opponent TEXT NOT NULL,
    batting_first INTEGER NOT NULL,
    is_standard INTEGER NOT NULL,
    batter_a_id TEXT NOT NULL,
    batter_a_name TEXT NOT NULL,
    batter_b_id TEXT NOT NULL,
    batter_b_name TEXT NOT NULL,
    entry_over INTEGER NOT NULL,
    runs INTEGER NOT NULL,
    legal_balls INTEGER NOT NULL,
    fours INTEGER NOT NULL,
    sixes INTEGER NOT NULL,
    boundary_runs INTEGER NOT NULL,
    innings_total INTEGER NOT NULL,
    share_of_total REAL,
    unbroken INTEGER NOT NULL,
    won INTEGER,
    PRIMARY KEY(match_id, innings, stand)
);

-- 9. gold_player_dependency
CREATE TABLE IF NOT EXISTS gold_player_dependency(
    competition TEXT NOT NULL,
    season TEXT NOT NULL,
    team TEXT NOT NULL,
    player_id TEXT NOT NULL,
    player TEXT NOT NULL,
    role TEXT NOT NULL,
    matches_played INTEGER NOT NULL,
    team_matches INTEGER NOT NULL,
    run_share REAL,
    wicket_share REAL,
    win_rate_with_impact REAL,
    win_rate_without_impact REAL,
    win_rate_delta_pp REAL,
    impact_matches INTEGER NOT NULL,
    non_impact_matches INTEGER NOT NULL,
    team_rr_on_crease REAL,
    team_rr_off_crease REAL,
    notes TEXT,
    PRIMARY KEY(competition, season, team, player_id, role)
);

-- 10. gold_player_evolution
CREATE TABLE IF NOT EXISTS gold_player_evolution(
    competition TEXT NOT NULL,
    player_id TEXT NOT NULL,
    player TEXT NOT NULL,
    season TEXT NOT NULL,
    team TEXT NOT NULL,
    innings INTEGER NOT NULL,
    runs INTEGER NOT NULL,
    balls INTEGER NOT NULL,
    outs INTEGER NOT NULL,
    strike_rate REAL,
    batting_avg REAL,
    runs_per_innings REAL,
    boundary_pct REAL,
    six_freq REAL,
    dot_pct REAL,
    pp_sr REAL,
    mid_sr REAL,
    death_sr REAL,
    b1_10_sr REAL,
    b11_20_sr REAL,
    b21_30_sr REAL,
    b31p_sr REAL,
    league_avg_sr REAL,
    sr_vs_league REAL,
    sr_delta_prev_season REAL,
    sr_delta_prior_career REAL,
    team_rr_on_crease REAL,
    team_win_pct REAL,
    evolution_tag TEXT,
    PRIMARY KEY(competition, player_id, season)
);

-- 11. gold_phase_differential
CREATE TABLE IF NOT EXISTS gold_phase_differential(
    competition TEXT NOT NULL,
    season TEXT NOT NULL,
    team TEXT NOT NULL,
    phase TEXT NOT NULL,
    stage_filter TEXT NOT NULL,
    matches_all INTEGER NOT NULL,
    matches_completed_both INTEGER NOT NULL,
    bat_rr REAL,
    bowl_rr REAL,
    rr_diff REAL,
    bat_wkts_per_inn REAL,
    bowl_wkts_per_inn REAL,
    wicket_diff REAL,
    boundary_pct_diff REAL,
    six_freq_diff REAL,
    dot_pct_diff REAL,
    extras_per_inn_diff REAL,
    net_phase_runs_per_match REAL,
    win_pct_when_won_phase REAL,
    win_pct_when_lost_phase REAL,
    completed_only_rr_diff REAL,
    selection_bias_note TEXT,
    PRIMARY KEY(competition, season, team, phase, stage_filter)
);

-- 12. gold_scenario_outcomes
CREATE TABLE IF NOT EXISTS gold_scenario_outcomes(
    competition TEXT NOT NULL,
    scope_label TEXT NOT NULL,
    team TEXT NOT NULL,
    scenario_group TEXT NOT NULL,
    scenario_name TEXT NOT NULL,
    matches INTEGER NOT NULL,
    wins INTEGER NOT NULL,
    losses INTEGER NOT NULL,
    ties_nr INTEGER NOT NULL,
    win_pct REAL,
    ci_low REAL,
    ci_high REAL,
    baseline_win_pct REAL,
    win_rate_diff_pp REAL,
    avg_pp_score REAL,
    avg_mid_rr REAL,
    avg_death_rr REAL,
    avg_final_score REAL,
    avg_remaining_bat_runs REAL,
    bat_first_win_pct REAL,
    chase_win_pct REAL,
    sample_warning TEXT,
    PRIMARY KEY(competition, scope_label, team, scenario_group, scenario_name)
);

-- 13. gold_team_identity
CREATE TABLE IF NOT EXISTS gold_team_identity(
    competition TEXT NOT NULL,
    season TEXT NOT NULL,
    team TEXT NOT NULL,
    matches INTEGER NOT NULL,
    identities_json TEXT NOT NULL,
    primary_style TEXT,
    pp_bat_z REAL,
    mid_bat_z REAL,
    death_bat_z REAL,
    pp_bowl_z REAL,
    death_bowl_z REAL,
    boundary_dep_z REAL,
    rotation_z REAL,
    top_heavy_z REAL,
    consistency_z REAL,
    PRIMARY KEY(competition, season, team)
);

-- 14. gold_metric_relationships
CREATE TABLE IF NOT EXISTS gold_metric_relationships(
    competition TEXT NOT NULL,
    grain TEXT NOT NULL,
    metric_x TEXT NOT NULL,
    metric_y TEXT NOT NULL,
    n INTEGER NOT NULL,
    pearson_r REAL,
    spearman_rho REAL,
    win_rate_diff_pp REAL,
    relative_risk REAL,
    odds_ratio REAL,
    ci_low REAL,
    ci_high REAL,
    p_value REAL,
    fdr_q REAL,
    early_period_r REAL,
    late_period_r REAL,
    stable_across_eras INTEGER NOT NULL,
    verdict TEXT NOT NULL,
    limitation TEXT NOT NULL,
    PRIMARY KEY(competition, grain, metric_x, metric_y)
);

-- 15. gold_championship_characteristics
CREATE TABLE IF NOT EXISTS gold_championship_characteristics(
    competition TEXT NOT NULL,
    cohort TEXT NOT NULL,
    seasons_covered INTEGER NOT NULL,
    team_seasons INTEGER NOT NULL,
    avg_league_win_pct REAL,
    avg_league_nrr REAL,
    avg_bat_rr REAL,
    avg_bowl_rr REAL,
    avg_pp_rr_diff REAL,
    avg_mid_rr_diff REAL,
    avg_death_rr_diff REAL,
    avg_top2_concentration REAL,
    pct_top2_bat_rank REAL,
    pct_top2_bowl_rank REAL,
    pct_table_topper REAL,
    PRIMARY KEY(competition, cohort)
);
"""


def canonical_team(competition, team):
    """Map known competition franchise renames while keeping unmapped teams unchanged."""
    if not team:
        return ""
    names = franchise_names(competition, team)
    return names[0] if names else team


def phase_windows(canonical_fmt):
    """Return analytical (phase_name, start_over, end_over) windows for a white-ball format."""
    return PHASE_WINDOWS.get(canonical_fmt, ())


def phase_for_over(over_1based, canonical_fmt):
    for name, lo, hi in phase_windows(canonical_fmt):
        if lo <= over_1based <= hi:
            return name, lo, hi
    return None, None, None


def safe_div(num, den, scale=1.0):
    if not den:
        return None
    return (num * scale) / den


def _median(vals):
    if not vals:
        return None
    s = sorted(vals)
    mid = len(s) // 2
    return (s[mid - 1] + s[mid]) / 2.0 if len(s) % 2 == 0 else float(s[mid])


def _std(vals):
    if len(vals) < 2:
        return 0.0 if vals else None
    mu = sum(vals) / len(vals)
    return (sum((x - mu) ** 2 for x in vals) / (len(vals) - 1)) ** 0.5


def _official_pp_overs(inn):
    pps = inn.get("powerplays") or []
    total = 0.0
    for pp in pps:
        if (pp.get("type") or "").lower() == "mandatory":
            try:
                lo = float(pp["from"])
                hi = float(pp["to"])
                total += max(0.0, (int(hi) - int(lo)) + 1)
            except (KeyError, TypeError, ValueError):
                continue
    return total if total > 0 else None


def _extract_match_rows(meta, doc):
    """Extract atomic match, phase, player, opening-pair, and partnership facts from one Cricsheet JSON."""
    mid = meta["match_id"]
    info = doc["info"]
    comp = meta["competition"] or ""
    season = str(meta["season"] or "")
    dt = meta["date"]
    end_dt = meta["end_date"]
    gender = meta["gender"]
    cfmt = meta["canonical_format"]
    bpo = meta["balls_per_over"]
    stage = meta["stage"]
    stage_group = classify_stage(stage)
    venue = canonical_venue(meta["venue"] or "")
    city = info.get("city")
    raw_t1, raw_t2 = meta["team1"], meta["team2"]
    t1 = canonical_team(comp, raw_t1)
    t2 = canonical_team(comp, raw_t2)
    winner = canonical_team(comp, meta["winner"]) if meta["winner"] else None
    result = meta["result"] or "no result"
    toss_winner = canonical_team(comp, meta["toss_winner"]) if meta["toss_winner"] else None
    toss_decision = meta["toss_decision"]
    method = meta["method"]
    scheduled = meta["scheduled"]
    target_overs = meta["target_overs"]
    target_runs = meta["target_runs"]
    quota = 20 if cfmt in ("T20", "IT20") else 50 if cfmt in ("ODI", "ODM") else None

    reg_inns = [inn for inn in doc.get("innings", []) if not inn.get("super_over")]
    has_super = int(any(inn.get("super_over") for inn in doc.get("innings", [])))
    is_standard = int(
        bool(
            quota
            and bpo == 6
            and method is None
            and len(reg_inns) == 2
            and not any(inn.get("forfeited") for inn in reg_inns)
            and (scheduled is None or scheduled == quota)
            and (target_overs is None or target_overs == quota)
        )
    )
    people = (info.get("registry") or {}).get("people") or {}
    windows = phase_windows(cfmt)

    # Reconstruct entry batting order once per match (preserves original slot across retired hurt).
    order_map = {}
    for inn_ord in reconstruct_batting_order(doc):
        order_map[inn_ord["innings"]] = {
            people.get(b["player"], b["player"]): b["position"]
            for b in inn_ord["batters"]
        }

    match_row = (
        mid, meta["sha256"], dt, end_dt, int(meta["year"]), season, comp,
        meta["level"], meta["format"], cfmt, gender, int(bpo), venue, city,
        stage, stage_group, t1, t2, raw_t1, raw_t2, winner, result,
        toss_winner, toss_decision, method, scheduled, target_overs, target_runs,
        is_standard, has_super,
    )

    team_phase_rows = []
    player_phase_rows = []
    tempo_rows = []
    opening_rows = []
    partnership_rows = []
    innings_summary = {}

    if not windows or bpo != 6:
        return (
            match_row, team_phase_rows, player_phase_rows,
            tempo_rows, opening_rows, partnership_rows, [],
        )

    for inn_idx, inn in enumerate(reg_inns, 1):
        if inn.get("forfeited"):
            continue
        raw_bat_team = inn["team"]
        bat_team = canonical_team(comp, raw_bat_team)
        bowl_team = t2 if bat_team == t1 else t1
        bat_first = 1 if inn_idx == 1 else 0
        won_bat = 1 if (result == "win" and winner == bat_team) else (0 if (result == "win" and winner) else None)
        off_pp = _official_pp_overs(inn)
        inn_target = (inn.get("target") or {}).get("runs") if inn_idx == 2 else None
        if inn_idx == 2 and inn_target is None and target_runs is not None:
            inn_target = target_runs
        pos_lookup = order_map.get(inn_idx, {})

        # Phase accumulators
        phase_acc = {}
        for pname, lo, hi in windows:
            phase_acc[pname] = {
                "lo": lo, "hi": hi,
                "started": False, "start_score": 0, "start_wickets": 0,
                "end_score": 0, "end_wickets": 0,
                "runs": 0, "batter_runs": 0, "bowler_charged_runs": 0,
                "extras_total": 0, "wides": 0, "noballs": 0, "byes": 0, "legbyes": 0, "penalty": 0,
                "legal_balls": 0, "batter_balls": 0, "wickets": 0, "bowler_wickets": 0,
                "dots": 0, "fours": 0, "sixes": 0, "boundary_runs": 0,
                "non_boundary_runs": 0, "non_boundary_balls": 0, "rotation_balls": 0,
                "overs_bowled": 0, "boundary_free_overs": 0, "multi_wicket_overs": 0,
                "all_out_in_phase": 0, "early_chase_end": 0,
            }

        # Player-phase and tempo accumulators
        p_phase = {}
        p_tempo = {}
        bowler_prev_over = {}

        def _get_pp(pid, pname_raw, ph_name):
            k = (pid, ph_name)
            if k not in p_phase:
                p_phase[k] = {
                    "player": pname_raw, "batted": 0, "bat_runs": 0, "bat_balls": 0,
                    "bat_outs": 0, "bat_dots": 0, "bat_fours": 0, "bat_sixes": 0,
                    "bat_nb_runs": 0, "bat_nb_balls": 0, "bat_rot": 0,
                    "crease_runs": 0, "crease_balls": 0,
                    "bowled": 0, "bowl_legal": 0, "bowl_runs": 0, "bowl_wkts": 0,
                    "bowl_dots": 0, "bowl_fours": 0, "bowl_sixes": 0,
                    "bowl_wides": 0, "bowl_noballs": 0, "new_ball": 0, "ret_spell": 0,
                }
            return p_phase[k]

        def _get_tempo(pid, pname_raw):
            if pid not in p_tempo:
                p_tempo[pid] = {
                    "player": pname_raw, "runs": 0, "balls": 0, "outs": 0,
                    "dots": 0, "fours": 0, "sixes": 0, "rot": 0,
                    "b1_10_r": 0, "b1_10_b": 0, "b11_20_r": 0, "b11_20_b": 0,
                    "b21_30_r": 0, "b21_30_b": 0, "b31p_r": 0, "b31p_b": 0,
                    "post50_r": 0, "post50_b": 0, "crease_r": 0, "crease_b": 0,
                }
            return p_tempo[pid]

        # Partnerships & opening pair tracking
        openers = None  # tuple (id_a, name_a, id_b, name_b) sorted by player_id
        opener_dismissal = {}  # pid -> (over_1based, legal_ball_1based)
        first_wkt_over = None
        first_wkt_ball = None
        cur_stand_num = 1
        cur_pair = None
        cur_stand = None
        stands_completed = []

        cum_runs = 0
        cum_wkts = 0
        cum_legal = 0
        tot_bowler_runs = 0
        tot_bowler_wkts = 0
        tot_extras = 0

        for over_obj in inn.get("overs", []):
            over_1 = int(over_obj["over"]) + 1
            ph_name, lo, hi = phase_for_over(over_1, cfmt)
            if ph_name is None:
                continue
            pa = phase_acc[ph_name]
            if not pa["started"]:
                pa["started"] = True
                pa["start_score"] = cum_runs
                pa["start_wickets"] = cum_wkts

            ov_legal = 0
            ov_bnds = 0
            ov_wkts = 0
            ov_bowlers_seen = set()

            for d in over_obj.get("deliveries", []):
                bat_name = d["batter"]
                ns_name = d["non_striker"]
                bowl_name = d["bowler"]
                bat_id = people.get(bat_name, bat_name)
                ns_id = people.get(ns_name, ns_name)
                bowl_id = people.get(bowl_name, bowl_name)

                if openers is None:
                    pair_sorted = sorted(((bat_id, bat_name), (ns_id, ns_name)), key=lambda x: x[0])
                    openers = (pair_sorted[0][0], pair_sorted[0][1], pair_sorted[1][0], pair_sorted[1][1])
                pair_now = tuple(sorted(((bat_id, bat_name), (ns_id, ns_name)), key=lambda x: x[0]))
                if cur_stand is None:
                    cur_pair = pair_now
                    cur_stand = {
                        "stand": cur_stand_num, "a_id": pair_now[0][0], "a_name": pair_now[0][1],
                        "b_id": pair_now[1][0], "b_name": pair_now[1][1],
                        "entry_over": over_1, "runs": 0, "legal_balls": 0, "fours": 0, "sixes": 0, "unbroken": 1,
                    }

                r_obj = d["runs"]
                ex = d.get("extras") or {}
                wides = int(ex.get("wides", 0))
                noballs = int(ex.get("noballs", 0))
                byes = int(ex.get("byes", 0))
                legbyes = int(ex.get("legbyes", 0))
                penalty = int(ex.get("penalty", 0))
                tot_r = int(r_obj["total"])
                bat_r = int(r_obj["batter"])
                ex_r = int(r_obj.get("extras", tot_r - bat_r))
                non_bnd = bool(r_obj.get("non_boundary"))

                is_legal = (wides == 0 and noballs == 0)
                is_bat_ball = (wides == 0)
                bowler_r = bat_r + wides + noballs
                is_four = (bat_r == 4 and not non_bnd)
                is_six = (bat_r == 6 and not non_bnd)
                is_bnd = is_four or is_six

                cum_runs += tot_r
                tot_bowler_runs += bowler_r
                tot_extras += ex_r
                if is_legal:
                    cum_legal += 1
                    ov_legal += 1

                # Phase team batting/bowling update
                pa["runs"] += tot_r
                pa["batter_runs"] += bat_r
                pa["bowler_charged_runs"] += bowler_r
                pa["extras_total"] += ex_r
                pa["wides"] += wides
                pa["noballs"] += noballs
                pa["byes"] += byes
                pa["legbyes"] += legbyes
                pa["penalty"] += penalty
                if is_legal:
                    pa["legal_balls"] += 1
                    if tot_r == 0:
                        pa["dots"] += 1
                if is_bat_ball:
                    pa["batter_balls"] += 1
                    if is_four:
                        pa["fours"] += 1
                        pa["boundary_runs"] += 4
                        ov_bnds += 1
                    elif is_six:
                        pa["sixes"] += 1
                        pa["boundary_runs"] += 6
                        ov_bnds += 1
                    else:
                        pa["non_boundary_runs"] += bat_r
                        pa["non_boundary_balls"] += 1
                        if bat_r > 0:
                            pa["rotation_balls"] += 1

                # Stand update
                cur_stand["runs"] += tot_r
                if is_legal:
                    cur_stand["legal_balls"] += 1
                if is_four:
                    cur_stand["fours"] += 1
                elif is_six:
                    cur_stand["sixes"] += 1

                # Batter phase & tempo update (plus team scoring on crease for BOTH batters!)
                bp = _get_pp(bat_id, bat_name, ph_name)
                nsp = _get_pp(ns_id, ns_name, ph_name)
                bt = _get_tempo(bat_id, bat_name)
                nst = _get_tempo(ns_id, ns_name)
                bp["batted"] = 1
                nsp["batted"] = 1
                bp["crease_runs"] += tot_r
                nsp["crease_runs"] += tot_r
                bt["crease_r"] += tot_r
                nst["crease_r"] += tot_r
                if is_legal:
                    bp["crease_balls"] += 1
                    nsp["crease_balls"] += 1
                    bt["crease_b"] += 1
                    nst["crease_b"] += 1

                if is_bat_ball:
                    prior_runs = bt["runs"]
                    bt["balls"] += 1
                    b_idx = bt["balls"]
                    bt["runs"] += bat_r
                    bp["bat_balls"] += 1
                    bp["bat_runs"] += bat_r
                    if bat_r == 0:
                        bp["bat_dots"] += 1
                        bt["dots"] += 1
                    if is_four:
                        bp["bat_fours"] += 1
                        bt["fours"] += 1
                    elif is_six:
                        bp["bat_sixes"] += 1
                        bt["sixes"] += 1
                    else:
                        bp["bat_nb_runs"] += bat_r
                        bp["bat_nb_balls"] += 1
                        if bat_r > 0:
                            bp["bat_rot"] += 1
                            bt["rot"] += 1
                    if b_idx <= 10:
                        bt["b1_10_r"] += bat_r
                        bt["b1_10_b"] += 1
                    elif b_idx <= 20:
                        bt["b11_20_r"] += bat_r
                        bt["b11_20_b"] += 1
                    elif b_idx <= 30:
                        bt["b21_30_r"] += bat_r
                        bt["b21_30_b"] += 1
                    else:
                        bt["b31p_r"] += bat_r
                        bt["b31p_b"] += 1
                    if prior_runs >= 50:
                        bt["post50_r"] += bat_r
                        bt["post50_b"] += 1

                # Bowler phase update
                wlp = _get_pp(bowl_id, bowl_name, ph_name)
                wlp["bowled"] = 1
                wlp["bowl_runs"] += bowler_r
                wlp["bowl_wides"] += wides
                wlp["bowl_noballs"] += noballs
                if is_legal:
                    wlp["bowl_legal"] += 1
                    if bowler_r == 0:
                        wlp["bowl_dots"] += 1
                if is_four:
                    wlp["bowl_fours"] += 1
                elif is_six:
                    wlp["bowl_sixes"] += 1
                if bowl_id not in ov_bowlers_seen:
                    ov_bowlers_seen.add(bowl_id)
                    if over_1 <= 2:
                        wlp["new_ball"] += 1
                    prev_ov = bowler_prev_over.get(bowl_id)
                    if prev_ov is not None and (over_1 - prev_ov) >= 3:
                        wlp["ret_spell"] += 1
                    bowler_prev_over[bowl_id] = over_1

                # Wickets (respecting NOT_OUT, CREDIT, and non-striker run-outs!)
                wicket_fell = False
                for w in d.get("wickets") or ():
                    kind = (w.get("kind") or "").lower()
                    if kind in NOT_OUT:
                        continue
                    wicket_fell = True
                    cum_wkts += 1
                    ov_wkts += 1
                    pa["wickets"] += 1
                    out_name = w.get("player_out") or bat_name
                    out_id = people.get(out_name, out_name)
                    out_pp = _get_pp(out_id, out_name, ph_name)
                    out_pp["batted"] = 1
                    out_pp["bat_outs"] += 1
                    out_t = _get_tempo(out_id, out_name)
                    out_t["outs"] += 1
                    if kind in CREDIT:
                        pa["bowler_wickets"] += 1
                        tot_bowler_wkts += 1
                        wlp["bowl_wkts"] += 1
                    if openers and out_id in (openers[0], openers[2]) and out_id not in opener_dismissal:
                        opener_dismissal[out_id] = (over_1, max(1, cum_legal))
                    if first_wkt_over is None:
                        first_wkt_over = over_1
                        first_wkt_ball = max(1, cum_legal)

                if wicket_fell and cur_stand is not None:
                    cur_stand["unbroken"] = 0
                    stands_completed.append(cur_stand)
                    cur_stand_num += 1
                    cur_stand = None

                pa["end_score"] = cum_runs
                pa["end_wickets"] = cum_wkts

            if ov_legal > 0:
                pa["overs_bowled"] += 1
                if ov_bnds == 0 and ov_legal >= bpo:
                    pa["boundary_free_overs"] += 1
                if ov_wkts >= 2:
                    pa["multi_wicket_overs"] += 1
            if cum_wkts >= 10:
                pa["all_out_in_phase"] = 1
            if inn_idx == 2 and inn_target is not None and cum_runs >= inn_target:
                if over_1 < hi or (over_1 == hi and ov_legal < bpo):
                    pa["early_chase_end"] = 1

        if cur_stand is not None:
            stands_completed.append(cur_stand)

        # Finalize team phase rows (only phases actually entered; never fabricate missing overs as 0!)
        inn_phase_lookup = {}
        for pname, lo, hi in windows:
            pa = phase_acc[pname]
            if not pa["started"]:
                continue
            expected_balls = (hi - lo + 1) * bpo
            complete_phase = int(
                pa["legal_balls"] >= expected_balls
                and not pa["all_out_in_phase"]
                and not pa["early_chase_end"]
            )
            team_phase_rows.append((
                mid, inn_idx, pname, lo, hi, off_pp if pname == "powerplay" else None,
                comp, season, dt, gender, cfmt, stage_group, venue,
                bat_team, bowl_team, bat_first, is_standard,
                pa["start_score"], pa["start_wickets"], pa["end_score"], pa["end_wickets"],
                pa["runs"], pa["batter_runs"], pa["bowler_charged_runs"],
                pa["extras_total"], pa["wides"], pa["noballs"], pa["byes"], pa["legbyes"], pa["penalty"],
                pa["legal_balls"], pa["batter_balls"], pa["wickets"], pa["bowler_wickets"],
                pa["dots"], pa["fours"], pa["sixes"], pa["boundary_runs"],
                pa["non_boundary_runs"], pa["non_boundary_balls"], pa["rotation_balls"],
                pa["overs_bowled"], pa["boundary_free_overs"], pa["multi_wicket_overs"],
                complete_phase, pa["all_out_in_phase"], pa["early_chase_end"], won_bat,
            ))
            inn_phase_lookup[pname] = pa

        # Player phase rows
        for (pid, ph_name), st in p_phase.items():
            is_bat_side = st["batted"] == 1 and st["bowled"] == 0
            p_team = bat_team if is_bat_side else (bowl_team if st["bowled"] else bat_team)
            p_opp = bowl_team if p_team == bat_team else bat_team
            player_phase_rows.append((
                mid, inn_idx, pid, st["player"], ph_name,
                comp, season, dt, gender, cfmt, stage_group, venue,
                p_team, p_opp, bat_first, is_standard,
                pos_lookup.get(pid) if st["batted"] else None,
                st["batted"], st["bat_runs"], st["bat_balls"], st["bat_outs"],
                st["bat_dots"], st["bat_fours"], st["bat_sixes"],
                st["bat_nb_runs"], st["bat_nb_balls"], st["bat_rot"],
                st["crease_runs"], st["crease_balls"],
                st["bowled"], st["bowl_legal"], st["bowl_runs"], st["bowl_wkts"],
                st["bowl_dots"], st["bowl_fours"], st["bowl_sixes"],
                st["bowl_wides"], st["bowl_noballs"], st["new_ball"], st["ret_spell"],
            ))

        # Player match tempo rows
        bat_scores = sorted((t["runs"] for t in p_tempo.values()), reverse=True)
        for pid, t in p_tempo.items():
            tempo_rows.append((
                mid, inn_idx, pid, t["player"], comp, season, dt, gender, cfmt,
                stage_group, venue, bat_team, bowl_team, bat_first, is_standard,
                pos_lookup.get(pid), t["runs"], t["balls"], t["outs"], t["dots"],
                t["fours"], t["sixes"], t["rot"],
                t["b1_10_r"], t["b1_10_b"], t["b11_20_r"], t["b11_20_b"],
                t["b21_30_r"], t["b21_30_b"], t["b31p_r"], t["b31p_b"],
                t["post50_r"], t["post50_b"], t["crease_r"], t["crease_b"],
                cum_runs, won_bat,
            ))

        # Partnerships rows
        for st in stands_completed:
            partnership_rows.append((
                mid, inn_idx, st["stand"], comp, season, dt, gender, cfmt,
                bat_team, bowl_team, bat_first, is_standard,
                st["a_id"], st["a_name"], st["b_id"], st["b_name"],
                st["entry_over"], st["runs"], st["legal_balls"],
                st["fours"], st["sixes"], 4 * st["fours"] + 6 * st["sixes"],
                cum_runs, safe_div(st["runs"], cum_runs, 100.0), st["unbroken"], won_bat,
            ))

        # Opening pair performance row
        if openers and stands_completed:
            a_id, a_name, b_id, b_name = openers
            st1 = stands_completed[0]
            pp_end = windows[0][2]  # 6 for T20, 10 for ODI
            a_out = opener_dismissal.get(a_id)
            b_out = opener_dismissal.get(b_id)
            a_out_ov, a_out_b = a_out if a_out else (None, None)
            b_out_ov, b_out_b = b_out if b_out else (None, None)
            a_out_pp = a_out_ov is not None and a_out_ov <= pp_end
            b_out_pp = b_out_ov is not None and b_out_ov <= pp_end
            a_out_10 = a_out_ov is not None and a_out_ov <= 10
            b_out_10 = b_out_ov is not None and b_out_ov <= 10
            a_out_2 = a_out_ov is not None and a_out_ov <= 2
            b_out_2 = b_out_ov is not None and b_out_ov <= 2
            a_out_3 = a_out_ov is not None and a_out_ov <= 3
            b_out_3 = b_out_ov is not None and b_out_ov <= 3
            a_runs = p_tempo.get(a_id, {}).get("runs", 0)
            a_balls = p_tempo.get(a_id, {}).get("balls", 0)
            b_runs = p_tempo.get(b_id, {}).get("runs", 0)
            b_balls = p_tempo.get(b_id, {}).get("balls", 0)
            pp_pa = inn_phase_lookup.get("powerplay", {})
            mid_pa = inn_phase_lookup.get("middle", {})
            dth_pa = inn_phase_lookup.get("death", {})
            # Remaining batting contribution = team total minus both openers' runs minus extras
            rem_bat = max(0, cum_runs - a_runs - b_runs - tot_extras)
            opening_rows.append((
                mid, inn_idx, comp, season, dt, gender, cfmt, stage_group, venue,
                bat_team, bowl_team, bat_first, is_standard,
                f"{a_id}|{b_id}", a_id, a_name, b_id, b_name,
                st1["runs"], st1["legal_balls"], st1["fours"], st1["sixes"],
                first_wkt_over, first_wkt_ball,
                int(a_out is not None), a_out_ov, a_out_b, a_runs, a_balls,
                int(b_out is not None), b_out_ov, b_out_b, b_runs, b_balls,
                int(not a_out_pp and not b_out_pp),
                int(a_out_pp and not b_out_pp),
                int(b_out_pp and not a_out_pp),
                int(a_out_pp and b_out_pp),
                int(not a_out_10 and not b_out_10),
                int(a_out_2 or b_out_2),
                int(a_out_3 and b_out_3),
                pp_pa.get("runs", 0), pp_pa.get("wickets", 0), pp_pa.get("legal_balls", 0),
                mid_pa.get("runs", 0), mid_pa.get("legal_balls", 0),
                dth_pa.get("runs", 0), dth_pa.get("legal_balls", 0),
                cum_runs, cum_wkts, cum_legal, rem_bat, inn_target, won_bat, result,
            ))

        innings_summary[inn_idx] = {
            "team": bat_team, "opponent": bowl_team, "innings": inn_idx, "bat_first": bat_first,
            "won": won_bat, "runs": cum_runs, "wkts": cum_wkts, "legal": cum_legal,
            "bowler_runs": tot_bowler_runs, "bowler_wkts": tot_bowler_wkts, "extras": tot_extras,
            "phases": inn_phase_lookup,
            "top1_share": safe_div(bat_scores[0], cum_runs, 100.0) if bat_scores else None,
            "top2_share": safe_div(sum(bat_scores[:2]), cum_runs, 100.0) if bat_scores else None,
        }

    # Build gold_team_match_outcome rows (two sides per completed match)
    outcome_rows = []
    if 1 in innings_summary and 2 in innings_summary:
        for me_i, opp_i in ((1, 2), (2, 1)):
            me = innings_summary[me_i]
            opp = innings_summary[opp_i]
            diffs = {}
            phases_won = 0
            phases_cmp = 0
            for pname in ("powerplay", "middle", "death"):
                mp = me["phases"].get(pname)
                op = opp["phases"].get(pname)
                if mp and op and mp["legal_balls"] > 0 and op["legal_balls"] > 0:
                    d_rr = (mp["runs"] * 6.0 / mp["legal_balls"]) - (op["runs"] * 6.0 / op["legal_balls"])
                    diffs[pname] = round(d_rr, 4)
                    phases_cmp += 1
                    if d_rr > 0:
                        phases_won += 1
                else:
                    diffs[pname] = None
            won_toss = 1 if (toss_winner and toss_winner == me["team"]) else (0 if toss_winner else None)
            outcome_rows.append((
                mid, me["team"], opp["team"], comp, season, dt, gender, cfmt, venue,
                stage, stage_group, me["innings"], me["bat_first"], won_toss, toss_decision,
                is_standard, result, me["won"],
                me["runs"], me["wkts"], me["legal"],
                opp["runs"], opp["wkts"], opp["legal"],
                opp["bowler_runs"], opp["bowler_wkts"], opp["extras"],
                me["phases"].get("powerplay", {}).get("runs", 0),
                me["phases"].get("powerplay", {}).get("legal_balls", 0),
                me["phases"].get("powerplay", {}).get("wickets", 0),
                me["phases"].get("middle", {}).get("runs", 0),
                me["phases"].get("middle", {}).get("legal_balls", 0),
                me["phases"].get("middle", {}).get("wickets", 0),
                me["phases"].get("death", {}).get("runs", 0),
                me["phases"].get("death", {}).get("legal_balls", 0),
                me["phases"].get("death", {}).get("wickets", 0),
                opp["phases"].get("powerplay", {}).get("runs", 0),
                opp["phases"].get("powerplay", {}).get("legal_balls", 0),
                opp["phases"].get("powerplay", {}).get("wickets", 0),
                opp["phases"].get("middle", {}).get("runs", 0),
                opp["phases"].get("middle", {}).get("legal_balls", 0),
                opp["phases"].get("middle", {}).get("wickets", 0),
                opp["phases"].get("death", {}).get("runs", 0),
                opp["phases"].get("death", {}).get("legal_balls", 0),
                opp["phases"].get("death", {}).get("wickets", 0),
                diffs["powerplay"], diffs["middle"], diffs["death"],
                phases_won, phases_cmp, me["top1_share"], me["top2_share"],
            ))

    return (
        match_row, team_phase_rows, player_phase_rows,
        tempo_rows, opening_rows, partnership_rows, outcome_rows,
    )


def _rebuild_rollups(mart_db, competition):
    """Recompute additive season-phase, player-season-phase, season-performance, and phase-differential rollups."""
    # 1. gold_team_season_phase (both all-stages and league-only, both batting and bowling)
    mart_db.execute("DELETE FROM gold_team_season_phase WHERE competition=?", (competition,))
    rows = mart_db.execute(
        """SELECT season, gender, canonical_format, stage_group, batting_team, bowling_team, phase,
                  is_standard, complete_phase, won_batting,
                  runs, bowler_charged_runs, legal_balls, batter_balls, wickets, bowler_wickets,
                  dots, fours, sixes, boundary_runs, non_boundary_runs, non_boundary_balls,
                  rotation_balls, extras_total, wides, noballs, overs_bowled,
                  boundary_free_overs, multi_wicket_overs
           FROM gold_team_match_phase WHERE competition=?""",
        (competition,),
    ).fetchall()

    # League baseline run rates per (season, phase, stage_filter)
    league_num = defaultdict(lambda: [0, 0])
    buckets = defaultdict(lambda: {
        "n": 0, "comp": 0, "wins": 0, "dec": 0,
        "runs": 0, "bruns": 0, "lb": 0, "bb": 0, "wkts": 0, "bwkts": 0,
        "dots": 0, "fours": 0, "sixes": 0, "bnd_r": 0, "nb_r": 0, "nb_b": 0, "rot": 0,
        "ex": 0, "wd": 0, "nb": 0, "ov": 0, "bf_ov": 0, "mw_ov": 0, "scores": [],
        "gender": "", "cfmt": "",
    })
    for r in rows:
        (season, gender, cfmt, stage_grp, bat_t, bowl_t, phase,
         is_std, comp_ph, won_bat,
         runs, bruns, lb, bb, wkts, bwkts,
         dots, fours, sixes, bnd_r, nb_r, nb_b, rot,
         ex, wd, nb, ov, bf_ov, mw_ov) = r
        filters = ("all", "league") if stage_grp == "group" else ("all",)
        for sf in filters:
            league_num[season, phase, sf][0] += runs
            league_num[season, phase, sf][1] += lb
            for role, team_name, won_flag in (
                ("batting", bat_t, won_bat),
                ("bowling", bowl_t, (1 - won_bat) if won_bat is not None else None),
            ):
                b = buckets[season, team_name, phase, role, sf]
                b["gender"] = gender
                b["cfmt"] = cfmt
                b["n"] += 1
                b["comp"] += comp_ph
                if won_flag is not None:
                    b["dec"] += 1
                    b["wins"] += won_flag
                b["runs"] += runs
                b["bruns"] += bruns
                b["lb"] += lb
                b["bb"] += bb
                b["wkts"] += wkts
                b["bwkts"] += bwkts
                b["dots"] += dots
                b["fours"] += fours
                b["sixes"] += sixes
                b["bnd_r"] += bnd_r
                b["nb_r"] += nb_r
                b["nb_b"] += nb_b
                b["rot"] += rot
                b["ex"] += ex
                b["wd"] += wd
                b["nb"] += nb
                b["ov"] += ov
                b["bf_ov"] += bf_ov
                b["mw_ov"] += mw_ov
                if comp_ph:
                    b["scores"].append(runs)

    tsp_insert = []
    for (season, team, phase, role, sf), b in buckets.items():
        l_r, l_b = league_num[season, phase, sf]
        base_rr = safe_div(l_r, l_b, 6.0)
        rr = safe_div(b["runs"], b["lb"], 6.0)
        b_econ = safe_div(b["bruns"], b["lb"], 6.0)
        r_per_w = safe_div(b["runs"], b["wkts"], 1.0)
        b_avg = safe_div(b["bruns"], b["bwkts"], 1.0)
        b_sr = safe_div(b["lb"], b["bwkts"], 1.0)
        w_per_ov = safe_div(b["wkts"], b["lb"], 6.0)
        dot_pct = safe_div(b["dots"], b["lb"], 100.0)
        bnd_pct = safe_div(b["fours"] + b["sixes"], b["bb"], 100.0)
        bnd_share = safe_div(b["bnd_r"], b["runs"], 100.0)
        four_f = safe_div(b["fours"], b["bb"], 100.0)
        six_f = safe_div(b["sixes"], b["bb"], 100.0)
        rot_pct = safe_div(b["rot"], b["nb_b"], 100.0)
        nb_sr = safe_div(b["nb_r"], b["nb_b"], 100.0)
        scores = b["scores"]
        avg_sc = sum(scores) / len(scores) if scores else None
        med_sc = _median(scores)
        std_sc = _std(scores)
        rr_vs = (rr - base_rr) if (rr is not None and base_rr is not None) else None
        if role == "bowling" and rr_vs is not None:
            rr_vs = -rr_vs  # Positive = better than league average (lower economy)
        win_pct = safe_div(b["wins"], b["dec"], 100.0)
        tsp_insert.append((
            competition, season, b["gender"], b["cfmt"], team, phase, role, sf,
            b["n"], b["comp"], b["wins"], b["dec"],
            b["runs"], b["bruns"], b["lb"], b["bb"], b["wkts"], b["bwkts"],
            b["dots"], b["fours"], b["sixes"], b["bnd_r"], b["nb_r"], b["nb_b"], b["rot"],
            b["ex"], b["wd"], b["nb"], b["ov"], b["bf_ov"], b["mw_ov"],
            rr, b_econ, r_per_w, b_avg, b_sr, w_per_ov,
            dot_pct, bnd_pct, bnd_share, four_f, six_f, rot_pct, nb_sr,
            avg_sc, med_sc, std_sc, base_rr, rr_vs, win_pct,
        ))
    if tsp_insert:
        mart_db.executemany(
            "INSERT INTO gold_team_season_phase VALUES (" + ",".join("?" for _ in range(len(tsp_insert[0]))) + ")",
            tsp_insert,
        )

    # 2. gold_player_season_phase
    mart_db.execute("DELETE FROM gold_player_season_phase WHERE competition=?", (competition,))
    prows = mart_db.execute(
        """SELECT season, gender, canonical_format, player_id, player, team, phase,
                  batted, bat_runs, bat_balls, bat_outs, bat_dots, bat_fours, bat_sixes, bat_rotation_balls,
                  bowled, bowl_legal_balls, bowl_runs, bowl_wickets, bowl_dots, bowl_fours, bowl_sixes
           FROM gold_player_match_phase WHERE competition=?""",
        (competition,),
    ).fetchall()
    lg_bat = defaultdict(lambda: [0, 0])
    lg_bowl = defaultdict(lambda: [0, 0])
    pb = defaultdict(lambda: {
        "player": "", "team": "", "gender": "", "cfmt": "",
        "bi": 0, "br": 0, "bb": 0, "bo": 0, "bd": 0, "bf": 0, "bs": 0, "brot": 0,
        "wi": 0, "wlb": 0, "wr": 0, "ww": 0, "wd": 0, "wf": 0, "ws": 0,
    })
    for r in prows:
        (season, gender, cfmt, pid, pname, team, phase,
         batted, br, bb, bo, bd, bf, bs, brot,
         bowled, wlb, wr, ww, wd, wf, ws) = r
        lg_bat[season, phase][0] += br
        lg_bat[season, phase][1] += bb
        lg_bowl[season, phase][0] += wr
        lg_bowl[season, phase][1] += wlb
        acc = pb[season, pid, phase]
        acc["player"] = pname
        acc["team"] = team
        acc["gender"] = gender
        acc["cfmt"] = cfmt
        if batted:
            acc["bi"] += 1
            acc["br"] += br
            acc["bb"] += bb
            acc["bo"] += bo
            acc["bd"] += bd
            acc["bf"] += bf
            acc["bs"] += bs
            acc["brot"] += brot
        if bowled:
            acc["wi"] += 1
            acc["wlb"] += wlb
            acc["wr"] += wr
            acc["ww"] += ww
            acc["wd"] += wd
            acc["wf"] += wf
            acc["ws"] += ws

    psp_insert = []
    for (season, pid, phase), a in pb.items():
        l_sr = safe_div(*lg_bat[season, phase], 100.0)
        l_ec = safe_div(*lg_bowl[season, phase], 6.0)
        bat_sr = safe_div(a["br"], a["bb"], 100.0)
        bat_avg = safe_div(a["br"], a["bo"], 1.0)
        bat_dot = safe_div(a["bd"], a["bb"], 100.0)
        bat_bnd = safe_div(a["bf"] + a["bs"], a["bb"], 100.0)
        bat_six = safe_div(a["bs"], a["bb"], 100.0)
        bowl_ec = safe_div(a["wr"], a["wlb"], 6.0)
        bowl_av = safe_div(a["wr"], a["ww"], 1.0)
        bowl_sr = safe_div(a["wlb"], a["ww"], 1.0)
        bowl_dt = safe_div(a["wd"], a["wlb"], 100.0)
        psp_insert.append((
            competition, season, a["gender"], a["cfmt"], pid, a["player"], a["team"], phase,
            a["bi"], a["br"], a["bb"], a["bo"], a["bd"], a["bf"], a["bs"], a["brot"],
            bat_sr, bat_avg, bat_dot, bat_bnd, bat_six, l_sr,
            (bat_sr - l_sr) if (bat_sr is not None and l_sr is not None) else None,
            a["wi"], a["wlb"], a["wr"], a["ww"], a["wd"], a["wf"], a["ws"],
            bowl_ec, bowl_av, bowl_sr, bowl_dt, l_ec,
            (l_ec - bowl_ec) if (bowl_ec is not None and l_ec is not None) else None,
        ))
    if psp_insert:
        mart_db.executemany(
            "INSERT INTO gold_player_season_phase VALUES (" + ",".join("?" for _ in range(len(psp_insert[0]))) + ")",
            psp_insert,
        )

    # 3. gold_team_season_performance (strictly separating league stage from verified knockouts/Final!)
    mart_db.execute("DELETE FROM gold_team_season_performance WHERE competition=?", (competition,))
    m_rows = mart_db.execute(
        """SELECT match_id, season, gender, canonical_format, team1, team2, winner, result, stage, stage_group
           FROM mart_matches WHERE competition=?""",
        (competition,),
    ).fetchall()
    out_rows = mart_db.execute(
        """SELECT match_id, season, team, stage_group, won, result,
                  runs_for, wickets_lost, legal_balls_faced,
                  runs_against, wickets_taken, legal_balls_bowled,
                  pp_bat_runs, pp_bat_balls, mid_bat_runs, mid_bat_balls, death_bat_runs, death_bat_balls,
                  pp_bowl_runs, pp_bowl_balls, mid_bowl_runs, mid_bowl_balls, death_bowl_runs, death_bowl_balls,
                  top2_bat_share
           FROM gold_team_match_outcome WHERE competition=?""",
        (competition,),
    ).fetchall()
    out_by_mt = {(r[0], r[2]): r for r in out_rows}
    season_has_final = defaultdict(int)
    ts = defaultdict(lambda: {
        "gender": "", "cfmt": "", "tot": 0, "lg_m": 0, "lg_w": 0, "lg_l": 0, "lg_nr": 0,
        "playoff": 0, "finalist": 0, "champ": 0,
        "rf": 0, "bf": 0, "ra": 0, "ba": 0,
        "pp_br": 0, "pp_bb": 0, "pp_wr": 0, "pp_wb": 0,
        "md_br": 0, "md_bb": 0, "md_wr": 0, "md_wb": 0,
        "dt_br": 0, "dt_bb": 0, "dt_wr": 0, "dt_wb": 0,
        "top2_shares": [],
    })
    for mid, season, gender, cfmt, t1, t2, winner, result, stage, stage_grp in m_rows:
        is_final = (stage == "Final")
        if is_final:
            season_has_final[season] = 1
        for team in (t1, t2):
            acc = ts[season, team]
            acc["gender"] = gender
            acc["cfmt"] = cfmt
            acc["tot"] += 1
            if stage_grp == "knockout":
                acc["playoff"] = 1
            if is_final:
                acc["finalist"] = 1
                if result == "win" and winner == team:
                    acc["champ"] = 1
            if stage_grp == "group":
                acc["lg_m"] += 1
                if result == "win" and winner == team:
                    acc["lg_w"] += 1
                elif result == "win" and winner:
                    acc["lg_l"] += 1
                else:
                    acc["lg_nr"] += 1
                o = out_by_mt.get((mid, team))
                if o:
                    (_, _, _, _, _, _, rf, wl, lbf, ra, wt, lbb,
                     pp_br, pp_bb, md_br, md_bb, dt_br, dt_bb,
                     pp_wr, pp_wb, md_wr, md_wb, dt_wr, dt_wb, top2) = o
                    # Cricket NRR rule: all-out innings count full quota overs (120 balls in T20, 300 in ODI).
                    quota_b = 120 if cfmt in ("T20", "IT20") else 300 if cfmt in ("ODI", "ODM") else lbf
                    acc["rf"] += rf
                    acc["bf"] += quota_b if wl >= 10 else lbf
                    acc["ra"] += ra
                    acc["ba"] += quota_b if wt >= 10 else lbb
                    acc["pp_br"] += pp_br; acc["pp_bb"] += pp_bb
                    acc["pp_wr"] += pp_wr; acc["pp_wb"] += pp_wb
                    acc["md_br"] += md_br; acc["md_bb"] += md_bb
                    acc["md_wr"] += md_wr; acc["md_wb"] += md_wb
                    acc["dt_br"] += dt_br; acc["dt_bb"] += dt_bb
                    acc["dt_wr"] += dt_wr; acc["dt_wb"] += dt_wb
                    if top2 is not None:
                        acc["top2_shares"].append(top2)

    # Rank teams within each season by league points proxy (2*W + 1*NR_tie, NRR tiebreak),
    # plus batting RR rank and bowling RR rank (strictly league-stage only!).
    by_season = defaultdict(list)
    for (season, team), a in ts.items():
        dec = a["lg_w"] + a["lg_l"]
        bat_rr = safe_div(a["rf"], a["bf"], 6.0)
        bowl_rr = safe_div(a["ra"], a["ba"], 6.0)
        nrr = (bat_rr - bowl_rr) if (bat_rr is not None and bowl_rr is not None) else None
        pts = 2 * a["lg_w"] + a["lg_nr"]
        pp_d = (safe_div(a["pp_br"], a["pp_bb"], 6.0) - safe_div(a["pp_wr"], a["pp_wb"], 6.0)) if (a["pp_bb"] and a["pp_wb"]) else None
        md_d = (safe_div(a["md_br"], a["md_bb"], 6.0) - safe_div(a["md_wr"], a["md_wb"], 6.0)) if (a["md_bb"] and a["md_wb"]) else None
        dt_d = (safe_div(a["dt_br"], a["dt_bb"], 6.0) - safe_div(a["dt_wr"], a["dt_wb"], 6.0)) if (a["dt_bb"] and a["dt_wb"]) else None
        top2_c = sum(a["top2_shares"]) / len(a["top2_shares"]) if a["top2_shares"] else None
        by_season[season].append({
            "season": season, "team": team, "a": a, "win_pct": safe_div(a["lg_w"], dec, 100.0),
            "nrr": nrr, "pts": pts, "bat_rr": bat_rr, "bowl_rr": bowl_rr,
            "pp_d": pp_d, "md_d": md_d, "dt_d": dt_d, "top2_c": top2_c,
        })

    perf_insert = []
    for season, items in by_season.items():
        tbl_order = sorted(items, key=lambda x: (-x["pts"], -(x["nrr"] or -99.0), x["team"]))
        bat_order = sorted(items, key=lambda x: (-(x["bat_rr"] or -99.0), x["team"]))
        bowl_order = sorted(items, key=lambda x: (x["bowl_rr"] if x["bowl_rr"] is not None else 99.0, x["team"]))
        tbl_r = {x["team"]: idx for idx, x in enumerate(tbl_order, 1)}
        bat_r = {x["team"]: idx for idx, x in enumerate(bat_order, 1)}
        bowl_r = {x["team"]: idx for idx, x in enumerate(bowl_order, 1)}
        for x in items:
            a = x["a"]
            perf_insert.append((
                competition, season, a["gender"], a["cfmt"], x["team"],
                a["tot"], a["lg_m"], a["lg_w"], a["lg_l"], a["lg_nr"],
                x["win_pct"], x["nrr"], x["pts"], tbl_r[x["team"]],
                a["playoff"], a["finalist"], a["champ"], season_has_final[season],
                x["bat_rr"], x["bowl_rr"], x["nrr"],
                x["pp_d"], x["md_d"], x["dt_d"], x["top2_c"],
                bat_r[x["team"]], bowl_r[x["team"]],
            ))
    if perf_insert:
        mart_db.executemany(
            "INSERT INTO gold_team_season_performance VALUES (" + ",".join("?" for _ in range(len(perf_insert[0]))) + ")",
            perf_insert,
        )

    # 4. gold_phase_differential (season x team x phase x stage_filter with completed-only bias diagnostic)
    mart_db.execute("DELETE FROM gold_phase_differential WHERE competition=?", (competition,))
    mp_rows = mart_db.execute(
        """SELECT match_id, season, stage_group, phase, batting_team, bowling_team,
                  runs, legal_balls, batter_balls, wickets, dots, fours, sixes, extras_total,
                  complete_phase, won_batting
           FROM gold_team_match_phase WHERE competition=? AND is_standard=1""",
        (competition,),
    ).fetchall()
    by_mph = defaultdict(list)
    for r in mp_rows:
        by_mph[r[0], r[3]].append(r)

    pd_acc = defaultdict(lambda: {
        "m_all": 0, "m_comp": 0,
        "br": 0, "bb": 0, "bbb": 0, "bw": 0, "bd": 0, "bf": 0, "bs": 0, "bex": 0,
        "wr": 0, "wb": 0, "wbb": 0, "ww": 0, "wd": 0, "wf": 0, "ws": 0, "wex": 0,
        "cbr": 0, "cbb": 0, "cwr": 0, "cwb": 0,
        "win_ph_w": 0, "win_ph_n": 0, "los_ph_w": 0, "los_ph_n": 0,
    })
    for (mid, phase), pair_rows in by_mph.items():
        if len(pair_rows) != 2:
            continue
        r1, r2 = pair_rows
        for me, opp in ((r1, r2), (r2, r1)):
            season, stage_grp = me[1], me[2]
            team = me[4]
            both_comp = int(me[14] == 1 and opp[14] == 1)
            won_match = me[15]
            me_rr = safe_div(me[6], me[7], 6.0)
            op_rr = safe_div(opp[6], opp[7], 6.0)
            filters = ("all", "league") if stage_grp == "group" else ("all",)
            for sf in filters:
                d = pd_acc[season, team, phase, sf]
                d["m_all"] += 1
                d["br"] += me[6]; d["bb"] += me[7]; d["bbb"] += me[8]; d["bw"] += me[9]
                d["bd"] += me[10]; d["bf"] += me[11]; d["bs"] += me[12]; d["bex"] += opp[13]
                d["wr"] += opp[6]; d["wb"] += opp[7]; d["wbb"] += opp[8]; d["ww"] += opp[9]
                d["wd"] += opp[10]; d["wf"] += opp[11]; d["ws"] += opp[12]; d["wex"] += me[13]
                if both_comp:
                    d["m_comp"] += 1
                    d["cbr"] += me[6]; d["cbb"] += me[7]
                    d["cwr"] += opp[6]; d["cwb"] += opp[7]
                if won_match is not None and me_rr is not None and op_rr is not None and me_rr != op_rr:
                    if me_rr > op_rr:
                        d["win_ph_n"] += 1
                        d["win_ph_w"] += won_match
                    else:
                        d["los_ph_n"] += 1
                        d["los_ph_w"] += won_match

    pd_insert = []
    for (season, team, phase, sf), d in pd_acc.items():
        bat_rr = safe_div(d["br"], d["bb"], 6.0)
        bowl_rr = safe_div(d["wr"], d["wb"], 6.0)
        rr_diff = (bat_rr - bowl_rr) if (bat_rr is not None and bowl_rr is not None) else None
        c_bat_rr = safe_div(d["cbr"], d["cbb"], 6.0)
        c_bowl_rr = safe_div(d["cwr"], d["cwb"], 6.0)
        c_diff = (c_bat_rr - c_bowl_rr) if (c_bat_rr is not None and c_bowl_rr is not None) else None
        bat_w_inn = safe_div(d["bw"], d["m_all"])
        bowl_w_inn = safe_div(d["ww"], d["m_all"])
        # Positive wicket_diff = took more wickets than lost
        wkt_diff = (bowl_w_inn - bat_w_inn) if (bat_w_inn is not None and bowl_w_inn is not None) else None
        bnd_diff = (safe_div(d["bf"] + d["bs"], d["bbb"], 100.0) - safe_div(d["wf"] + d["ws"], d["wbb"], 100.0)) if (d["bbb"] and d["wbb"]) else None
        six_diff = (safe_div(d["bs"], d["bbb"], 100.0) - safe_div(d["ws"], d["wbb"], 100.0)) if (d["bbb"] and d["wbb"]) else None
        # Positive dot_diff = bowled more dots than faced
        dot_diff = (safe_div(d["wd"], d["wb"], 100.0) - safe_div(d["bd"], d["bb"], 100.0)) if (d["wb"] and d["bb"]) else None
        # Extras diff: extras received minus extras conceded per match
        ex_diff = safe_div(d["wex"] - d["bex"], d["m_all"])
        net_runs = safe_div(d["br"] - d["wr"], d["m_all"])
        bias_gap = (c_diff - rr_diff) if (c_diff is not None and rr_diff is not None) else 0.0
        drop_pct = 100.0 * (d["m_all"] - d["m_comp"]) / d["m_all"] if d["m_all"] else 0.0
        note = (
            f"Completed-both subset drops {d['m_all'] - d['m_comp']}/{d['m_all']} "
            f"({drop_pct:.0f}%) matches (early chases/all-outs); RR diff shifts {bias_gap:+.2f}."
        )
        pd_insert.append((
            competition, season, team, phase, sf, d["m_all"], d["m_comp"],
            bat_rr, bowl_rr, rr_diff, bat_w_inn, bowl_w_inn, wkt_diff,
            bnd_diff, six_diff, dot_diff, ex_diff, net_runs,
            safe_div(d["win_ph_w"], d["win_ph_n"], 100.0),
            safe_div(d["los_ph_w"], d["los_ph_n"], 100.0),
            c_diff, note,
        ))
    if pd_insert:
        mart_db.executemany(
            "INSERT INTO gold_phase_differential VALUES (" + ",".join("?" for _ in range(len(pd_insert[0]))) + ")",
            pd_insert,
        )


def build_mart(
    root,
    out_path,
    *,
    competitions=("Indian Premier League",),
    before=None,
    archives=None,
    policy=None,
    bilateral_allowlist=None,
):
    """Incrementally build or refresh the Strategic Research Mart for one or more competitions."""
    from .competition_policy import load_policy as _load_policy
    from .coverage_profile import (
        CoverageIndex,
        build_coverage_profiles,
        persist_coverage_profiles,
    )

    root = Path(root)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    catalog_path = root / "analytics.sqlite"
    archive_paths = (
        list(archives)
        if archives is not None
        else sorted((root / "landing").glob("*/source.zip"), key=lambda p: (-p.stat().st_size, str(p)))
    )
    active_policy = (
        policy.with_allowlist(bilateral_allowlist)
        if policy is not None
        else _load_policy(root, bilateral_allowlist=bilateral_allowlist)
    )

    with closing(sqlite3.connect(catalog_path.resolve().as_uri() + "?mode=ro", uri=True)) as cat:
        cat.row_factory = sqlite3.Row
        cat_ver = cat.execute("SELECT version FROM checkpoint").fetchone()[0]
        if competitions == "always_on" or competitions == ("always_on",):
            # Discover every always-on league and marquee ICC tournament (plus allowlisted bilaterals)
            discovered = []
            for r in cat.execute(
                """SELECT DISTINCT competition, level, gender, format, team1, team2, date
                   FROM matches WHERE competition IS NOT NULL AND competition != ''"""
            ):
                ok, _tier, _reason = active_policy.is_allowed(
                    competition=r["competition"],
                    level=r["level"],
                    gender=r["gender"],
                    fmt=r["format"],
                    team1=r["team1"],
                    team2=r["team2"],
                    match_date=r["date"],
                )
                if ok and r["competition"] not in discovered:
                    discovered.append(r["competition"])
            competitions = tuple(sorted(discovered))
        coverage_profiles = build_coverage_profiles(
            cat,
            policy=active_policy,
            archives=archive_paths,
            as_of=before,
        )
        comp_ph = ",".join("?" for _ in competitions)
        date_sql = "AND d.end_date < ?" if before else ""
        params = list(competitions) + ([before] if before else [])
        meta_rows = (
            [
                dict(r)
                for r in cat.execute(
                    f"""SELECT m.match_id, m.sha256, m.date, d.end_date, m.year, m.season,
                               m.competition, m.level, m.format, m.gender, m.balls_per_over,
                               m.venue, m.team1, m.team2, m.winner, m.result,
                               mc.stage, mc.canonical_format, mc.toss_winner, mc.toss_decision,
                               ct.method, ct.scheduled, ct.target_overs, ct.target_runs
                        FROM matches m
                        JOIN match_dates d USING(match_id)
                        JOIN match_context mc USING(match_id)
                        LEFT JOIN chase_targets ct USING(match_id)
                        WHERE m.competition IN ({comp_ph})
                          AND NOT EXISTS (SELECT 1 FROM lineup_conflicts lc WHERE lc.match_id=m.match_id)
                          {date_sql}
                        ORDER BY m.date, m.match_id""",
                    tuple(params),
                ).fetchall()
            ]
            if competitions
            else []
        )

    with closing(sqlite3.connect(out_path)) as mart:
        mart.execute("PRAGMA foreign_keys = ON")
        mart.executescript(MART_SCHEMA)
        existing = dict(mart.execute("SELECT match_id, sha256 FROM mart_matches").fetchall())
        wanted = {m["match_id"]: m for m in meta_rows}
        to_load = {
            mid: m["sha256"]
            for mid, m in wanted.items()
            if existing.get(mid) != m["sha256"]
        }
        # Remove matches in target competitions that were dropped or revised
        changed_comps = set()
        if to_load:
            docs = {}
            try:
                for mid, doc in sources(to_load, archive_paths):
                    docs[mid] = doc
            except ValueError:
                pass
            missing = sorted(set(to_load) - set(docs))
            with mart:
                for mid, doc in docs.items():
                    meta = wanted[mid]
                    changed_comps.add(meta["competition"])
                    mart.execute("DELETE FROM mart_matches WHERE match_id=?", (mid,))
                    (m_row, tp_rows, pp_rows, t_rows, op_rows, p_rows, o_rows) = _extract_match_rows(meta, doc)
                    mart.execute(
                        "INSERT INTO mart_matches VALUES (" + ",".join("?" for _ in range(len(m_row))) + ")",
                        m_row,
                    )
                    for tbl, rows_list in (
                        ("gold_team_match_phase", tp_rows),
                        ("gold_player_match_phase", pp_rows),
                        ("player_match_tempo", t_rows),
                        ("gold_opening_pair_performance", op_rows),
                        ("gold_batting_partnerships", p_rows),
                        ("gold_team_match_outcome", o_rows),
                    ):
                        if rows_list:
                            mart.executemany(
                                f"INSERT INTO {tbl} VALUES (" + ",".join("?" for _ in range(len(rows_list[0]))) + ")",
                                rows_list,
                            )
        else:
            missing = []

        # Rebuild season rollups for any competition with new/revised data or empty rollups
        with mart:
            for comp in competitions:
                has_roll = mart.execute(
                    "SELECT 1 FROM gold_team_season_performance WHERE competition=? LIMIT 1",
                    (comp,),
                ).fetchone()
                if comp in changed_comps or not has_roll:
                    _rebuild_rollups(mart, comp)
            mart.execute(
                "INSERT OR REPLACE INTO mart_meta VALUES ('schema_version', ?)",
                (str(MART_SCHEMA_VERSION),),
            )
            mart.execute(
                "INSERT OR REPLACE INTO mart_meta VALUES ('catalog_version', ?)",
                (str(cat_ver),),
            )
        cov_count = persist_coverage_profiles(mart, coverage_profiles)

        counts = {
            t: mart.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in GOLD_TABLES
        }
        counts["coverage_profiles"] = cov_count

    return {
        "mart_path": str(out_path),
        "competitions": list(competitions),
        "catalog_version": cat_ver,
        "matches_total": len(wanted),
        "matches_loaded": len(to_load) - len(missing),
        "matches_skipped_unchanged": len(wanted) - len(to_load),
        "missing_archives": missing,
        "coverage_summary": CoverageIndex(coverage_profiles).summary(),
        "table_counts": counts,
    }


def export_gold_datasets(mart_path, out_dir, *, tables=GOLD_TABLES, include_coverage=False):
    """Export Gold tables to CSV and JSON for Python, SQL, PySpark, Power BI, and Fabric."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    exported = {}
    with closing(sqlite3.connect(Path(mart_path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        export_list = list(tables)
        if include_coverage and "coverage_profiles" not in export_list and db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='coverage_profiles'"
        ).fetchone():
            export_list.append("coverage_profiles")
        for tbl in export_list:
            cur = db.execute(f"SELECT * FROM {tbl}")
            cols = [d[0] for d in cur.description]
            rows = [dict(r) for r in cur.fetchall()]
            csv_path = out_dir / f"{tbl}.csv"
            with csv_path.open("w", encoding="utf-8", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=cols)
                w.writeheader()
                w.writerows(rows)
            json_path = out_dir / f"{tbl}.json"
            json_path.write_text(
                json.dumps({"table": tbl, "rows": len(rows), "data": rows}, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            exported[tbl] = {"rows": len(rows), "csv": str(csv_path), "json": str(json_path)}
    return exported


def main(argv=None):
    from .competition_policy import allowlist_from_cli, load_policy as _load_policy

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--out", type=Path, default=Path("data/strategic/research_mart.sqlite"))
    p.add_argument("--competition", action="append", help="Competition name (repeatable; default IPL)")
    p.add_argument("--scope", choices=("custom", "always-on"), default="custom",
                   help="Use 'always-on' to load all Cricsheet leagues + marquee ICC tournaments (plus allowlisted bilaterals)")
    p.add_argument("--allow-bilateral-series", action="append")
    p.add_argument("--allow-bilateral-teams", action="append")
    p.add_argument("--allow-bilateral-window", action="append")
    p.add_argument("--before", help="Exclusive end_date cutoff (YYYY-MM-DD)")
    p.add_argument("--export-dir", type=Path, help="Optional directory to export CSV/JSON Gold tables")
    args = p.parse_args(argv)
    allowlist = allowlist_from_cli(
        series=args.allow_bilateral_series,
        teams=args.allow_bilateral_teams,
        windows=args.allow_bilateral_window,
    )
    pol = _load_policy(args.root, bilateral_allowlist=allowlist)
    comps = "always_on" if args.scope == "always-on" else (tuple(args.competition) if args.competition else ("Indian Premier League",))
    res = build_mart(args.root, args.out, competitions=comps, before=args.before, policy=pol)
    if args.export_dir:
        res["exported"] = export_gold_datasets(args.out, args.export_dir, include_coverage=True)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
