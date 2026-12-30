"""Reusable Strategic Cricket Analytics Engines (Phases 3–11).

Pure stdlib + SQLite over research_mart.sqlite (built by strategic_mart.py).
Competition-agnostic and format-aware: no hardcoded IPL-only logic inside
shared calculators. Enforces additive ratio math, clustered/one-side-per-match
inference, Benjamini–Hochberg FDR, split-era confirmatory checks, and zero
knockout leakage.
"""

import json
import math
import random
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from .descriptive_analytics import wilson95
from .strategic_mart import canonical_team, safe_div
from .win_model import _sigmoid, _solve_linear, fit_logistic


# ---------------------------------------------------------------------------
# Pure-stdlib statistical primitives
# ---------------------------------------------------------------------------


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def _std_pop(xs):
    if not xs:
        return 0.0
    mu = sum(xs) / len(xs)
    return math.sqrt(sum((x - mu) ** 2 for x in xs) / len(xs))


def _std_sample(xs):
    if len(xs) < 2:
        return 0.0
    mu = sum(xs) / len(xs)
    return math.sqrt(sum((x - mu) ** 2 for x in xs) / (len(xs) - 1))


def _avg_ranks(xs):
    """Assign average 1-based ranks for Spearman correlation with tie handling."""
    indexed = sorted(enumerate(xs), key=lambda kv: kv[1])
    ranks = [0.0] * len(xs)
    i = 0
    n = len(indexed)
    while i < n:
        j = i + 1
        while j < n and indexed[j][1] == indexed[i][1]:
            j += 1
        avg_r = (i + 1 + j) / 2.0
        for k in range(i, j):
            ranks[indexed[k][0]] = avg_r
        i = j
    return ranks


def pearson_r(xs, ys):
    """Return (r, two_sided_p_approx) for paired observations."""
    n = len(xs)
    if n < 3 or len(ys) != n:
        return None, None
    mx = sum(xs) / n
    my = sum(ys) / n
    dx = [x - mx for x in xs]
    dy = [y - my for y in ys]
    sx = math.sqrt(sum(v * v for v in dx))
    sy = math.sqrt(sum(v * v for v in dy))
    if sx == 0.0 or sy == 0.0:
        return 0.0, 1.0
    r = max(-1.0, min(1.0, sum(a * b for a, b in zip(dx, dy)) / (sx * sy)))
    if abs(r) >= 1.0 - 1e-12:
        return r, 0.0
    # Fisher z-transform approximation (accurate for n >= 10; conservative df adjustment for small n)
    z = 0.5 * math.log((1.0 + r) / (1.0 - r)) * math.sqrt(max(1.0, n - 3.0))
    p = math.erfc(abs(z) / math.sqrt(2.0))
    return r, p


def spearman_rho(xs, ys):
    if len(xs) < 3 or len(ys) != len(xs):
        return None, None
    return pearson_r(_avg_ranks(xs), _avg_ranks(ys))


def relative_risk_and_odds(w1, n1, w0, n0):
    """Compare outcome rate in group 1 vs group 0 with Haldane-Anscombe guard."""
    if not n1 or not n0:
        return None, None, None
    p1 = w1 / n1
    p0 = w0 / n0
    diff_pp = (p1 - p0) * 100.0
    a, b = w1, n1 - w1
    c, d = w0, n0 - w0
    if 0 in (a, b, c, d):
        a, b, c, d = a + 0.5, b + 0.5, c + 0.5, d + 0.5
    rr = (a / (a + b)) / (c / (c + d))
    or_val = (a * d) / (b * c)
    return diff_pp, rr, or_val


def bootstrap_ci(items, stat_fn, *, n_boot=400, seed=42, cluster_key=None):
    """Deterministic percentile 95% bootstrap CI (cluster-resampled when cluster_key is set)."""
    if len(items) < 4:
        return None, None
    rng = random.Random(seed)
    vals = []
    if cluster_key is None:
        n = len(items)
        for _ in range(n_boot):
            sample = [items[rng.randrange(n)] for _ in range(n)]
            v = stat_fn(sample)
            if v is not None:
                vals.append(v)
    else:
        clusters = defaultdict(list)
        for it in items:
            clusters[cluster_key(it)].append(it)
        keys = sorted(clusters.keys())
        m = len(keys)
        if m < 4:
            return None, None
        for _ in range(n_boot):
            sample = []
            for _ in range(m):
                sample.extend(clusters[keys[rng.randrange(m)]])
            v = stat_fn(sample)
            if v is not None:
                vals.append(v)
    if len(vals) < 20:
        return None, None
    vals.sort()
    lo = vals[int(0.025 * len(vals))]
    hi = vals[min(len(vals) - 1, int(0.975 * len(vals)))]
    return lo, hi


def benjamini_hochberg(p_values):
    """Return BH-FDR adjusted q-values preserving input order (None entries stay None)."""
    valid = [(i, p) for i, p in enumerate(p_values) if p is not None]
    out = [None] * len(p_values)
    m = len(valid)
    if not m:
        return out
    valid.sort(key=lambda ip: ip[1])
    running_min = 1.0
    for rank_idx in range(m - 1, -1, -1):
        orig_i, p = valid[rank_idx]
        q = min(running_min, p * m / (rank_idx + 1))
        running_min = q
        out[orig_i] = min(1.0, q)
    return out


def ols_standardized(x_rows, y_vals, feature_names, *, ridge=1e-4):
    """Standardized multiple linear regression (beta = SD change in Y per 1 SD in X)."""
    n = len(y_vals)
    p = len(feature_names)
    if n < p + 4:
        return None
    mu_y = _mean(y_vals)
    sd_y = _std_pop(y_vals)
    if sd_y == 0.0:
        return None
    zy = [(y - mu_y) / sd_y for y in y_vals]
    cols = [[row[j] for row in x_rows] for j in range(p)]
    zcols = []
    for col in cols:
        mu = _mean(col)
        sd = _std_pop(col)
        if sd == 0.0:
            zcols.append([0.0] * n)
        else:
            zcols.append([(v - mu) / sd for v in col])
    xtx = [[0.0] * p for _ in range(p)]
    xty = [0.0] * p
    for j in range(p):
        xty[j] = sum(zcols[j][i] * zy[i] for i in range(n))
        for k in range(j, p):
            val = sum(zcols[j][i] * zcols[k][i] for i in range(n))
            xtx[j][k] = val
            xtx[k][j] = val
        xtx[j][j] += ridge
    betas = _solve_linear(xtx, xty)
    preds = [sum(betas[j] * zcols[j][i] for j in range(p)) for i in range(n)]
    ss_res = sum((zy[i] - preds[i]) ** 2 for i in range(n))
    r2 = max(0.0, 1.0 - ss_res / n)
    adj_r2 = 1.0 - (1.0 - r2) * (n - 1) / max(1, n - p - 1)
    return {
        "n": n,
        "r2": round(r2, 4),
        "adj_r2": round(adj_r2, 4),
        "coefficients": [
            {"feature": name, "std_beta": round(b, 4)}
            for name, b in sorted(zip(feature_names, betas), key=lambda kv: -abs(kv[1]))
        ],
    }


def logistic_standardized(x_rows, y_vals, feature_names, *, ridge=1.0):
    """Standardized L2 logistic regression returning log-odds & odds ratio per 1 SD."""
    n = len(y_vals)
    p = len(feature_names)
    if n < p + 10:
        return None
    cols = [[row[j] for row in x_rows] for j in range(p)]
    zcols = []
    for col in cols:
        mu = _mean(col)
        sd = _std_pop(col)
        zcols.append([0.0] * n if sd == 0.0 else [(v - mu) / sd for v in col])
    feats = [[1.0] + [zcols[j][i] for j in range(p)] for i in range(n)]
    w = fit_logistic(feats, y_vals, ridge=ridge)
    probs = [_sigmoid(sum(wj * xj for wj, xj in zip(w, row))) for row in feats]
    acc = sum(1 for pr, y in zip(probs, y_vals) if (pr >= 0.5) == bool(y)) / n
    ll = sum(
        y * math.log(max(pr, 1e-9)) + (1 - y) * math.log(max(1.0 - pr, 1e-9))
        for pr, y in zip(probs, y_vals)
    )
    p_bar = sum(y_vals) / n
    ll_null = sum(
        y * math.log(max(p_bar, 1e-9)) + (1 - y) * math.log(max(1.0 - p_bar, 1e-9))
        for y in y_vals
    )
    mcfadden = 1.0 - (ll / ll_null) if ll_null else 0.0
    return {
        "n": n,
        "accuracy": round(acc, 4),
        "mcfadden_r2": round(mcfadden, 4),
        "coefficients": [
            {
                "feature": name,
                "std_log_odds": round(coef, 4),
                "odds_ratio_per_sd": round(math.exp(coef), 3),
            }
            for name, coef in sorted(zip(feature_names, w[1:]), key=lambda kv: -abs(kv[1]))
        ],
    }


def detect_change_point(season_values, *, min_side=3):
    """Find the strongest sustained mean shift (before vs from-season onward)."""
    vals = [(s, v) for s, v in season_values if v is not None]
    n = len(vals)
    if n < 2 * min_side:
        return None
    best = None
    overall_sd = _std_sample([v for _, v in vals]) or 1.0
    for idx in range(min_side, n - min_side + 1):
        before = [v for _, v in vals[:idx]]
        after = [v for _, v in vals[idx:]]
        m1, m2 = _mean(before), _mean(after)
        delta = m2 - m1
        # Two-sample standardized effect size weighted by balance
        score = abs(delta) / overall_sd * math.sqrt((idx * (n - idx)) / n)
        if best is None or score > best["score"]:
            best = {
                "split_season": vals[idx][0],
                "before_seasons": [vals[0][0], vals[idx - 1][0]],
                "after_seasons": [vals[idx][0], vals[-1][0]],
                "before_mean": round(m1, 2),
                "after_mean": round(m2, 2),
                "delta": round(delta, 2),
                "effect_sd": round(delta / overall_sd, 2),
                "score": round(score, 3),
            }
    return best


def _season_sort_key(season_str):
    s = str(season_str)
    digits = "".join(ch for ch in s[:4] if ch.isdigit())
    return (int(digits) if digits else 0, s)


# ---------------------------------------------------------------------------
# Phases 3 & 4 — Team Batting & Bowling Phase Analysis
# ---------------------------------------------------------------------------


