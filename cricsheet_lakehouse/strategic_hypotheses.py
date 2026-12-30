"""Automatic 12-Step Cricket Hypothesis Discovery & Investigation Engine (Phase 12).

Evaluates reusable, falsifiable cricket questions across any competition, team,
player, or opening pair in research_mart.sqlite. Reports negative, weak,
opposite, and inconclusive findings honestly alongside strong associations.
"""

import sqlite3
from contextlib import closing
from pathlib import Path

from . import strategic_analytics as sa
from .descriptive_analytics import wilson95

VERDICTS = (
    "Strong supported association",
    "Moderate supported association",
    "Weak association",
    "No clear association",
    "Opposite relationship observed",
    "Insufficient evidence",
)


def _hypothesis_record(
    *,
    hid,
    category,
    question,
    population,
    comparison_groups,
    method,
    sample_n,
    min_n,
    metrics,
    evidence,
    uncertainty,
    competing_explanations,
    stability,
    verdict,
    short_answer,
    suggested_visual,
    competition,
    subject,
):
    assert verdict in VERDICTS, f"Invalid verdict: {verdict}"
    sample_status = (
        "insufficient"
        if sample_n < min_n
        else "thin"
        if sample_n < 2 * min_n
        else "sufficient"
    )
    return {
        "id": hid,
        "competition": competition,
        "category": category,
        "subject": subject,
        "research_question": question,
        "qualifying_population": population,
        "comparison_groups": comparison_groups,
        "method": method,
        "sample_check": {"n": sample_n, "minimum_required": min_n, "status": sample_status},
        "metrics": metrics,
        "evidence": evidence,
        "uncertainty": uncertainty,
        "competing_explanations": competing_explanations,
        "historical_stability": stability,
        "verdict": verdict,
        "short_answer": short_answer,
        "suggested_visual": suggested_visual,
    }


