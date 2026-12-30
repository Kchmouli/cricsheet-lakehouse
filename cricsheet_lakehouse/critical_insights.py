"""Prototype critical-insight engine: deterministic state-par baselines,
pitch-relative dominance, discrete return spells, and compound story bundles.

Read-only research tool. Produces both quick single-post hooks and structured
deep-research threads from analytics.sqlite (and optional landing archives),
without writing drafts, modifying databases, or authorizing publication.
"""

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from statistics import median
from zipfile import BadZipFile

from . import bowling_spells, flagship_insights, win_model as wm
from .benchmarks import CREDIT
from .discover import sources
from .eligibility import (
    TOP_MEN_INTL,
    TOP_WOMEN_INTL,
    canonical_format,
    display_format,
    international_tier,
    team_key,
)
from .recap_insights import _standard_match
from .situations import FORMATS, trace, windows
from .timing import india_today

BANNED_COPY = re.compile(
    r"\b(all[- ]time|best ever|worst ever|proves?|caused|guarantees?|first ever|"
    r"world record|choked|panicked|intentionally|due to pressure)\b",
    re.I,
)

FLAGSHIP_TOPICS = frozenset({
    "turning_point_wpa",
    "impact_above_expected",
    "state_par_phase",
    "test_block_swing",
    "repeat_pattern",
    "toss_bias",
    "knockout_split",
    "form_cycle",
})

CHECKPOINTS = {
    "T20": (6, 10, 15),
    "IT20": (6, 10, 15),
    "ODI": (10, 25, 40),
    "ODM": (10, 25, 40),
}

PHASES = {
    "T20": ((1, 6, "powerplay"), (7, 15, "middle"), (16, 20, "death")),
    "IT20": ((1, 6, "powerplay"), (7, 15, "middle"), (16, 20, "death")),
    "ODI": ((1, 10, "powerplay"), (11, 40, "middle"), (41, 50, "death")),
    "ODM": ((1, 10, "powerplay"), (11, 40, "middle"), (41, 50, "death")),
}

TEST_BLOCKS = (
    (1, 20, "opening new ball"),
    (21, 50, "middle session"),
    (51, 80, "old ball"),
    (81, 100, "second new ball"),
)


@dataclass(frozen=True)
class CriticalRules:
    min_peers: int = 20
    max_peers: int = 50
    lookback_years: int = 3
    test_lookback_years: int = 10
    min_t20_runs: int = 35
    min_t20_balls: int = 20
    min_odi_runs: int = 50
    min_odi_balls: int = 40
    min_test_runs: int = 60
    min_test_balls: int = 80
    min_match_other_balls: int = 120
    min_pressure_balls: int = 100
    min_t20_swing: int = 20
    min_odi_swing: int = 35
    min_t20_par_rpo: float = 2.0
    min_odi_par_rpo: float = 1.2
    max_tail_share: float = 0.15

    def __post_init__(self):
        if self.min_peers < 5 or self.max_peers < self.min_peers or self.max_peers > 100:
            raise ValueError("Require 5 <= min_peers <= max_peers <= 100")
        if self.lookback_years < 1 or self.test_lookback_years < 1:
            raise ValueError("Lookback years must be positive")
        if not 0 < self.max_tail_share <= 0.5:
            raise ValueError("max_tail_share must be in (0, 0.5]")


def _standard_white_ball(alias):
    """Allow IT20 alongside T20, ODI and ODM for unadjusted six-ball matches."""
    return f"""({alias}.format IN ('T20','IT20','ODI','ODM') AND {alias}.balls_per_over=6
        AND {alias}.result IN ('win','tie')
        AND EXISTS (
            SELECT 1 FROM chase_targets t
            JOIN innings first ON first.match_id=t.match_id AND first.number=1
            WHERE t.match_id={alias}.match_id AND t.method IS NULL
              AND t.scheduled=CASE WHEN {alias}.format IN ('T20','IT20') THEN 20 ELSE 50 END
              AND t.target_overs=t.scheduled AND t.target_runs=first.runs+1
              AND first.forfeited=0
        ))"""


def _scope_filter(meta, alias="m"):
    """Club fixtures compare within competition; international fixtures isolate top-tier peers."""
    if meta["level"] == "club" and meta["competition"]:
        return (
            f"{alias}.competition=? AND {alias}.level=? AND {alias}.gender=? "
            f"AND {alias}.format=? AND {alias}.balls_per_over=?",
            (
                meta["competition"],
                meta["level"],
                meta["gender"],
                meta["format"],
                meta["balls_per_over"],
            ),
            f"{meta['competition']} ({meta['gender']} {meta['format']})",
        )
    tier = (
        international_tier(meta["gender"], meta.get("team1"), meta.get("team2"))
        if meta["level"] == "international"
        else "all"
    )
    fmt_disp = display_format(meta["format"], meta["level"], meta["gender"])
    if tier == "top" and meta["format"] in ("T20", "IT20", "ODI"):
        pool = sorted(TOP_WOMEN_INTL if meta["gender"] == "female" else TOP_MEN_INTL)
        ph = ",".join("?" for _ in pool)
        fmt_sql = f"{alias}.format IN ('T20','IT20')" if meta["format"] in ("T20", "IT20") else f"{alias}.format=?"
        fmt_params = () if meta["format"] in ("T20", "IT20") else (meta["format"],)
        return (
            f"{alias}.level=? AND {alias}.gender=? AND {fmt_sql} AND {alias}.balls_per_over=? "
            f"AND {alias}.team1 IN ({ph}) AND {alias}.team2 IN ({ph})",
            (meta["level"], meta["gender"], *fmt_params, meta["balls_per_over"], *pool, *pool),
            f"top-tier {fmt_disp}",
        )
    return (
        f"{alias}.level=? AND {alias}.gender=? AND {alias}.format=? AND {alias}.balls_per_over=?",
        (meta["level"], meta["gender"], meta["format"], meta["balls_per_over"]),
        fmt_disp,
    )


def load_match_meta(db, mid):
    row = db.execute(
        """SELECT match_id, date, year, season, competition, level, format, gender,
                  balls_per_over, venue, team1, team2, winner, result, sha256
           FROM matches WHERE match_id=?""",
        (mid,),
    ).fetchone()
    if not row:
        return None
    keys = (
        "match_id", "date", "year", "season", "competition", "level", "format",
        "gender", "balls_per_over", "venue", "team1", "team2", "winner", "result", "sha256",
    )
    meta = dict(zip(keys, row, strict=True))
    meta["innings"] = [
        dict(zip(("number", "team", "opponent", "runs", "wickets", "legal_balls", "forfeited"), r, strict=True))
        for r in db.execute(
            """SELECT number, team, opponent, runs, wickets, legal_balls, forfeited
               FROM innings WHERE match_id=? ORDER BY number""",
            (mid,),
        )
    ]
    target = db.execute(
        "SELECT scheduled, target_overs, target_runs, method FROM chase_targets WHERE match_id=?",
        (mid,),
    ).fetchone()
    meta["target"] = (
        dict(zip(("scheduled", "target_overs", "target_runs", "method"), target, strict=True))
        if target
        else None
    )
    meta["has_conflict"] = bool(
        db.execute("SELECT 1 FROM lineup_conflicts WHERE match_id=? LIMIT 1", (mid,)).fetchone()
    )
    meta["stage"] = None
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='match_context'").fetchone():
        st = db.execute("SELECT stage FROM match_context WHERE match_id=?", (mid,)).fetchone()
        meta["stage"] = st[0] if st else None
    return meta


def is_standard_limited(meta):
    fmt = meta["format"]
    if fmt not in CHECKPOINTS or meta["balls_per_over"] != 6:
        return False
    if meta["result"] not in ("win", "tie") or len(meta["innings"]) != 2:
        return False
    first, second = meta["innings"]
    if first["forfeited"] or second["forfeited"] or first["runs"] is None or second["runs"] is None:
        return False
    t = meta["target"]
    quota = 20 if fmt in ("T20", "IT20") else 50
    return bool(
        t
        and t["method"] is None
        and t["scheduled"] == quota
        and t["target_overs"] == quota
        and t["target_runs"] == first["runs"] + 1
    )