def team_phase_analysis(db, competition, *, stage_filter="all", min_innings=10):
    """Season & franchise batting/bowling phase leaderboards, baselines, and momentum checks."""
    db.row_factory = sqlite3.Row
    rows = [
        dict(r)
        for r in db.execute(
            """SELECT * FROM gold_team_season_phase
               WHERE competition=? AND stage_filter=? ORDER BY season, team, phase""",
            (competition, stage_filter),
        ).fetchall()
    ]
    # Aggregate multi-season franchise profiles strictly from additive numerators/denominators
    fran = defaultdict(lambda: {
        "n": 0, "comp": 0, "wins": 0, "dec": 0,
        "runs": 0, "bruns": 0, "lb": 0, "bb": 0, "wkts": 0, "bwkts": 0,
        "dots": 0, "fours": 0, "sixes": 0, "bnd_r": 0, "nb_r": 0, "nb_b": 0, "rot": 0,
        "ex": 0, "wd": 0, "nb": 0, "ov": 0, "bf_ov": 0, "mw_ov": 0,
        "rel_weighted": 0.0, "rel_balls": 0,
    })
    for r in rows:
        k = (r["team"], r["phase"], r["role"])
        f = fran[k]
        f["n"] += r["innings_count"]
        f["comp"] += r["complete_innings"]
        f["wins"] += r["wins"]
        f["dec"] += r["decided"]
        f["runs"] += r["runs"]
        f["bruns"] += r["bowler_charged_runs"]
        f["lb"] += r["legal_balls"]
        f["bb"] += r["batter_balls"]
        f["wkts"] += r["wickets"]
        f["bwkts"] += r["bowler_wickets"]
        f["dots"] += r["dots"]
        f["fours"] += r["fours"]
        f["sixes"] += r["sixes"]
        f["bnd_r"] += r["boundary_runs"]
        f["nb_r"] += r["non_boundary_runs"]
        f["nb_b"] += r["non_boundary_balls"]
        f["rot"] += r["rotation_balls"]
        f["ex"] += r["extras_total"]
        f["wd"] += r["wides"]
        f["nb"] += r["noballs"]
        f["ov"] += r["overs_bowled"]
        f["bf_ov"] += r["boundary_free_overs"]
        f["mw_ov"] += r["multi_wicket_overs"]
        if r["rr_vs_league"] is not None:
            f["rel_weighted"] += r["rr_vs_league"] * r["legal_balls"]
            f["rel_balls"] += r["legal_balls"]

    leaderboards = {}
    for role in ("batting", "bowling"):
        for phase in ("powerplay", "middle", "death"):
            entries = []
            for (team, ph, rl), f in fran.items():
                if ph != phase or rl != role or f["n"] < min_innings or not f["lb"]:
                    continue
                entries.append({
                    "team": team,
                    "innings": f["n"],
                    "run_rate": round(safe_div(f["runs"], f["lb"], 6.0), 2),
                    "bowler_economy": round(safe_div(f["bruns"], f["lb"], 6.0), 2),
                    "rr_vs_league": round(f["rel_weighted"] / f["rel_balls"], 3) if f["rel_balls"] else 0.0,
                    "wickets_per_inn": round(f["wkts"] / f["n"], 2),
                    "runs_per_wicket": round(safe_div(f["runs"], f["wkts"]), 1) if f["wkts"] else None,
                    "bowling_sr": round(safe_div(f["lb"], f["bwkts"]), 1) if f["bwkts"] else None,
                    "dot_pct": round(safe_div(f["dots"], f["lb"], 100.0), 1),
                    "boundary_pct": round(safe_div(f["fours"] + f["sixes"], f["bb"], 100.0), 1) if f["bb"] else None,
                    "boundary_run_share": round(safe_div(f["bnd_r"], f["runs"], 100.0), 1) if f["runs"] else None,
                    "six_freq": round(safe_div(f["sixes"], f["bb"], 100.0), 2) if f["bb"] else None,
                    "strike_rotation_pct": round(safe_div(f["rot"], f["nb_b"], 100.0), 1) if f["nb_b"] else None,
                    "boundary_free_over_pct": round(safe_div(f["bf_ov"], f["ov"], 100.0), 1) if f["ov"] else None,
                    "multi_wicket_over_pct": round(safe_div(f["mw_ov"], f["ov"], 100.0), 1) if f["ov"] else None,
                    "win_pct": round(safe_div(f["wins"], f["dec"], 100.0), 1) if f["dec"] else None,
                })
            entries.sort(key=lambda e: -e["rr_vs_league"])
            leaderboards[f"{role}_{phase}"] = entries

    # Below-average total defense & momentum-loss / recovery checks
    m_rows = [
        dict(r)
        for r in db.execute(
            """SELECT match_id, season, team, batting_first, won, runs_for,
                      pp_bat_runs, pp_bat_balls, pp_bat_wkts, mid_bat_runs, mid_bat_balls,
                      death_bat_runs, death_bat_balls
               FROM gold_team_match_outcome
               WHERE competition=? AND is_standard=1 AND won IS NOT NULL""",
            (competition,),
        ).fetchall()
    ]
    season_inn1_med = {}
    season_pp_med = {}
    by_s_inn1 = defaultdict(list)
    by_s_pp = defaultdict(list)
    for r in m_rows:
        if r["batting_first"]:
            by_s_inn1[r["season"]].append(r["runs_for"])
        if r["pp_bat_balls"] >= 36:
            by_s_pp[r["season"]].append(r["pp_bat_runs"])
    for s, vals in by_s_inn1.items():
        vals.sort()
        season_inn1_med[s] = vals[len(vals) // 2]
    for s, vals in by_s_pp.items():
        vals.sort()
        season_pp_med[s] = vals[len(vals) // 2]

    defend_below = defaultdict(lambda: [0, 0])
    recover_poor_pp = defaultdict(lambda: [0, 0])
    fade_strong_pp = defaultdict(lambda: [0, 0])
    for r in m_rows:
        t = r["team"]
        if r["batting_first"] and r["season"] in season_inn1_med:
            if r["runs_for"] < season_inn1_med[r["season"]]:
                defend_below[t][1] += 1
                defend_below[t][0] += r["won"]
        if r["pp_bat_balls"] >= 36 and r["season"] in season_pp_med:
            med_pp = season_pp_med[r["season"]]
            if r["pp_bat_runs"] <= med_pp - 8 or r["pp_bat_wkts"] >= 3:
                recover_poor_pp[t][1] += 1
                recover_poor_pp[t][0] += r["won"]
            elif r["pp_bat_runs"] >= med_pp + 10 and r["pp_bat_wkts"] <= 1:
                fade_strong_pp[t][1] += 1
                fade_strong_pp[t][0] += (1 - r["won"])

    def _rank_rate(d, min_n=10):
        out = []
        for t, (w, n) in d.items():
            if n >= min_n:
                lo, hi = wilson95(w, n)
                out.append({
                    "team": t, "count": w, "matches": n,
                    "rate_pct": round(100.0 * w / n, 1),
                    "ci95": [round(lo * 100, 1), round(hi * 100, 1)],
                })
        return sorted(out, key=lambda x: -x["rate_pct"])

    return {
        "competition": competition,
        "stage_filter": stage_filter,
        "leaderboards": leaderboards,
        "defending_below_median_totals": _rank_rate(defend_below),
        "recovery_from_poor_powerplay": _rank_rate(recover_poor_pp),
        "losses_after_strong_powerplay": _rank_rate(fade_strong_pp),
    }


# ---------------------------------------------------------------------------
# Phase 5 — Phase Differentials & Team Advantage
# ---------------------------------------------------------------------------


def phase_differential_analysis(db, competition):
    """Analyze phase-win conversion rates, team phase advantages, and completed-phase selection bias."""
    db.row_factory = sqlite3.Row
    # Match-level phase wins: evaluate ONE deterministic side per standard decided match (batting_first=1)
    # to avoid double-counting opposite sides of the same match!
    m_rows = [
        dict(r)
        for r in db.execute(
            """SELECT match_id, season, team, won, pp_rr_diff, mid_rr_diff, death_rr_diff,
                      phases_won, phases_compared
               FROM gold_team_match_outcome
               WHERE competition=? AND is_standard=1 AND batting_first=1 AND won IS NOT NULL""",
            (competition,),
        ).fetchall()
    ]
    phase_win_stats = {}
    for ph, col in (("powerplay", "pp_rr_diff"), ("middle", "mid_rr_diff"), ("death", "death_rr_diff")):
        w_won, n_won = 0, 0
        w_lost, n_lost = 0, 0
        for r in m_rows:
            d = r[col]
            if d is None or d == 0:
                continue
            if d > 0:
                n_won += 1
                w_won += r["won"]
            else:
                n_lost += 1
                w_lost += (1 - r["won"])
        # Combine: how often does the side that wins phase X win the match?
        tot_n = n_won + n_lost
        tot_w = w_won + w_lost
        lo, hi = wilson95(tot_w, tot_n) if tot_n else (0.0, 0.0)
        phase_win_stats[ph] = {
            "matches_compared": tot_n,
            "phase_winner_won_match": tot_w,
            "win_pct": round(100.0 * tot_w / tot_n, 1) if tot_n else None,
            "ci95": [round(lo * 100, 1), round(hi * 100, 1)],
            "bat_first_won_phase_win_pct": round(100.0 * w_won / n_won, 1) if n_won else None,
            "chase_won_phase_win_pct": round(100.0 * w_lost / n_lost, 1) if n_lost else None,
        }

    # Winning >= 2 of 3 phases (strictly on matches where all 3 phases were entered by both teams)
    ge2_w = ge2_n = 0
    for r in m_rows:
        if r["phases_compared"] == 3:
            if r["phases_won"] >= 2:
                ge2_n += 1
                ge2_w += r["won"]
            else:
                ge2_n += 1
                ge2_w += (1 - r["won"])
    lo2, hi2 = wilson95(ge2_w, ge2_n) if ge2_n else (0.0, 0.0)

    # Selection bias diagnostic: compare all standard matches vs completed-both-phases-only for Death overs!
    mp_rows = [
        dict(r)
        for r in db.execute(
            """SELECT match_id, innings, phase, runs, legal_balls, complete_phase, won_batting
               FROM gold_team_match_phase
               WHERE competition=? AND is_standard=1 AND won_batting IS NOT NULL""",
            (competition,),
        ).fetchall()
    ]
    by_mp = defaultdict(dict)
    for r in mp_rows:
        by_mp[r["match_id"], r["phase"]][r["innings"]] = r
    bias_diag = {}
    for ph in ("powerplay", "middle", "death"):
        all_n = comp_n = all_w = comp_w = 0
        for (mid, p), inns in by_mp.items():
            if p != ph or 1 not in inns or 2 not in inns:
                continue
            i1, i2 = inns[1], inns[2]
            if not i1["legal_balls"] or not i2["legal_balls"]:
                continue
            rr1 = i1["runs"] * 6.0 / i1["legal_balls"]
            rr2 = i2["runs"] * 6.0 / i2["legal_balls"]
            if rr1 == rr2:
                continue
            winner_won = 1 if (rr1 > rr2 and i1["won_batting"] == 1) or (rr2 > rr1 and i2["won_batting"] == 1) else 0
            all_n += 1
            all_w += winner_won
            if i1["complete_phase"] and i2["complete_phase"]:
                comp_n += 1
                comp_w += winner_won
        bias_diag[ph] = {
            "all_entered_matches": all_n,
            "completed_both_matches": comp_n,
            "dropped_incomplete_pct": round(100.0 * (all_n - comp_n) / all_n, 1) if all_n else 0.0,
            "all_entered_win_pct": round(100.0 * all_w / all_n, 1) if all_n else None,
            "completed_both_win_pct": round(100.0 * comp_w / comp_n, 1) if comp_n else None,
            "selection_bias_pp": round(100.0 * comp_w / comp_n - 100.0 * all_w / all_n, 2) if (all_n and comp_n) else None,
        }

    # Team multi-season phase advantage profile
    pd_rows = [
        dict(r)
        for r in db.execute(
            """SELECT team, phase, SUM(matches_all) m,
                      SUM(rr_diff * matches_all) / NULLIF(SUM(matches_all), 0) avg_diff
               FROM gold_phase_differential
               WHERE competition=? AND stage_filter='all'
               GROUP BY team, phase HAVING m >= 20""",
            (competition,),
        ).fetchall()
    ]
    team_adv = defaultdict(dict)
    for r in pd_rows:
        team_adv[r["team"]][r["phase"]] = round(r["avg_diff"], 3) if r["avg_diff"] is not None else None
    team_profiles = []
    for team, phs in sorted(team_adv.items()):
        valid_phs = [(p, v) for p, v in phs.items() if v is not None]
        if not valid_phs:
            continue
        best_p, best_v = max(valid_phs, key=lambda kv: kv[1])
        worst_p, worst_v = min(valid_phs, key=lambda kv: kv[1])
        team_profiles.append({
            "team": team,
            "powerplay_rr_diff": phs.get("powerplay"),
            "middle_rr_diff": phs.get("middle"),
            "death_rr_diff": phs.get("death"),
            "strongest_phase": best_p,
            "weakest_phase": worst_p,
            "phases_positive": sum(1 for _, v in valid_phs if v > 0),
        })
    team_profiles.sort(key=lambda x: -((x["powerplay_rr_diff"] or 0) + (x["middle_rr_diff"] or 0) + (x["death_rr_diff"] or 0)))

    return {
        "competition": competition,
        "phase_winner_conversion": phase_win_stats,
        "win_two_of_three_phases": {
            "matches": ge2_n,
            "won_match": ge2_w,
            "win_pct": round(100.0 * ge2_w / ge2_n, 1) if ge2_n else None,
            "ci95": [round(lo2 * 100, 1), round(hi2 * 100, 1)],
        },
        "selection_bias_diagnostic": bias_diag,
        "team_phase_advantages": team_profiles,
    }


# ---------------------------------------------------------------------------
# Phase 6 — Player Evolution & Transformation
# ---------------------------------------------------------------------------


def player_evolution(db, competition, player_id, *, team_filter=None):
    """Comprehensive seasonal, phase, ball-band, rolling, and change-point evolution for any player."""
    db.row_factory = sqlite3.Row
    # Contemporary league batting strike rate by season (additive sum!)
    lg_rows = db.execute(
        """SELECT season, SUM(runs) r, SUM(balls) b, SUM(fours+sixes) bnd, SUM(sixes) s6, SUM(dots) d
           FROM player_match_tempo WHERE competition=? GROUP BY season""",
        (competition,),
    ).fetchall()
    lg_by_s = {
        r["season"]: {
            "sr": safe_div(r["r"], r["b"], 100.0),
            "bnd_pct": safe_div(r["bnd"], r["b"], 100.0),
            "six_freq": safe_div(r["s6"], r["b"], 100.0),
            "dot_pct": safe_div(r["d"], r["b"], 100.0),
        }
        for r in lg_rows
    }

    inn_rows = [
        dict(r)
        for r in db.execute(
            """SELECT * FROM player_match_tempo
               WHERE competition=? AND player_id=?
               ORDER BY date, match_id, innings""",
            (competition, player_id),
        ).fetchall()
    ]
    if not inn_rows:
        return None
    if team_filter:
        c_team = canonical_team(competition, team_filter)
        inn_rows = [r for r in inn_rows if r["team"] == c_team]
        if not inn_rows:
            return None

    ph_rows = [
        dict(r)
        for r in db.execute(
            """SELECT season, phase, SUM(bat_runs) r, SUM(bat_balls) b, SUM(bat_outs) o,
                      SUM(bat_dots) d, SUM(bat_fours) f4, SUM(bat_sixes) s6, SUM(bat_rotation_balls) rot
               FROM gold_player_match_phase
               WHERE competition=? AND player_id=? AND batted=1
               GROUP BY season, phase""",
            (competition, player_id),
        ).fetchall()
    ]
    ph_by_s = defaultdict(dict)
    for r in ph_rows:
        ph_by_s[r["season"]][r["phase"]] = {
            "runs": r["r"], "balls": r["b"], "outs": r["o"],
            "sr": round(safe_div(r["r"], r["b"], 100.0), 1) if r["b"] else None,
            "dot_pct": round(safe_div(r["d"], r["b"], 100.0), 1) if r["b"] else None,
            "six_freq": round(safe_div(r["s6"], r["b"], 100.0), 2) if r["b"] else None,
        }

    # Group innings by season
    by_s = defaultdict(list)
    for r in inn_rows:
        by_s[r["season"]].append(r)

    seasons_sorted = sorted(by_s.keys(), key=_season_sort_key)
    seasonal = []
    cum_r = cum_b = 0
    prev_sr = None
    player_name = inn_rows[-1]["player"]

    for s in seasons_sorted:
        rows_s = by_s[s]
        inns_n = len(rows_s)
        runs = sum(r["runs"] for r in rows_s)
        balls = sum(r["balls"] for r in rows_s)
        outs = sum(r["outs"] for r in rows_s)
        dots = sum(r["dots"] for r in rows_s)
        fours = sum(r["fours"] for r in rows_s)
        sixes = sum(r["sixes"] for r in rows_s)
        rot = sum(r["rotation_balls"] for r in rows_s)
        b1_r, b1_b = sum(r["b1_10_runs"] for r in rows_s), sum(r["b1_10_balls"] for r in rows_s)
        b2_r, b2_b = sum(r["b11_20_runs"] for r in rows_s), sum(r["b11_20_balls"] for r in rows_s)
        b3_r, b3_b = sum(r["b21_30_runs"] for r in rows_s), sum(r["b21_30_balls"] for r in rows_s)
        b4_r, b4_b = sum(r["b31p_runs"] for r in rows_s), sum(r["b31p_balls"] for r in rows_s)
        p50_r, p50_b = sum(r["post50_runs"] for r in rows_s), sum(r["post50_balls"] for r in rows_s)
        cr_r, cr_b = sum(r["team_runs_on_crease"] for r in rows_s), sum(r["team_balls_on_crease"] for r in rows_s)
        tot_team_r = sum(r["innings_total_runs"] for r in rows_s)
        dec = [r for r in rows_s if r["won"] is not None]
        wins = sum(r["won"] for r in dec)

        sr = safe_div(runs, balls, 100.0)
        prior_career_sr = safe_div(cum_r, cum_b, 100.0) if cum_b >= 60 else None
        lg = lg_by_s.get(s, {})
        lg_sr = lg.get("sr")
        sr_vs_lg = (sr - lg_sr) if (sr is not None and lg_sr is not None) else None
        sr_delta_prev = (sr - prev_sr) if (sr is not None and prev_sr is not None) else None
        sr_delta_prior = (sr - prior_career_sr) if (sr is not None and prior_career_sr is not None) else None

        tag = "steady"
        if sr_vs_lg is not None and sr_delta_prior is not None:
            if sr_delta_prior >= 12.0 and sr_vs_lg >= 5.0:
                tag = "breakout_acceleration"
            elif sr_delta_prior >= 8.0:
                tag = "upward_shift"
            elif sr_delta_prior <= -12.0:
                tag = "slowdown"

        phs = ph_by_s.get(s, {})
        seasonal.append({
            "season": s,
            "team": rows_s[-1]["team"],
            "innings": inns_n,
            "runs": runs,
            "balls": balls,
            "outs": outs,
            "strike_rate": round(sr, 2) if sr is not None else None,
            "batting_avg": round(safe_div(runs, outs), 2) if outs else None,
            "runs_per_innings": round(runs / inns_n, 2),
            "balls_per_dismissal": round(balls / outs, 1) if outs else None,
            "boundary_pct": round(safe_div(fours + sixes, balls, 100.0), 1) if balls else None,
            "six_freq": round(safe_div(sixes, balls, 100.0), 2) if balls else None,
            "dot_pct": round(safe_div(dots, balls, 100.0), 1) if balls else None,
            "strike_rotation_pct": round(safe_div(rot, balls - fours - sixes, 100.0), 1) if (balls - fours - sixes) > 0 else None,
            "team_run_share_pct": round(safe_div(runs, tot_team_r, 100.0), 1) if tot_team_r else None,
            "pp_sr": phs.get("powerplay", {}).get("sr"),
            "mid_sr": phs.get("middle", {}).get("sr"),
            "death_sr": phs.get("death", {}).get("sr"),
            "b1_10_sr": round(safe_div(b1_r, b1_b, 100.0), 1) if b1_b else None,
            "b11_20_sr": round(safe_div(b2_r, b2_b, 100.0), 1) if b2_b else None,
            "b21_30_sr": round(safe_div(b3_r, b3_b, 100.0), 1) if b3_b else None,
            "b31p_sr": round(safe_div(b4_r, b4_b, 100.0), 1) if b4_b else None,
            "post50_sr": round(safe_div(p50_r, p50_b, 100.0), 1) if p50_b >= 10 else None,
            "league_avg_sr": round(lg_sr, 2) if lg_sr is not None else None,
            "sr_vs_league": round(sr_vs_lg, 2) if sr_vs_lg is not None else None,
            "sr_delta_prev_season": round(sr_delta_prev, 2) if sr_delta_prev is not None else None,
            "sr_delta_prior_career": round(sr_delta_prior, 2) if sr_delta_prior is not None else None,
            "team_rr_on_crease": round(safe_div(cr_r, cr_b, 6.0), 2) if cr_b else None,
            "team_win_pct": round(100.0 * wins / len(dec), 1) if dec else None,
            "evolution_tag": tag,
        })
        cum_r += runs
        cum_b += balls
        if balls >= 50:
            prev_sr = sr

    # Rolling windows (last 5, 10, 20 innings)
    rolling = {}
    for w in (5, 10, 20):
        if len(inn_rows) >= w:
            sl = inn_rows[-w:]
            r_w = sum(x["runs"] for x in sl)
            b_w = sum(x["balls"] for x in sl)
            o_w = sum(x["outs"] for x in sl)
            rolling[f"last_{w}"] = {
                "innings": w,
                "from_date": sl[0]["date"],
                "to_date": sl[-1]["date"],
                "runs": r_w,
                "balls": b_w,
                "strike_rate": round(safe_div(r_w, b_w, 100.0), 2) if b_w else None,
                "batting_avg": round(safe_div(r_w, o_w), 2) if o_w else None,
                "runs_per_innings": round(r_w / w, 2),
            }

    # Change-point detection on raw SR and league-adjusted SR (filtering seasons with >= 100 balls)
    qual_s = [x for x in seasonal if x["balls"] >= 100]
    cp_sr = detect_change_point([(x["season"], x["strike_rate"]) for x in qual_s])
    cp_rel = detect_change_point([(x["season"], x["sr_vs_league"]) for x in qual_s])

    # Performance splits: team win rate when player makes >= 50, 30+, vs < 20
    # Plus team scoring rate off-crease vs on-crease in the same innings!
    splits = {}
    for lbl, pred in (
        ("scored_50_plus", lambda r: r["runs"] >= 50),
        ("scored_30_plus", lambda r: r["runs"] >= 30),
        ("scored_under_20", lambda r: r["runs"] < 20),
        ("batting_first", lambda r: r["batting_first"] == 1),
        ("chasing", lambda r: r["batting_first"] == 0),
    ):
        sub = [r for r in inn_rows if pred(r)]
        dec = [r for r in sub if r["won"] is not None]
        w_n = sum(r["won"] for r in dec)
        lo, hi = wilson95(w_n, len(dec)) if dec else (0.0, 0.0)
        splits[lbl] = {
            "innings": len(sub),
            "decided": len(dec),
            "wins": w_n,
            "win_pct": round(100.0 * w_n / len(dec), 1) if dec else None,
            "ci95": [round(lo * 100, 1), round(hi * 100, 1)] if dec else None,
            "avg_runs": round(_mean([r["runs"] for r in sub]), 1) if sub else None,
            "sr": round(safe_div(sum(r["runs"] for r in sub), sum(r["balls"] for r in sub), 100.0), 1) if sub else None,
        }

    return {
        "competition": competition,
        "player_id": player_id,
        "player": player_name,
        "career_innings": len(inn_rows),
        "career_runs": sum(r["runs"] for r in inn_rows),
        "career_balls": sum(r["balls"] for r in inn_rows),
        "career_sr": round(safe_div(sum(r["runs"] for r in inn_rows), sum(r["balls"] for r in inn_rows), 100.0), 2),
        "seasonal": seasonal,
        "rolling_latest": rolling,
        "change_point_raw_sr": cp_sr,
        "change_point_league_adjusted_sr": cp_rel,
        "splits": splits,
        "pace_vs_spin_status": "Blocked: Cricsheet JSON does not include bowler style (pace vs spin).",
    }


def populate_player_evolution_table(db, competition, *, min_career_innings=25):
    """Materialize gold_player_evolution for all qualifying batters in a competition."""
    db.execute("DELETE FROM gold_player_evolution WHERE competition=?", (competition,))
    pids = [
        r[0]
        for r in db.execute(
            """SELECT player_id FROM player_match_tempo
               WHERE competition=? GROUP BY player_id HAVING COUNT(*) >= ?""",
            (competition, min_career_innings),
        ).fetchall()
    ]
    rows_ins = []
    for pid in pids:
        ev = player_evolution(db, competition, pid)
        if not ev:
            continue
        for s in ev["seasonal"]:
            if s["innings"] < 3:
                continue
            rows_ins.append((
                competition, pid, ev["player"], s["season"], s["team"],
                s["innings"], s["runs"], s["balls"], s["outs"],
                s["strike_rate"], s["batting_avg"], s["runs_per_innings"],
                s["boundary_pct"], s["six_freq"], s["dot_pct"],
                s["pp_sr"], s["mid_sr"], s["death_sr"],
                s["b1_10_sr"], s["b11_20_sr"], s["b21_30_sr"], s["b31p_sr"],
                s["league_avg_sr"], s["sr_vs_league"],
                s["sr_delta_prev_season"], s["sr_delta_prior_career"],
                s["team_rr_on_crease"], s["team_win_pct"], s["evolution_tag"],
            ))
    if rows_ins:
        db.executemany(
            "INSERT INTO gold_player_evolution VALUES (" + ",".join("?" for _ in range(len(rows_ins[0]))) + ")",
            rows_ins,
        )
    return len(rows_ins)


# ---------------------------------------------------------------------------
# Phase 7 — Configurable Opening-Pair & Player Dependency Scenario Engine
# ---------------------------------------------------------------------------


def _eval_scenario_subset(subset, base_win_pct, *, label, group, comp, scope_label, team):
    n = len(subset)
    dec = [r for r in subset if r["won"] is not None]
    wins = sum(r["won"] for r in dec)
    losses = len(dec) - wins
    ties_nr = n - len(dec)
    win_pct = (100.0 * wins / len(dec)) if dec else None
    lo, hi = wilson95(wins, len(dec)) if dec else (None, None)
    diff_pp = (win_pct - base_win_pct) if (win_pct is not None and base_win_pct is not None) else None

    pp_vals = [r["team_pp_runs"] for r in subset if r["team_pp_balls"] >= 36]
    mid_r, mid_b = sum(r["team_mid_runs"] for r in subset), sum(r["team_mid_balls"] for r in subset)
    dth_r, dth_b = sum(r["team_death_runs"] for r in subset), sum(r["team_death_balls"] for r in subset)
    # Comparable final score: batting-first standard innings (or all innings if none batting first)
    bf_subs = [r for r in subset if r["batting_first"] == 1 and r["is_standard"] == 1]
    final_vals = [r["team_total_runs"] for r in (bf_subs or subset)]
    rem_vals = [r["remaining_bat_runs"] for r in subset]

    bf_dec = [r for r in dec if r["batting_first"] == 1]
    ch_dec = [r for r in dec if r["batting_first"] == 0]
    warn = f"Small sample (n={n}); interpret uncertainty intervals cautiously." if n < 10 else ""
    return {
        "competition": comp,
        "scope_label": scope_label,
        "team": team,
        "scenario_group": group,
        "scenario_name": label,
        "matches": n,
        "wins": wins,
        "losses": losses,
        "ties_nr": ties_nr,
        "win_pct": round(win_pct, 1) if win_pct is not None else None,
        "ci_low": round(lo * 100.0, 1) if lo is not None else None,
        "ci_high": round(hi * 100.0, 1) if hi is not None else None,
        "baseline_win_pct": round(base_win_pct, 1) if base_win_pct is not None else None,
        "win_rate_diff_pp": round(diff_pp, 1) if diff_pp is not None else None,
        "avg_pp_score": round(_mean(pp_vals), 1) if pp_vals else None,
        "avg_mid_rr": round(safe_div(mid_r, mid_b, 6.0), 2) if mid_b else None,
        "avg_death_rr": round(safe_div(dth_r, dth_b, 6.0), 2) if dth_b else None,
        "avg_final_score": round(_mean(final_vals), 1) if final_vals else None,
        "avg_remaining_bat_runs": round(_mean(rem_vals), 1) if rem_vals else None,
        "bat_first_win_pct": round(100.0 * sum(r["won"] for r in bf_dec) / len(bf_dec), 1) if bf_dec else None,
        "chase_win_pct": round(100.0 * sum(r["won"] for r in ch_dec) / len(ch_dec), 1) if ch_dec else None,
        "sample_warning": warn,
        "match_ids": [r["match_id"] for r in subset],
    }


def opening_pair_scenarios(db, competition, team, batter_a_id, batter_b_id, *, seasons=None):
    """Evaluate all 10 opening-pair scenarios plus league/team dependency benchmarks."""
    db.row_factory = sqlite3.Row
    c_team = canonical_team(competition, team)
    pair_key = "|".join(sorted((batter_a_id, batter_b_id)))
    params = [competition, c_team, pair_key]
    s_sql = ""
    if seasons:
        s_sql = " AND season IN (" + ",".join("?" for _ in seasons) + ")"
        params.extend(seasons)
    rows = [
        dict(r)
        for r in db.execute(
            f"""SELECT * FROM gold_opening_pair_performance
                WHERE competition=? AND team=? AND pair_key=?{s_sql}
                ORDER BY date, match_id""",
            tuple(params),
        ).fetchall()
    ]
    if not rows:
        return None

    # Canonical ordering inside row: batter_a_id < batter_b_id
    id_a, name_a = rows[-1]["batter_a_id"], rows[-1]["batter_a_name"]
    id_b, name_b = rows[-1]["batter_b_id"], rows[-1]["batter_b_name"]
    scope_label = f"{name_a} & {name_b}"
    dec_all = [r for r in rows if r["won"] is not None]
    base_win = (100.0 * sum(r["won"] for r in dec_all) / len(dec_all)) if dec_all else None
    seasons_used = sorted({r["season"] for r in rows}, key=_season_sort_key)

    defs = [
        ("1. Both survive powerplay", lambda r: r["both_survive_pp"] == 1),
        (f"2. Only {name_a} out in powerplay", lambda r: r["only_a_out_pp"] == 1),
        (f"3. Only {name_b} out in powerplay", lambda r: r["only_b_out_pp"] == 1),
        ("4. Both dismissed in powerplay", lambda r: r["both_out_pp"] == 1),
        ("5. Both survive 10 overs", lambda r: r["both_survive_10"] == 1),
        ("6. At least one out in first 2 overs", lambda r: r["one_out_first_2"] == 1),
        ("7. Both dismissed within first 3 overs", lambda r: r["both_out_first_3"] == 1),
        ("8. Opening stand exceeds 50", lambda r: r["stand_runs"] > 50),
        ("9. Opening stand exceeds 100", lambda r: r["stand_runs"] > 100),
        ("10. Opening stand ends below 20", lambda r: r["stand_runs"] < 20),
    ]
    scenarios = [
        _eval_scenario_subset(
            [r for r in rows if pred(r)], base_win,
            label=lbl, group="opening_pair", comp=competition, scope_label=scope_label, team=c_team,
        )
        for lbl, pred in defs
    ]

    # Benchmarks in the SAME seasons window + full competition history
    s_ph = ",".join("?" for _ in seasons_used)
    same_era_other_teams = [
        dict(r)
        for r in db.execute(
            f"""SELECT * FROM gold_opening_pair_performance
                WHERE competition=? AND season IN ({s_ph}) AND team!=?""",
            (competition, *seasons_used, c_team),
        ).fetchall()
    ]
    team_all_history = [
        dict(r)
        for r in db.execute(
            """SELECT * FROM gold_opening_pair_performance
               WHERE competition=? AND team=?""",
            (competition, c_team),
        ).fetchall()
    ]
    league_all = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM gold_opening_pair_performance WHERE competition=?",
            (competition,),
        ).fetchall()
    ]

    def _bm(pool, pred, name_lbl, tm_lbl):
        sub = [r for r in pool if pred(r)]
        dec_p = [r for r in pool if r["won"] is not None]
        pool_base = (100.0 * sum(r["won"] for r in dec_p) / len(dec_p)) if dec_p else 50.0
        return _eval_scenario_subset(
            sub, pool_base, label=name_lbl, group="benchmark",
            comp=competition, scope_label=f"benchmark:{scope_label}", team=tm_lbl,
        )

    benchmarks = {
        "team_any_two_pp_wickets_all_seasons": _bm(
            team_all_history, lambda r: r["team_pp_wkts"] >= 2,
            f"{c_team} losing 2+ PP wickets (all seasons)", c_team,
        ),
        "other_teams_both_openers_out_pp_same_seasons": _bm(
            same_era_other_teams, lambda r: r["both_out_pp"] == 1,
            f"Other teams losing both openers in PP ({seasons_used[0]}–{seasons_used[-1]})", "Other teams",
        ),
        "other_teams_both_survive_pp_same_seasons": _bm(
            same_era_other_teams, lambda r: r["both_survive_pp"] == 1,
            f"Other teams both openers survive PP ({seasons_used[0]}–{seasons_used[-1]})", "Other teams",
        ),
        "league_all_both_openers_out_pp": _bm(
            league_all, lambda r: r["both_out_pp"] == 1,
            "All league teams losing both openers in PP (all seasons)", "League",
        ),
        "league_all_stand_below_20": _bm(
            league_all, lambda r: r["stand_runs"] < 20,
            "All league teams opening stand < 20 (all seasons)", "League",
        ),
    }

    # Compare against ALL other opening pairs in the competition with >= 15 matches together
    by_pair = defaultdict(list)
    for r in league_all:
        by_pair[r["team"], r["pair_key"]].append(r)
    peer_pairs = []
    for (ptm, pkey), plist in by_pair.items():
        if len(plist) < 15:
            continue
        dec_p = [r for r in plist if r["won"] is not None]
        if len(dec_p) < 12:
            continue
        ov_w = 100.0 * sum(r["won"] for r in dec_p) / len(dec_p)
        both_out = [r for r in dec_p if r["both_out_pp"] == 1]
        not_both = [r for r in dec_p if r["both_out_pp"] == 0]
        bo_w = (100.0 * sum(r["won"] for r in both_out) / len(both_out)) if both_out else None
        nb_w = (100.0 * sum(r["won"] for r in not_both) / len(not_both)) if not_both else None
        peer_pairs.append({
            "team": ptm,
            "pair": f"{plist[-1]['batter_a_name']} & {plist[-1]['batter_b_name']}",
            "pair_key": pkey,
            "matches": len(plist),
            "avg_stand": round(_mean([r["stand_runs"] for r in plist]), 1),
            "overall_win_pct": round(ov_w, 1),
            "both_out_pp_n": len(both_out),
            "both_out_pp_win_pct": round(bo_w, 1) if bo_w is not None else None,
            "at_least_one_survives_pp_win_pct": round(nb_w, 1) if nb_w is not None else None,
            "dependency_gap_pp": round(nb_w - bo_w, 1) if (bo_w is not None and nb_w is not None) else None,
        })
    peer_pairs.sort(key=lambda x: -(x["dependency_gap_pp"] if x["dependency_gap_pp"] is not None else -999))

    return {
        "competition": competition,
        "team": c_team,
        "pair_key": pair_key,
        "batter_a": {"player_id": id_a, "name": name_a},
        "batter_b": {"player_id": id_b, "name": name_b},
        "seasons": seasons_used,
        "overall": {
            "matches": len(rows),
            "decided": len(dec_all),
            "wins": sum(r["won"] for r in dec_all),
            "win_pct": round(base_win, 1) if base_win is not None else None,
            "avg_stand_runs": round(_mean([r["stand_runs"] for r in rows]), 1),
            "avg_stand_balls": round(_mean([r["stand_legal_balls"] for r in rows]), 1),
        },
        "scenarios": scenarios,
        "benchmarks": benchmarks,
        "peer_opening_pairs": peer_pairs[:15],
        "methodological_note": (
            "Survival and stand-size scenarios are partially coupled to match state and chase targets; "
            "compare win-rate drops against other teams losing both openers in the same seasons "
            "before attributing team-specific dependency."
        ),
    }


