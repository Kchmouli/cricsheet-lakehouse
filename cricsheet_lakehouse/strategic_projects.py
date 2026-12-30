"""End-to-End Runner for the Five Flagship IPL Strategic Research Projects.

Executes all five acceptance research projects on verified local archives,
materializes all 15 Gold tables in research_mart.sqlite, exports CSV/JSON
datasets, renders editorial SVG visualizations, writes five Markdown research
reports, builds the interactive Strategic Research Explorer (dashboard.html),
and records runtime & peak memory benchmarks.
"""

import argparse
import json
import sqlite3
import time
import tracemalloc
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import strategic_analytics as sa
from . import strategic_dashboard as sd
from . import strategic_editorial as se
from . import strategic_hypotheses as sh
from . import strategic_mart as sm

IPL = "Indian Premier League"
BBL = "Big Bash League"
WPL = "Women's Premier League"


def _find_player_id(db, competition, name_like):
    row = db.execute(
        """SELECT player_id, MAX(player), COUNT(*) n
           FROM player_match_tempo
           WHERE competition=? AND player LIKE ?
           GROUP BY player_id ORDER BY n DESC LIMIT 1""",
        (competition, name_like),
    ).fetchone()
    return (row[0], row[1]) if row else (None, None)


def _md_table(headers, rows):
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for r in rows:
        lines.append("| " + " | ".join(str(x if x is not None else "—") for x in r) + " |")
    return "\n".join(lines)