def state_par_window(
    db, meta, innings_no, start_over, end_over, initial_wickets, initial_score, rules
):
    """Deterministic historical par from strictly earlier same-state innings."""
    fmt = meta["format"]
    is_test = fmt in ("Test", "MDM")
    scope_sql, scope_params, scope_label = _scope_filter(meta, "m")
    prev_over = start_over - 1
    lookback = f"-{rules.test_lookback_years if is_test else rules.lookback_years} years"

    if is_test:
        rows = db.execute(
            f"""
            SELECT m.match_id, m.date, m.sha256,
                   b.score - COALESCE(a.score, 0) AS seg_runs,
                   b.fallen - COALESCE(a.fallen, 0) AS seg_wickets,
                   COALESCE(a.fallen, 0) AS start_wickets
            FROM matches m
            JOIN progression b ON b.match_id=m.match_id AND b.over_number=?
            LEFT JOIN progression a ON a.match_id=b.match_id AND a.number=b.number AND a.over_number=?
            WHERE {scope_sql}
              AND m.date < ? AND m.date >= date(?, ?)
              AND m.result IN ('win', 'tie', 'draw')
              AND NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)
              AND b.legal - COALESCE(a.legal, 0) = ?
              AND b.score >= COALESCE(a.score, 0)
              AND b.fallen >= COALESCE(a.fallen, 0)
              AND abs(COALESCE(a.fallen, 0) - ?) <= 2
            ORDER BY m.date DESC, m.match_id DESC, b.number DESC
            LIMIT ?
            """,
            (
                end_over,
                prev_over,
                *scope_params,
                meta["date"],
                meta["date"],
                lookback,
                (end_over - prev_over) * 6,
                initial_wickets,
                rules.max_peers,
            ),
        ).fetchall()
    else:
        quota = 20 if fmt in ("T20", "IT20") else 50
        need = None
        if innings_no == 2 and meta["target"] and meta["target"]["target_runs"]:
            need = meta["target"]["target_runs"] - initial_score
        remaining_overs = quota - prev_over
        rows = db.execute(
            f"""
            SELECT m.match_id, m.date, m.sha256,
                   b.score - COALESCE(a.score, 0) AS seg_runs,
                   b.fallen - COALESCE(a.fallen, 0) AS seg_wickets,
                   COALESCE(a.fallen, 0) AS start_wickets
            FROM matches m
            JOIN progression b ON b.match_id=m.match_id AND b.over_number=? AND b.number=?
            JOIN chase_targets t ON t.match_id=m.match_id
            LEFT JOIN progression a ON a.match_id=b.match_id AND a.number=b.number AND a.over_number=?
            WHERE {scope_sql}
              AND m.date < ? AND m.date >= date(?, ?)
              AND {_standard_white_ball('m')}
              AND NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)
              AND b.legal = ? AND COALESCE(a.legal, 0) = ?
              AND b.score >= COALESCE(a.score, 0)
              AND b.fallen >= COALESCE(a.fallen, 0)
              AND abs(COALESCE(a.fallen, 0) - ?) <= 1
              AND (? IS NULL OR abs((t.target_runs - COALESCE(a.score, 0)) - ?) <= 1.5 * ?)
            ORDER BY m.date DESC, m.match_id DESC
            LIMIT ?
            """,
            (
                end_over,
                innings_no,
                prev_over,
                *scope_params,
                meta["date"],
                meta["date"],
                lookback,
                end_over * 6,
                prev_over * 6,
                initial_wickets,
                need,
                need,
                remaining_overs,
                rules.max_peers,
            ),
        ).fetchall()

    if len(rows) < rules.min_peers:
        return None
    run_vals = [r[3] for r in rows]
    wkt_vals = [r[4] for r in rows]
    peers = [
        {
            "match_id": r[0],
            "date": r[1],
            "sha256": r[2],
            "runs": r[3],
            "wickets": r[4],
            "initial_wickets": r[5],
        }
        for r in rows
    ]
    return {
        "scope": scope_label,
        "peer_count": len(peers),
        "first_date": peers[-1]["date"],
        "last_date": peers[0]["date"],
        "mean_runs": round(sum(run_vals) / len(run_vals), 2),
        "median_runs": float(median(run_vals)),
        "mean_wickets": round(sum(wkt_vals) / len(wkt_vals), 2),
        "median_wickets": float(median(wkt_vals)),
        "peers": peers,
    }


def _score_finding(deviation, leverage, rarity, stability):
    """Unified 0-100 criticality score across all formats and detectors."""
    points = {
        "deviation": max(0, min(35, round(deviation))),
        "leverage": max(0, min(25, round(leverage))),
        "rarity": max(0, min(20, round(rarity))),
        "stability": max(0, min(20, round(stability))),
    }
    return points, sum(points.values())


def detect_checkpoint_reversals(db, meta, rules):
    """Detect matches where the losing side led at a standard checkpoint."""
    if not is_standard_limited(meta) or meta["result"] != "win" or not meta["winner"]:
        return []
    first, second = meta["innings"]
    winner = meta["winner"]
    loser = second["team"] if winner == first["team"] else first["team"]
    fmt = meta["format"]
    min_swing = rules.min_t20_swing if fmt in ("T20", "IT20") else rules.min_odi_swing

    prog = {}
    for num, over_no, score, fallen, legal in db.execute(
        """SELECT number, over_number, score, fallen, legal
           FROM progression WHERE match_id=? ORDER BY number, over_number""",
        (meta["match_id"],),
    ):
        prog[num, over_no] = (score, fallen, legal)

    best = None
    for cp in CHECKPOINTS[fmt]:
        p1, p2 = prog.get((1, cp)), prog.get((2, cp))
        if not p1 or not p2 or p1[2] != cp * 6 or p2[2] != cp * 6:
            continue
        first_after = first["runs"] - p1[0]
        second_after = second["runs"] - p2[0]
        if winner == first["team"]:
            loser_lead = p2[0] - p1[0]
            loser_wkts_at_cp, winner_wkts_at_cp = p2[1], p1[1]
            loser_score_at_cp, winner_score_at_cp = p2[0], p1[0]
            swing = first_after - second_after
            win_after, lose_after = first_after, second_after
            margin_text = f"{first['runs'] - second['runs']} runs"
        else:
            loser_lead = p1[0] - p2[0]
            loser_wkts_at_cp, winner_wkts_at_cp = p1[1], p2[1]
            loser_score_at_cp, winner_score_at_cp = p1[0], p2[0]
            swing = second_after - first_after
            win_after, lose_after = second_after, first_after
            margin_text = f"{10 - second['wickets']} wickets"

        if loser_lead <= 0 or swing < min_swing:
            continue
        quota = 20 if fmt in ("T20", "IT20") else 50
        # Late-game reversals carry higher leverage than early powerplay leads.
        stage_weight = cp / quota
        candidate = (
            swing * (0.6 + stage_weight),
            {
                "checkpoint_over": cp,
                "remaining_overs": quota - cp,
                "winner": winner,
                "loser": loser,
                "loser_lead": loser_lead,
                "loser_score_at_cp": loser_score_at_cp,
                "loser_wickets_at_cp": loser_wkts_at_cp,
                "winner_score_at_cp": winner_score_at_cp,
                "winner_wickets_at_cp": winner_wkts_at_cp,
                "winner_after": win_after,
                "loser_after": lose_after,
                "swing": swing,
                "margin_text": margin_text,
                "first_innings": f"{first['team']} {first['runs']}/{first['wickets']}",
                "second_innings": f"{second['team']} {second['runs']}/{second['wickets']}",
            },
        )
        if best is None or candidate[0] > best[0]:
            best = candidate

    if not best:
        return []
    calc = best[1]
    quota = 20 if fmt in ("T20", "IT20") else 50
    scale = 1.0 if fmt in ("T20", "IT20") else 0.55
    deviation = min(35, calc["swing"] * 0.65 * scale)
    leverage = min(25, 8 + 14 * (calc["checkpoint_over"] / quota))
    rarity = min(20, 5 + calc["loser_lead"] * 0.45 * scale)
    stability = 14  # Full regulation match comparison across both sides
    points, total_score = _score_finding(deviation, leverage, rarity, stability)

    cp = calc["checkpoint_over"]
    headline = f"{calc['loser']} led after {cp} overs and lost"
    summary = (
        f"After {cp} overs, {calc['loser']} stood at {calc['loser_score_at_cp']}/{calc['loser_wickets_at_cp']}, "
        f"{calc['loser_lead']} ahead of {calc['winner']}'s {calc['winner_score_at_cp']}/{calc['winner_wickets_at_cp']}. "
        f"{calc['winner']} outscored them {calc['winner_after']} to {calc['loser_after']} from there."
    )
    why = f"{calc['winner']} trailed by {calc['loser_lead']} after {cp} overs and won by {calc['margin_text']}."
    return [
        {
            "topic": "checkpoint_reversal",
            "match_id": meta["match_id"],
            "team": calc["winner"],
            "headline": headline,
            "summary": summary,
            "why": why,
            "basis": "Observed innings comparison",
            "points": points,
            "score": total_score,
            "calculation": calc,
            "peers": [],
        }
    ]