def investigate_opening_dependency(db, competition, team, batter_a_id, batter_b_id):
    """H1: Does <team> depend unusually heavily on <A & B> surviving the powerplay?"""
    res = sa.opening_pair_scenarios(db, competition, team, batter_a_id, batter_b_id)
    if not res:
        return None
    pair_lbl = f"{res['batter_a']['name']} & {res['batter_b']['name']}"
    sc_surv = res["scenarios"][0]   # Both survive PP
    sc_both = res["scenarios"][3]   # Both dismissed in PP
    bm_other = res["benchmarks"]["other_teams_both_openers_out_pp_same_seasons"]
    bm_surv = res["benchmarks"]["other_teams_both_survive_pp_same_seasons"]

    n_tot = res["overall"]["matches"]
    n_both = sc_both["matches"]
    n_surv = sc_surv["matches"]
    own_gap = (
        (sc_surv["win_pct"] - sc_both["win_pct"])
        if (sc_surv["win_pct"] is not None and sc_both["win_pct"] is not None)
        else None
    )
    peer_gap = (
        (bm_surv["win_pct"] - bm_other["win_pct"])
        if (bm_surv["win_pct"] is not None and bm_other["win_pct"] is not None)
        else None
    )
    excess_drop = (
        (bm_other["win_pct"] - sc_both["win_pct"])
        if (bm_other["win_pct"] is not None and sc_both["win_pct"] is not None)
        else None
    )

    if n_tot < 15 or n_both < 5 or n_surv < 5 or own_gap is None or excess_drop is None:
        verdict = "Insufficient evidence"
        answer = f"Sample too small ({n_tot} matches; {n_surv} both-survive, {n_both} both-out in PP) to separate team dependency from noise."
    elif excess_drop >= 12.0 and own_gap >= 30.0:
        verdict = "Strong supported association"
        answer = (
            f"{res['team']} won {sc_both['win_pct']}% when both fell in the powerplay vs {sc_surv['win_pct']}% "
            f"when both survived ({own_gap:+.1f} pp gap), trailing other teams' {bm_other['win_pct']}% "
            f"when both openers fell in the same seasons by {excess_drop:.1f} pp."
        )
    elif own_gap >= 20.0 and excess_drop >= 5.0:
        verdict = "Moderate supported association"
        answer = (
            f"{res['team']} shows a {own_gap:.1f} pp survival gap ({sc_surv['win_pct']}% vs {sc_both['win_pct']}%), "
            f"moderately steeper than other teams ({bm_other['win_pct']}% when both openers fall in PP)."
        )
    elif own_gap >= 15.0 and abs(excess_drop) < 5.0:
        verdict = "Weak association"
        answer = (
            f"{res['team']}'s win rate drops when both fall in the powerplay ({sc_both['win_pct']}%), "
            f"but that tracks the league baseline for losing both openers ({bm_other['win_pct']}%) rather than unusual excess dependency."
        )
    elif excess_drop <= -5.0:
        verdict = "Opposite relationship observed"
        answer = (
            f"Surprisingly, {res['team']} won {sc_both['win_pct']}% when both fell in the powerplay — "
            f"outperforming other teams' {bm_other['win_pct']}% in the same seasons ({excess_drop:+.1f} pp)."
        )
    else:
        verdict = "No clear association"
        answer = (
            f"No clear excess dependency beyond normal early-wicket effects "
            f"({sc_both['win_pct']}% vs league {bm_other['win_pct']}% when both openers fall in PP)."
        )

    # Stability check across individual seasons in res['seasons']
    season_checks = []
    for s in res["seasons"]:
        s_res = sa.opening_pair_scenarios(db, competition, team, batter_a_id, batter_b_id, seasons=[s])
        if s_res:
            season_checks.append({
                "season": s,
                "matches": s_res["overall"]["matches"],
                "both_survive_pp_win_pct": s_res["scenarios"][0]["win_pct"],
                "both_out_pp_win_pct": s_res["scenarios"][3]["win_pct"],
            })

    return _hypothesis_record(
        hid=f"dep_{res['team'].lower().replace(' ', '_')}_{res['pair_key']}",
        category="Player dependency",
        question=f"Does {res['team']} depend unusually heavily on {pair_lbl} surviving the powerplay?",
        population=f"{n_tot} {competition} matches ({res['seasons'][0]}–{res['seasons'][-1]}) where {pair_lbl} opened together.",
        comparison_groups=[
            f"Both survive PP (n={n_surv}) vs both dismissed in PP (n={n_both})",
            f"Other {competition} teams losing both openers in PP in {res['seasons'][0]}–{res['seasons'][-1]} (n={bm_other['matches']})",
        ],
        method="Exact ball-by-ball powerplay survival splits with 95% Wilson CIs benchmarked against same-era league openers.",
        sample_n=n_tot,
        min_n=15,
        metrics={
            "pair_overall_win_pct": res["overall"]["win_pct"],
            "both_survive_pp_win_pct": sc_surv["win_pct"],
            "both_out_pp_win_pct": sc_both["win_pct"],
            "own_survival_gap_pp": round(own_gap, 1) if own_gap is not None else None,
            "other_teams_both_out_pp_win_pct": bm_other["win_pct"],
            "other_teams_survival_gap_pp": round(peer_gap, 1) if peer_gap is not None else None,
            "excess_dependency_pp": round(excess_drop, 1) if excess_drop is not None else None,
            "avg_remaining_bat_when_both_out": sc_both["avg_remaining_bat_runs"],
        },
        evidence={
            "seasons": res["seasons"],
            "match_count": n_tot,
            "source_match_ids": sorted({m for sc in res["scenarios"] for m in sc["match_ids"]}),
        },
        uncertainty={
            "both_survive_pp_ci95": [sc_surv["ci_low"], sc_surv["ci_high"]],
            "both_out_pp_ci95": [sc_both["ci_low"], sc_both["ci_high"]],
            "other_teams_both_out_ci95": [bm_other["ci_low"], bm_other["ci_high"]],
        },
        competing_explanations=[
            "Any team losing two wickets in the powerplay faces reduced batting resources regardless of opener identity.",
            "Chasing smaller targets inflates survival rates mechanically when the chase finishes early.",
            "Bowling strength and pitch flatness in specific home venues co-vary with high-scoring openers.",
        ],
        stability={"by_season": season_checks},
        verdict=verdict,
        short_answer=answer,
        suggested_visual="Scenario win-rate comparison bar chart with 95% Wilson error bars against league baseline.",
        competition=competition,
        subject=f"{res['team']}: {pair_lbl}",
    )