def _write_project_1(db, out_dir, chart_dir):
    """Project 1: Virat Kohli's batting evolution and RCB's championship seasons."""
    kohli_id, kohli_name = _find_player_id(db, IPL, "%Kohli%")
    ev = sa.player_evolution(db, IPL, kohli_id, team_filter="Royal Challengers Bengaluru")
    hyp = sh.investigate_player_transformation(db, IPL, kohli_id, team_filter="Royal Challengers Bengaluru")
    rcb_perf = [
        dict(r)
        for r in db.execute(
            """SELECT season, league_wins, league_losses, league_win_pct, league_nrr,
                      league_table_rank, playoff_qualified, finalist, champion,
                      bat_rr_league, bowl_rr_league, pp_rr_diff, mid_rr_diff, death_rr_diff,
                      top2_bat_concentration, bat_rank_league, bowl_rank_league
               FROM gold_team_season_performance
               WHERE competition=? AND team='Royal Challengers Bengaluru'
               ORDER BY season""",
            (IPL,),
        ).fetchall()
    ]
    # RCB performance in matches with Kohli < 20 vs 50+ across 2023-2026 vs 2016-2022
    recent_inns = [
        dict(r)
        for r in db.execute(
            """SELECT season, runs, balls, won, innings_total_runs, team_runs_on_crease, team_balls_on_crease
               FROM player_match_tempo
               WHERE competition=? AND player_id=? AND team='Royal Challengers Bengaluru'""",
            (IPL, kohli_id),
        ).fetchall()
    ]
    champ_seasons = {r["season"] for r in rcb_perf if r["champion"]}
    pre_s = {"2019", "2020/21", "2021", "2022", "2023", "2024"} - champ_seasons

    def _era_split(s_set):
        sub = [x for x in recent_inns if x["season"] in s_set]
        if not sub:
            return {}
        lo = [x for x in sub if x["runs"] < 20 and x["won"] is not None]
        hi = [x for x in sub if x["runs"] >= 40 and x["won"] is not None]
        return {
            "innings": len(sub),
            "runs": sum(x["runs"] for x in sub),
            "sr": round(sm.safe_div(sum(x["runs"] for x in sub), sum(x["balls"] for x in sub), 100.0), 1),
            "win_pct_when_under_20": round(100.0 * sum(x["won"] for x in lo) / len(lo), 1) if lo else None,
            "n_under_20": len(lo),
            "win_pct_when_40_plus": round(100.0 * sum(x["won"] for x in hi) / len(hi), 1) if hi else None,
            "n_40_plus": len(hi),
        }

    era_pre = _era_split(pre_s)
    era_ch = _era_split(champ_seasons)

    svg = sd.svg_line_chart(
        "Virat Kohli Strike Rate vs Contemporary IPL Average (2008–2026)",
        "Additive seasonal strike rate (min 100 balls) compared against league-wide IPL tempo",
        [s["season"] for s in ev["seasonal"]],
        [
            {"name": "Virat Kohli SR", "values": [s["strike_rate"] for s in ev["seasonal"]], "color": sd.PALETTE["red"]},
            {"name": "IPL League Avg SR", "values": [s["league_avg_sr"] for s in ev["seasonal"]], "color": sd.PALETTE["teal"], "dashed": True},
            {"name": "Kohli Powerplay SR", "values": [s["pp_sr"] for s in ev["seasonal"]], "color": sd.PALETTE["amber"]},
        ],
        y_label="Strike Rate",
        marker_x=(ev["change_point_raw_sr"] or {}).get("split_season"),
    )
    (chart_dir / "project_1_kohli_evolution.svg").write_text(svg, encoding="utf-8")

    # Report
    recent_rows = [
        [
            s["season"], s["innings"], s["runs"], s["strike_rate"], s["league_avg_sr"],
            f"{s['sr_vs_league']:+.1f}" if s["sr_vs_league"] is not None else "—",
            s["pp_sr"], s["mid_sr"], s["six_freq"], s["dot_pct"], s["b1_10_sr"], s["team_rr_on_crease"],
        ]
        for s in ev["seasonal"][-8:]
    ]
    rcb_rows = [
        [
            r["season"], f"{r['league_wins']}-{r['league_losses']}", f"{r['league_nrr']:+.3f}",
            r["bat_rank_league"], r["bowl_rank_league"],
            f"{r['pp_rr_diff']:+.2f}" if r["pp_rr_diff"] is not None else "—",
            f"{r['mid_rr_diff']:+.2f}" if r["mid_rr_diff"] is not None else "—",
            f"{r['death_rr_diff']:+.2f}" if r["death_rr_diff"] is not None else "—",
            "Champion" if r["champion"] else ("Playoffs" if r["playoff_qualified"] else "League"),
        ]
        for r in rcb_perf[-8:]
    ]
    md = f"""# Project 1 — Virat Kohli's Batting Evolution and RCB's Championship Seasons

**Player:** {kohli_name} (`{kohli_id}`) · **Team:** Royal Challengers Bengaluru · **Sample:** {ev['career_innings']} IPL innings, {ev['career_runs']:,} runs ({ev['seasonal'][0]['season']}–{ev['seasonal'][-1]['season']})  
**Hypothesis Verdict:** **{hyp['verdict']}**

## Executive Summary

{hyp['short_answer']}

- **RCB Championship Seasons Verified:** {', '.join(sorted(champ_seasons))} (verified from `match_context.stage = 'Final'`).
- **Automated Change Point (Raw SR):** Split at **{ev['change_point_raw_sr']['split_season']}** (`{ev['change_point_raw_sr']['before_mean']}` → `{ev['change_point_raw_sr']['after_mean']}`, `{ev['change_point_raw_sr']['delta']:+.1f}` SR points).
- **League-Adjusted Change Point:** Split at **{ev['change_point_league_adjusted_sr']['split_season']}** (`{ev['change_point_league_adjusted_sr']['before_mean']:+.1f}` → `{ev['change_point_league_adjusted_sr']['after_mean']:+.1f}` vs contemporary league SR).
- **RCB Without Big Kohli Contributions:** In pre-title seasons (`{', '.join(sorted(pre_s))}`), RCB won **{era_pre.get('win_pct_when_under_20')}%** (`n={era_pre.get('n_under_20')}`) when Kohli made `< 20`; in championship seasons (`{', '.join(sorted(champ_seasons))}`), RCB won **{era_ch.get('win_pct_when_under_20')}%** (`n={era_ch.get('n_under_20')}`) when Kohli made `< 20` — showing whether squad depth & bowling also transformed alongside Kohli's tempo.

## Kohli Seasonal Evolution (Last 8 IPL Seasons)

{_md_table(['Season', 'Inn', 'Runs', 'SR', 'Lg SR', 'vs Lg', 'PP SR', 'Mid SR', '6s/100b', 'Dot%', 'B1-10 SR', 'Team RR On'], recent_rows)}

## RCB Team Development (League-Stage Only, Last 8 Seasons)

{_md_table(['Season', 'W-L', 'NRR', 'Bat Rk', 'Bowl Rk', 'PP Diff', 'Mid Diff', 'Death Diff', 'Finish'], rcb_rows)}

## Limitations & Competing Explanations

- **Pace vs Spin Blocked:** {ev['pace_vs_spin_status']}
- **Era Inflation & Impact Player:** IPL league-wide strike rates jumped after 2023; comparing Kohli's raw SR without subtracting contemporary league SR overstates individual change.
- **No Causal Attribution:** Kohli's faster powerplay/middle tempo coincided with RCB's improved bowling rankings and lower-order depth in championship seasons; this evidence supports association, not single-factor causation.

## Reproducible Command

```powershell
.\\.venv\\Scripts\\python.exe -m cricsheet_lakehouse.strategic_projects --root data --out data/strategic
```
"""
    (out_dir / "project_1_kohli_rcb.md").write_text(md, encoding="utf-8")
    return {"evolution": ev, "hypothesis": hyp, "rcb_perf": rcb_perf, "era_pre": era_pre, "era_champ": era_ch, "svg": svg}