def detect_state_par_phases(db, meta, rules):
    """Compare each completed white-ball phase against strictly earlier same-state peers."""
    if not is_standard_limited(meta):
        return []
    fmt = meta["format"]
    rpo_gate = rules.min_t20_par_rpo if fmt in ("T20", "IT20") else rules.min_odi_par_rpo

    prog = {}
    for num, over_no, score, fallen, legal in db.execute(
        """SELECT number, over_number, score, fallen, legal
           FROM progression WHERE match_id=? ORDER BY number, over_number""",
        (meta["match_id"],),
    ):
        prog[num, over_no] = (score, fallen, legal)

    findings = []
    for inn in meta["innings"]:
        num = inn["number"]
        for start_over, end_over, label in PHASES[fmt]:
            prev = (0, 0, 0) if start_over == 1 else prog.get((num, start_over - 1))
            end = prog.get((num, end_over))
            if not prev or not end:
                continue
            if prev[2] != (start_over - 1) * 6 or end[2] != end_over * 6:
                continue
            seg_runs = end[0] - prev[0]
            seg_wickets = end[1] - prev[1]
            par = state_par_window(
                db, meta, num, start_over, end_over, prev[1], prev[0], rules
            )
            if not par:
                continue
            overs = end_over - start_over + 1
            runs_vs_median = round(seg_runs - par["median_runs"], 1)
            runs_vs_mean = round(seg_runs - par["mean_runs"], 1)
            rpo_gap = runs_vs_mean / overs
            if abs(rpo_gap) < rpo_gate:
                continue
            peer_runs = [p["runs"] for p in par["peers"]]
            above = seg_runs > par["mean_runs"]
            hits = sum(r >= seg_runs if above else r <= seg_runs for r in peer_runs)
            tail_share = hits / par["peer_count"]
            if tail_share > rules.max_tail_share:
                continue

            won = meta["winner"] == inn["team"]
            # High leverage when it's a chase, death overs, or aligns with the result.
            leverage = 8 + (5 if num == 2 else 2) + (5 if label == "death" else 2)
            if (above and won) or (not above and not won):
                leverage += 3
            deviation = min(35, abs(rpo_gap) * (7.5 if fmt in ("T20", "IT20") else 11.5))
            rarity = min(20, round(20 * (1 - tail_share) ** 2))
            stability = min(20, round(18 * par["peer_count"] / rules.max_peers))
            points, total_score = _score_finding(deviation, leverage, rarity, stability)

            direction = "above" if above else "below"
            if above and not won and meta.get("result") == "win" and meta.get("winner"):
                first_inn, second_inn = meta["innings"]
                if meta["winner"] == first_inn["team"]:
                    margin = f"{first_inn['runs'] - second_inn['runs']} runs"
                else:
                    margin = f"{10 - second_inn['wickets']} wickets"
                win_hero = db.execute(
                    """SELECT player, runs, balls, outs FROM figures
                       WHERE match_id=? AND team=? AND batted=1
                       ORDER BY runs DESC, balls ASC LIMIT 1""",
                    (meta["match_id"], meta["winner"]),
                ).fetchone()
                hero_note = ""
                if win_hero and win_hero[1] >= 50:
                    star = "*" if win_hero[3] == 0 else ""
                    hero_note = f" {win_hero[0]}'s {win_hero[1]}{star} off {win_hero[2]} powered {meta['winner']}'s win by {margin}."
                else:
                    hero_note = f" {meta['winner']} still won by {margin}."
                headline = f"{inn['team']} made {seg_runs}/{seg_wickets} in overs {start_over}-{end_over} but lost by {margin}"
                summary = (
                    f"In overs {start_over}-{end_over} against {inn['opponent']}, {inn['team']} made "
                    f"{seg_runs}/{seg_wickets} from {prev[0]}/{prev[1]}. Across {par['peer_count']} earlier "
                    f"comparable {par['scope']} innings, the median was {par['median_runs']:g} "
                    f"(mean {par['mean_runs']:.1f}), putting them {abs(runs_vs_median):g} runs above par.{hero_note}"
                )
            else:
                headline = f"{inn['team']} made {seg_runs}/{seg_wickets} in overs {start_over}-{end_over} against {inn['opponent']}"
                summary = (
                    f"In overs {start_over}-{end_over} against {inn['opponent']}, {inn['team']} made "
                    f"{seg_runs}/{seg_wickets} from {prev[0]}/{prev[1]}. Across {par['peer_count']} earlier "
                    f"comparable {par['scope']} innings, the median was {par['median_runs']:g} "
                    f"(mean {par['mean_runs']:.1f}), putting them {abs(runs_vs_median):g} runs {direction} par."
                )
            hits_phrase = (
                f"None of the {par['peer_count']}"
                if hits == 0
                else f"Only {hits} of {par['peer_count']}"
            )
            why = (
                f"{hits_phrase} earlier innings from similar wickets in hand "
                f"produced {'as many or more' if above else 'as few or fewer'} runs in overs {start_over}-{end_over}."
            )
            findings.append(
                {
                    "topic": "state_par_phase",
                    "match_id": meta["match_id"],
                    "team": inn["team"],
                    "innings": num,
                    "phase": label,
                    "headline": headline,
                    "summary": summary,
                    "why": why,
                    "basis": "Historical state-par comparison",
                    "points": points,
                    "score": total_score,
                    "calculation": {
                        "innings": num,
                        "team": inn["team"],
                        "opponent": inn["opponent"],
                        "start_over": start_over,
                        "end_over": end_over,
                        "phase": label,
                        "start_score": prev[0],
                        "start_wickets": prev[1],
                        "runs": seg_runs,
                        "wickets": seg_wickets,
                        "median_par": par["median_runs"],
                        "mean_par": par["mean_runs"],
                        "runs_vs_median": runs_vs_median,
                        "runs_vs_mean": runs_vs_mean,
                        "rpo_gap": round(rpo_gap, 2),
                        "hits": hits,
                        "peer_count": par["peer_count"],
                        "peer_window": f"{par['first_date']} to {par['last_date']}",
                        "scope": par["scope"],
                        "team_won": won,
                    },
                    "peers": par["peers"],
                }
            )
    return findings