def investigate_player_transformation(db, competition, player_id, *, team_filter=None):
    """H2: Has <player>'s strike-rate transformation genuinely outpaced league scoring inflation?"""
    ev = sa.player_evolution(db, competition, player_id, team_filter=team_filter)
    if not ev:
        return None
    cp_raw = ev["change_point_raw_sr"]
    cp_rel = ev["change_point_league_adjusted_sr"]
    qual = [s for s in ev["seasonal"] if s["balls"] >= 100]
    if len(qual) < 6 or not cp_raw or not cp_rel:
        return _hypothesis_record(
            hid=f"evol_{player_id}",
            category="Player transformation",
            question=f"Has {ev['player']} achieved a sustained batting transformation relative to league inflation in {competition}?",
            population=f"{ev['career_innings']} {competition} innings ({len(qual)} seasons with 100+ balls).",
            comparison_groups=["Before vs from change-point season (raw SR and league-adjusted SR)"],
            method="CUSUM/mean-shift change-point detection on raw and contemporary-league-adjusted seasonal strike rate.",
            sample_n=len(qual),
            min_n=6,
            metrics={"career_sr": ev["career_sr"], "qualifying_seasons": len(qual)},
            evidence={"seasons": [s["season"] for s in qual], "career_innings": ev["career_innings"]},
            uncertainty={"note": "Need >= 6 seasons of 100+ balls for before/after change-point testing."},
            competing_explanations=["Insufficient longitudinal seasons for change-point split."],
            stability={"qualifying_seasons": len(qual)},
            verdict="Insufficient evidence",
            short_answer=f"{ev['player']} has only {len(qual)} qualifying 100-ball seasons; more longitudinal data required.",
            suggested_visual="Player SR vs league average seasonal trend line.",
            competition=competition,
            subject=ev["player"],
        )

    raw_d = cp_raw["delta"]
    rel_d = cp_rel["delta"]
    # Check recent 3 qualifying seasons vs prior career
    recent3 = qual[-3:]
    prior = qual[:-3]
    rec_sr = sum(s["runs"] for s in recent3) * 100.0 / sum(s["balls"] for s in recent3)
    pri_sr = sum(s["runs"] for s in prior) * 100.0 / sum(s["balls"] for s in prior)
    rec_lg = sum(s["league_avg_sr"] * s["balls"] for s in recent3) / sum(s["balls"] for s in recent3)
    pri_lg = sum(s["league_avg_sr"] * s["balls"] for s in prior) / sum(s["balls"] for s in prior)
    rec_rel = rec_sr - rec_lg
    pri_rel = pri_sr - pri_lg
    net_rel_shift = rec_rel - pri_rel

    if raw_d >= 12.0 and net_rel_shift >= 5.0:
        verdict = "Strong supported association"
        answer = (
            f"{ev['player']} jumped from SR {pri_sr:.1f} to {rec_sr:.1f} ({rec_sr - pri_sr:+.1f}) across the last three seasons, "
            f"outpacing contemporary league inflation by {net_rel_shift:+.1f} SR points ({pri_rel:+.1f} -> {rec_rel:+.1f} vs league)."
        )
    elif raw_d >= 8.0 and net_rel_shift >= 0.0:
        verdict = "Moderate supported association"
        answer = (
            f"{ev['player']} lifted raw strike rate from {pri_sr:.1f} to {rec_sr:.1f} ({rec_sr - pri_sr:+.1f}), "
            f"modestly outpacing league inflation ({net_rel_shift:+.1f} SR points vs league)."
        )
    elif raw_d >= 8.0 and net_rel_shift < 0.0:
        verdict = "Weak association"
        answer = (
            f"{ev['player']}'s raw SR rose ({pri_sr:.1f} -> {rec_sr:.1f}, {rec_sr - pri_sr:+.1f}), "
            f"but contemporary league SR rose faster ({pri_lg:.1f} -> {rec_lg:.1f}), leaving league-adjusted SR at {net_rel_shift:+.1f}."
        )
    elif raw_d <= -8.0 and net_rel_shift <= -5.0:
        verdict = "Opposite relationship observed"
        answer = (
            f"{ev['player']}'s strike rate slowed relative to the league ({pri_rel:+.1f} -> {rec_rel:+.1f}, {net_rel_shift:+.1f} vs league)."
        )
    else:
        verdict = "No clear association"
        answer = f"{ev['player']}'s strike rate stayed close to prior career benchmarks relative to league inflation ({net_rel_shift:+.1f})."

    return _hypothesis_record(
        hid=f"evol_{player_id}",
        category="Player transformation",
        question=f"Did {ev['player']}'s batting strike rate genuinely transform beyond contemporary {competition} scoring inflation?",
        population=f"{ev['career_innings']} innings across {len(qual)} seasons with 100+ balls ({qual[0]['season']}–{qual[-1]['season']}).",
        comparison_groups=[
            f"Recent 3 seasons ({recent3[0]['season']}–{recent3[-1]['season']}) vs prior seasons ({prior[0]['season']}–{prior[-1]['season']})",
            "Raw strike rate vs contemporary season league-average strike rate",
        ],
        method="Additive ball-weighted strike-rate shift + mean-shift change-point detection controlling for league-average SR.",
        sample_n=len(qual),
        min_n=6,
        metrics={
            "prior_sr": round(pri_sr, 2),
            "recent3_sr": round(rec_sr, 2),
            "raw_sr_shift": round(rec_sr - pri_sr, 2),
            "prior_league_sr": round(pri_lg, 2),
            "recent3_league_sr": round(rec_lg, 2),
            "prior_sr_vs_league": round(pri_rel, 2),
            "recent3_sr_vs_league": round(rec_rel, 2),
            "league_adjusted_shift": round(net_rel_shift, 2),
            "raw_change_point": cp_raw,
            "league_adjusted_change_point": cp_rel,
        },
        evidence={
            "career_innings": ev["career_innings"],
            "career_runs": ev["career_runs"],
            "seasons": [s["season"] for s in qual],
        },
        uncertainty={"change_point_raw_effect_sd": cp_raw["effect_sd"], "change_point_rel_effect_sd": cp_rel["effect_sd"]},
        competing_explanations=[
            "Impact Player substitution rules (from 2023 in IPL) increased batting depth and league-wide scoring tempo.",
            "Batting position changes (opening vs #3) alter powerplay ball exposure.",
            "Home venue pitch conditions and stronger batting partners reduce wicket-preservation pressure.",
        ],
        stability={"recent_3_seasons": [{"season": s["season"], "sr": s["strike_rate"], "sr_vs_league": s["sr_vs_league"]} for s in recent3]},
        verdict=verdict,
        short_answer=answer,
        suggested_visual="Dual-line seasonal chart: player SR vs league average SR with change-point marker.",
        competition=competition,
        subject=ev["player"],
    )