def _write_project_2(db, out_dir, chart_dir):
    """Project 2: How dependent are Sunrisers Hyderabad on Abhishek Sharma and Travis Head?"""
    abh_id, _ = _find_player_id(db, IPL, "%Abhishek Sharma%")
    head_id, _ = _find_player_id(db, IPL, "%Head%")
    sc = sa.opening_pair_scenarios(db, IPL, "Sunrisers Hyderabad", abh_id, head_id)
    hyp = sh.investigate_opening_dependency(db, IPL, "Sunrisers Hyderabad", abh_id, head_id)

    bar_items = [
        {
            "label": s["scenario_name"],
            "value": s["win_pct"],
            "ci": [s["ci_low"], s["ci_high"]],
            "note": f"n={s['matches']}",
            "color": sd.PALETTE["teal"] if (s["win_pct"] or 0) >= (sc["overall"]["win_pct"] or 50) else sd.PALETTE["red"],
        }
        for s in sc["scenarios"]
    ]
    bm_other = sc["benchmarks"]["other_teams_both_openers_out_pp_same_seasons"]
    bar_items.append({
        "label": f"Benchmark: Other IPL both out PP ({sc['seasons'][0]}–{sc['seasons'][-1]})",
        "value": bm_other["win_pct"],
        "ci": [bm_other["ci_low"], bm_other["ci_high"]],
        "note": f"n={bm_other['matches']}",
        "color": sd.PALETTE["amber"],
    })
    svg = sd.svg_horizontal_bars(
        "SRH Win Rate Across Abhishek Sharma & Travis Head Scenarios (IPL 2024–2026)",
        "Win percentage with 95% Wilson confidence intervals vs overall pair win rate and same-era league benchmark",
        bar_items,
        value_suffix="%",
        baseline=sc["overall"]["win_pct"],
        ci_key="ci",
    )
    (chart_dir / "project_2_srh_dependency.svg").write_text(svg, encoding="utf-8")

    sc_rows = [
        [
            s["scenario_name"], s["matches"], f"{s['wins']}-{s['losses']}" + (f" ({s['ties_nr']} NR)" if s["ties_nr"] else ""),
            f"{s['win_pct']}%" if s["win_pct"] is not None else "—",
            f"[{s['ci_low']}%, {s['ci_high']}%]" if s["ci_low"] is not None else "—",
            f"{s['win_rate_diff_pp']:+.1f}" if s["win_rate_diff_pp"] is not None else "—",
            s["avg_pp_score"], s["avg_mid_rr"], s["avg_death_rr"], s["avg_remaining_bat_runs"],
        ]
        for s in sc["scenarios"]
    ]
    peer_rows = [
        [p["team"], p["pair"], p["matches"], p["avg_stand"], f"{p['overall_win_pct']}%", p["both_out_pp_n"], f"{p['both_out_pp_win_pct']}%", f"{p['at_least_one_survives_pp_win_pct']}%", f"{p['dependency_gap_pp']:+.1f}"]
        for p in sc["peer_opening_pairs"][:10]
    ]
    md = f"""# Project 2 — How Dependent Are Sunrisers Hyderabad on Abhishek Sharma & Travis Head?

**Opening Pair:** {sc['batter_a']['name']} (`{sc['batter_a']['player_id']}`) & {sc['batter_b']['name']} (`{sc['batter_b']['player_id']}`)  
**Sample:** {sc['overall']['matches']} IPL matches opening together ({', '.join(sc['seasons'])}) · Overall win rate: **{sc['overall']['win_pct']}%** ({sc['overall']['wins']}/{sc['overall']['decided']}) · Avg stand: **{sc['overall']['avg_stand_runs']}** runs ({sc['overall']['avg_stand_balls']} balls)  
**Hypothesis Verdict:** **{hyp['verdict']}**

## Executive Summary

{hyp['short_answer']}

## All 10 Opening-Pair Scenarios (With 95% Wilson CIs)

{_md_table(['Scenario', 'M', 'W-L', 'Win%', '95% CI', 'vs Base pp', 'Avg PP', 'Mid RR', 'Death RR', 'Rem Bat'], sc_rows)}

## Benchmarks (Separating Team Dependency From General Early-Wicket Pain)

- **Other IPL teams losing both openers in PP ({sc['seasons'][0]}–{sc['seasons'][-1]}):** **{bm_other['win_pct']}%** (`n={bm_other['matches']}`, 95% CI `[{bm_other['ci_low']}%, {bm_other['ci_high']}%]`, avg remaining batting `{bm_other['avg_remaining_bat_runs']}` runs).
- **Other IPL teams when both openers survive PP ({sc['seasons'][0]}–{sc['seasons'][-1]}):** **{sc['benchmarks']['other_teams_both_survive_pp_same_seasons']['win_pct']}%** (`n={sc['benchmarks']['other_teams_both_survive_pp_same_seasons']['matches']}`).
- **SRH losing any 2+ wickets in PP (all seasons):** **{sc['benchmarks']['team_any_two_pp_wickets_all_seasons']['win_pct']}%** (`n={sc['benchmarks']['team_any_two_pp_wickets_all_seasons']['matches']}`).
- **All IPL teams losing both openers in PP (2008–2026):** **{sc['benchmarks']['league_all_both_openers_out_pp']['win_pct']}%** (`n={sc['benchmarks']['league_all_both_openers_out_pp']['matches']}`).

## Comparison Across IPL Opening Pairs (Min 15 Matches, Ranked by Both-Out-PP Drop)

{_md_table(['Team', 'Opening Pair', 'M', 'Avg Stand', 'Overall Win%', 'Both Out PP (n)', 'Win% Both Out', 'Win% ≥1 Survives', 'Gap pp'], peer_rows)}

## Limitations & Selection Effects

- {sc['methodological_note']}
- Individual scenario cells with `n < 10` carry wide Wilson confidence intervals and should not be over-interpreted as exact probabilities.
"""
    (out_dir / "project_2_srh_dependency.md").write_text(md, encoding="utf-8")
    return {"scenarios": sc, "hypothesis": hyp, "svg": svg}