def detect_pitch_relative_knocks(db, meta, rules):
    """Identify knocks that dominated relative to the rest of the exact same match."""
    if meta["has_conflict"] or not meta["innings"]:
        return []
    fmt = meta["format"]
    if fmt in ("T20", "IT20"):
        min_runs, min_balls, sr_gate, low_pitch_sr = rules.min_t20_runs, rules.min_t20_balls, 35.0, 115.0
    elif fmt in ("ODI", "ODM"):
        min_runs, min_balls, sr_gate, low_pitch_sr = rules.min_odi_runs, rules.min_odi_balls, 25.0, 75.0
    elif fmt in ("Test", "MDM"):
        min_runs, min_balls, sr_gate, low_pitch_sr = rules.min_test_runs, rules.min_test_balls, 25.0, 48.0
    else:
        return []

    rows = db.execute(
        """SELECT number, team, opponent, player_id, player, runs, balls, outs
           FROM figures WHERE match_id=? AND batted=1 AND balls>0""",
        (meta["match_id"],),
    ).fetchall()
    if not rows:
        return []
    total_bat_runs = sum(r[5] for r in rows)
    total_bat_balls = sum(r[6] for r in rows)
    inn_totals = {i["number"]: i["runs"] for i in meta["innings"] if i["runs"] is not None}

    findings = []
    for num, team, opp, pid, player, runs, balls, outs in rows:
        other_balls = total_bat_balls - balls
        other_runs = total_bat_runs - runs
        if runs < min_runs or balls < min_balls or other_balls < rules.min_match_other_balls:
            continue
        sr = 100.0 * runs / balls
        match_other_sr = 100.0 * other_runs / other_balls
        sr_gap = sr - match_other_sr
        team_total = inn_totals.get(num) or 0
        team_share = (100.0 * runs / team_total) if team_total else 0.0

        tough_pitch_anchor = (
            match_other_sr <= low_pitch_sr
            and team_share >= 35.0
            and sr >= match_other_sr
            and (fmt not in ("Test", "MDM") or runs >= 80)
        )
        if sr_gap < sr_gate and not tough_pitch_anchor:
            continue

        # Attach acceleration profile (balls 1-10 vs balls 11+) from catalog.acceleration.
        accel_rows = db.execute(
            """SELECT first_ball, runs, balls FROM acceleration
               WHERE match_id=? AND number=? AND player_id=? ORDER BY first_ball""",
            (meta["match_id"], num, pid),
        ).fetchall()
        early_runs = sum(r for fb, r, b in accel_rows if fb in (1, 6))
        early_balls = sum(b for fb, r, b in accel_rows if fb in (1, 6))
        late_runs = sum(r for fb, r, b in accel_rows if fb >= 11)
        late_balls = sum(b for fb, r, b in accel_rows if fb >= 11)
        pacing = None
        if early_balls >= 8 and late_balls >= 10:
            pacing = {
                "early_runs": early_runs,
                "early_balls": early_balls,
                "early_sr": round(100.0 * early_runs / early_balls, 1),
                "late_runs": late_runs,
                "late_balls": late_balls,
                "late_sr": round(100.0 * late_runs / late_balls, 1),
            }

        won = meta["winner"] == team
        runs_above_match_pace = round(runs - balls * (other_runs / other_balls), 1)
        deviation = min(35, sr_gap * 0.35 + max(0.0, runs_above_match_pace) * 0.45)
        leverage = 8 + (5 if won else 2) + (5 if tough_pitch_anchor else 0) + (4 if num == 2 else 0)
        rarity = min(20, round(team_share * 0.30 + (4 if tough_pitch_anchor else 0)))
        stability = min(
            20,
            round(min(1.0, balls / (min_balls * 2.5)) * 12 + min(1.0, other_balls / 300) * 6),
        )
        points, total_score = _score_finding(deviation, leverage, rarity, stability)

        not_out = "*" if outs == 0 else ""
        headline = f"{player} outpaced the rest of the match"
        if tough_pitch_anchor and sr_gap < sr_gate:
            headline = f"{player} anchored a low-scoring surface"
        summary = (
            f"{player} made {runs}{not_out} off {balls} (SR {sr:.1f}) for {team} against {opp}. "
            f"All other batting contributions in the match combined for a strike rate of {match_other_sr:.1f} "
            f"({other_runs} off {other_balls}), putting {player} {runs_above_match_pace:+.1f} runs relative to match pace."
        )
        possessive = f"{team}'" if team.endswith("s") else f"{team}'s"
        why = f"SR gap of {sr_gap:+.1f} above the rest of the match ({team_share:.1f}% of {possessive} {team_total})."
        if pacing and pacing["late_sr"] - pacing["early_sr"] >= 35:
            why += (
                f" Pacing shift: {pacing['early_runs']} off the first {pacing['early_balls']} balls "
                f"(SR {pacing['early_sr']}), then {pacing['late_runs']} off the next {pacing['late_balls']} "
                f"(SR {pacing['late_sr']})."
            )
        findings.append(
            {
                "topic": "pitch_relative_knock",
                "match_id": meta["match_id"],
                "team": team,
                "player_id": pid,
                "player": player,
                "innings": num,
                "headline": headline,
                "summary": summary,
                "why": why,
                "basis": "Match-relative batting comparison",
                "points": points,
                "score": total_score,
                "calculation": {
                    "innings": num,
                    "player_id": pid,
                    "player": player,
                    "team": team,
                    "opponent": opp,
                    "runs": runs,
                    "balls": balls,
                    "not_out": outs == 0,
                    "sr": round(sr, 1),
                    "match_other_runs": other_runs,
                    "match_other_balls": other_balls,
                    "match_other_sr": round(match_other_sr, 1),
                    "sr_gap": round(sr_gap, 1),
                    "runs_above_match_pace": runs_above_match_pace,
                    "team_total": team_total,
                    "team_share_pct": round(team_share, 1),
                    "tough_pitch_anchor": tough_pitch_anchor,
                    "pacing": pacing,
                    "team_won": won,
                },
                "peers": [],
            }
        )
    return findings


def detect_test_block_swings(db, meta, rules):
    """Detect decisive 20- or 30-over Test/MDM blocks against historical block par."""
    if meta["format"] not in ("Test", "MDM") or meta["balls_per_over"] != 6 or meta["has_conflict"]:
        return []
    prog = {}
    for num, over_no, score, fallen, legal in db.execute(
        """SELECT number, over_number, score, fallen, legal
           FROM progression WHERE match_id=? ORDER BY number, over_number""",
        (meta["match_id"],),
    ):
        prog[num, over_no] = (score, fallen, legal)

    findings = []
    for inn in meta["innings"]:
        num = inn["number"]
        for start_over, end_over, label in TEST_BLOCKS:
            prev = (0, 0, 0) if start_over == 1 else prog.get((num, start_over - 1))
            end = prog.get((num, end_over))
            if not prev or not end:
                continue
            if end[2] - prev[2] != (end_over - start_over + 1) * 6:
                continue
            seg_runs = end[0] - prev[0]
            seg_wickets = end[1] - prev[1]
            par = state_par_window(
                db, meta, num, start_over, end_over, prev[1], prev[0], rules
            )
            if not par:
                continue
            wkt_gap = round(seg_wickets - par["mean_wickets"], 2)
            run_gap = round(seg_runs - par["mean_runs"], 1)
            collapse = seg_wickets >= 4 and wkt_gap >= 1.5
            surge = seg_wickets <= 1 and run_gap >= 30.0
            if not (collapse or surge):
                continue

            if collapse:
                hits = sum(p["wickets"] >= seg_wickets for p in par["peers"])
                tail_share = hits / par["peer_count"]
                hits_note = (
                    f"none of the {par['peer_count']}"
                    if hits == 0
                    else f"only {hits} of {par['peer_count']}"
                )
                headline = f"{inn['opponent']} broke the {label} block"
                summary = (
                    f"In overs {start_over}-{end_over} of innings {num}, {inn['team']} lost "
                    f"{seg_wickets} wickets for {seg_runs} runs ({label}). Across {par['peer_count']} "
                    f"earlier {par['scope']} blocks from similar states, teams averaged "
                    f"{par['mean_wickets']:.1f} wickets lost for {par['mean_runs']:.1f} runs."
                )
                why = (
                    f"{wkt_gap:+.1f} wickets above block par; {hits_note} "
                    f"earlier comparable blocks saw as many dismissals."
                )
                deviation = min(35, wkt_gap * 8.5)
            else:
                hits = sum(p["runs"] >= seg_runs for p in par["peers"])
                tail_share = hits / par["peer_count"]
                hits_note = (
                    f"none of the {par['peer_count']} earlier blocks matched that total"
                    if hits == 0
                    else f"{hits} of {par['peer_count']} earlier blocks matched that total"
                )
                headline = f"{inn['team']} accelerated in the {label} block"
                summary = (
                    f"In overs {start_over}-{end_over} of innings {num}, {inn['team']} added "
                    f"{seg_runs}/{seg_wickets} ({label}). Across {par['peer_count']} earlier "
                    f"comparable {par['scope']} blocks, the average was {par['mean_runs']:.1f} runs."
                )
                why = f"{run_gap:+.1f} runs above block par with at most one wicket lost ({hits_note})."
                deviation = min(35, run_gap * 0.55)

            leverage = 10 + (6 if label in ("opening new ball", "second new ball") else 2) + (4 if num >= 3 else 0)
            rarity = min(20, round(20 * (1 - tail_share) ** 2))
            stability = min(20, round(18 * par["peer_count"] / rules.max_peers))
            points, total_score = _score_finding(deviation, leverage, rarity, stability)

            findings.append(
                {
                    "topic": "test_block_swing",
                    "match_id": meta["match_id"],
                    "team": inn["opponent"] if collapse else inn["team"],
                    "innings": num,
                    "headline": headline,
                    "summary": summary,
                    "why": why,
                    "basis": "Historical Test block-par comparison",
                    "points": points,
                    "score": total_score,
                    "calculation": {
                        "innings": num,
                        "batting_team": inn["team"],
                        "bowling_team": inn["opponent"],
                        "start_over": start_over,
                        "end_over": end_over,
                        "block_label": label,
                        "runs": seg_runs,
                        "wickets": seg_wickets,
                        "mean_runs_par": par["mean_runs"],
                        "mean_wickets_par": par["mean_wickets"],
                        "runs_vs_par": run_gap,
                        "wickets_vs_par": wkt_gap,
                        "hits": hits,
                        "peer_count": par["peer_count"],
                        "peer_window": f"{par['first_date']} to {par['last_date']}",
                        "scope": par["scope"],
                        "mode": "collapse" if collapse else "surge",
                    },
                    "peers": par["peers"],
                }
            )
    return findings