def discover_hypotheses(db, competition, *, era_split_season=None, flagship_pairs=(), flagship_players=()):
    """Automatically generate and evaluate a diverse suite of strategic cricket hypotheses."""
    hypotheses = []

    # 1. Phase importance hypothesis (PP batting vs Middle control vs Death batting vs Death bowling)
    rel = sa.relationship_analysis(db, competition, populate_table=False)
    ph = sa.phase_differential_analysis(db, competition)
    ols = rel.get("multivariable_season_phase_ols")
    logi = rel.get("multivariable_match_logistic")
    if ols and logi:
        top_season_driver = ols["coefficients"][0]
        top_match_driver = logi["coefficients"][0]
        conv = ph["phase_winner_conversion"]
        best_ph = max(
            ((p, v["win_pct"]) for p, v in conv.items() if v["win_pct"] is not None),
            key=lambda kv: kv[1],
        )
        verdict = "Strong supported association" if ols["r2"] >= 0.45 else "Moderate supported association"
        hypotheses.append(_hypothesis_record(
            hid=f"phase_importance_{competition.lower().replace(' ', '_')}",
            category="Statistical relationships",
            question=f"Which phase — powerplay, middle overs, or death — is most strongly associated with {competition} success?",
            population=f"{logi['n']} standard decided matches and {ols['n']} team-seasons (league stage).",
            comparison_groups=["Standardized multivariable logistic regression (match win) and season-centered OLS (league win %)"],
            method="One-side-per-match L2 logistic regression + season-centered multivariable OLS + phase-win conversion rates.",
            sample_n=logi["n"],
            min_n=100,
            metrics={
                "match_top_driver": top_match_driver,
                "season_top_driver": top_season_driver,
                "season_r2": ols["r2"],
                "match_logistic_accuracy": logi["accuracy"],
                "phase_winner_win_pct": {k: v["win_pct"] for k, v in conv.items()},
                "win_2_of_3_phases_win_pct": ph["win_two_of_three_phases"]["win_pct"],
            },
            evidence={"matches": logi["n"], "team_seasons": ols["n"]},
            uncertainty={"best_phase_ci95": conv[best_ph[0]]["ci95"], "win_2_of_3_ci95": ph["win_two_of_three_phases"]["ci95"]},
            competing_explanations=[
                "Middle overs span 9 overs (45% of an innings), giving middle-over run rate larger cumulative leverage on total runs.",
                "Completed-death subsets exclude early successful chases and all-outs, introducing selection bias if analyzed alone.",
            ],
            stability={"early_vs_late_phase_diffs": [
                {k: r[k] for k in ("metric_x", "pearson_r", "early_period_r", "late_period_r", "fdr_q", "stable_across_eras")}
                for r in rel["relationships"]
                if r["grain"] == "match" and r["metric_x"] in ("pp_rr_diff", "mid_rr_diff", "death_rr_diff")
            ]},
            verdict=verdict,
            short_answer=(
                f"Winning the {best_ph[0]} phase converts to victory {best_ph[1]}% of the time (and winning 2+ of 3 phases "
                f"wins {ph['win_two_of_three_phases']['win_pct']}%). In multivariable season-adjusted models, "
                f"{top_season_driver['feature']} carries the largest standardized weight (beta={top_season_driver['std_beta']:+.3f}; R²={ols['r2']:.2f})."
            ),
            suggested_visual="Standardized effect-size bar chart comparing all 6 batting/bowling phase predictors.",
            competition=competition,
            subject=f"{competition} phase leverage",
        ))

    # 2. Championship profile hypothesis: balanced vs specialist teams
    ch = sa.championship_analysis(db, competition, populate_table=False)
    if ch.get("verified_seasons", 0) >= 5:
        kr = ch["key_rates"]
        n_s = ch["verified_seasons"]
        bal_pct = kr["balanced_top4_both_won"]["pct"]
        bat1_pct = kr["strongest_batting_team_won"]["pct"]
        bowl1_pct = kr["strongest_bowling_team_won"]["pct"]
        verdict = (
            "Strong supported association"
            if bal_pct >= 55.0
            else "Moderate supported association"
            if bal_pct >= 35.0
            else "Weak association"
        )
        hypotheses.append(_hypothesis_record(
            hid=f"champ_balance_{competition.lower().replace(' ', '_')}",
            category="Championship characteristics",
            question=f"Do balanced {competition} teams win titles more often than the single strongest batting or bowling side?",
            population=f"{n_s} verified complete {competition} seasons with recorded Finals (league-stage predictors only).",
            comparison_groups=["Champions vs Runners-Up vs Playoff qualifiers vs Eliminated teams"],
            method="League-stage-only rank and NRR profiling across verified seasons (zero knockout leakage).",
            sample_n=n_s,
            min_n=8,
            metrics=kr,
            evidence={"verified_seasons": n_s, "seasons": ch["seasons"]},
            uncertainty={"note": f"Championship sample is n={n_s} seasons; single-season knockout variance is inherently high."},
            competing_explanations=[
                "Knockout play introduces high single-match variance (toss, dew, injuries).",
                "League size expanded from 8 to 10 teams in recent IPL seasons, shifting top-4 percentile thresholds.",
            ],
            stability={"champions": ch["champions_list"][-5:]},
            verdict=verdict,
            short_answer=(
                f"Across {n_s} verified seasons, the #1 league batting team won {bat1_pct}% ({kr['strongest_batting_team_won']['count']}/{n_s}) "
                f"and #1 bowling team won {bowl1_pct}% ({kr['strongest_bowling_team_won']['count']}/{n_s}), "
                f"whereas teams ranked top-4 in BOTH batting and bowling won {bal_pct}% ({kr['balanced_top4_both_won']['count']}/{n_s})."
            ),
            suggested_visual="League batting rank vs bowling rank scatter plot highlighting Champions and Runners-Up.",
            competition=competition,
            subject=f"{competition} champions",
        ))

    # 3. Historical era shift hypothesis (e.g. Impact Player 2023+ in IPL)
    if era_split_season:
        evo = sa.historical_evolution(db, competition, era_split_season=era_split_season)
        ec = evo.get("era_comparison")
        if ec and "overall_rr" in ec["metrics"]:
            rr_d = ec["metrics"]["overall_rr"]["delta"]
            s6_d = ec["metrics"]["sixes_per_100_balls"]["delta"]
            verdict = (
                "Strong supported association"
                if rr_d >= 0.50 and s6_d >= 0.80
                else "Moderate supported association"
                if rr_d >= 0.25
                else "No clear association"
            )
            hypotheses.append(_hypothesis_record(
                hid=f"era_shift_{competition.lower().replace(' ', '_')}_{era_split_season}",
                category="Historical evolution",
                question=f"Did {competition} scoring rates and six-hitting shift meaningfully from {era_split_season} onward?",
                population=f"All standard regulation {competition} matches comparing {ec['pre_seasons'][0]}–{ec['pre_seasons'][-1]} vs {ec['post_seasons'][0]}–{ec['post_seasons'][-1]}.",
                comparison_groups=[f"Pre-era ({ec['pre_seasons'][0]}–{ec['pre_seasons'][-1]}) vs Post-era ({ec['post_seasons'][0]}–{ec['post_seasons'][-1]})"],
                method="Additive seasonal rate comparison plus automated change-point detection (descriptive, non-causal).",
                sample_n=len(evo["seasons"]),
                min_n=6,
                metrics=ec["metrics"],
                evidence={"pre_seasons": ec["pre_seasons"], "post_seasons": ec["post_seasons"]},
                uncertainty={"change_point_overall_rr": evo["change_point_overall_rr"], "change_point_sixes": evo["change_point_sixes"]},
                competing_explanations=[
                    "Rule changes (such as Impact Player) coincide with flatter pitches, boundary dimensions, and tactical shifts.",
                    "Before-and-after era comparisons are descriptive and cannot isolate a single rule's causal share.",
                ],
                stability={"post_season_rrs": [{k: s[k] for k in ("season", "overall_rr", "sixes_per_100_balls")} for s in evo["seasons"] if s["season"] in ec["post_seasons"]]},
                verdict=verdict,
                short_answer=(
                    f"From {era_split_season} onward, {competition} overall run rate rose {rr_d:+.2f} RPO "
                    f"({ec['metrics']['overall_rr']['pre']} -> {ec['metrics']['overall_rr']['post']}) and six frequency jumped "
                    f"{s6_d:+.2f} per 100 balls ({ec['metrics']['sixes_per_100_balls']['pre']} -> {ec['metrics']['sixes_per_100_balls']['post']})."
                ),
                suggested_visual="Multi-line seasonal trend chart (PP, Middle, Death RPO & Sixes/100 balls) with vertical era marker.",
                competition=competition,
                subject=f"{competition} {era_split_season}+ era",
            ))

    # 4. Honest null/weak check: Extras conceded vs match win (frequently assumed decisive!)
    ex_rel = next((r for r in rel["relationships"] if r["grain"] == "match" and r["metric_x"] == "extras_conceded"), None)
    if ex_rel:
        hypotheses.append(_hypothesis_record(
            hid=f"extras_win_{competition.lower().replace(' ', '_')}",
            category="Cricket hypothesis testing",
            question=f"Does conceding fewer extras strongly predict winning individual {competition} matches?",
            population=f"{ex_rel['n']} standard decided {competition} matches (one side per match).",
            comparison_groups=["Above-median vs below-median extras conceded"],
            method="One-side-per-match Pearson r, Spearman rho, bootstrap 95% CI, BH-FDR q, and split-era stability.",
            sample_n=ex_rel["n"],
            min_n=50,
            metrics={
                "pearson_r": ex_rel["pearson_r"],
                "spearman_rho": ex_rel["spearman_rho"],
                "win_rate_diff_pp": ex_rel["win_rate_diff_pp"],
                "fdr_q": ex_rel["fdr_q"],
            },
            evidence={"matches": ex_rel["n"]},
            uncertainty={"ci95_r": [ex_rel["ci_low"], ex_rel["ci_high"]], "p_value": ex_rel["p_value"], "fdr_q": ex_rel["fdr_q"]},
            competing_explanations=[
                "Extras represent a small fraction of total runs compared with boundary variance and wicket-taking.",
                "Shorter all-out innings mechanically produce fewer total extras.",
            ],
            stability={"early_r": ex_rel["early_period_r"], "late_r": ex_rel["late_period_r"], "stable": bool(ex_rel["stable_across_eras"])},
            verdict=ex_rel["verdict"],
            short_answer=(
                f"Honest null/weak check: extras conceded shows r={ex_rel['pearson_r']:+.3f} (FDR q={ex_rel['fdr_q']}; "
                f"win-rate diff {ex_rel['win_rate_diff_pp']:+.1f} pp) — verdict: {ex_rel['verdict']}."
            ),
            suggested_visual="Win-rate comparison across extras buckets with 95% CIs.",
            competition=competition,
            subject="Extras vs winning",
        ))

    # 5. Flagship opening-pair dependency hypotheses
    for tm, a_id, b_id in flagship_pairs:
        h = investigate_opening_dependency(db, competition, tm, a_id, b_id)
        if h:
            hypotheses.append(h)

    # 6. Flagship player evolution hypotheses
    for pid, tm_filter in flagship_players:
        h = investigate_player_transformation(db, competition, pid, team_filter=tm_filter)
        if h:
            hypotheses.append(h)

    return hypotheses