def _write_project_3(db, out_dir, chart_dir):
    """Project 3: What matters most in IPL success — PP batting, middle control, death batting, or death bowling?"""
    rel = sa.relationship_analysis(db, IPL, populate_table=False)
    ph = sa.phase_differential_analysis(db, IPL)
    ols = rel["multivariable_season_phase_ols"]
    logi = rel["multivariable_match_logistic"]

    bar_items = [
        {
            "label": c["feature"].replace("_vs_season", " (season-centered)").replace("_", " "),
            "value": c["std_beta"],
            "color": sd.PALETTE["teal"] if "bowl" in c["feature"] else sd.PALETTE["red"],
        }
        for c in ols["coefficients"]
    ]
    svg = sd.svg_horizontal_bars(
        "What Drives IPL Season Win %? Standardized 6-Phase Regression Weights",
        f"League-stage team-seasons (n={ols['n']}, R²={ols['r2']:.3f}; season-centered rates; positive = better batting or tighter bowling)",
        bar_items,
    )
    (chart_dir / "project_3_phase_drivers.svg").write_text(svg, encoding="utf-8")

    match_rows = [
        [r["metric_x"], r["metric_y"], r["n"], f"{r['pearson_r']:+.3f}", f"{r['spearman_rho']:+.3f}",
         f"{r['win_rate_diff_pp']:+.1f}" if r["win_rate_diff_pp"] is not None else "—",
         f"{r['fdr_q']:.4f}", f"{r['early_period_r']:+.3f}", f"{r['late_period_r']:+.3f}", r["verdict"]]
        for r in rel["relationships"] if r["grain"] == "match"
    ]
    ols_rows = [[c["feature"], f"{c['std_beta']:+.4f}"] for c in ols["coefficients"]]
    logi_rows = [[c["feature"], f"{c['std_log_odds']:+.4f}", f"{c['odds_ratio_per_sd']:.3f}"] for c in logi["coefficients"]]
    bias_rows = [
        [p, v["all_entered_matches"], v["completed_both_matches"], f"{v['dropped_incomplete_pct']}%",
         f"{v['all_entered_win_pct']}%", f"{v['completed_both_win_pct']}%", f"{v['selection_bias_pp']:+.2f}"]
        for p, v in ph["selection_bias_diagnostic"].items()
    ]
    md = f"""# Project 3 — What Matters Most in IPL Success?

**Scope:** All standard decided IPL matches (`n={logi['n']}` one-side-per-match observations) and league-stage team-seasons (`n={ols['n']}`) across 2008–2026.

## Key Findings

1. **Season-Level Multivariable Model (Era-Adjusted 6-Phase OLS, R² = {ols['r2']:.3f}, Adj R² = {ols['adj_r2']:.3f}):**
{_md_table(['Phase Predictor (Season-Centered)', 'Standardized Beta (SD Win% per 1 SD)'], ols_rows)}

2. **Match-Level Multivariable Logistic Regression (One Side Per Match, Accuracy = {logi['accuracy']*100:.1f}%, McFadden R² = {logi['mcfadden_r2']:.3f}):**
{_md_table(['Match Predictor', 'Std Log-Odds', 'Odds Ratio / 1 SD'], logi_rows)}

3. **Phase-Win Conversion Rates:**
   - Winning Powerplay → **{ph['phase_winner_conversion']['powerplay']['win_pct']}%** (`n={ph['phase_winner_conversion']['powerplay']['matches_compared']}`, 95% CI `{ph['phase_winner_conversion']['powerplay']['ci95']}`)
   - Winning Middle Overs → **{ph['phase_winner_conversion']['middle']['win_pct']}%** (`n={ph['phase_winner_conversion']['middle']['matches_compared']}`, 95% CI `{ph['phase_winner_conversion']['middle']['ci95']}`)
   - Winning Death Overs → **{ph['phase_winner_conversion']['death']['win_pct']}%** (`n={ph['phase_winner_conversion']['death']['matches_compared']}`, 95% CI `{ph['phase_winner_conversion']['death']['ci95']}`)
   - Winning **≥ 2 of 3 Phases** → **{ph['win_two_of_three_phases']['win_pct']}%** (`n={ph['win_two_of_three_phases']['matches']}`, 95% CI `{ph['win_two_of_three_phases']['ci95']}`)

## Match-Level Relationships (FDR-Adjusted & Split-Era Checked)

{_md_table(['Predictor', 'Outcome', 'n', 'Pearson r', 'Spearman ρ', 'Win Diff pp', 'FDR q', 'Early r', 'Late r', 'Verdict'], match_rows)}

## Selection Bias Warning (Completed-Phase vs All-Entered)

{_md_table(['Phase', 'All Entered', 'Completed Both', 'Dropped %', 'Win% All', 'Win% Completed', 'Bias (pp)'], bias_rows)}

*Never treat missing overs in early chases or all-outs as zero scoring. Comparing only completed death phases drops over 40% of standard matches and shifts the apparent death-phase win conversion.*
"""
    (out_dir / "project_3_what_matters_most.md").write_text(md, encoding="utf-8")
    return {"relationships": rel, "phase_diffs": ph, "svg": svg}