def split_bowling_spells(rows):
    """Group a bowler's deliveries into discrete spells (gap >= 3 overs starts a new spell)."""
    by_bowler_over = defaultdict(list)
    for r in rows:
        by_bowler_over[r["bowler"], r["over"]].append(r)
    bowler_overs = defaultdict(list)
    for bowler, over_no in sorted(by_bowler_over):
        bowler_overs[bowler].append(over_no)

    spells = []
    for bowler, overs in bowler_overs.items():
        current = []
        for over_no in overs:
            if current and over_no - current[-1] > 2:
                spells.append((bowler, current))
                current = [over_no]
            else:
                current.append(over_no)
        if current:
            spells.append((bowler, current))

    result = []
    spell_index = defaultdict(int)
    for bowler, overs in sorted(spells, key=lambda x: (x[1][0], x[0])):
        spell_index[bowler] += 1
        balls = [b for o in overs for b in by_bowler_over[bowler, o]]
        legal = sum(b["valid"] for b in balls)
        charged = sum(b["total"] for b in balls)
        wickets = sum(b["out"] for b in balls)
        dots = sum(b["valid"] and b["total"] == 0 for b in balls)
        result.append(
            {
                "bowler": bowler,
                "spell_number": spell_index[bowler],
                "overs": overs,
                "start_over": overs[0],
                "end_over": overs[-1],
                "start_score": balls[0]["score"],
                "start_wickets": balls[0]["fallen"],
                "legal_balls": legal,
                "runs": charged,
                "wickets": wickets,
                "dots": dots,
            }
        )
    return result


def detect_return_spells(db, meta, doc):
    """Detect high-leverage return spells (spell 2+) using bowler-charged runs and entry state."""
    if meta["has_conflict"] or any(i.get("super_over") for i in doc["innings"]):
        return []
    info = doc["info"]
    limits = windows(doc)
    if info["match_type"] in FORMATS and not limits:
        return []
    people = info["registry"]["people"]
    findings = []

    for num, inn in enumerate(doc["innings"], 1):
        if inn.get("forfeited") or inn.get("penalty_runs"):
            continue
        team = inn["team"]
        expected = db.execute(
            "SELECT runs, wickets, legal_balls FROM innings WHERE match_id=? AND number=? AND team=?",
            (meta["match_id"], num, team),
        ).fetchone()
        rep = bowling_spells.replay_innings(doc, num, expected=expected)
        if not rep:
            continue
        bowling_team = rep["bowling_team"]
        spells = bowling_spells.split_spells(rep)
        total_legal = rep["total_legal_balls"]
        total_charged = rep["total_charged_runs"]
        bpo = rep["balls_per_over"]

        for sp in spells:
            if not sp["is_return"] or sp["legal_balls"] < 6:
                continue
            other_legal = total_legal - sp["legal_balls"]
            other_charged = total_charged - sp["charged_runs"]
            if other_legal < 36:
                continue
            sp_rpo = bpo * sp["charged_runs"] / sp["legal_balls"]
            other_rpo = bpo * other_charged / other_legal
            prior_rpo = sp["prior_3over_rpo"] if sp["prior_3over_rpo"] is not None else other_rpo
            entry_rrr = sp["entry_rrr"]
            entry_wih = sp["entry_wickets_in_hand"]

            is_t20 = bool(limits and limits[2] == 20)
            is_limited = bool(limits)
            high_leverage_chase = entry_rrr is not None and 6.5 <= entry_rrr <= 16.0 and entry_wih >= 3
            high_tempo_entry = prior_rpo >= (9.0 if is_t20 else 6.0 if is_limited else 4.0)
            rpo_saved = other_rpo - sp_rpo

            # Skip dead-rubber chases unless a multi-over 3+ wicket burst genuinely turned it.
            if entry_rrr is not None and (entry_rrr > 18.0 or (entry_rrr < 4.5 and not (sp["wickets"] >= 3 and sp["legal_balls"] >= 12))):
                continue

            if is_limited:
                strike_impact = (
                    (sp["wickets"] >= 3 and sp_rpo <= other_rpo and sp["legal_balls"] >= 12)
                    or (
                        sp["wickets"] >= 2
                        and rpo_saved >= (2.0 if is_t20 else 1.2)
                        and (high_leverage_chase or high_tempo_entry)
                    )
                )
                choke_impact = (
                    sp["legal_balls"] >= 12
                    and (high_leverage_chase or high_tempo_entry)
                    and sp_rpo <= other_rpo * 0.55
                    and rpo_saved >= (3.0 if is_t20 else 1.8)
                )
            else:
                # Test / MDM: require 3+ wickets in a return spell or a sustained 4+ over choke.
                strike_impact = sp["wickets"] >= 3 and (sp_rpo <= other_rpo or sp["wickets"] >= 4)
                choke_impact = (
                    sp["legal_balls"] >= 24
                    and sp["wickets"] >= 1
                    and sp_rpo <= other_rpo * 0.5
                    and rpo_saved >= 1.5
                )
            if not (strike_impact or choke_impact):
                continue

            won = meta["winner"] == bowling_team
            deviation = min(35, max(0.0, rpo_saved) * 3.5 + sp["wickets"] * 5.5)
            leverage = (
                8
                + (6 if high_leverage_chase else 3 if high_tempo_entry else 1)
                + (4 if won else 0)
                + (3 if sp["wickets"] >= 3 else 0)
            )
            rarity = min(20, round(max(0.0, 1.0 - sp_rpo / max(other_rpo, 0.1)) * 14 + sp["wickets"] * 2.5))
            stability = min(20, round(min(1.0, sp["legal_balls"] / 24) * 14 + 4))
            points, total_score = _score_finding(deviation, leverage, rarity, stability)

            if len(sp["overs"]) == 1:
                overs_span = f"over {sp['overs'][0]}"
            elif len(sp["overs"]) >= 4:
                overs_span = f"overs {sp['overs'][0]}-{sp['overs'][-1]} ({len(sp['overs'])} overs)"
            else:
                overs_span = f"overs {', '.join(map(str, sp['overs']))}"
            headline = f"{sp['bowler']}'s return spell shifted innings {num}"
            context_note = (
                f" with {entry_wih} wickets in hand and {entry_rrr:.2f} required"
                if entry_rrr is not None
                else f" with {entry_wih} wickets in hand after the prior three overs went at {prior_rpo:.2f} rpo"
            )
            wkt_label = "wicket" if sp["wickets"] == 1 else "wickets"
            summary = (
                f"Returning for spell #{sp['spell_number']} in {overs_span} against {team}{context_note}, "
                f"{sp['bowler']} conceded {sp['charged_runs']} charged runs and took {sp['wickets']} bowler-credited {wkt_label} "
                f"in {sp['legal_balls']} legal balls ({sp_rpo:.2f} rpo, {sp['dots']} dots). "
                f"The rest of the innings went at {other_rpo:.2f} rpo."
            )
            why = (
                f"Spell #{sp['spell_number']} conceded {rpo_saved:.2f} fewer charged runs per over than teammates"
                + (f" and added {sp['wickets']} bowler-credited {wkt_label}." if sp["wickets"] else ".")
            )
            findings.append(
                {
                    "topic": "return_spell_impact",
                    "match_id": meta["match_id"],
                    "team": bowling_team,
                    "player_id": people.get(sp["bowler"]),
                    "player": sp["bowler"],
                    "innings": num,
                    "headline": headline,
                    "summary": summary,
                    "why": why,
                    "basis": "Delivery-verified spell sequence (charged runs)",
                    "points": points,
                    "score": total_score,
                    "calculation": {
                        **sp,
                        "bowler_id": people.get(sp["bowler"]),
                        "bowling_team": bowling_team,
                        "batting_team": team,
                        "innings": num,
                        "spell_rpo": round(sp_rpo, 2),
                        "other_rpo": round(other_rpo, 2),
                        "rpo_saved": round(rpo_saved, 2),
                        "prior_3over_rpo": round(prior_rpo, 2),
                        "entry_rrr": entry_rrr,
                        "entry_wickets_in_hand": entry_wih,
                        "team_won": won,
                    },
                    "peers": [],
                }
            )
    return findings


