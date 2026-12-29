"""Deterministic, time-safe Expected Runs (xRuns) and Win Probability (WP / WPA)
models for standard six-ball white-ball cricket (T20, IT20, ODI, ODM).

Pure Python stdlib + SQLite. Trains strictly on matches before a cutoff date
and supports held-out seasonal calibration backtesting (Brier, log-loss, ECE,
and xRuns RMSE vs naive run-rate baseline).
"""

import argparse
import json
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from .eligibility import TOP_MEN_INTL, TOP_WOMEN_INTL, canonical_format, canonical_venue

QUOTA_BY_FORMAT = {"T20": 20, "IT20": 20, "ODI": 50, "ODM": 50}


def _sigmoid(x):
    if x >= 0:
        z = math.exp(-min(x, 40.0))
        return 1.0 / (1.0 + z)
    z = math.exp(max(x, -40.0))
    return z / (1.0 + z)


def _solve_linear(matrix, rhs):
    """Gaussian elimination with partial pivoting for small dense systems."""
    n = len(rhs)
    a = [row[:] + [rhs[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        a[col], a[pivot] = a[pivot], a[col]
        diag = a[col][col]
        if abs(diag) < 1e-12:
            return [0.0] * n
        for r in range(col + 1, n):
            factor = a[r][col] / diag
            for c in range(col, n + 1):
                a[r][c] -= factor * a[col][c]
    sol = [0.0] * n
    for r in range(n - 1, -1, -1):
        val = a[r][n] - sum(a[r][c] * sol[c] for c in range(r + 1, n))
        sol[r] = val / a[r][r]
    return sol


def fit_logistic(features, labels, weights=None, *, ridge=0.5, max_iter=25):
    """Deterministic L2-regularized weighted logistic regression via IRLS."""
    if not features:
        return [0.0]
    p = len(features[0])
    w = [0.0] * p
    if weights is None:
        weights = [1.0] * len(features)
    exp = math.exp
    pairs = list(zip(features, labels, weights, strict=True))
    for _ in range(max_iter):
        if p == 4:
            w0, w1, w2, w3 = w
            g0 = g1 = g2 = g3 = 0.0
            h00 = h01 = h02 = h03 = 0.0
            h11 = h12 = h13 = h22 = h23 = h33 = 0.0
            for x, y, sw in pairs:
                x0, x1, x2, x3 = x
                z = w0 * x0 + w1 * x1 + w2 * x2 + w3 * x3
                if z >= 0.0:
                    ez = exp(-40.0 if z > 40.0 else -z)
                    prob = 1.0 / (1.0 + ez)
                else:
                    ez = exp(-40.0 if z < -40.0 else z)
                    prob = ez / (1.0 + ez)
                err = sw * (prob - y)
                pq = prob * (1.0 - prob)
                wt = sw * (pq if pq > 1e-6 else 1e-6)
                g0 += err * x0
                g1 += err * x1
                g2 += err * x2
                g3 += err * x3
                wx0 = wt * x0
                h00 += wx0 * x0
                h01 += wx0 * x1
                h02 += wx0 * x2
                h03 += wx0 * x3
                wx1 = wt * x1
                h11 += wx1 * x1
                h12 += wx1 * x2
                h13 += wx1 * x3
                wx2 = wt * x2
                h22 += wx2 * x2
                h23 += wx2 * x3
                h33 += wt * x3 * x3
            grad = [g0, g1 + ridge * w1, g2 + ridge * w2, g3 + ridge * w3]
            hess = [
                [h00 + 1e-6, h01, h02, h03],
                [h01, h11 + ridge, h12, h13],
                [h02, h12, h22 + ridge, h23],
                [h03, h13, h23, h33 + ridge],
            ]
        elif p == 5:
            w0, w1, w2, w3, w4 = w
            g0 = g1 = g2 = g3 = g4 = 0.0
            h00 = h01 = h02 = h03 = h04 = 0.0
            h11 = h12 = h13 = h14 = h22 = h23 = h24 = h33 = h34 = h44 = 0.0
            for x, y, sw in pairs:
                x0, x1, x2, x3, x4 = x
                z = w0 * x0 + w1 * x1 + w2 * x2 + w3 * x3 + w4 * x4
                if z >= 0.0:
                    ez = exp(-40.0 if z > 40.0 else -z)
                    prob = 1.0 / (1.0 + ez)
                else:
                    ez = exp(-40.0 if z < -40.0 else z)
                    prob = ez / (1.0 + ez)
                err = sw * (prob - y)
                pq = prob * (1.0 - prob)
                wt = sw * (pq if pq > 1e-6 else 1e-6)
                g0 += err * x0
                g1 += err * x1
                g2 += err * x2
                g3 += err * x3
                g4 += err * x4
                wx0 = wt * x0
                h00 += wx0 * x0
                h01 += wx0 * x1
                h02 += wx0 * x2
                h03 += wx0 * x3
                h04 += wx0 * x4
                wx1 = wt * x1
                h11 += wx1 * x1
                h12 += wx1 * x2
                h13 += wx1 * x3
                h14 += wx1 * x4
                wx2 = wt * x2
                h22 += wx2 * x2
                h23 += wx2 * x3
                h24 += wx2 * x4
                wx3 = wt * x3
                h33 += wx3 * x3
                h34 += wx3 * x4
                h44 += wt * x4 * x4
            grad = [g0, g1 + ridge * w1, g2 + ridge * w2, g3 + ridge * w3, g4 + ridge * w4]
            hess = [
                [h00 + 1e-6, h01, h02, h03, h04],
                [h01, h11 + ridge, h12, h13, h14],
                [h02, h12, h22 + ridge, h23, h24],
                [h03, h13, h23, h33 + ridge, h34],
                [h04, h14, h24, h34, h44 + ridge],
            ]
        else:
            grad = [0.0] * p
            hess = [[0.0] * p for _ in range(p)]
            for x, y, sample_w in pairs:
                z = sum(wi * xi for wi, xi in zip(w, x, strict=True))
                prob = _sigmoid(z)
                err = sample_w * (prob - y)
                wt = sample_w * max(prob * (1.0 - prob), 1e-6)
                for i in range(p):
                    xi = x[i]
                    grad[i] += err * xi
                    hi = hess[i]
                    wxi = wt * xi
                    for j in range(i, p):
                        hi[j] += wxi * x[j]
            for i in range(p):
                for j in range(i):
                    hess[i][j] = hess[j][i]
                # Do not shrink intercept (index 0).
                if i > 0:
                    grad[i] += ridge * w[i]
                    hess[i][i] += ridge
                else:
                    hess[i][i] += 1e-6
        step = _solve_linear(hess, grad)
        w = [wi - si for wi, si in zip(w, step, strict=True)]
        if max(abs(si) for si in step) < 1e-6:
            break
    return w


def _scope_sql(canonical_fmt):
    """Match club T20 vs unified international IT20 (both T20 and IT20 labels)."""
    if canonical_fmt == "IT20":
        return "m.level='international' AND m.format IN ('T20','IT20')"
    if canonical_fmt == "T20":
        return "m.level='club' AND m.format='T20'"
    return "m.format=?"


def _scope_params(canonical_fmt):
    return () if canonical_fmt in ("IT20", "T20") else (canonical_fmt,)


def _load_standard_matches(db, canonical_fmt, gender, start_date, end_date, *, tier=None):
    """Load completed unadjusted white-ball matches and over-by-over progression."""
    quota = QUOTA_BY_FORMAT[canonical_fmt]
    has_ctx = bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='match_context'").fetchone()
    )
    venue_expr = "COALESCE(mc.venue_key, m.venue)" if has_ctx else "m.venue"
    ctx_join = "LEFT JOIN match_context mc ON mc.match_id=m.match_id" if has_ctx else ""
    tier_sql = ""
    tier_params = ()
    if tier == "top" and canonical_fmt in ("IT20", "ODI"):
        top_teams = sorted(TOP_WOMEN_INTL if gender == "female" else TOP_MEN_INTL)
        ph = ",".join("?" for _ in top_teams)
        tier_sql = f"AND m.team1 IN ({ph}) AND m.team2 IN ({ph})"
        tier_params = (*top_teams, *top_teams)

    rows = db.execute(
        f"""
        SELECT m.match_id, m.date, {venue_expr}, m.team1, m.team2, m.winner,
               i1.team, i1.runs, i1.wickets, i1.legal_balls,
               i2.team, i2.runs, i2.wickets, i2.legal_balls,
               t.target_runs
        FROM matches m
        {ctx_join}
        JOIN chase_targets t ON t.match_id=m.match_id
        JOIN innings i1 ON i1.match_id=m.match_id AND i1.number=1
        JOIN innings i2 ON i2.match_id=m.match_id AND i2.number=2
        WHERE {_scope_sql(canonical_fmt)}
          AND m.gender=? AND m.balls_per_over=6
          AND m.result='win' AND m.winner IN (m.team1, m.team2)
          AND m.date >= ? AND m.date < ?
          AND t.method IS NULL AND t.scheduled=? AND t.target_overs=?
          AND t.target_runs = i1.runs + 1
          AND i1.forfeited=0 AND i2.forfeited=0
          AND i1.runs IS NOT NULL AND i2.runs IS NOT NULL
          {tier_sql}
          AND NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)
        ORDER BY m.date, m.match_id
        """,
        (*_scope_params(canonical_fmt), gender, start_date, end_date, quota, quota, *tier_params),
    ).fetchall()
    if not rows:
        return []

    matches = {}
    for r in rows:
        mid = r[0]
        matches[mid] = {
            "match_id": mid,
            "date": r[1],
            "venue": canonical_venue(r[2]),
            "winner": r[5],
            "bat1": r[6],
            "runs1": r[7],
            "wkts1": r[8],
            "balls1": r[9],
            "bat2": r[10],
            "runs2": r[11],
            "wkts2": r[12],
            "balls2": r[13],
            "target": r[14],
            "bat1_won": int(r[5] == r[6]),
            "prog1": {},
            "prog2": {},
        }

    # Fetch progression in chunks to stay well inside SQLite parameter limits.
    all_ids = list(matches)
    for start in range(0, len(all_ids), 800):
        chunk = all_ids[start : start + 800]
        placeholders = ",".join("?" for _ in chunk)
        for mid, num, over_no, score, fallen, legal in db.execute(
            f"""SELECT match_id, number, over_number, score, fallen, legal
                FROM progression WHERE match_id IN ({placeholders}) AND number IN (1, 2)""",
            chunk,
        ):
            if 1 <= over_no <= quota:
                key = "prog1" if num == 1 else "prog2"
                matches[mid][key][over_no] = (score, fallen, legal)

    return list(matches.values())


@dataclass
class WinModel:
    canonical_format: str
    gender: str
    quota: int
    cutoff_date: str
    train_start: str
    train_matches: int
    scope_par: float
    scope_std: float
    scope_chase_rate: float
    venue_prior: int
    venue_stats: dict  # venue_key -> (count, avg_total, chase_win_rate)
    rem_mean: dict  # (innings, over, wickets) -> float
    rem_std: dict  # (innings, over, wickets) -> float
    over_rem_mean: dict  # (innings, over) -> float
    over_rem_std: dict  # (innings, over) -> float
    step_mean: dict  # (over, start_wickets) -> float expected runs in that over (1-indexed)
    over_step_mean: dict  # over -> float expected runs in that over
    max_swing_dist: list  # sorted training-set max |WPA| per match for historical percentile
    beta1: list  # Innings 1 logistic coefficients (predicts Bat1 win)
    beta2: list  # Innings 2 logistic coefficients (predicts Bat2 win)
    tier: str = "all"

    def venue_par(self, venue):
        key = canonical_venue(venue)
        info = self.venue_stats.get(key)
        if not info:
            return self.scope_par
        n, avg_tot, _ = info
        return (n * avg_tot + self.venue_prior * self.scope_par) / (n + self.venue_prior)

    def venue_chase_rate(self, venue):
        key = canonical_venue(venue)
        info = self.venue_stats.get(key)
        if not info:
            return self.scope_chase_rate
        n, _, chase_rate = info
        return (n * chase_rate + self.venue_prior * self.scope_chase_rate) / (n + self.venue_prior)

    def expected_remaining(self, innings_no, over_no, wickets_down, venue, *, vpar_override=None):
        """Untruncated expected remaining runs from (over, wickets), scaled by venue par."""
        if over_no >= self.quota or wickets_down >= 10:
            return 0.0
        w = max(0, min(9, int(wickets_down)))
        # Use untruncated innings-1 scoring-capacity curve for both innings so chase capacity
        # is never biased downward by early chase completions.
        raw = self.rem_mean.get((1, over_no, w))
        if raw is None:
            raw = self.over_rem_mean.get((1, over_no), 0.0)
        vpar = self.venue_par(venue) if vpar_override is None else vpar_override
        scale = vpar / max(self.scope_par, 1.0)
        return max(0.0, raw * scale)

    def std_remaining(self, innings_no, over_no, wickets_down):
        if over_no >= self.quota or wickets_down >= 10:
            return 1.0
        w = max(0, min(9, int(wickets_down)))
        val = self.rem_std.get((1, over_no, w))
        if val is None:
            val = self.over_rem_std.get((1, over_no), 10.0)
        return max(3.0, val)

    def projected_total(self, over_no, score, wickets_down, venue, *, vpar_override=None):
        return score + self.expected_remaining(1, over_no, wickets_down, venue, vpar_override=vpar_override)

    def expected_over_runs(self, over_no, start_wickets, venue):
        """Expected runs scored in 1-indexed over_no when entering with start_wickets down."""
        w = max(0, min(9, int(start_wickets)))
        raw = self.step_mean.get((over_no, w))
        if raw is None:
            raw = self.over_step_mean.get(over_no, self.scope_par / self.quota)
        scale = self.venue_par(venue) / max(self.scope_par, 1.0)
        return max(0.5, raw * scale)

    def wicket_run_value(self, over_no, wickets_before, venue):
        """Expected run cost of losing one wicket at (over_no, wickets_before)."""
        if wickets_before >= 9 or over_no >= self.quota:
            return 2.0
        before = self.expected_remaining(1, over_no, wickets_before, venue)
        after = self.expected_remaining(1, over_no, wickets_before + 1, venue)
        return max(2.0, before - after)

    def swing_percentile(self, abs_wpa):
        """Share of earlier training matches with a smaller max single-over |WPA|."""
        if not self.max_swing_dist:
            return None
        smaller = sum(x < abs_wpa for x in self.max_swing_dist)
        return round(100.0 * smaller / len(self.max_swing_dist), 1)

    def _inn1_features(self, over_no, score, wickets_down, venue, *, vpar_override=None, chase_override=None):
        vpar = self.venue_par(venue) if vpar_override is None else vpar_override
        chase_rate = self.venue_chase_rate(venue) if chase_override is None else chase_override
        proj = self.projected_total(over_no, score, wickets_down, venue, vpar_override=vpar)
        # Normalize surplus by combined scope + remaining uncertainty so early overs stay humble.
        rem_sd = self.std_remaining(1, over_no, wickets_down)
        denom = math.sqrt(self.scope_std ** 2 + rem_sd ** 2)
        z_total = max(-5.0, min(5.0, (proj - vpar) / max(denom, 1.0)))
        progress = over_no / self.quota
        chase_bias = chase_rate - 0.5
        return [1.0, z_total, chase_bias, z_total * progress]

    def _inn2_features(self, over_no, score, wickets_down, venue, target, *, vpar_override=None, chase_override=None):
        vpar = self.venue_par(venue) if vpar_override is None else vpar_override
        chase_rate = self.venue_chase_rate(venue) if chase_override is None else chase_override
        need = target - score
        overs_left = self.quota - over_no
        xrem = self.expected_remaining(2, over_no, wickets_down, venue, vpar_override=vpar)
        sd = self.std_remaining(2, over_no, wickets_down)
        z_margin = max(-8.0, min(8.0, (xrem - need) / sd))
        # Compare required rate against expected scoring rate in the *remaining* overs
        # (not whole-innings average), so death-over chases aren't penalized for normal death tempo.
        expected_rem_rpo = max(1.0, xrem / max(overs_left, 1))
        rrr = need / max(overs_left, 1)
        rrr_gap = max(-4.0, min(4.0, (rrr - expected_rem_rpo) / expected_rem_rpo))
        wkts_left = (10 - wickets_down) / 10.0
        chase_bias = chase_rate - 0.5
        return [1.0, z_margin, rrr_gap, wkts_left, chase_bias]

    def win_prob(
        self, innings_no, over_no, score, wickets_down, venue, target=None,
        *, vpar_override=None, chase_override=None,
    ):
        """Return P(batting-first team wins) in [0.0, 1.0] for any over boundary."""
        if innings_no == 1:
            f0, f1, f2, f3 = self._inn1_features(
                over_no, score, wickets_down, venue,
                vpar_override=vpar_override, chase_override=chase_override,
            )
            b0, b1, b2, b3 = self.beta1
            return _sigmoid(b0 * f0 + b1 * f1 + b2 * f2 + b3 * f3)
        if target is None:
            raise ValueError("Target required for innings 2 win probability")
        if score >= target:
            return 0.0  # Chasing side already won -> Bat1 win prob = 0
        if wickets_down >= 10 or over_no >= self.quota:
            return 1.0  # Chasing side fell short -> Bat1 win prob = 1
        f0, f1, f2, f3, f4 = self._inn2_features(
            over_no, score, wickets_down, venue, target,
            vpar_override=vpar_override, chase_override=chase_override,
        )
        b0, b1, b2, b3, b4 = self.beta2
        p_chase = _sigmoid(b0 * f0 + b1 * f1 + b2 * f2 + b3 * f3 + b4 * f4)
        return 1.0 - p_chase

    def trace_match(self, db, match_id):
        """Compute over-by-over WP, WPA, RAE, and match turning point."""
        row = db.execute(
            """SELECT m.match_id, m.date, m.venue, m.team1, m.team2, m.winner, m.result,
                      i1.team, i1.runs, i1.wickets, i1.legal_balls,
                      i2.team, i2.runs, i2.wickets, i2.legal_balls,
                      t.target_runs, t.scheduled, t.target_overs, t.method
               FROM matches m
               JOIN chase_targets t ON t.match_id=m.match_id
               JOIN innings i1 ON i1.match_id=m.match_id AND i1.number=1
               JOIN innings i2 ON i2.match_id=m.match_id AND i2.number=2
               WHERE m.match_id=?""",
            (match_id,),
        ).fetchone()
        if not row:
            raise ValueError(f"Standard white-ball match not found: {match_id}")
        venue = canonical_venue(row[2])
        bat1, runs1, wkts1, _, bat2, runs2, wkts2, _, target = row[7:16]
        if row[18] is not None or row[16] != self.quota or row[17] != self.quota or target != runs1 + 1:
            raise ValueError(f"Match {match_id} is not an unadjusted {self.quota}-over game")

        prog = {1: {}, 2: {}}
        for num, over_no, score, fallen, legal in db.execute(
            "SELECT number, over_number, score, fallen, legal FROM progression "
            "WHERE match_id=? AND number IN (1, 2) ORDER BY number, over_number",
            (match_id,),
        ):
            prog[num][over_no] = (score, fallen, legal)

        overs = []
        vpar = self.venue_par(venue)

        # Innings 1 trajectory
        prev_score, prev_wkts = 0, 0
        prev_wp = self.win_prob(1, 0, 0, 0, venue)
        prev_proj = self.projected_total(0, 0, 0, venue)
        for over_no in sorted(prog[1]):
            score, fallen, legal = prog[1][over_no]
            wp = self.win_prob(1, over_no, score, fallen, venue)
            proj = self.projected_total(over_no, score, fallen, venue)
            wpa_bat1 = wp - prev_wp
            rae = proj - prev_proj
            overs.append(
                {
                    "innings": 1,
                    "over": over_no,
                    "batting_team": bat1,
                    "bowling_team": bat2,
                    "runs": score - prev_score,
                    "wickets": fallen - prev_wkts,
                    "score": score,
                    "fallen": fallen,
                    "projected_total": round(proj, 1),
                    "rae": round(rae, 2),
                    "wp_bat1_before": round(prev_wp, 4),
                    "wp_bat1_after": round(wp, 4),
                    "wpa_bat1": round(wpa_bat1, 4),
                    "abs_wpa": round(abs(wpa_bat1), 4),
                }
            )
            prev_score, prev_wkts, prev_wp, prev_proj = score, fallen, wp, proj

        # Innings 2 trajectory
        prev_score, prev_wkts = 0, 0
        prev_wp = self.win_prob(2, 0, 0, 0, venue, target=target)
        prev_xrem = self.expected_remaining(2, 0, 0, venue)
        for over_no in sorted(prog[2]):
            score, fallen, legal = prog[2][over_no]
            wp = self.win_prob(2, over_no, score, fallen, venue, target=target)
            xrem = self.expected_remaining(2, over_no, fallen, venue)
            # In chase, runs added above expectation = actual_runs - (prev_xrem - xrem)
            rae = (score - prev_score) - (prev_xrem - xrem)
            wpa_bat1 = wp - prev_wp
            overs.append(
                {
                    "innings": 2,
                    "over": over_no,
                    "batting_team": bat2,
                    "bowling_team": bat1,
                    "runs": score - prev_score,
                    "wickets": fallen - prev_wkts,
                    "score": score,
                    "fallen": fallen,
                    "need_after": max(0, target - score),
                    "rae": round(rae, 2),
                    "wp_bat1_before": round(prev_wp, 4),
                    "wp_bat1_after": round(wp, 4),
                    "wpa_bat1": round(wpa_bat1, 4),
                    "abs_wpa": round(abs(wpa_bat1), 4),
                }
            )
            prev_score, prev_wkts, prev_wp, prev_xrem = score, fallen, wp, xrem

        ranked = sorted(overs, key=lambda o: (-o["abs_wpa"], o["innings"], o["over"]))
        return {
            "match_id": match_id,
            "date": row[1],
            "venue": venue,
            "venue_par": round(vpar, 1),
            "venue_chase_rate": round(self.venue_chase_rate(venue), 3),
            "bat1": bat1,
            "bat2": bat2,
            "scoreline": f"{bat1} {runs1}/{wkts1} vs {bat2} {runs2}/{wkts2}",
            "winner": row[5],
            "turning_point": ranked[0] if ranked else None,
            "top_swings": ranked[:5],
            "overs": overs,
        }


def fit(db, canonical_fmt, gender, before_date, *, train_years=5, venue_prior=10, tier="all"):
    """Fit time-safe xRuns and Win Probability models on matches strictly before cutoff."""
    if canonical_fmt not in QUOTA_BY_FORMAT:
        raise ValueError(f"Unsupported white-ball format: {canonical_fmt}")
    quota = QUOTA_BY_FORMAT[canonical_fmt]
    cutoff = date.fromisoformat(before_date) if isinstance(before_date, str) else before_date
    start = cutoff - timedelta(days=train_years * 365)
    matches = _load_standard_matches(
        db, canonical_fmt, gender, start.isoformat(), cutoff.isoformat(), tier=tier
    )
    if len(matches) < 20:
        raise ValueError(f"Need at least 20 training matches, found {len(matches)}")
    effective_prior = min(venue_prior, 5) if tier == "top" else venue_prior

    totals = [m["runs1"] for m in matches]
    scope_par = sum(totals) / len(totals)
    var = sum((x - scope_par) ** 2 for x in totals) / len(totals)
    scope_std = max(10.0, math.sqrt(var))
    scope_chase_rate = sum(1 - m["bat1_won"] for m in matches) / len(matches)

    # Venue totals (leave-one-out applied during training to prevent in-sample target leakage).
    v_sum_runs = defaultdict(float)
    v_sum_chase = defaultdict(float)
    v_count = defaultdict(int)
    for m in matches:
        if m["venue"]:
            v_sum_runs[m["venue"]] += m["runs1"]
            v_sum_chase[m["venue"]] += 1 - m["bat1_won"]
            v_count[m["venue"]] += 1
    venue_stats = {
        v: (v_count[v], v_sum_runs[v] / v_count[v], v_sum_chase[v] / v_count[v])
        for v in v_count
    }

    def loo_venue(m):
        v = m["venue"]
        n = v_count.get(v, 0) - 1
        if not v or n <= 0:
            return scope_par, scope_chase_rate
        avg_r = (v_sum_runs[v] - m["runs1"]) / n
        avg_c = (v_sum_chase[v] - (1 - m["bat1_won"])) / n
        vpar = (n * avg_r + effective_prior * scope_par) / (n + effective_prior)
        vch = (n * avg_c + effective_prior * scope_chase_rate) / (n + effective_prior)
        return vpar, vch

    # Untruncated Innings 1 remaining runs & per-over runs normalized by leave-one-out venue par scale.
    cell_vals = defaultdict(list)
    over_vals = defaultdict(list)
    step_vals = defaultdict(list)
    over_step_vals = defaultdict(list)
    for m in matches:
        vpar, _ = loo_venue(m)
        inv_scale = scope_par / max(vpar, 1.0)
        final_runs = m["runs1"]
        norm0 = final_runs * inv_scale
        cell_vals[1, 0, 0].append(norm0)
        over_vals[1, 0].append(norm0)
        prev_sc, prev_wk = 0, 0
        for over_no in sorted(m["prog1"]):
            score, fallen, legal = m["prog1"][over_no]
            if prev_wk < 10 and over_no <= quota:
                ov_runs = max(0, score - prev_sc) * inv_scale
                step_vals[over_no, prev_wk].append(ov_runs)
                over_step_vals[over_no].append(ov_runs)
            prev_sc, prev_wk = score, fallen
            if over_no >= quota or fallen >= 10:
                continue
            rem = max(0, final_runs - score) * inv_scale
            cell_vals[1, over_no, fallen].append(rem)
            over_vals[1, over_no].append(rem)

    over_step_mean = {k: sum(v) / len(v) for k, v in over_step_vals.items()}
    step_mean = {}
    for (over_no, w), vals in step_vals.items():
        n = len(vals)
        o_mu = over_step_mean[over_no]
        step_mean[over_no, w] = (n * (sum(vals) / n) + 12.0 * o_mu) / (n + 12.0)

    over_rem_mean = {k: sum(v) / len(v) for k, v in over_vals.items()}
    over_rem_std = {}
    for k, v in over_vals.items():
        mu = over_rem_mean[k]
        over_rem_std[k] = max(4.0, math.sqrt(sum((x - mu) ** 2 for x in v) / len(v)))

    # Empirical Bayes shrinkage of sparse (innings, over, wickets) cells toward over mean.
    rem_mean = {}
    rem_std = {}
    cell_prior = 12.0
    for (inn_no, over_no, w), vals in cell_vals.items():
        n = len(vals)
        o_mu = over_rem_mean[inn_no, over_no]
        o_sd = over_rem_std[inn_no, over_no]
        c_mu = sum(vals) / n
        rem_mean[inn_no, over_no, w] = (n * c_mu + cell_prior * o_mu) / (n + cell_prior)
        c_var = sum((x - c_mu) ** 2 for x in vals) / n
        rem_std[inn_no, over_no, w] = max(
            4.0, math.sqrt((n * c_var + cell_prior * o_sd * o_sd) / (n + cell_prior))
        )

    # Assemble placeholder model to generate leak-free features for logistic regression.
    model = WinModel(
        canonical_format=canonical_fmt,
        gender=gender,
        quota=quota,
        cutoff_date=cutoff.isoformat(),
        train_start=start.isoformat(),
        train_matches=len(matches),
        scope_par=scope_par,
        scope_std=scope_std,
        scope_chase_rate=scope_chase_rate,
        venue_prior=effective_prior,
        venue_stats=venue_stats,
        rem_mean=rem_mean,
        rem_std=rem_std,
        over_rem_mean=over_rem_mean,
        over_rem_std=over_rem_std,
        step_mean=step_mean,
        over_step_mean=over_step_mean,
        max_swing_dist=[],
        beta1=[0.0, 0.0, 0.0, 0.0],
        beta2=[0.0, 0.0, 0.0, 0.0, 0.0],
        tier=tier,
    )

    x1, y1, w1 = [], [], []
    x2, y2, w2 = [], [], []
    for m in matches:
        venue = m["venue"]
        vpar, vch = loo_venue(m)
        states1 = [(0, 0, 0)] + [(ov, sc, fl) for ov, (sc, fl, _) in m["prog1"].items()]
        sw1 = 1.0 / len(states1)
        for ov, sc, fl in states1:
            x1.append(model._inn1_features(ov, sc, fl, venue, vpar_override=vpar, chase_override=vch))
            y1.append(m["bat1_won"])
            w1.append(sw1)

        chase_won = 1 - m["bat1_won"]
        target = m["target"]
        states2 = [(0, 0, 0)] + [
            (ov, sc, fl)
            for ov, (sc, fl, _) in m["prog2"].items()
            if ov < quota and fl < 10 and sc < target
        ]
        sw2 = 1.0 / len(states2)
        for ov, sc, fl in states2:
            x2.append(model._inn2_features(ov, sc, fl, venue, target, vpar_override=vpar, chase_override=vch))
            y2.append(chase_won)
            w2.append(sw2)

    model.beta1 = fit_logistic(x1, y1, w1, ridge=1.0)
    model.beta2 = fit_logistic(x2, y2, w2, ridge=1.0)

    # Record training-set distribution of max single-over |WPA| per match for historical rarity.
    swings = []
    wp_fn = model.win_prob
    for m in matches:
        venue = m["venue"]
        vpar = model.venue_par(venue)
        vch = model.venue_chase_rate(venue)
        max_sw = 0.0
        prev_wp = wp_fn(1, 0, 0, 0, venue, vpar_override=vpar, chase_override=vch)
        for ov in sorted(m["prog1"]):
            sc, fl, _ = m["prog1"][ov]
            wp = wp_fn(1, ov, sc, fl, venue, vpar_override=vpar, chase_override=vch)
            diff = wp - prev_wp
            if diff < 0.0:
                diff = -diff
            if diff > max_sw:
                max_sw = diff
            prev_wp = wp
        tgt = m["target"]
        prev_wp = wp_fn(2, 0, 0, 0, venue, target=tgt, vpar_override=vpar, chase_override=vch)
        for ov in sorted(m["prog2"]):
            sc, fl, _ = m["prog2"][ov]
            wp = wp_fn(2, ov, sc, fl, venue, target=tgt, vpar_override=vpar, chase_override=vch)
            diff = wp - prev_wp
            if diff < 0.0:
                diff = -diff
            if diff > max_sw:
                max_sw = diff
            prev_wp = wp
        swings.append(max_sw)
    model.max_swing_dist = sorted(swings)
    return model


def backtest(db, canonical_fmt, gender, split_date, *, train_years=5, end_date="2099-12-31", tier="all"):
    """Train strictly before split_date and evaluate calibration on >= split_date."""
    model = fit(db, canonical_fmt, gender, split_date, train_years=train_years, tier=tier)
    test_matches = _load_standard_matches(db, canonical_fmt, gender, split_date, end_date, tier=tier)
    if not test_matches:
        raise ValueError(f"No held-out matches found on or after {split_date}")

    preds = {1: [], 2: []}
    sq_err_model = []
    sq_err_naive = []
    for m in test_matches:
        venue = m["venue"]
        y = m["bat1_won"]
        # Innings 1 over states (evaluate xRuns from over 3 onward vs naive run-rate projection)
        for over_no, (score, fallen, _legal) in m["prog1"].items():
            p = model.win_prob(1, over_no, score, fallen, venue)
            preds[1].append((p, y))
            if 3 <= over_no < model.quota and fallen < 10:
                proj = model.projected_total(over_no, score, fallen, venue)
                naive = score * (model.quota / over_no)
                sq_err_model.append((proj - m["runs1"]) ** 2)
                sq_err_naive.append((naive - m["runs1"]) ** 2)
        # Innings 2 active chase states
        target = m["target"]
        for over_no, (score, fallen, _legal) in m["prog2"].items():
            if over_no >= model.quota or fallen >= 10 or score >= target:
                continue
            p = model.win_prob(2, over_no, score, fallen, venue, target=target)
            preds[2].append((p, y))

    def metrics(pairs):
        if not pairs:
            return {"count": 0, "brier": None, "log_loss": None}
        n = len(pairs)
        brier = sum((p - y) ** 2 for p, y in pairs) / n
        ll = -sum(
            y * math.log(max(min(p, 1 - 1e-6), 1e-6))
            + (1 - y) * math.log(max(min(1 - p, 1 - 1e-6), 1e-6))
            for p, y in pairs
        ) / n
        return {"count": n, "brier": round(brier, 4), "log_loss": round(ll, 4)}

    all_pairs = preds[1] + preds[2]
    base_rate = sum(y for _, y in all_pairs) / len(all_pairs)
    const_brier = round(sum((base_rate - y) ** 2 for _, y in all_pairs) / len(all_pairs), 4)

    # 10-bin reliability table
    bins = [[] for _ in range(10)]
    for p, y in all_pairs:
        idx = min(9, int(p * 10))
        bins[idx].append((p, y))
    cal_rows = []
    ece = 0.0
    for i, bucket in enumerate(bins):
        if not bucket:
            continue
        pred_mean = sum(p for p, _ in bucket) / len(bucket)
        actual = sum(y for _, y in bucket) / len(bucket)
        err = abs(pred_mean - actual)
        ece += (len(bucket) / len(all_pairs)) * err
        cal_rows.append(
            {
                "bin": f"{i * 10}-{(i + 1) * 10}%",
                "count": len(bucket),
                "pred_mean": round(pred_mean, 3),
                "actual_win_rate": round(actual, 3),
                "abs_error": round(err, 3),
            }
        )

    return {
        "scope": f"{canonical_fmt} {gender}",
        "split_date": split_date,
        "train_window": f"{model.train_start} to <{model.cutoff_date}",
        "train_matches": model.train_matches,
        "test_matches": len(test_matches),
        "scope_par": round(model.scope_par, 1),
        "scope_chase_rate": round(model.scope_chase_rate, 3),
        "xruns_rmse": round(math.sqrt(sum(sq_err_model) / len(sq_err_model)), 2) if sq_err_model else None,
        "naive_runrate_rmse": round(math.sqrt(sum(sq_err_naive) / len(sq_err_naive)), 2) if sq_err_naive else None,
        "overall": metrics(all_pairs),
        "constant_baseline_brier": const_brier,
        "innings1": metrics(preds[1]),
        "innings2": metrics(preds[2]),
        "ece": round(ece, 4),
        "calibration_bins": cal_rows,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    p.add_argument("--backtest", nargs=2, metavar=("FORMAT", "GENDER"), help="e.g. T20 male, IT20 female, ODI male")
    p.add_argument("--split", default="2025-01-01", help="Held-out split date (YYYY-MM-DD)")
    p.add_argument("--train-years", type=int, default=5)
    p.add_argument("--match", help="Trace WP, WPA, RAE and turning point for one match ID")
    args = p.parse_args()
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if args.backtest:
            fmt, gender = args.backtest
            print(json.dumps(backtest(db, fmt, gender, args.split, train_years=args.train_years), indent=2))
            return
        if args.match:
            row = db.execute(
                "SELECT format, level, gender, date FROM matches WHERE match_id=?", (args.match,)
            ).fetchone()
            if not row:
                p.error(f"Unknown match ID: {args.match}")
            cfmt = canonical_format(row[0], row[1])
            model = fit(db, cfmt, row[2], row[3], train_years=args.train_years)
            print(json.dumps(model.trace_match(db, args.match), indent=2))
            return
        p.error("Specify --backtest FORMAT GENDER or --match MATCH_ID")


if __name__ == "__main__":
    main()