def populate_dependency_and_scenarios(db, competition, *, flagship_pairs=()):
    """Materialize gold_player_dependency and gold_scenario_outcomes."""
    db.row_factory = sqlite3.Row
    db.execute("DELETE FROM gold_player_dependency WHERE competition=?", (competition,))
    db.execute("DELETE FROM gold_scenario_outcomes WHERE competition=?", (competition,))

    # Team season batting & bowling totals for concentration shares
    team_bat_tot = {
        (r["season"], r["team"]): (r["runs"], r["m"])
        for r in db.execute(
            """SELECT season, team, SUM(runs_for) runs, COUNT(*) m
               FROM gold_team_match_outcome WHERE competition=? GROUP BY season, team""",
            (competition,),
        )
    }
    team_wkt_tot = {
        (r["season"], r["team"]): r["wkts"]
        for r in db.execute(
            """SELECT season, team, SUM(bowler_wickets_taken) wkts
               FROM gold_team_match_outcome WHERE competition=? GROUP BY season, team""",
            (competition,),
        )
    }

    # Batting dependency per (season, team, player_id)
    bat_rows = db.execute(
        """SELECT season, team, player_id, player, runs, team_runs_on_crease, team_balls_on_crease,
                  innings_total_runs, won
           FROM player_match_tempo WHERE competition=?""",
        (competition,),
    ).fetchall()
    by_bt = defaultdict(list)
    for r in bat_rows:
        by_bt[r["season"], r["team"], r["player_id"]].append(r)

    dep_insert = []
    for (season, team, pid), plist in by_bt.items():
        if len(plist) < 6:
            continue
        tot_r, tm_m = team_bat_tot.get((season, team), (0, len(plist)))
        p_runs = sum(x["runs"] for x in plist)
        share = safe_div(p_runs, tot_r, 100.0)
        hi = [x for x in plist if x["runs"] >= 30 and x["won"] is not None]
        lo = [x for x in plist if x["runs"] < 30 and x["won"] is not None]
        w_hi = safe_div(sum(x["won"] for x in hi), len(hi), 100.0) if hi else None
        w_lo = safe_div(sum(x["won"] for x in lo), len(lo), 100.0) if lo else None
        cr_r = sum(x["team_runs_on_crease"] for x in plist)
        cr_b = sum(x["team_balls_on_crease"] for x in plist)
        off_r = sum(max(0, x["innings_total_runs"] - x["team_runs_on_crease"]) for x in plist)
        off_b = sum(max(0, 120 - x["team_balls_on_crease"]) for x in plist)
        dep_insert.append((
            competition, season, team, pid, plist[-1]["player"], "batting",
            len(plist), tm_m, round(share, 2) if share is not None else None, None,
            round(w_hi, 1) if w_hi is not None else None,
            round(w_lo, 1) if w_lo is not None else None,
            round(w_hi - w_lo, 1) if (w_hi is not None and w_lo is not None) else None,
            len(hi), len(lo),
            round(safe_div(cr_r, cr_b, 6.0), 2) if cr_b else None,
            round(safe_div(off_r, off_b, 6.0), 2) if off_b else None,
            "Impact threshold: 30+ runs (descriptive association; score-linked outcome coupling applies).",
        ))

    # Bowling dependency (2+ wickets vs 0 wickets)
    bowl_rows = db.execute(
        """SELECT p.season, p.team, p.player_id, MAX(p.player) player, p.match_id,
                  SUM(p.bowl_wickets) wkts, o.won
           FROM gold_player_match_phase p
           JOIN gold_team_match_outcome o ON o.match_id=p.match_id AND o.team=p.team
           WHERE p.competition=? AND p.bowled=1
           GROUP BY p.season, p.team, p.player_id, p.match_id""",
        (competition,),
    ).fetchall()
    by_wl = defaultdict(list)
    for r in bowl_rows:
        by_wl[r["season"], r["team"], r["player_id"]].append(r)
    for (season, team, pid), plist in by_wl.items():
        if len(plist) < 6:
            continue
        tot_w = team_wkt_tot.get((season, team), 0)
        tm_m = team_bat_tot.get((season, team), (0, len(plist)))[1]
        pw = sum(x["wkts"] for x in plist)
        wshare = safe_div(pw, tot_w, 100.0)
        hi = [x for x in plist if x["wkts"] >= 2 and x["won"] is not None]
        lo = [x for x in plist if x["wkts"] == 0 and x["won"] is not None]
        w_hi = safe_div(sum(x["won"] for x in hi), len(hi), 100.0) if hi else None
        w_lo = safe_div(sum(x["won"] for x in lo), len(lo), 100.0) if lo else None
        dep_insert.append((
            competition, season, team, pid, plist[-1]["player"], "bowling",
            len(plist), tm_m, None, round(wshare, 2) if wshare is not None else None,
            round(w_hi, 1) if w_hi is not None else None,
            round(w_lo, 1) if w_lo is not None else None,
            round(w_hi - w_lo, 1) if (w_hi is not None and w_lo is not None) else None,
            len(hi), len(lo), None, None,
            "Impact threshold: 2+ bowler-credited wickets vs wicketless spells.",
        ))

    if dep_insert:
        db.executemany(
            "INSERT INTO gold_player_dependency VALUES (" + ",".join("?" for _ in range(len(dep_insert[0]))) + ")",
            dep_insert,
        )

    # Materialize top opening pairs (>= 20 matches) + any explicitly requested flagship pairs
    top_pairs = [
        (r["team"], r["batter_a_id"], r["batter_b_id"])
        for r in db.execute(
            """SELECT team, batter_a_id, batter_b_id, COUNT(*) n
               FROM gold_opening_pair_performance
               WHERE competition=? GROUP BY team, pair_key HAVING n >= 20
               ORDER BY n DESC LIMIT 12""",
            (competition,),
        ).fetchall()
    ]
    seen_p = set()
    scen_insert = []
    for team, a_id, b_id in list(flagship_pairs) + top_pairs:
        key = (canonical_team(competition, team), "|".join(sorted((a_id, b_id))))
        if key in seen_p:
            continue
        seen_p.add(key)
        res = opening_pair_scenarios(db, competition, team, a_id, b_id)
        if not res:
            continue
        for s in res["scenarios"]:
            scen_insert.append((
                s["competition"], s["scope_label"], s["team"], s["scenario_group"], s["scenario_name"],
                s["matches"], s["wins"], s["losses"], s["ties_nr"],
                s["win_pct"], s["ci_low"], s["ci_high"], s["baseline_win_pct"], s["win_rate_diff_pp"],
                s["avg_pp_score"], s["avg_mid_rr"], s["avg_death_rr"],
                s["avg_final_score"], s["avg_remaining_bat_runs"],
                s["bat_first_win_pct"], s["chase_win_pct"], s["sample_warning"],
            ))
    if scen_insert:
        db.executemany(
            "INSERT OR REPLACE INTO gold_scenario_outcomes VALUES (" + ",".join("?" for _ in range(len(scen_insert[0]))) + ")",
            scen_insert,
        )
    return len(dep_insert), len(scen_insert)