def player_pressure_context(db, meta, player_id, player_name, rules):
    """Query strictly earlier chase-pressure splits from catalog.batter_pressure."""
    if not player_id or meta["format"] not in CHECKPOINTS:
        return None
    scope_sql, scope_params, scope_label = _scope_filter(meta, "m")
    rows = db.execute(
        f"""
        SELECT CASE WHEN bp.band >= 10 THEN 'high' ELSE 'calm' END AS tier,
               sum(bp.runs), sum(bp.balls), sum(bp.dismissals), count(DISTINCT bp.match_id),
               min(m.date), max(m.date)
        FROM batter_pressure bp
        JOIN matches m ON m.match_id=bp.match_id
        WHERE bp.player_id=? AND bp.band IN (6, 8, 10, 12)
          AND {scope_sql} AND m.date < ?
          AND NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)
        GROUP BY tier
        """,
        (player_id, *scope_params, meta["date"]),
    ).fetchall()
    by_tier = {r[0]: r[1:] for r in rows}
    if "calm" not in by_tier or "high" not in by_tier:
        return None
    c_runs, c_balls, c_outs, c_games, c_first, c_last = by_tier["calm"]
    h_runs, h_balls, h_outs, h_games, h_first, h_last = by_tier["high"]
    if c_balls < rules.min_pressure_balls or h_balls < rules.min_pressure_balls:
        return None
    calm_sr = round(100.0 * c_runs / c_balls, 1)
    high_sr = round(100.0 * h_runs / h_balls, 1)
    delta = round(high_sr - calm_sr, 1)
    calm_out_rate = round(100.0 * c_outs / c_balls, 1)
    high_out_rate = round(100.0 * h_outs / h_balls, 1)
    risk_note = ""
    if h_outs >= 3 and high_out_rate >= calm_out_rate + 3.0:
        bpd_high = h_balls / h_outs
        bpd_calm = c_balls / c_outs if c_outs else None
        calm_part = f"every {bpd_calm:.1f} balls" if bpd_calm else f"0 outs in {c_balls} balls"
        risk_note = (
            f" That came with higher dismissal risk: out every {bpd_high:.1f} balls at 10+ required "
            f"({high_out_rate} per 100 balls) versus {calm_part} ({calm_out_rate} per 100) at 6-10."
        )
    return {
        "player_id": player_id,
        "player": player_name,
        "scope": scope_label,
        "calm_rrr_6_to_10": {
            "runs": c_runs, "balls": c_balls, "outs": c_outs, "sr": calm_sr,
            "outs_per_100": calm_out_rate, "matches": c_games,
        },
        "high_rrr_10_plus": {
            "runs": h_runs, "balls": h_balls, "outs": h_outs, "sr": high_sr,
            "outs_per_100": high_out_rate, "matches": h_games,
        },
        "sr_delta": delta,
        "date_range": f"{min(c_first, h_first)} to {max(c_last, h_last)}",
        "summary": (
            f"In earlier {scope_label} chases before {meta['date']}, {player_name} struck at "
            f"{high_sr} ({h_runs} off {h_balls}, {h_outs} outs) when requiring 10+ per over, "
            f"versus {calm_sr} ({c_runs} off {c_balls}, {c_outs} outs) at 6-10 required ({delta:+.1f} SR shift).{risk_note}"
        ),
    }


def check_copy_hygiene(texts):
    """Ensure generated quick posts and thread cards obey descriptive copy rules."""
    issues = []
    for text in texts:
        if not text.strip():
            issues.append("Empty copy segment.")
        if BANNED_COPY.search(text):
            issues.append("Remove unsupported causality, record or win-probability wording.")
    return sorted(set(issues))


def bundle_match(db, meta, rules, *, doc=None, model=None, dist_cache=None):
    """Assemble all critical signals for one match into a Quick Post + Deep Research Thread."""
    findings = []
    if model is not None:
        findings.extend(flagship_insights.detect_turning_point_wpa(db, meta, model, doc=doc))
        if doc is not None:
            findings.extend(
                flagship_insights.detect_impact_above_expected(
                    db, meta, model, doc, dist_cache=dist_cache
                )
            )
    findings.extend(detect_checkpoint_reversals(db, meta, rules))
    findings.extend(detect_state_par_phases(db, meta, rules))
    findings.extend(detect_pitch_relative_knocks(db, meta, rules))
    findings.extend(detect_test_block_swings(db, meta, rules))
    if doc is not None:
        findings.extend(detect_return_spells(db, meta, doc))

    if not findings:
        return None

    # Choose the strongest measured event, irrespective of the detector family.
    findings.sort(
        key=lambda f: (
            -f["score"],
            f["topic"],
            f["headline"],
        )
    )
    lead = findings[0]

    # Pick complementary supporting findings for a compound thread.
    # For a turning-point lead, prefer same-innings context and allow a two-phase arc
    # (e.g., powerplay trouble + middle-overs recovery) alongside the match-defining knock.
    supporting = []
    seen_topics = {lead["topic"]}
    seen_phases = set()
    phase_count = 0
    batting_rae_lead = lead["topic"] == "impact_above_expected" and lead.get("role") == "batting"
    wpa_lead = lead["topic"] == "turning_point_wpa"
    rest = list(findings[1:])
    if wpa_lead:
        rest.sort(
            key=lambda f: (
                0 if f.get("innings") == lead.get("innings") else 1,
                -f["score"],
                f["topic"],
                f["headline"],
            )
        )
    for item in rest:
        if batting_rae_lead and item["topic"] == "pitch_relative_knock":
            continue
        if len(supporting) == 2 and not (
            wpa_lead
            and phase_count == 1
            and item["topic"] == "state_par_phase"
            and item.get("innings") == lead.get("innings")
        ):
            continue
        if item["topic"] == "state_par_phase":
            pkey = (item.get("innings"), item.get("phase"))
            if pkey in seen_phases:
                continue
            max_phases = 2 if (wpa_lead and item.get("innings") == lead.get("innings")) else 1
            if phase_count >= max_phases:
                continue
            seen_phases.add(pkey)
            phase_count += 1
        elif item["topic"] in seen_topics:
            continue
        else:
            seen_topics.add(item["topic"])
        supporting.append(item)
        if len(supporting) >= (3 if wpa_lead and phase_count >= 2 else 2):
            if not (wpa_lead and phase_count == 1 and len(supporting) == 2):
                break

    # Enrich with strictly earlier chase-pressure context ONLY when the featured batter batted in a chase (innings 2).
    pressure_ctx = None
    for item in (lead, *supporting):
        if (
            item["topic"] in ("pitch_relative_knock", "impact_above_expected")
            and item.get("innings") == 2
            and item.get("player_id")
            and item.get("role", "batting") == "batting"
        ):
            pressure_ctx = player_pressure_context(
                db, meta, item["player_id"], item["player"], rules
            )
            if pressure_ctx:
                break

    scoreline = " vs ".join(
        f"{i['team']} {i['runs']}/{i['wickets']}" for i in meta["innings"] if i["runs"] is not None
    )
    # Avoid duplicating the exact why sentence when summary already carries it or in record copy.
    lead_body = lead["summary"] if lead.get("is_record") else f"{lead['summary']} {lead['why']}"
    quick_post = {
        "headline": lead["headline"],
        "text": lead_body,
        "topic": lead["topic"],
        "score": lead["score"],
        "points": lead["points"],
        "basis": lead["basis"],
    }

    cards = []
    if wpa_lead:
        tp_over = lead["calculation"]["turning_point"]["over"]
        pre_phases = sorted(
            [
                s
                for s in supporting
                if s["topic"] == "state_par_phase"
                and s.get("innings") == lead.get("innings")
                and s["calculation"]["end_over"] < tp_over
            ],
            key=lambda s: s["calculation"]["start_over"],
        )
        pre_ids = {id(s) for s in pre_phases}
        player_cards = [
            s
            for s in supporting
            if id(s) not in pre_ids and s["topic"] in ("impact_above_expected", "pitch_relative_knock")
        ]
        other_cards = [
            s
            for s in supporting
            if id(s) not in pre_ids and s["topic"] not in ("impact_above_expected", "pitch_relative_knock")
        ]
        saw_trouble = False
        for ph in pre_phases:
            vs_med = ph["calculation"]["runs_vs_median"]
            pname = ph["calculation"]["phase"]
            if vs_med < 0 and pname == "powerplay":
                role = "Early trouble"
                saw_trouble = True
            elif vs_med > 0 and pname == "middle" and saw_trouble:
                role = "Middle-overs recovery"
            else:
                role = "Phase setup"
            cards.append(
                {
                    "role": role,
                    "title": ph["headline"],
                    "body": f"{ph['summary']} {ph['why']}",
                    "topic": ph["topic"],
                    "score": ph["score"],
                }
            )
        cards.append(
            {
                "role": "Turning point" if pre_phases else "Lead hook",
                "title": lead["headline"],
                "body": lead_body,
                "topic": lead["topic"],
                "score": lead["score"],
            }
        )
        for pc in player_cards:
            cards.append(
                {
                    "role": "Player impact",
                    "title": pc["headline"],
                    "body": f"{pc['summary']} {pc['why']}",
                    "topic": pc["topic"],
                    "score": pc["score"],
                }
            )
        for oc in other_cards:
            cards.append(
                {
                    "role": "Supporting mechanism",
                    "title": oc["headline"],
                    "body": f"{oc['summary']} {oc['why']}",
                    "topic": oc["topic"],
                    "score": oc["score"],
                }
            )
    else:
        cards.append(
            {
                "role": "Lead hook",
                "title": lead["headline"],
                "body": lead_body,
                "topic": lead["topic"],
                "score": lead["score"],
            }
        )
        for sup in supporting:
            cards.append(
                {
                    "role": "Supporting mechanism",
                    "title": sup["headline"],
                    "body": f"{sup['summary']} {sup['why']}",
                    "topic": sup["topic"],
                    "score": sup["score"],
                }
            )
    if pressure_ctx:
        cards.append(
            {
                "role": "Historical chase-pressure context",
                "title": f"How {pressure_ctx['player']} handles 10+ required",
                "body": pressure_ctx["summary"],
                "topic": "pressure_profile",
            }
        )

    peer_ids = sorted({p["match_id"] for f in (lead, *supporting) for p in f.get("peers", [])})
    cards.append(
        {
            "role": "Evidence & scope",
            "title": f"{meta['competition'] or meta['level']} · {meta['date']}",
            "body": (
                f"{scoreline} at {meta['venue']}. Match ID {meta['match_id']}. "
                + (
                    f"State-par comparisons use {len(peer_ids)} strictly earlier peer matches. "
                    if peer_ids
                    else "Match-internal replay and catalog comparison. "
                )
                + "Descriptive historical evidence only; no causality or forecast implied. "
                "Source: Cricsheet (ODC-By 1.0)."
            ),
            "topic": "provenance",
        }
    )
    for idx, card in enumerate(cards, 1):
        card["card"] = idx

    deep_thread = {
        "eligible": len(cards) >= 3,
        "card_count": len(cards),
        "cards": cards,
    }
    copy_issues = check_copy_hygiene(
        [quick_post["headline"], quick_post["text"], *(c["title"] for c in cards), *(c["body"] for c in cards)]
    )
    fingerprint = hashlib.sha256(
        json.dumps([meta["match_id"], meta["sha256"], lead["topic"], lead["score"]], sort_keys=True).encode()
    ).hexdigest()[:16]

    return {
        "match_id": meta["match_id"],
        "sha256": meta["sha256"],
        "date": meta["date"],
        "competition": meta["competition"] or meta["level"],
        "format": meta["format"],
        "gender": meta["gender"],
        "venue": meta["venue"],
        "stage": meta.get("stage"),
        "is_record": bool(lead.get("is_record")),
        "scoreline": scoreline,
        "winner": meta["winner"],
        "fingerprint": fingerprint,
        "top_score": lead["score"],
        "finding_count": len(findings),
        "topics": sorted({f["topic"] for f in findings}),
        "quick_post": quick_post,
        "deep_thread": deep_thread,
        "pressure_context": pressure_ctx,
        "peer_match_ids": peer_ids,
        "copy_hygiene": {"ok": not copy_issues, "issues": copy_issues},
        "findings": findings,
    }