def _write_project_4(db, out_dir, chart_dir):
    """Project 4: What statistical characteristics do IPL champions share?"""
    ch = sa.championship_analysis(db, IPL, populate_table=False)
    kr = ch["key_rates"]

    bar_items = [
        {"label": c["cohort"], "value": c["avg_league_nrr"], "note": f"n={c['team_seasons']}, Win {c['avg_league_win_pct']}%",
         "color": sd.PALETTE["red"] if c["cohort"] == "Champion" else (sd.PALETTE["teal"] if "Playoff" in c["cohort"] or "Runner" in c["cohort"] else sd.PALETTE["slate"])}
        for c in ch["cohorts"]
    ]
    svg = sd.svg_horizontal_bars(
        "IPL Championship Profiles — League-Stage Net Run Rate by Final Finish (2008–2026)",
        f"Strictly league-stage predictors across {ch['verified_seasons']} verified IPL editions (zero knockout leakage)",
        bar_items,
        baseline=0.0,
    )
    (chart_dir / "project_4_champions.svg").write_text(svg, encoding="utf-8")

    coh_rows = [
        [c["cohort"], c["team_seasons"], f"{c['avg_league_win_pct']}%", f"{c['avg_league_nrr']:+.3f}",
         c["avg_bat_rr"], c["avg_bowl_rr"], f"{c['avg_pp_rr_diff']:+.3f}", f"{c['avg_mid_rr_diff']:+.3f}",
         f"{c['avg_death_rr_diff']:+.3f}", f"{c['avg_top2_concentration']}%", f"{c['pct_top2_bat_rank']}%", f"{c['pct_top2_bowl_rank']}%"]
        for c in ch["cohorts"]
    ]
    champ_rows = [
        [c["season"], c["team"], f"{c['league_wins']}-{c['league_losses']}", f"{c['league_nrr']:+.3f}",
         c["table_rank"], c["bat_rank"], c["bowl_rank"], c["pp_rr_diff"], c["mid_rr_diff"], c["death_rr_diff"]]
        for c in ch["champions_list"]
    ]
    md = f"""# Project 4 — What Statistical Characteristics Do IPL Champions Share?

**Scope:** All **{ch['verified_seasons']} verified IPL seasons** (`{ch['seasons'][0]}`–`{ch['seasons'][-1]}`), using **league-stage performance exclusively** as predictors (zero knockout leakage).

## Key Championship Conversion Rates

- **Table-topper (#1 league rank) won the title:** **{kr['table_topper_won']['pct']}%** (`{kr['table_topper_won']['count']}/{ch['verified_seasons']}`)
- **Top-2 league finish won the title:** **{kr['top2_table_won']['pct']}%** (`{kr['top2_table_won']['count']}/{ch['verified_seasons']}`)
- **#1 League Batting team won the title:** **{kr['strongest_batting_team_won']['pct']}%** (`{kr['strongest_batting_team_won']['count']}/{ch['verified_seasons']}`)
- **#1 League Bowling team won the title:** **{kr['strongest_bowling_team_won']['pct']}%** (`{kr['strongest_bowling_team_won']['count']}/{ch['verified_seasons']}`)
- **Balanced (Top-3 in BOTH Batting & Bowling) won the title:** **{kr['balanced_top3_both_won']['pct']}%** (`{kr['balanced_top3_both_won']['count']}/{ch['verified_seasons']}`)
- **Balanced (Top-4 in BOTH Batting & Bowling) won the title:** **{kr['balanced_top4_both_won']['pct']}%** (`{kr['balanced_top4_both_won']['count']}/{ch['verified_seasons']}`)

## Cohort Comparison (League-Stage Only)

{_md_table(['Cohort', 'Team-Seasons', 'Win%', 'NRR', 'Bat RR', 'Bowl RR', 'PP Diff', 'Mid Diff', 'Death Diff', 'Top2 Bat%', 'Top-2 Bat Rk', 'Top-2 Bowl Rk'], coh_rows)}

## All Verified IPL Champions (League-Stage Profile)

{_md_table(['Season', 'Champion', 'League W-L', 'NRR', 'Table Rk', 'Bat Rk', 'Bowl Rk', 'PP Diff', 'Mid Diff', 'Death Diff'], champ_rows)}

## Limitations

- {ch['limitation']}
- Single-elimination playoff matches introduce substantial variance; league balance increases title probability rather than guaranteeing trophies.
"""
    (out_dir / "project_4_championship_characteristics.md").write_text(md, encoding="utf-8")
    return {"championships": ch, "svg": svg}