# ---------------------------------------------------------------------------
# Phase 8 — Statistical Relationship & Correlation Engine
# ---------------------------------------------------------------------------


def relationship_analysis(db, competition, *, populate_table=True):
    """Test match-level (one side per match) & team-season relationships with FDR and split-era checks."""
    db.row_factory = sqlite3.Row
    # Match-level: select strictly batting_first=1 per standard decided match -> independent matches!
    m_rows = [
        dict(r)
        for r in db.execute(
            """SELECT o.*,
                      p_pp.dots pp_dots, p_pp.fours+p_pp.sixes pp_bnds, p_pp.batter_balls pp_bb,
                      p_pp.rotation_balls pp_rot, p_pp.non_boundary_balls pp_nbb,
                      p_tot.tot_dots, p_tot.tot_lb, p_tot.tot_bnds, p_tot.tot_bb,
                      p_tot.tot_rot, p_tot.tot_nbb,
                      op.stand_runs opening_stand
               FROM gold_team_match_outcome o
               LEFT JOIN gold_team_match_phase p_pp
                 ON p_pp.match_id=o.match_id AND p_pp.innings=o.innings AND p_pp.phase='powerplay'
               LEFT JOIN (
                   SELECT match_id, innings,
                          SUM(dots) tot_dots, SUM(legal_balls) tot_lb,
                          SUM(fours+sixes) tot_bnds, SUM(batter_balls) tot_bb,
                          SUM(rotation_balls) tot_rot, SUM(non_boundary_balls) tot_nbb
                   FROM gold_team_match_phase WHERE competition=?
                   GROUP BY match_id, innings
               ) p_tot ON p_tot.match_id=o.match_id AND p_tot.innings=o.innings
               LEFT JOIN gold_opening_pair_performance op
                 ON op.match_id=o.match_id AND op.innings=o.innings
               WHERE o.competition=? AND o.is_standard=1 AND o.batting_first=1 AND o.won IS NOT NULL
               ORDER BY o.date, o.match_id""",
            (competition, competition),
        ).fetchall()
    ]
    seasons_all = sorted({r["season"] for r in m_rows}, key=_season_sort_key)
    split_idx = len(seasons_all) // 2
    early_set = set(seasons_all[:split_idx])
    late_set = set(seasons_all[split_idx:])

    def _feat(r, name):
        if name == "pp_bat_rr":
            return safe_div(r["pp_bat_runs"], r["pp_bat_balls"], 6.0)
        if name == "pp_bat_wkts":
            return float(r["pp_bat_wkts"])
        if name == "mid_bat_rr":
            return safe_div(r["mid_bat_runs"], r["mid_bat_balls"], 6.0)
        if name == "death_bat_rr":
            return safe_div(r["death_bat_runs"], r["death_bat_balls"], 6.0) if r["death_bat_balls"] >= 12 else None
        if name == "pp_bowl_econ":
            return safe_div(r["pp_bowl_runs"], r["pp_bowl_balls"], 6.0)
        if name == "death_bowl_econ":
            return safe_div(r["death_bowl_runs"], r["death_bowl_balls"], 6.0) if r["death_bowl_balls"] >= 12 else None
        if name == "opening_stand":
            return float(r["opening_stand"]) if r["opening_stand"] is not None else None
        if name == "boundary_pct":
            return safe_div(r["tot_bnds"], r["tot_bb"], 100.0) if r["tot_bb"] else None
        if name == "dot_pct":
            return safe_div(r["tot_dots"], r["tot_lb"], 100.0) if r["tot_lb"] else None
        if name == "strike_rotation_pct":
            return safe_div(r["tot_rot"], r["tot_nbb"], 100.0) if r["tot_nbb"] else None
        if name == "extras_conceded":
            return float(r["extras_conceded"])
        if name == "pp_rr_diff":
            return r["pp_rr_diff"]
        if name == "mid_rr_diff":
            return r["mid_rr_diff"]
        if name == "death_rr_diff":
            return r["death_rr_diff"]
        return None

    match_specs = [
        ("pp_bat_rr", "match_win", "One side per standard match (batting first); phase pace partially linked to total."),
        ("pp_bat_wkts", "match_win", "One side per standard match (batting first)."),
        ("mid_bat_rr", "match_win", "One side per standard match (batting first)."),
        ("death_bat_rr", "match_win", "Requires >= 12 legal death balls; excludes early all-outs."),
        ("pp_bowl_econ", "match_win", "Lower bowling economy corresponds to higher win rate (negative r expected)."),
        ("death_bowl_econ", "match_win", "Requires >= 12 legal death balls bowled; excludes chases ending before over 17."),
        ("pp_bat_wkts", "final_score", "First-innings final total vs wickets lost in overs 1–6."),
        ("opening_stand", "match_win", "First-innings opening partnership runs vs match win."),
        ("boundary_pct", "match_win", "First-innings boundary percentage vs match win."),
        ("dot_pct", "match_win", "First-innings dot-ball percentage vs match win (negative r expected)."),
        ("strike_rotation_pct", "match_win", "First-innings non-boundary strike rotation % vs match win."),
        ("extras_conceded", "match_win", "Total extras conceded by batting-first team while bowling."),
        ("pp_rr_diff", "match_win", "Batting-minus-bowling powerplay RR differential (one side per match)."),
        ("mid_rr_diff", "match_win", "Batting-minus-bowling middle-over RR differential (one side per match)."),
        ("death_rr_diff", "match_win", "Batting-minus-bowling death-over RR differential (entered by both teams)."),
    ]

    results = []
    for mx, my, lim in match_specs:
        obs = []
        for r in m_rows:
            x = _feat(r, mx)
            y = float(r["won"]) if my == "match_win" else float(r["runs_for"])
            if x is not None:
                obs.append((x, y, r["season"], r["match_id"]))
        if len(obs) < 20:
            continue
        xs = [o[0] for o in obs]
        ys = [o[1] for o in obs]
        r_val, p_val = pearson_r(xs, ys)
        rho_val, _ = spearman_rho(xs, ys)
        lo_ci, hi_ci = bootstrap_ci(obs, lambda s: pearson_r([z[0] for z in s], [z[1] for z in s])[0], n_boot=300, seed=42)
        early_obs = [o for o in obs if o[2] in early_set]
        late_obs = [o for o in obs if o[2] in late_set]
        er = pearson_r([o[0] for o in early_obs], [o[1] for o in early_obs])[0] if len(early_obs) >= 15 else None
        lr = pearson_r([o[0] for o in late_obs], [o[1] for o in late_obs])[0] if len(late_obs) >= 15 else None
        stable = int(
            er is not None and lr is not None
            and (er * lr > 0) and min(abs(er), abs(lr)) >= 0.08
        )
        diff_pp = rr_v = or_v = None
        if my == "match_win":
            med_x = sorted(xs)[len(xs) // 2]
            hi_g = [o[1] for o in obs if o[0] > med_x]
            lo_g = [o[1] for o in obs if o[0] <= med_x]
            if hi_g and lo_g:
                diff_pp, rr_v, or_v = relative_risk_and_odds(sum(hi_g), len(hi_g), sum(lo_g), len(lo_g))
        results.append({
            "competition": competition, "grain": "match", "metric_x": mx, "metric_y": my,
            "n": len(obs),
            "pearson_r": round(r_val, 4), "spearman_rho": round(rho_val, 4),
            "win_rate_diff_pp": round(diff_pp, 1) if diff_pp is not None else None,
            "relative_risk": round(rr_v, 3) if rr_v is not None else None,
            "odds_ratio": round(or_v, 3) if or_v is not None else None,
            "ci_low": round(lo_ci, 4) if lo_ci is not None else None,
            "ci_high": round(hi_ci, 4) if hi_ci is not None else None,
            "p_value": round(p_val, 6) if p_val is not None else None,
            "early_period_r": round(er, 4) if er is not None else None,
            "late_period_r": round(lr, 4) if lr is not None else None,
            "stable_across_eras": stable,
            "limitation": lim,
        })

    # Team-season-level relationships (strictly league-stage predictors!)
    ts_rows = [
        dict(r)
        for r in db.execute(
            """SELECT p.*,
                      bp.run_rate pp_bat_rr, bm.run_rate mid_bat_rr, bd.run_rate death_bat_rr,
                      wp.run_rate pp_bowl_rr, wm.run_rate mid_bowl_rr, wd.run_rate death_bowl_rr
               FROM gold_team_season_performance p
               LEFT JOIN gold_team_season_phase bp ON bp.competition=p.competition AND bp.season=p.season AND bp.team=p.team AND bp.phase='powerplay' AND bp.role='batting' AND bp.stage_filter='league'
               LEFT JOIN gold_team_season_phase bm ON bm.competition=p.competition AND bm.season=p.season AND bm.team=p.team AND bm.phase='middle' AND bm.role='batting' AND bm.stage_filter='league'
               LEFT JOIN gold_team_season_phase bd ON bd.competition=p.competition AND bd.season=p.season AND bd.team=p.team AND bd.phase='death' AND bd.role='batting' AND bd.stage_filter='league'
               LEFT JOIN gold_team_season_phase wp ON wp.competition=p.competition AND wp.season=p.season AND wp.team=p.team AND wp.phase='powerplay' AND wp.role='bowling' AND wp.stage_filter='league'
               LEFT JOIN gold_team_season_phase wm ON wm.competition=p.competition AND wm.season=p.season AND wm.team=p.team AND wm.phase='middle' AND wm.role='bowling' AND wm.stage_filter='league'
               LEFT JOIN gold_team_season_phase wd ON wd.competition=p.competition AND wd.season=p.season AND wd.team=p.team AND wd.phase='death' AND wd.role='bowling' AND wd.stage_filter='league'
               WHERE p.competition=? AND p.league_matches >= 8 AND p.league_win_pct IS NOT NULL""",
            (competition,),
        ).fetchall()
    ]
    season_specs = [
        ("bat_rr_league", "league_win_pct", "League-stage batting run rate vs league win %."),
        ("bowl_rr_league", "league_win_pct", "League-stage bowling run rate conceded vs league win % (lower is better)."),
        ("pp_rr_diff", "league_win_pct", "League-stage powerplay RR differential vs league win %."),
        ("mid_rr_diff", "league_win_pct", "League-stage middle-over RR differential vs league win %."),
        ("death_rr_diff", "league_win_pct", "League-stage death-over RR differential vs league win %."),
        ("pp_bat_rr", "league_win_pct", "League-stage powerplay batting RR vs league win % (confounded by era inflation across seasons)."),
        ("mid_bat_rr", "league_win_pct", "League-stage middle-over batting RR vs league win %."),
        ("death_bat_rr", "league_win_pct", "League-stage death-over batting RR vs league win %."),
        ("pp_bowl_rr", "league_win_pct", "League-stage powerplay bowling RR vs league win %."),
        ("death_bowl_rr", "league_win_pct", "League-stage death bowling RR vs league win %."),
        ("top2_bat_concentration", "league_win_pct", "Top-2 batter share per innings vs league win %."),
        ("net_rr_league", "playoff_qualified", "League-stage NRR vs playoff qualification."),
        ("bat_rr_league", "champion", "League-stage batting RR vs verified championship (rare outcome; small champion n)."),
        ("bowl_rr_league", "champion", "League-stage bowling RR vs verified championship (rare outcome; small champion n)."),
    ]
    for mx, my, lim in season_specs:
        obs = [
            (r[mx], float(r[my]), r["season"], r["team"])
            for r in ts_rows
            if r.get(mx) is not None and r.get(my) is not None
        ]
        if len(obs) < 16:
            continue
        xs = [o[0] for o in obs]
        ys = [o[1] for o in obs]
        r_val, p_val = pearson_r(xs, ys)
        rho_val, _ = spearman_rho(xs, ys)
        lo_ci, hi_ci = bootstrap_ci(
            obs, lambda s: pearson_r([z[0] for z in s], [z[1] for z in s])[0],
            n_boot=300, seed=42, cluster_key=lambda o: o[3],
        )
        early_obs = [o for o in obs if o[2] in early_set]
        late_obs = [o for o in obs if o[2] in late_set]
        er = pearson_r([o[0] for o in early_obs], [o[1] for o in early_obs])[0] if len(early_obs) >= 12 else None
        lr = pearson_r([o[0] for o in late_obs], [o[1] for o in late_obs])[0] if len(late_obs) >= 12 else None
        stable = int(er is not None and lr is not None and (er * lr > 0) and min(abs(er), abs(lr)) >= 0.12)
        results.append({
            "competition": competition, "grain": "team_season", "metric_x": mx, "metric_y": my,
            "n": len(obs),
            "pearson_r": round(r_val, 4), "spearman_rho": round(rho_val, 4),
            "win_rate_diff_pp": None, "relative_risk": None, "odds_ratio": None,
            "ci_low": round(lo_ci, 4) if lo_ci is not None else None,
            "ci_high": round(hi_ci, 4) if hi_ci is not None else None,
            "p_value": round(p_val, 6) if p_val is not None else None,
            "early_period_r": round(er, 4) if er is not None else None,
            "late_period_r": round(lr, 4) if lr is not None else None,
            "stable_across_eras": stable,
            "limitation": lim,
        })

    # Apply Benjamini–Hochberg FDR across all tested relationships
    qs = benjamini_hochberg([r["p_value"] for r in results])
    for r, q in zip(results, qs):
        r["fdr_q"] = round(q, 6) if q is not None else None
        ar = abs(r["pearson_r"])
        if q is not None and q < 0.01 and ar >= 0.30 and r["stable_across_eras"]:
            r["verdict"] = "Strong supported association"
        elif q is not None and q < 0.05 and ar >= 0.15 and r["stable_across_eras"]:
            r["verdict"] = "Moderate supported association"
        elif q is not None and q < 0.10 and ar >= 0.08:
            r["verdict"] = "Weak association"
        else:
            r["verdict"] = "No clear association"

    # Multivariable models directly comparing PP batting, Middle control, Death batting, and Death bowling!
    # 1) Match-level standardized logistic regression (one side per match, complete 6-feature rows)
    mv_feats = [
        "pp_bat_rr", "pp_bat_wkts", "mid_bat_rr", "death_bat_rr",
        "pp_bowl_econ", "mid_bowl_econ", "death_bowl_econ",
    ]
    mv_x, mv_y = [], []
    for r in m_rows:
        if r["pp_bat_balls"] >= 36 and r["mid_bat_balls"] >= 36 and r["death_bat_balls"] >= 12 and r["pp_bowl_balls"] >= 36 and r["mid_bowl_balls"] >= 36 and r["death_bowl_balls"] >= 12:
            mv_x.append([
                r["pp_bat_runs"] * 6.0 / r["pp_bat_balls"],
                float(r["pp_bat_wkts"]),
                r["mid_bat_runs"] * 6.0 / r["mid_bat_balls"],
                r["death_bat_runs"] * 6.0 / r["death_bat_balls"],
                r["pp_bowl_runs"] * 6.0 / r["pp_bowl_balls"],
                r["mid_bowl_runs"] * 6.0 / r["mid_bowl_balls"],
                r["death_bowl_runs"] * 6.0 / r["death_bowl_balls"],
            ])
            mv_y.append(int(r["won"]))
    match_logistic = logistic_standardized(mv_x, mv_y, mv_feats)

    # 2) Season-level standardized OLS (league win % ~ season-centered 6 phase rates!)
    # Subtract each season's league mean so era scoring inflation never biases the phase weights!
    s_means = defaultdict(lambda: defaultdict(list))
    for r in ts_rows:
        for col in ("pp_bat_rr", "mid_bat_rr", "death_bat_rr", "pp_bowl_rr", "mid_bowl_rr", "death_bowl_rr"):
            if r.get(col) is not None:
                s_means[r["season"]][col].append(r[col])
    ols_feats = [
        "pp_bat_vs_season", "mid_bat_vs_season", "death_bat_vs_season",
        "pp_bowl_vs_season", "mid_bowl_vs_season", "death_bowl_vs_season",
    ]
    ols_x, ols_y = [], []
    for r in ts_rows:
        cols_ok = all(r.get(c) is not None for c in ("pp_bat_rr", "mid_bat_rr", "death_bat_rr", "pp_bowl_rr", "mid_bowl_rr", "death_bowl_rr"))
        if cols_ok:
            sm = s_means[r["season"]]
            ols_x.append([
                r["pp_bat_rr"] - _mean(sm["pp_bat_rr"]),
                r["mid_bat_rr"] - _mean(sm["mid_bat_rr"]),
                r["death_bat_rr"] - _mean(sm["death_bat_rr"]),
                _mean(sm["pp_bowl_rr"]) - r["pp_bowl_rr"],   # Positive = better bowling (lower econ)
                _mean(sm["mid_bowl_rr"]) - r["mid_bowl_rr"],
                _mean(sm["death_bowl_rr"]) - r["death_bowl_rr"],
            ])
            ols_y.append(r["league_win_pct"])
    season_ols = ols_standardized(ols_x, ols_y, ols_feats)

    # Also season-level OLS with 3 phase differentials (PP diff, Mid diff, Death diff)
    diff_x, diff_y = [], []
    for r in ts_rows:
        if r.get("pp_rr_diff") is not None and r.get("mid_rr_diff") is not None and r.get("death_rr_diff") is not None:
            diff_x.append([r["pp_rr_diff"], r["mid_rr_diff"], r["death_rr_diff"]])
            diff_y.append(r["league_win_pct"])
    season_diff_ols = ols_standardized(diff_x, diff_y, ["pp_rr_diff", "mid_rr_diff", "death_rr_diff"])

    if populate_table:
        db.execute("DELETE FROM gold_metric_relationships WHERE competition=?", (competition,))
        rel_ins = [
            (
                r["competition"], r["grain"], r["metric_x"], r["metric_y"], r["n"],
                r["pearson_r"], r["spearman_rho"], r["win_rate_diff_pp"], r["relative_risk"],
                r["odds_ratio"], r["ci_low"], r["ci_high"], r["p_value"], r["fdr_q"],
                r["early_period_r"], r["late_period_r"], r["stable_across_eras"],
                r["verdict"], r["limitation"],
            )
            for r in results
        ]
        if rel_ins:
            db.executemany(
                "INSERT INTO gold_metric_relationships VALUES (" + ",".join("?" for _ in range(len(rel_ins[0]))) + ")",
                rel_ins,
            )

    return {
        "competition": competition,
        "early_seasons": sorted(early_set, key=_season_sort_key),
        "late_seasons": sorted(late_set, key=_season_sort_key),
        "relationships": results,
        "multivariable_match_logistic": match_logistic,
        "multivariable_season_phase_ols": season_ols,
        "multivariable_season_diff_ols": season_diff_ols,
    }


# ---------------------------------------------------------------------------
# Phase 9 — Team Identity & Playing Style
# ---------------------------------------------------------------------------


def team_identity_analysis(db, competition, *, min_matches=8, populate_table=True):
    """Assign transparent, overlapping z-score playing-style labels per team-season."""
    db.row_factory = sqlite3.Row
    tsp = [
        dict(r)
        for r in db.execute(
            """SELECT * FROM gold_team_season_phase
               WHERE competition=? AND stage_filter='all'""",
            (competition,),
        ).fetchall()
    ]
    perf = {
        (r["season"], r["team"]): dict(r)
        for r in db.execute(
            "SELECT * FROM gold_team_season_performance WHERE competition=?",
            (competition,),
        ).fetchall()
    }
    # Defending vs chasing win rates per (season, team)
    role_wr = defaultdict(lambda: [0, 0, 0, 0])  # bf_w, bf_n, ch_w, ch_n
    for r in db.execute(
        """SELECT season, team, batting_first, won
           FROM gold_team_match_outcome
           WHERE competition=? AND is_standard=1 AND won IS NOT NULL""",
        (competition,),
    ):
        acc = role_wr[r["season"], r["team"]]
        if r["batting_first"]:
            acc[0] += r["won"]; acc[1] += 1
        else:
            acc[2] += r["won"]; acc[3] += 1

    # Assemble per-(season, team) feature vectors
    by_st = defaultdict(dict)
    for r in tsp:
        by_st[r["season"], r["team"]][r["role"], r["phase"]] = r

    by_season = defaultdict(list)
    for (season, team), d in by_st.items():
        p = perf.get((season, team))
        if not p or p["matches_total"] < min_matches:
            continue
        bp, bm, bd = d.get(("batting", "powerplay")), d.get(("batting", "middle")), d.get(("batting", "death"))
        wp, wm, wd = d.get(("bowling", "powerplay")), d.get(("bowling", "middle")), d.get(("bowling", "death"))
        if not all((bp, bm, bd, wp, wm, wd)):
            continue
        # Aggregate full-innings boundary share & strike rotation
        tot_r = bp["runs"] + bm["runs"] + bd["runs"]
        tot_bnd_r = bp["boundary_runs"] + bm["boundary_runs"] + bd["boundary_runs"]
        tot_rot = bp["rotation_balls"] + bm["rotation_balls"] + bd["rotation_balls"]
        tot_nbb = bp["non_boundary_balls"] + bm["non_boundary_balls"] + bd["non_boundary_balls"]
        tot_std = _mean([x["std_phase_score"] for x in (bp, bm, bd) if x["std_phase_score"] is not None])
        bf_w, bf_n, ch_w, ch_n = role_wr[season, team]
        by_season[season].append({
            "season": season, "team": team, "matches": p["matches_total"],
            "pp_bat": bp["run_rate"], "mid_bat": bm["run_rate"], "death_bat": bd["run_rate"],
            "pp_bowl": -(wp["run_rate"] or 0.0),  # Higher = better containment
            "pp_wkts": wp["wickets_per_over"] or 0.0,
            "death_bowl": -(wd["run_rate"] or 0.0),
            "bnd_dep": safe_div(tot_bnd_r, tot_r, 100.0),
            "rotation": safe_div(tot_rot, tot_nbb, 100.0),
            "top_heavy": p["top2_bat_concentration"],
            "variance": tot_std,
            "bf_win_pct": safe_div(bf_w, bf_n, 100.0) if bf_n >= 4 else None,
            "ch_win_pct": safe_div(ch_w, ch_n, 100.0) if ch_n >= 4 else None,
            "bat_rank": p["bat_rank_league"], "bowl_rank": p["bowl_rank_league"],
        })

    identities_out = []
    for season in sorted(by_season.keys(), key=_season_sort_key):
        items = by_season[season]
        if len(items) < 4:
            continue
        metrics = ("pp_bat", "mid_bat", "death_bat", "pp_bowl", "pp_wkts", "death_bowl", "bnd_dep", "rotation", "top_heavy", "variance")
        stats = {}
        for m in metrics:
            vals = [x[m] for x in items if x[m] is not None]
            stats[m] = (_mean(vals), _std_pop(vals))

        for x in items:
            z = {}
            for m in metrics:
                mu, sd = stats[m]
                z[m] = ((x[m] - mu) / sd) if (x[m] is not None and sd > 0) else 0.0
            tags = []
            if z["pp_bat"] >= 0.75:
                tags.append("Aggressive starters")
            elif z["pp_bat"] <= -0.75:
                tags.append("Conservative starters")
            if z["mid_bat"] >= 0.75:
                tags.append("Middle-over specialists")
            if z["death_bat"] >= 0.75:
                tags.append("Powerful finishers")
            if z["pp_wkts"] >= 0.75:
                tags.append("Powerplay wicket-taking")
            if z["death_bowl"] >= 0.75:
                tags.append("Death bowling specialists")
            if z["top_heavy"] >= 0.75:
                tags.append("Top-heavy batting")
            elif z["top_heavy"] <= -0.75:
                tags.append("Balanced batting")
            if z["bnd_dep"] >= 0.75:
                tags.append("Boundary-dependent")
            if z["rotation"] >= 0.75:
                tags.append("Strike-rotation specialists")
            if x["bf_win_pct"] is not None and x["bf_win_pct"] >= 65.0:
                tags.append("Effective defenders")
            if x["ch_win_pct"] is not None and x["ch_win_pct"] >= 65.0:
                tags.append("Chase specialists")
            if x["bowl_rank"] <= 2 and x["bat_rank"] >= 5:
                tags.append("Bowling-dependent")
            if z["pp_bat"] >= 0.3 and z["mid_bat"] >= 0.3 and z["death_bat"] >= 0.3:
                tags.append("All-phase batting performers")
            if z["variance"] >= 0.85:
                tags.append("High-variance")
            elif z["variance"] <= -0.85:
                tags.append("Consistent performers")

            identities_out.append({
                "competition": competition, "season": season, "team": x["team"],
                "matches": x["matches"], "identities": tags,
                "primary_style": tags[0] if tags else "Balanced / league-average",
                "pp_bat_z": round(z["pp_bat"], 2), "mid_bat_z": round(z["mid_bat"], 2),
                "death_bat_z": round(z["death_bat"], 2), "pp_bowl_z": round(z["pp_bowl"], 2),
                "death_bowl_z": round(z["death_bowl"], 2), "boundary_dep_z": round(z["bnd_dep"], 2),
                "rotation_z": round(z["rotation"], 2), "top_heavy_z": round(z["top_heavy"], 2),
                "consistency_z": round(-z["variance"], 2),
            })

    if populate_table:
        db.execute("DELETE FROM gold_team_identity WHERE competition=?", (competition,))
        ins = [
            (
                r["competition"], r["season"], r["team"], r["matches"],
                json.dumps(r["identities"]), r["primary_style"],
                r["pp_bat_z"], r["mid_bat_z"], r["death_bat_z"], r["pp_bowl_z"],
                r["death_bowl_z"], r["boundary_dep_z"], r["rotation_z"],
                r["top_heavy_z"], r["consistency_z"],
            )
            for r in identities_out
        ]
        if ins:
            db.executemany(
                "INSERT INTO gold_team_identity VALUES (" + ",".join("?" for _ in range(len(ins[0]))) + ")",
                ins,
            )
    return identities_out


# ---------------------------------------------------------------------------
# Phase 10 — Championship & Tournament Research (League-Stage Predictors Only!)
# ---------------------------------------------------------------------------


def championship_analysis(db, competition, *, populate_table=True):
    """Compare verified Champions, Runners-Up, Playoff qualifiers, and Eliminated teams using league-stage stats only."""
    db.row_factory = sqlite3.Row
    rows = [
        dict(r)
        for r in db.execute(
            """SELECT * FROM gold_team_season_performance
               WHERE competition=? AND has_verified_final=1 AND league_matches >= 6
               ORDER BY season, league_table_rank""",
            (competition,),
        ).fetchall()
    ]
    if not rows:
        return {"competition": competition, "verified_seasons": 0, "cohorts": [], "note": "No verified Finals found."}

    seasons = sorted({r["season"] for r in rows}, key=_season_sort_key)
    cohorts = defaultdict(list)
    for r in rows:
        if r["champion"]:
            cohorts["Champion"].append(r)
        elif r["finalist"]:
            cohorts["Runner-up"].append(r)
        elif r["playoff_qualified"]:
            cohorts["Playoff (non-finalist)"].append(r)
        else:
            cohorts["Eliminated"].append(r)
        if r["playoff_qualified"]:
            cohorts["All Playoff teams"].append(r)

    summary = []
    for name in ("Champion", "Runner-up", "Playoff (non-finalist)", "All Playoff teams", "Eliminated"):
        grp = cohorts.get(name, [])
        if not grp:
            continue
        n = len(grp)
        summary.append({
            "competition": competition,
            "cohort": name,
            "seasons_covered": len(seasons),
            "team_seasons": n,
            "avg_league_win_pct": round(_mean([x["league_win_pct"] for x in grp if x["league_win_pct"] is not None]), 1),
            "avg_league_nrr": round(_mean([x["league_nrr"] for x in grp if x["league_nrr"] is not None]), 3),
            "avg_bat_rr": round(_mean([x["bat_rr_league"] for x in grp if x["bat_rr_league"] is not None]), 2),
            "avg_bowl_rr": round(_mean([x["bowl_rr_league"] for x in grp if x["bowl_rr_league"] is not None]), 2),
            "avg_pp_rr_diff": round(_mean([x["pp_rr_diff"] for x in grp if x["pp_rr_diff"] is not None]), 3),
            "avg_mid_rr_diff": round(_mean([x["mid_rr_diff"] for x in grp if x["mid_rr_diff"] is not None]), 3),
            "avg_death_rr_diff": round(_mean([x["death_rr_diff"] for x in grp if x["death_rr_diff"] is not None]), 3),
            "avg_top2_concentration": round(_mean([x["top2_bat_concentration"] for x in grp if x["top2_bat_concentration"] is not None]), 1),
            "pct_top2_bat_rank": round(100.0 * sum(1 for x in grp if x["bat_rank_league"] <= 2) / n, 1),
            "pct_top2_bowl_rank": round(100.0 * sum(1 for x in grp if x["bowl_rank_league"] <= 2) / n, 1),
            "pct_table_topper": round(100.0 * sum(1 for x in grp if x["league_table_rank"] == 1) / n, 1),
        })

    # Key championship questions
    champs = cohorts["Champion"]
    n_s = len(champs)
    best_bat_won = sum(1 for x in champs if x["bat_rank_league"] == 1)
    best_bowl_won = sum(1 for x in champs if x["bowl_rank_league"] == 1)
    top3_both = sum(1 for x in champs if x["bat_rank_league"] <= 3 and x["bowl_rank_league"] <= 3)
    top4_both = sum(1 for x in champs if x["bat_rank_league"] <= 4 and x["bowl_rank_league"] <= 4)
    table_top_won = sum(1 for x in champs if x["league_table_rank"] == 1)
    top2_table_won = sum(1 for x in champs if x["league_table_rank"] <= 2)

    # Year-over-year champion improvement (season t vs season t-1 for same franchise)
    by_tm = defaultdict(dict)
    for r in rows:
        by_tm[r["team"]][r["season"]] = r
    s_idx = {s: i for i, s in enumerate(seasons)}
    yoy_deltas = []
    for c in champs:
        idx = s_idx[c["season"]]
        if idx > 0:
            prev = by_tm[c["team"]].get(seasons[idx - 1])
            if prev and prev["league_nrr"] is not None and c["league_nrr"] is not None:
                yoy_deltas.append({
                    "season": c["season"], "team": c["team"],
                    "nrr_jump": round(c["league_nrr"] - prev["league_nrr"], 3),
                    "win_pct_jump": round((c["league_win_pct"] or 0) - (prev["league_win_pct"] or 0), 1),
                    "bat_rank_prev": prev["bat_rank_league"], "bat_rank_champ": c["bat_rank_league"],
                    "bowl_rank_prev": prev["bowl_rank_league"], "bowl_rank_champ": c["bowl_rank_league"],
                })

    if populate_table:
        db.execute("DELETE FROM gold_championship_characteristics WHERE competition=?", (competition,))
        ins = [
            (
                s["competition"], s["cohort"], s["seasons_covered"], s["team_seasons"],
                s["avg_league_win_pct"], s["avg_league_nrr"], s["avg_bat_rr"], s["avg_bowl_rr"],
                s["avg_pp_rr_diff"], s["avg_mid_rr_diff"], s["avg_death_rr_diff"],
                s["avg_top2_concentration"], s["pct_top2_bat_rank"], s["pct_top2_bowl_rank"],
                s["pct_table_topper"],
            )
            for s in summary
        ]
        if ins:
            db.executemany(
                "INSERT INTO gold_championship_characteristics VALUES (" + ",".join("?" for _ in range(len(ins[0]))) + ")",
                ins,
            )

    return {
        "competition": competition,
        "verified_seasons": n_s,
        "seasons": seasons,
        "cohorts": summary,
        "key_rates": {
            "strongest_batting_team_won": {"count": best_bat_won, "of": n_s, "pct": round(100.0 * best_bat_won / n_s, 1)},
            "strongest_bowling_team_won": {"count": best_bowl_won, "of": n_s, "pct": round(100.0 * best_bowl_won / n_s, 1)},
            "balanced_top3_both_won": {"count": top3_both, "of": n_s, "pct": round(100.0 * top3_both / n_s, 1)},
            "balanced_top4_both_won": {"count": top4_both, "of": n_s, "pct": round(100.0 * top4_both / n_s, 1)},
            "table_topper_won": {"count": table_top_won, "of": n_s, "pct": round(100.0 * table_top_won / n_s, 1)},
            "top2_table_won": {"count": top2_table_won, "of": n_s, "pct": round(100.0 * top2_table_won / n_s, 1)},
        },
        "champions_list": [
            {
                "season": c["season"], "team": c["team"],
                "league_wins": c["league_wins"], "league_losses": c["league_losses"],
                "league_nrr": round(c["league_nrr"], 3) if c["league_nrr"] is not None else None,
                "table_rank": c["league_table_rank"],
                "bat_rank": c["bat_rank_league"], "bowl_rank": c["bowl_rank_league"],
                "pp_rr_diff": round(c["pp_rr_diff"], 2) if c["pp_rr_diff"] is not None else None,
                "mid_rr_diff": round(c["mid_rr_diff"], 2) if c["mid_rr_diff"] is not None else None,
                "death_rr_diff": round(c["death_rr_diff"], 2) if c["death_rr_diff"] is not None else None,
            }
            for c in champs
        ],
        "yoy_champion_improvements": yoy_deltas,
        "limitation": "Uses recorded league-stage matches only (no knockout leakage). Official standings deductions/tiebreakers not in Cricsheet.",
    }


# ---------------------------------------------------------------------------
# Phase 11 — Historical Evolution of Cricket Strategy
# ---------------------------------------------------------------------------


def historical_evolution(db, competition, *, era_split_season=None):
    """Track seasonal evolution of scoring, phases, sixes, dots, stands, depth, and chases."""
    db.row_factory = sqlite3.Row
    ph_rows = db.execute(
        """SELECT season, phase,
                  SUM(runs) r, SUM(bowler_charged_runs) br, SUM(legal_balls) lb, SUM(batter_balls) bb,
                  SUM(wickets) w, SUM(dots) d, SUM(fours) f4, SUM(sixes) s6,
                  SUM(boundary_runs) bnd_r, SUM(rotation_balls) rot, SUM(non_boundary_balls) nbb,
                  COUNT(*) inns
           FROM gold_team_match_phase
           WHERE competition=? AND is_standard=1
           GROUP BY season, phase""",
        (competition,),
    ).fetchall()
    by_s = defaultdict(dict)
    for r in ph_rows:
        by_s[r["season"]][r["phase"]] = dict(r)

    op_rows = {
        r["season"]: dict(r)
        for r in db.execute(
            """SELECT season, AVG(stand_runs) avg_stand, AVG(stand_legal_balls) avg_stand_balls,
                      SUM(CASE WHEN stand_runs>=50 THEN 1 ELSE 0 END)*100.0/COUNT(*) pct_50_stands
               FROM gold_opening_pair_performance
               WHERE competition=? AND is_standard=1 GROUP BY season""",
            (competition,),
        )
    }
    depth_rows = {
        r["season"]: dict(r)
        for r in db.execute(
            """SELECT season,
                      SUM(CASE WHEN batting_position>=5 THEN runs ELSE 0 END)*100.0/NULLIF(SUM(runs),0) lower_order_share,
                      SUM(CASE WHEN batting_position>=5 THEN runs ELSE 0 END)*100.0/NULLIF(SUM(CASE WHEN batting_position>=5 THEN balls ELSE 0 END),0) lower_order_sr
               FROM player_match_tempo
               WHERE competition=? AND is_standard=1 GROUP BY season""",
            (competition,),
        )
    }
    chase_rows = {
        r["season"]: dict(r)
        for r in db.execute(
            """SELECT season,
                      COUNT(*) std_matches,
                      AVG(CASE WHEN batting_first=1 THEN runs_for END) avg_inn1,
                      AVG(CASE WHEN batting_first=0 AND won=1 THEN runs_against+1 END) avg_successful_target,
                      MAX(CASE WHEN batting_first=0 AND won=1 THEN runs_against+1 END) max_successful_target,
                      SUM(CASE WHEN batting_first=0 AND won=1 THEN 1 ELSE 0 END)*100.0/NULLIF(SUM(CASE WHEN batting_first=0 AND won IS NOT NULL THEN 1 ELSE 0 END),0) chase_win_pct
               FROM gold_team_match_outcome
               WHERE competition=? AND is_standard=1 GROUP BY season""",
            (competition,),
        )
    }

    seasons = sorted(by_s.keys(), key=_season_sort_key)
    series = []
    for s in seasons:
        phs = by_s[s]
        tot_r = sum(p["r"] for p in phs.values())
        tot_br = sum(p["br"] for p in phs.values())
        tot_lb = sum(p["lb"] for p in phs.values())
        tot_bb = sum(p["bb"] for p in phs.values())
        tot_w = sum(p["w"] for p in phs.values())
        tot_d = sum(p["d"] for p in phs.values())
        tot_f4 = sum(p["f4"] for p in phs.values())
        tot_s6 = sum(p["s6"] for p in phs.values())
        tot_rot = sum(p["rot"] for p in phs.values())
        tot_nbb = sum(p["nbb"] for p in phs.values())
        pp, md, dt = phs.get("powerplay", {}), phs.get("middle", {}), phs.get("death", {})
        ch = chase_rows.get(s, {})
        op = op_rows.get(s, {})
        dp = depth_rows.get(s, {})
        series.append({
            "season": s,
            "standard_matches": int(ch.get("std_matches", 0) // 2),
            "overall_rr": round(safe_div(tot_r, tot_lb, 6.0), 2) if tot_lb else None,
            "bowler_econ": round(safe_div(tot_br, tot_lb, 6.0), 2) if tot_lb else None,
            "pp_rr": round(safe_div(pp.get("r", 0), pp.get("lb", 0), 6.0), 2) if pp.get("lb") else None,
            "mid_rr": round(safe_div(md.get("r", 0), md.get("lb", 0), 6.0), 2) if md.get("lb") else None,
            "death_rr": round(safe_div(dt.get("r", 0), dt.get("lb", 0), 6.0), 2) if dt.get("lb") else None,
            "pp_wkts_per_inn": round(pp["w"] / pp["inns"], 2) if pp.get("inns") else None,
            "sixes_per_100_balls": round(safe_div(tot_s6, tot_bb, 100.0), 2) if tot_bb else None,
            "fours_per_100_balls": round(safe_div(tot_f4, tot_bb, 100.0), 2) if tot_bb else None,
            "boundary_pct": round(safe_div(tot_f4 + tot_s6, tot_bb, 100.0), 1) if tot_bb else None,
            "dot_pct": round(safe_div(tot_d, tot_lb, 100.0), 1) if tot_lb else None,
            "strike_rotation_pct": round(safe_div(tot_rot, tot_nbb, 100.0), 1) if tot_nbb else None,
            "runs_per_wicket": round(safe_div(tot_r, tot_w), 1) if tot_w else None,
            "avg_inn1_score": round(ch["avg_inn1"], 1) if ch.get("avg_inn1") else None,
            "avg_opening_stand": round(op["avg_stand"], 1) if op.get("avg_stand") else None,
            "pct_50_opening_stands": round(op["pct_50_stands"], 1) if op.get("pct_50_stands") else None,
            "lower_order_run_share_pct": round(dp["lower_order_share"], 1) if dp.get("lower_order_share") else None,
            "lower_order_sr": round(dp["lower_order_sr"], 1) if dp.get("lower_order_sr") else None,
            "avg_successful_chase_target": round(ch["avg_successful_target"], 1) if ch.get("avg_successful_target") else None,
            "max_successful_chase_target": ch.get("max_successful_target"),
            "chase_win_pct": round(ch["chase_win_pct"], 1) if ch.get("chase_win_pct") is not None else None,
        })

    # Era comparison (e.g. IPL Impact Player 2023+ vs 2018-2022, descriptive only)
    era_cmp = None
    if era_split_season:
        split_k = _season_sort_key(era_split_season)
        pre = [x for x in series if _season_sort_key(x["season"]) < split_k]
        post = [x for x in series if _season_sort_key(x["season"]) >= split_k]
        # Also compare immediate 5-season pre-era window to avoid confounding with 2008-2012
        pre_recent = pre[-5:] if len(pre) >= 5 else pre
        if pre_recent and post:
            era_cmp = {
                "split_season": era_split_season,
                "pre_seasons": [x["season"] for x in pre_recent],
                "post_seasons": [x["season"] for x in post],
                "metrics": {},
                "note": "Descriptive before-and-after comparison; rule changes coincide with pitch, bat, and tactical shifts.",
            }
            for k in ("overall_rr", "pp_rr", "mid_rr", "death_rr", "sixes_per_100_balls", "dot_pct", "avg_inn1_score", "avg_successful_chase_target", "lower_order_sr"):
                v_pre = _mean([x[k] for x in pre_recent if x[k] is not None])
                v_post = _mean([x[k] for x in post if x[k] is not None])
                if v_pre is not None and v_post is not None:
                    era_cmp["metrics"][k] = {
                        "pre": round(v_pre, 2), "post": round(v_post, 2), "delta": round(v_post - v_pre, 2),
                    }

    return {
        "competition": competition,
        "seasons": series,
        "change_point_overall_rr": detect_change_point([(x["season"], x["overall_rr"]) for x in series]),
        "change_point_sixes": detect_change_point([(x["season"], x["sixes_per_100_balls"]) for x in series]),
        "era_comparison": era_cmp,
    }


def materialize_all_derived_tables(mart_path, competition, *, flagship_pairs=()):
    """Populate all 6 derived Gold tables in research_mart.sqlite for a competition."""
    with closing(sqlite3.connect(mart_path)) as db:
        with db:
            n_ev = populate_player_evolution_table(db, competition)
            n_dep, n_sc = populate_dependency_and_scenarios(db, competition, flagship_pairs=flagship_pairs)
            rel = relationship_analysis(db, competition, populate_table=True)
            ids = team_identity_analysis(db, competition, populate_table=True)
            ch = championship_analysis(db, competition, populate_table=True)
    return {
        "competition": competition,
        "gold_player_evolution": n_ev,
        "gold_player_dependency": n_dep,
        "gold_scenario_outcomes": n_sc,
        "gold_metric_relationships": len(rel["relationships"]),
        "gold_team_identity": len(ids),
        "gold_championship_characteristics": len(ch.get("cohorts", [])),
    }