def analyze_matches(root, match_ids, cutoff=None, rules=None, *, archives=None):
    """Run the prototype critical-insight engine across selected match IDs."""
    rules = rules or CriticalRules()
    cutoff = cutoff or india_today()
    if not match_ids:
        raise ValueError("Supply at least one match ID")
    db_uri = (root / "analytics.sqlite").resolve().as_uri() + "?mode=ro"
    archive_paths = list(archives) if archives is not None else sorted(
        (root / "landing").glob("*/source.zip"), key=lambda p: (-p.stat().st_size, str(p))
    )
    bundles = []
    skipped = []

    with closing(sqlite3.connect(db_uri, uri=True)) as db:
        db.execute("BEGIN")
        version_row = db.execute("SELECT version FROM checkpoint").fetchone()
        version = version_row[0] if version_row else None
        metas = {}
        for mid in dict.fromkeys(match_ids):
            meta = load_match_meta(db, mid)
            if not meta:
                skipped.append({"match_id": mid, "reason": "Match not found in catalog"})
                continue
            if meta["date"] >= cutoff.isoformat():
                skipped.append({"match_id": mid, "reason": "Match is on or after cutoff date"})
                continue
            metas[mid] = meta

        docs = {}
        archive_status = "No local delivery archive"
        if metas and archive_paths:
            try:
                docs = dict(sources({m: meta["sha256"] for m, meta in metas.items()}, archive_paths))
                archive_status = f"Verified {len(docs)} match archives"
            except (ValueError, BadZipFile, OSError) as exc:
                archive_status = f"Delivery spells skipped ({exc})"

        for mid, meta in metas.items():
            bundle = bundle_match(db, meta, rules, doc=docs.get(mid))
            if bundle:
                bundles.append(bundle)
            else:
                skipped.append({"match_id": mid, "reason": "No qualifying critical insight above threshold"})

    bundles.sort(key=lambda b: (-b["top_score"], b["date"], b["match_id"]))
    return {
        "as_of": cutoff.isoformat(),
        "catalog_version": version,
        "archive_status": archive_status,
        "rules": asdict(rules),
        "analyzed": len(metas),
        "bundled": len(bundles),
        "skipped": skipped,
        "bundles": bundles,
    }


def _cached_model(db, meta, model_cache):
    """Fit and cache a strictly time-safe WinModel keyed by (canonical_format, gender, tier, year)."""
    cfmt = canonical_format(meta["format"], meta["level"])
    if cfmt not in wm.QUOTA_BY_FORMAT or meta["balls_per_over"] != 6:
        return None
    tier = (
        international_tier(meta["gender"], meta["team1"], meta["team2"])
        if meta["level"] == "international"
        else "all"
    )
    cutoff = f"{meta['date'][:4]}-01-01"
    key = (cfmt, meta["gender"], tier, cutoff)
    if key not in model_cache:
        try:
            model_cache[key] = wm.fit(db, cfmt, meta["gender"], cutoff, train_years=5, tier=tier)
        except ValueError:
            if tier == "top":
                try:
                    model_cache[key] = wm.fit(db, cfmt, meta["gender"], cutoff, train_years=5, tier="all")
                except ValueError:
                    model_cache[key] = None
            else:
                model_cache[key] = None
    return model_cache[key]