def _write_project_5(db, out_dir, chart_dir):
    """Project 5: How has T20 batting and bowling strategy evolved across IPL seasons (plus BBL/WPL context)?"""
    evo_ipl = sa.historical_evolution(db, IPL, era_split_season="2023")
    evo_bbl = sa.historical_evolution(db, BBL, era_split_season="2020/21")
    evo_wpl = sa.historical_evolution(db, WPL)

    s_ipl = evo_ipl["seasons"]
    svg = sd.svg_line_chart(
        "Evolution of IPL Phase Scoring Rates (2008–2026)",
        "Additive run rate per over across standard regulation IPL matches (vertical marker: 2023 Impact Player era)",
        [x["season"] for x in s_ipl],
        [
            {"name": "Powerplay (1–6)", "values": [x["pp_rr"] for x in s_ipl], "color": sd.PALETTE["red"]},
            {"name": "Middle (7–15)", "values": [x["mid_rr"] for x in s_ipl], "color": sd.PALETTE["teal"]},
            {"name": "Death (16–20)", "values": [x["death_rr"] for x in s_ipl], "color": sd.PALETTE["amber"]},
            {"name": "Overall RR", "values": [x["overall_rr"] for x in s_ipl], "color": sd.PALETTE["slate"], "dashed": True},
        ],
        y_label="Runs per Over",
        marker_x="2023",
    )
    (chart_dir / "project_5_ipl_evolution.svg").write_text(svg, encoding="utf-8")

    ec = evo_ipl["era_comparison"]
    era_rows = [
        [k, v["pre"], v["post"], f"{v['delta']:+.2f}"]
        for k, v in ec["metrics"].items()
    ]
    season_rows = [
        [x["season"], x["standard_matches"], x["overall_rr"], x["pp_rr"], x["mid_rr"], x["death_rr"],
         x["sixes_per_100_balls"], x["dot_pct"], x["avg_inn1_score"], x["avg_opening_stand"],
         x["lower_order_sr"], x["avg_successful_chase_target"]]
        for x in s_ipl
    ]
    # Cross-competition latest-3-season comparison (IPL vs BBL vs WPL)
    cross_rows = []
    for lbl, ev_c in (("IPL (Men)", evo_ipl), ("BBL (Men)", evo_bbl), ("WPL (Women)", evo_wpl)):
        rec = ev_c["seasons"][-3:]
        if not rec:
            continue
        cross_rows.append([
            lbl, f"{rec[0]['season']}–{rec[-1]['season']}",
            round(sa._mean([x["overall_rr"] for x in rec if x["overall_rr"]]), 2),
            round(sa._mean([x["pp_rr"] for x in rec if x["pp_rr"]]), 2),
            round(sa._mean([x["mid_rr"] for x in rec if x["mid_rr"]]), 2),
            round(sa._mean([x["death_rr"] for x in rec if x["death_rr"]]), 2),
            round(sa._mean([x["sixes_per_100_balls"] for x in rec if x["sixes_per_100_balls"]]), 2),
            round(sa._mean([x["dot_pct"] for x in rec if x["dot_pct"]]), 1),
        ])

    md = f"""# Project 5 — Evolution of T20 Batting & Bowling Strategy Across IPL Seasons (2008–2026)

**Scope:** All 19 IPL seasons (`2007/08`–`2026`, standard regulation games), with cross-competition benchmarks against Big Bash League (`BBL`) and Women's Premier League (`WPL`).

## Impact Player Era Comparison (Descriptive: 2018–2022 vs 2023–2026)

{_md_table(['Metric', 'Pre (2018–2022)', 'Post (2023–2026)', 'Delta'], era_rows)}

- **Automated Change Point (Overall RPO):** Split at **{evo_ipl['change_point_overall_rr']['split_season']}** (`{evo_ipl['change_point_overall_rr']['before_mean']}` → `{evo_ipl['change_point_overall_rr']['after_mean']}` RPO).
- **Automated Change Point (Sixes / 100 balls):** Split at **{evo_ipl['change_point_sixes']['split_season']}** (`{evo_ipl['change_point_sixes']['before_mean']}` → `{evo_ipl['change_point_sixes']['after_mean']}`).

## Cross-Competition Benchmark (Latest 3 Seasons)

{_md_table(['Competition', 'Seasons', 'Overall RR', 'PP RR', 'Mid RR', 'Death RR', '6s/100b', 'Dot%'], cross_rows)}

## Full IPL Season-by-Season Trajectory

{_md_table(['Season', 'Std M', 'RR', 'PP RR', 'Mid RR', 'Death RR', '6s/100b', 'Dot%', 'Avg 1st', 'Avg Open', 'LowOrd SR', 'Avg Chase'], season_rows)}

## Limitations

- {ec['note']}
- Boundary dimensions, pitch preparation, and ball-manufacture changes are not recorded in Cricsheet and co-vary with the 2023 Impact Player rule change.
"""
    (out_dir / "project_5_ipl_evolution.md").write_text(md, encoding="utf-8")
    return {"evolution_ipl": evo_ipl, "evolution_bbl": evo_bbl, "evolution_wpl": evo_wpl, "svg": svg}