def daily_candidates(catalog, pairs, linked, teams, today, archives=(), rules=None, *, fixtures=(),
                     diagnostics=None, model_cache=None):
    """Build bounded, daily-ranker-compatible critical & flagship insights from an open catalog."""
    rules = rules or CriticalRules()
    since_pair = (today - timedelta(days=5 * 365)).isoformat()
    since_recent = (today - timedelta(days=14)).isoformat()
    selected_ids = []
    seen = set()
    pair_counts = Counter()
    recent_count = 0

    for mid, dt in catalog.execute(
        """SELECT match_id, date FROM matches m
           WHERE m.date < ? AND m.date >= ? AND result IN ('win', 'tie', 'draw')
             AND NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)
           ORDER BY date DESC, match_id DESC""",
        (today.isoformat(), since_pair if pairs else since_recent),
    ):
        pair = pairs.get(mid)
        if pair and pair_counts[pair] < 8:
            pair_counts[pair] += 1
            selected_ids.append(mid)
            seen.add(mid)
        elif dt >= since_recent and recent_count < (8 if pairs else 12) and mid not in seen:
            recent_count += 1
            selected_ids.append(mid)
            seen.add(mid)
        if not pairs and recent_count >= 12:
            break

    metas = {}
    for mid in selected_ids:
        meta = load_match_meta(catalog, mid)
        if meta:
            metas[mid] = meta

    docs = {}
    if metas and archives:
        try:
            docs = dict(sources({m: meta["sha256"] for m, meta in metas.items()}, archives))
        except (ValueError, BadZipFile, OSError):
            docs = {}

    model_cache = {} if model_cache is None else model_cache
    dist_cache = {}
    results = []
    if diagnostics is not None:
        diagnostics.update(
            screened=len(metas),
            source_replays=len(docs),
            models=0,
            no_signal=0,
            copy_holds=0,
            detected=Counter(),
        )
    for mid, meta in metas.items():
        model = _cached_model(catalog, meta, model_cache)
        bundle = bundle_match(
            catalog, meta, rules, doc=docs.get(mid), model=model, dist_cache=dist_cache
        )
        if diagnostics is not None:
            diagnostics["models"] += int(model is not None)
            if bundle:
                diagnostics["detected"].update(f["topic"] for f in bundle["findings"])
                diagnostics["copy_holds"] += int(not bundle["copy_hygiene"]["ok"])
            else:
                diagnostics["no_signal"] += 1
        if not bundle or not bundle["copy_hygiene"]["ok"]:
            continue
        lead = bundle["findings"][0]
        qp = bundle["quick_post"]
        # Scale 0-100 criticality into 0-75 base points so it competes fairly with discovery/recaps.
        scaled = {k: round(v * 0.75) for k, v in qp["points"].items()}
        event = meta["competition"] or ""
        tkey = team_key(event, lead["team"]) if lead.get("team") else None
        results.append(
            {
                "kind": "critical",
                "category": "Critical analysis",
                "subject": mid,
                "rank": 1,
                "research_only": True,
                "date": bundle["date"],
                "competition": bundle["competition"],
                "gender": bundle["gender"],
                "format": bundle["format"],
                "team": lead["team"],
                "topic": qp["topic"],
                "headline": qp["headline"],
                "summary": qp["text"],
                "angle": lead["why"],
                "basis": qp["basis"],
                "points": scaled,
                "score": sum(scaled.values()),
                "critical_score": bundle["top_score"],
                "fixture_link": bool(
                    tkey and (meta["gender"], meta["format"], tkey) in teams
                ),
                "competition_link": bool(tkey and tkey in linked.get(mid, ())),
                "matchup": pairs.get(mid),
                "matches": [mid],
                "calculation": lead.get("calculation", {}),
                "stage": bundle.get("stage"),
                "is_record": bundle.get("is_record", False),
                "deep_thread": bundle["deep_thread"],
                "pressure_context": bundle["pressure_context"],
                "peer_match_ids": bundle["peer_match_ids"],
                "topics": bundle["topics"],
            }
        )
        if diagnostics is not None:
            primary = results[-1]
            primary["player_id"] = lead.get("player_id")
            # Keep the best finding per topic and role. A supporting finding
            # must stand on its own evidence and cannot inherit the lead's thread.
            seen_angles = {(lead["topic"], lead.get("role"))}
            for f in bundle["findings"][1:]:
                key = (f["topic"], f.get("role"))
                if key in seen_angles or check_copy_hygiene(
                    [f["headline"], f["summary"], f["why"]]
                ):
                    continue
                seen_angles.add(key)
                side = team_key(event, f["team"]) if f.get("team") else None
                results.append(
                    {
                        **primary,
                        "rank": len(seen_angles),
                        "topic": f["topic"],
                        "team": f["team"],
                        "player_id": f.get("player_id"),
                        "fixture_link": bool(
                            side and (meta["gender"], meta["format"], side) in teams
                        ),
                        "competition_link": bool(side and side in linked.get(mid, ())),
                        "headline": f["headline"],
                        "summary": f["summary"],
                        "angle": f["why"],
                        "basis": f.get("basis", f["topic"].replace("_", " ")),
                        "points": f["points"],
                        "score": f["score"],
                        "critical_score": f["score"],
                        "calculation": f.get("calculation", {}),
                        "is_record": bool(f.get("is_record")),
                        "peer_match_ids": sorted(
                            {p["match_id"] for p in f.get("peers", [])}
                        ),
                        "deep_thread": {},
                        "pressure_context": None,
                        "supporting_finding": True,
                    }
                )

    # Add multi-match Repeat Patterns from Schema 8 team_phases (fast SQLite, no ZIP needed).
    for pat in flagship_insights.detect_repeat_patterns(catalog, today, fixtures=fixtures)[:12]:
        if check_copy_hygiene([pat["headline"], pat["summary"], pat["why"]]):
            continue
        scaled = {k: round(v * 0.75) for k, v in pat["points"].items()}
        event = pat["competition"] if pat["level"] == "club" else ""
        tkey = team_key(event, pat["team"])
        results.append(
            {
                "kind": "critical",
                "category": "Repeat pattern",
                "subject": pat["subject"],
                "rank": 1,
                "research_only": True,
                "date": pat["date"],
                "first_date": pat["first_date"],
                "competition": pat["competition"],
                "gender": pat["gender"],
                "format": pat["format"],
                "team": pat["team"],
                "topic": "repeat_pattern",
                "headline": pat["headline"],
                "summary": pat["summary"],
                "angle": pat["why"],
                "basis": pat["basis"],
                "points": scaled,
                "score": sum(scaled.values()),
                "critical_score": pat["score"],
                "fixture_link": bool(tkey and (pat["gender"], pat["format"], tkey) in teams),
                "competition_link": False,
                "matchup": None,
                "matches": pat["matches"],
                "calculation": pat["calculation"],
                "deep_thread": {"eligible": False, "card_count": 0, "cards": []},
                "pressure_context": None,
                "peer_match_ids": [],
                "topics": ["repeat_pattern"],
            }
        )
    # Add v0.7.1 fixture-relevant descriptive analytics (venue toss bias, knockouts, rolling form).
    for desc in flagship_insights.detect_descriptive_insights(catalog, today, fixtures=fixtures)[:10]:
        if check_copy_hygiene([desc["headline"], desc["summary"], desc["why"]]):
            continue
        scaled = {k: round(v * 0.75) for k, v in desc["points"].items()}
        event = desc["competition"] if desc["level"] == "club" else ""
        tkey = team_key(event, desc["team"]) if desc.get("team") else None
        results.append(
            {
                "kind": "critical",
                "category": desc["category"],
                "subject": desc["subject"],
                "rank": 1,
                "research_only": True,
                "date": desc["date"],
                "first_date": desc["first_date"],
                "competition": desc["competition"],
                "gender": desc["gender"],
                "format": desc["format"],
                "team": desc["team"],
                "topic": desc["topic"],
                "headline": desc["headline"],
                "summary": desc["summary"],
                "angle": desc["why"],
                "basis": desc["basis"],
                "points": scaled,
                "score": sum(scaled.values()),
                "critical_score": desc["score"],
                "fixture_link": bool(tkey and (desc["gender"], desc["format"], tkey) in teams),
                "competition_link": False,
                "matchup": None,
                "matches": desc["matches"],
                "calculation": desc["calculation"],
                "deep_thread": {"eligible": False, "card_count": 0, "cards": []},
                "pressure_context": None,
                "peer_match_ids": [],
                "topics": [desc["topic"]],
            }
        )
    return results


def render_markdown(report):
    lines = [
        "# Critical insights prototype report",
        "",
        f"As of `{report['as_of']}` (catalog v{report['catalog_version']}). {report['archive_status']}. "
        "Read-only research output; no publication approval implied.",
        "",
    ]
    for idx, b in enumerate(report["bundles"], 1):
        qp = b["quick_post"]
        lines.extend(
            [
                f"## {idx}. {qp['headline']} (Score {b['top_score']}/100)",
                "",
                f"*{b['competition']} · {b['gender']} {b['format']} · {b['date']} · {b['venue']} · {b['scoreline']}*",
                "",
                f"**Quick post ({qp['topic']})**: {qp['text']}",
                "",
                f"Score breakdown: "
                + ", ".join(f"{k}={v}" for k, v in qp["points"].items())
                + f" · Copy hygiene: {'PASS' if b['copy_hygiene']['ok'] else 'CHECK'}",
                "",
            ]
        )
        if b["deep_thread"]["eligible"]:
            lines.append(f"**Deep research thread ({b['deep_thread']['card_count']} cards)**")
            lines.append("")
            for card in b["deep_thread"]["cards"]:
                lines.append(f"{card['card']}. **{card['role']} — {card['title']}**: {card['body']}")
            lines.append("")
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--match", nargs="+", required=True, help="Catalog match IDs to inspect")
    p.add_argument("--as-of", type=date.fromisoformat, default=india_today())
    p.add_argument("--min-peers", type=int, default=20)
    p.add_argument("--markdown", action="store_true", help="Print Markdown instead of JSON")
    args = p.parse_args()
    try:
        rules = CriticalRules(min_peers=args.min_peers)
        report = analyze_matches(args.root, args.match, args.as_of, rules)
        print(render_markdown(report) if args.markdown else json.dumps(report, indent=2))
    except (ValueError, OSError, sqlite3.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