def run_all(root=Path("data"), out_dir=Path("data/strategic")):
    """Execute the full strategic pipeline, all 5 projects, exports, dashboard, and benchmarks."""
    root = Path(root)
    out_dir = Path(out_dir)
    reports_dir = out_dir / "reports"
    charts_dir = out_dir / "charts"
    datasets_dir = out_dir / "datasets"
    for d in (out_dir, reports_dir, charts_dir, datasets_dir):
        d.mkdir(parents=True, exist_ok=True)
    mart_path = out_dir / "research_mart.sqlite"

    tracemalloc.start()
    t0 = time.perf_counter()
    comps = (IPL, BBL, WPL)
    mart_info = sm.build_mart(root, mart_path, competitions=comps)
    t_mart = time.perf_counter() - t0

    with closing(sqlite3.connect(mart_path)) as db:
        db.row_factory = sqlite3.Row
        kohli_id, _ = _find_player_id(db, IPL, "%Kohli%")
        abh_id, _ = _find_player_id(db, IPL, "%Abhishek Sharma%")
        head_id, _ = _find_player_id(db, IPL, "%Head%")

    flagship_pairs = [("Sunrisers Hyderabad", abh_id, head_id)] if (abh_id and head_id) else []
    derived_stats = {}
    t_d0 = time.perf_counter()
    for c in comps:
        derived_stats[c] = sa.materialize_all_derived_tables(
            mart_path, c, flagship_pairs=flagship_pairs if c == IPL else ()
        )
    t_derived = time.perf_counter() - t_d0

    # Export all 15 Gold tables to CSV & JSON
    t_e0 = time.perf_counter()
    exported = sm.export_gold_datasets(mart_path, datasets_dir)
    t_export = time.perf_counter() - t_e0

    # Run all 5 flagship projects + hypotheses + editorial package + dashboard
    t_p0 = time.perf_counter()
    with closing(sqlite3.connect(mart_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        p1 = _write_project_1(db, reports_dir, charts_dir)
        p2 = _write_project_2(db, reports_dir, charts_dir)
        p3 = _write_project_3(db, reports_dir, charts_dir)
        p4 = _write_project_4(db, reports_dir, charts_dir)
        p5 = _write_project_5(db, reports_dir, charts_dir)

        cov_index = None
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='coverage_profiles'"
        ).fetchone():
            from .coverage_profile import CoverageIndex

            cov_rows = []
            for r in db.execute("SELECT * FROM coverage_profiles"):
                d = dict(r)
                d["missing_match_numbers"] = json.loads(d.pop("missing_match_numbers_json", "[]"))
                d["known_gaps"] = json.loads(d.pop("known_gaps_json", "[]"))
                d["has_final"] = bool(d["has_final"])
                d["continuity_verified"] = bool(d["continuity_verified"])
                cov_rows.append(d)
            cov_index = CoverageIndex(cov_rows)

        comp_payloads = {}
        for comp_name, era_split in ((IPL, "2023"), (BBL, "2020/21"), (WPL, None)):
            f_pairs = flagship_pairs if comp_name == IPL else ()
            f_players = [(kohli_id, "Royal Challengers Bengaluru")] if (comp_name == IPL and kohli_id) else ()
            hyps = sh.discover_hypotheses(
                db, comp_name, era_split_season=era_split,
                flagship_pairs=f_pairs, flagship_players=f_players,
            )
            ed_pkg = se.build_editorial_package(hyps, coverage_index=cov_index)
            comp_payloads[comp_name] = {
                "season_performance": [dict(r) for r in db.execute("SELECT * FROM gold_team_season_performance WHERE competition=? ORDER BY season, league_table_rank", (comp_name,))],
                "player_evolution_rows": [dict(r) for r in db.execute("SELECT * FROM gold_player_evolution WHERE competition=? ORDER BY season DESC, runs DESC", (comp_name,))],
                "player_dependency": [dict(r) for r in db.execute("SELECT * FROM gold_player_dependency WHERE competition=? ORDER BY season DESC, COALESCE(run_share, wicket_share) DESC", (comp_name,))],
                "scenario_rows": [dict(r) for r in db.execute("SELECT * FROM gold_scenario_outcomes WHERE competition=?", (comp_name,))],
                "team_phases": sa.team_phase_analysis(db, comp_name),
                "phase_differentials": sa.phase_differential_analysis(db, comp_name),
                "relationships": p3["relationships"] if comp_name == IPL else sa.relationship_analysis(db, comp_name, populate_table=False),
                "championships": p4["championships"] if comp_name == IPL else sa.championship_analysis(db, comp_name, populate_table=False),
                "identities": sa.team_identity_analysis(db, comp_name, populate_table=False),
                "evolution": p5["evolution_ipl"] if comp_name == IPL else (p5["evolution_bbl"] if comp_name == BBL else p5["evolution_wpl"]),
                "flagship_player_evolution": p1["evolution"] if comp_name == IPL else None,
                "flagship_opening_pair": p2["scenarios"] if comp_name == IPL else None,
                "hypotheses": hyps,
                "editorial": ed_pkg,
                "charts": (
                    {
                        "kohli_evolution": p1["svg"],
                        "srh_scenarios": p2["svg"],
                        "phase_drivers": p3["svg"],
                        "championship_profiles": p4["svg"],
                        "ipl_evolution": p5["svg"],
                    }
                    if comp_name == IPL
                    else {}
                ),
            }
    t_proj = time.perf_counter() - t_p0
    _, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    total_sec = time.perf_counter() - t0

    dashboard_payload = {
        "generated_at": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %z"),
        "catalog_version": mart_info["catalog_version"],
        "benchmark": {
            "matches_analyzed": mart_info["matches_total"],
            "mart_build_sec": round(t_mart, 2),
            "derived_tables_sec": round(t_derived, 2),
            "export_csv_json_sec": round(t_export, 2),
            "projects_and_hypotheses_sec": round(t_proj, 2),
            "total_sec": round(total_sec, 2),
            "peak_memory_mb": round(peak_mem / (1024 * 1024), 1),
        },
        "competitions": comp_payloads,
    }
    dash_path = sd.render_dashboard(dashboard_payload, out_dir / "dashboard.html")
    (out_dir / "editorial_briefs.json").write_text(
        json.dumps({c: p["editorial"] for c, p in comp_payloads.items()}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    summary = {
        "mart": mart_info,
        "derived_tables": derived_stats,
        "datasets_exported": len(exported),
        "reports": [str(reports_dir / f"project_{i}_{slug}.md") for i, slug in (
            (1, "kohli_rcb"), (2, "srh_dependency"), (3, "what_matters_most"),
            (4, "championship_characteristics"), (5, "ipl_evolution"),
        )],
        "charts": sorted(str(p) for p in charts_dir.glob("*.svg")),
        "dashboard": str(dash_path),
        "editorial_briefs": str(out_dir / "editorial_briefs.json"),
        "benchmark": dashboard_payload["benchmark"],
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--out", type=Path, default=Path("data/strategic"))
    args = p.parse_args(argv)
    print(json.dumps(run_all(args.root, args.out), indent=2))


if __name__ == "__main__":
    main()
