"""Flagship cricket analytics built on the Surprise + Baseline + Consequence test:
1. Turning Point (Win Probability Added — max |ΔWP| over + comeback context)
2. Impact Above Expectation (delivery-exact Batter & Bowler RAE, ranked historically)
3. Repeat Patterns (multi-match sub-phase tendencies on Schema 8 team_phases)

Read-only analytical research. No draft export or publication authority.
"""

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from zipfile import BadZipFile

from . import descriptive_analytics as da, win_model as wm
from .discover import sources
from .eligibility import (
    TOP_MEN_INTL,
    TOP_WOMEN_INTL,
    canonical_format,
    canonical_venue,
    display_format,
    international_tier,
    team_key,
)
from .situations import FORMATS, trace, windows
from .timing import india_today
from .wickets import NOT_OUT

PHASE_LABELS = {
    "powerplay": "opening window",
    "post_powerplay": "second window",
    "middle_late": "late middle overs",
    "death": "death overs",
    "new_ball_1": "opening new ball",
    "session_2": "middle session",
    "old_ball": "old ball",
    "new_ball_2": "second new ball",
}


def _score(deviation, leverage, rarity, stability):
    points = {
        "deviation": max(0, min(35, round(deviation))),
        "leverage": max(0, min(25, round(leverage))),
        "rarity": max(0, min(20, round(rarity))),
        "stability": max(0, min(20, round(stability))),
    }
    return points, sum(points.values())


def _over_actors(doc, innings_no, over_no):
    """Extract the bowler and main batter(s) for a 1-indexed over from verified JSON."""
    if not doc or innings_no < 1 or innings_no > len(doc.get("innings", [])):
        return None
    inn = doc["innings"][innings_no - 1]
    for idx, ov in enumerate(inn.get("overs", [])):
        if ov.get("over", idx) + 1 == over_no:
            bowlers = []
            bat_runs = Counter()
            for d in ov.get("deliveries", []):
                if d["bowler"] not in bowlers:
                    bowlers.append(d["bowler"])
                bat_runs[d["batter"]] += d["runs"]["batter"]
            top_bat = bat_runs.most_common(1)[0] if bat_runs else None
            return {
                "bowler": bowlers[0] if len(bowlers) == 1 else ", ".join(bowlers),
                "top_batter": top_bat[0] if top_bat and top_bat[1] > 0 else None,
                "top_batter_runs": top_bat[1] if top_bat else 0,
            }
    return None


def _dismissed_batters(innings):
    """A dismissal may involve the non-striker and need not credit the bowler."""
    return {
        wicket["player_out"]
        for over in innings.get("overs", [])
        for ball in over["deliveries"]
        for wicket in ball.get("wickets", [])
        if wicket["kind"] not in NOT_OUT
    }


def _innings_hero(doc, innings_no):
    """Return top batter's (name, runs, balls, not_out) in a 1-indexed innings."""
    if not doc or innings_no < 1 or innings_no > len(doc.get("innings", [])):
        return None
    inn = doc["innings"][innings_no - 1]
    runs = Counter()
    balls = Counter()
    outs = _dismissed_batters(inn)
    for ov in inn.get("overs", []):
        for d in ov.get("deliveries", []):
            bat = d["batter"]
            runs[bat] += d["runs"]["batter"]
            if "wides" not in d.get("extras", {}):
                balls[bat] += 1
    if not runs:
        return None
    name, total = runs.most_common(1)[0]
    return {"player": name, "runs": total, "balls": balls[name], "not_out": name not in outs}


def _scope_label(meta, model):
    base = display_format(meta["format"], meta["level"], meta["gender"])
    if meta["level"] == "international" and model.tier == "top":
        return f"top-tier {base}"
    return base


def detect_turning_point_wpa(db, meta, model, *, doc=None):
    """Find the single over that moved calibrated model win probability the most."""
    if not model or meta.get("has_conflict") or meta.get("result") != "win" or not meta.get("winner"):
        return []
    try:
        tr = model.trace_match(db, meta["match_id"])
    except ValueError:
        return []
    tp = tr.get("turning_point")
    if not tp:
        return []

    winner = tr["winner"]
    bat1 = tr["bat1"]
    winner_is_bat1 = winner == bat1

    def winner_wp(ov, key):
        p = ov[key]
        return p if winner_is_bat1 else 1.0 - p

    min_winner_wp = min(
        (min(winner_wp(o, "wp_bat1_before"), winner_wp(o, "wp_bat1_after")) for o in tr["overs"]),
        default=0.5,
    )
    min_ov = min(
        tr["overs"],
        key=lambda o: min(winner_wp(o, "wp_bat1_before"), winner_wp(o, "wp_bat1_after")),
    )

    abs_wpa = tp["abs_wpa"]
    comeback = min_winner_wp <= 0.15
    if abs_wpa < 0.18 and not (comeback and abs_wpa >= 0.12):
        return []

    pct = model.swing_percentile(abs_wpa)
    pct_val = pct if pct is not None else 50.0
    runner_up = tr["top_swings"][1] if len(tr["top_swings"]) > 1 else None
    actors = _over_actors(doc, tp["innings"], tp["over"]) if doc else None
    hero = _innings_hero(doc, tp["innings"]) if doc else None

    w_before = winner_wp(tp, "wp_bat1_before")
    w_after = winner_wp(tp, "wp_bat1_after")
    swing_pts = round(abs_wpa * 100, 1)
    favored = bat1 if tp["wpa_bat1"] > 0 else tr["bat2"]
    scope_text = _scope_label(meta, model)

    actor_clause = ""
    if actors and actors["bowler"]:
        actor_clause = f" (bowled by {actors['bowler']}"
        if actors["top_batter"] and tp["runs"] >= 10 and actors["top_batter_runs"] * 2 >= tp["runs"]:
            actor_clause += f"; {actors['top_batter']} hit {actors['top_batter_runs']}"
        actor_clause += ")"

    hero_clause = ""
    if hero and hero["runs"] >= 40 and hero["balls"] and tp["batting_team"] == winner:
        star = "*" if hero["not_out"] else ""
        sr = 100.0 * hero["runs"] / hero["balls"]
        if (model.quota == 20 and sr >= 150) or (model.quota == 50 and sr >= 110):
            verb = "powered"
        elif (model.quota == 20 and sr >= 120) or (model.quota == 50 and sr >= 85):
            verb = "led"
        else:
            verb = "anchored"
        hero_clause = f" {hero['player']} {verb} the chase with {hero['runs']}{star} off {hero['balls']} balls." if tp["innings"] == 2 else f" {hero['player']} {verb} the innings with {hero['runs']}{star} off {hero['balls']} balls."

    comeback_clause = ""
    if comeback and min_ov["over"] != tp["over"]:
        comeback_clause = (
            f" {winner} had dropped as low as {min_winner_wp * 100:.1f}% model win probability "
            f"after innings {min_ov['innings']} over {min_ov['over']}."
        )

    runner_clause = ""
    if runner_up:
        runner_clause = (
            f" Next largest swing: innings {runner_up['innings']} over {runner_up['over']} "
            f"({runner_up['abs_wpa'] * 100:.1f} points)."
        )

    # Craft a punchy chase-specific headline when a late over swings the chase (batting surge or bowling defence).
    if tp["innings"] == 2 and tp.get("need_after") is not None:
        need_before = tp["need_after"] + tp["runs"]
        balls_before = (model.quota - tp["over"] + 1) * 6
        if tp["runs"] >= 12 and favored == tp["batting_team"]:
            if actors and actors.get("top_batter") and actors["top_batter_runs"] * 2 >= tp["runs"]:
                headline = (
                    f"{need_before} needed off {balls_before}, then {actors['top_batter']} "
                    f"took {actors['top_batter_runs']} of {tp['runs']} in over {tp['over']}"
                )
            else:
                headline = (
                    f"{need_before} needed off {balls_before}, then {tp['batting_team']} "
                    f"took {tp['runs']} in over {tp['over']}"
                )
        elif favored == tp["bowling_team"] and actors and actors.get("bowler"):
            headline = (
                f"{need_before} needed off {balls_before}, then {actors['bowler']} "
                f"held {tp['batting_team']} to {tp['runs']}/{tp['wickets']} in over {tp['over']}"
            )
        else:
            headline = f"Innings {tp['innings']}, over {tp['over']} swung the match for {favored}"
    else:
        headline = f"Innings {tp['innings']}, over {tp['over']} swung the match for {favored}"

    possessive_winner = f"{winner}'" if winner.endswith("s") else f"{winner}'s"
    summary = (
        f"In over {tp['over']} of innings {tp['innings']}{actor_clause}, {tp['batting_team']} went "
        f"{tp['runs']}/{tp['wickets']} to reach {tp['score']}/{tp['fallen']}. "
        f"{possessive_winner} model win probability moved from {w_before * 100:.1f}% to {w_after * 100:.1f}% "
        f"(a {swing_pts:.1f}-point swing, {tp['rae']:+.1f} runs vs expected).{hero_clause}{comeback_clause}{runner_clause}"
    )
    why = (
        f"Larger single-over swing than {pct_val:.1f}% of {model.train_matches:,} earlier "
        f"{scope_text} matches (venue par {tr['venue_par']})."
    )

    deviation = min(35, abs_wpa * 85)
    leverage = min(25, 10 + (15 if comeback else 9 if min_winner_wp <= 0.30 else 4))
    rarity = min(20, round(20 * (pct_val / 100.0) ** 2))
    stability = min(20, round(min(1.0, model.train_matches / 200) * 16 + 4))
    points, total_score = _score(deviation, leverage, rarity, stability)

    return [
        {
            "topic": "turning_point_wpa",
            "match_id": meta["match_id"],
            "team": favored,
            "innings": tp["innings"],
            "headline": headline,
            "summary": summary,
            "why": why,
            "basis": f"Calibrated {scope_text} win model ({model.train_matches} earlier matches)",
            "points": points,
            "score": total_score,
            "calculation": {
                "turning_point": tp,
                "runner_up": runner_up,
                "actors": actors,
                "hero": hero,
                "winner": winner,
                "favored": favored,
                "min_winner_wp": round(min_winner_wp, 4),
                "min_winner_over": {"innings": min_ov["innings"], "over": min_ov["over"]},
                "swing_percentile": pct_val,
                "train_matches": model.train_matches,
                "venue_par": tr["venue_par"],
                "scope_label": scope_text,
            },
            "peers": [],
        }
    ]


def _historical_batting_rae_dist(db, canonical_fmt, gender, before_date, scope_rpb, min_balls, *, tier="all"):
    """Empirical distribution of simple batting runs-above-scope-par across earlier innings."""
    scope_sql = wm._scope_sql(canonical_fmt)
    tier_sql, tier_params = "", ()
    if tier == "top" and canonical_fmt in ("IT20", "ODI"):
        pool = sorted(TOP_WOMEN_INTL if gender == "female" else TOP_MEN_INTL)
        ph = ",".join("?" for _ in pool)
        tier_sql = f"AND m.team1 IN ({ph}) AND m.team2 IN ({ph})"
        tier_params = (*pool, *pool)
    params = (*wm._scope_params(canonical_fmt), gender, before_date, before_date, min_balls, *tier_params)
    vals = [
        runs - balls * scope_rpb
        for runs, balls in db.execute(
            f"""SELECT f.runs, f.balls
                FROM figures f JOIN matches m USING(match_id)
                WHERE {scope_sql} AND m.gender=? AND m.balls_per_over=6
                  AND m.date < ? AND m.date >= date(?, '-5 years')
                  AND f.batted=1 AND f.balls >= ?
                  {tier_sql}
                  AND NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)""",
            params,
        )
    ]
    return vals


def _historical_bowling_impact_dist(db, canonical_fmt, gender, before_date, scope_rpb, avg_wkt_val, min_balls, *, tier="all"):
    """Empirical distribution of bowling impact (econ saved + wicket value) across earlier spells."""
    scope_sql = wm._scope_sql(canonical_fmt)
    tier_sql, tier_params = "", ()
    if tier == "top" and canonical_fmt in ("IT20", "ODI"):
        pool = sorted(TOP_WOMEN_INTL if gender == "female" else TOP_MEN_INTL)
        ph = ",".join("?" for _ in pool)
        tier_sql = f"AND m.team1 IN ({ph}) AND m.team2 IN ({ph})"
        tier_params = (*pool, *pool)
    params = (*wm._scope_params(canonical_fmt), gender, before_date, before_date, min_balls, *tier_params)
    vals = [
        (legal * scope_rpb - conceded) + wickets * avg_wkt_val
        for legal, conceded, wickets in db.execute(
            f"""SELECT f.legal_balls, f.conceded, f.wickets
                FROM figures f JOIN matches m USING(match_id)
                WHERE {scope_sql} AND m.gender=? AND m.balls_per_over=6
                  AND m.date < ? AND m.date >= date(?, '-5 years')
                  AND f.legal_balls >= ?
                  {tier_sql}
                  AND NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)""",
            params,
        )
    ]
    return vals


def _competition_high_score(db, meta):
    """Compare with completed matches before this game, plus the game itself."""
    if not meta.get("competition") or meta.get("level") != "club" or not meta.get("match_id"):
        return None
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='match_dates'").fetchone():
        return None
    scores = db.execute(
        """SELECT f.runs,m.match_id,f.number,f.player_id,m.date
           FROM figures f JOIN matches m USING(match_id) JOIN match_dates d USING(match_id)
           WHERE m.competition=? AND m.level=? AND m.gender=?
             AND m.format=? AND m.balls_per_over=6 AND f.batted=1
             AND d.end_date>=m.date AND (d.end_date<? OR m.match_id=?)
             AND NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)
           ORDER BY m.date,m.match_id,f.number,f.player_id""",
        (meta["competition"], meta["level"], meta["gender"], meta["format"],meta["date"],meta["match_id"]),
    ).fetchall()
    matches = {s[1] for s in scores}
    if len(matches)<100 or meta["match_id"] not in matches:
        return None
    top = max(s[0] for s in scores)
    return top,len(matches),dict(first=scores[0][-1],last=scores[-1][-1],innings=len(scores),
        matches=sorted(matches),leaders=[f"{mid}/{n}/{pid}" for v,mid,n,pid,_ in scores if v==top])


def detect_impact_above_expected(db, meta, model, doc, *, dist_cache=None):
    """Compute delivery-exact Batter & Bowler Impact Above Expected, ranked historically."""
    if not model or not doc or meta.get("has_conflict"):
        return []
    info = doc["info"]
    limits = windows(doc)
    if info["match_type"] in FORMATS and not limits:
        return []
    if any(i.get("super_over") for i in doc["innings"]):
        return []

    is_t20 = model.quota == 20
    min_bat_balls = 15 if is_t20 else 30
    min_bat_rae = 18.0 if is_t20 else 25.0
    min_bowl_balls = 12 if is_t20 else 30
    min_bowl_impact = 22.0 if is_t20 else 30.0
    venue = canonical_venue(info.get("venue"))
    vpar = round(model.venue_par(venue), 1)
    people = info["registry"]["people"]

    scope_rpb = model.scope_par / (6.0 * model.quota)
    avg_wkt_val = model.wicket_run_value(model.quota // 2, 3, venue)
    cache = dist_cache if dist_cache is not None else {}
    scope_text = _scope_label(meta, model)

    scope = (model.canonical_format, model.gender, model.tier, meta["date"], scope_rpb)
    bat_key = ("bat", *scope, min_bat_balls)
    if bat_key not in cache:
        cache[bat_key] = _historical_batting_rae_dist(
            db, model.canonical_format, model.gender, meta["date"], scope_rpb, min_bat_balls, tier=model.tier
        )
    bat_hist = cache[bat_key]

    # Two games on the same date can have different venue-adjusted wicket values.
    bowl_key = ("bowl", *scope, min_bowl_balls, avg_wkt_val)
    if bowl_key not in cache:
        cache[bowl_key] = _historical_bowling_impact_dist(
            db, model.canonical_format, model.gender, meta["date"], scope_rpb, avg_wkt_val, min_bowl_balls, tier=model.tier
        )
    bowl_hist = cache[bowl_key]

    comp_record = _competition_high_score(db, meta)

    findings = []
    for num, inn in enumerate(doc["innings"], 1):
        if inn.get("forfeited") or inn.get("penalty_runs"):
            continue
        rows = trace(inn, limits)
        if not rows:
            continue
        team = inn["team"]
        opp = next(t for t in info["teams"] if t != team)
        expected = db.execute(
            "SELECT runs, wickets, legal_balls FROM innings WHERE match_id=? AND number=? AND team=?",
            (meta["match_id"], num, team),
        ).fetchone()
        if tuple(sum(r[k] for r in rows) for k in ("total", "lost", "valid")) != expected:
            continue

        dismissed = _dismissed_batters(inn)
        bat_stats = defaultdict(lambda: {"runs": 0, "balls": 0, "xruns": 0.0, "overs": set()})
        bowl_stats = defaultdict(lambda: {"runs": 0, "legal": 0, "xruns": 0.0, "wickets": 0, "wkt_val": 0.0, "overs": set()})

        for r in rows:
            ov = r["over"]
            w_before = r["fallen"]
            xrpb = model.expected_over_runs(ov, w_before, venue) / 6.0
            if r["faced"]:
                bs = bat_stats[r["batter"]]
                bs["runs"] += r["runs"]
                bs["balls"] += 1
                bs["xruns"] += xrpb
                bs["overs"].add(ov)

            bw = bowl_stats[r["bowler"]]
            bw["runs"] += r["total"]
            bw["overs"].add(ov)
            if r["valid"]:
                bw["legal"] += 1
                bw["xruns"] += xrpb
            if r["out"]:
                bw["wickets"] += 1
                bw["wkt_val"] += model.wicket_run_value(ov, w_before, venue)

        # Evaluate top batting impact
        for player, s in bat_stats.items():
            rae = s["runs"] - s["xruns"]
            if s["balls"] < min_bat_balls or rae < min_bat_rae or len(bat_hist) < 50:
                continue
            higher = sum(x >= rae for x in bat_hist)
            top_pct = max(0.1, round(100.0 * higher / len(bat_hist), 1))
            if top_pct > 10.0:
                continue
            won = meta.get("winner") == team
            not_out = "" if player in dismissed else "*"
            lo, hi = min(s["overs"]), max(s["overs"])
            is_record = bool(comp_record and s["runs"] == comp_record[0])
            if is_record:
                label = "joint highest" if len(comp_record[2]["leaders"])>1 else "highest"
                headline = (
                    f"{player} hit {s['runs']}{not_out} off {s['balls']}, the {label} recorded {meta['competition']} score by then"
                )
                summary = (
                    f"Against {opp}, {player} posted the {label} score in {comp_record[1]:,} recorded "
                    f"{meta['competition']} matches through {meta['date']}. "
                    f"An average {scope_text} batter facing those over and wicket states scores "
                    f"{s['xruns']:.1f} (venue par {vpar}). "
                    f"That puts {player} {rae:+.1f} runs above expectation "
                    f"(top {top_pct:.1f}% of {len(bat_hist):,} earlier innings)."
                )
                why = f"The model estimated {s['xruns']:.0f} runs from those {s['balls']} balls. {player} made {s['runs']}."
            else:
                headline = f"{player} made {s['runs']}{not_out} off {s['balls']} against {opp}"
                summary = (
                    f"In overs {lo}-{hi} against {opp} (venue par {vpar}), an average {scope_text} "
                    f"batter facing those states scores {s['xruns']:.1f} off {s['balls']} balls. "
                    f"{player} made {s['runs']}{not_out} — {rae:+.1f} runs above expectation."
                )
                why = (
                    f"Top {top_pct:.1f}% among {len(bat_hist):,} earlier {scope_text} "
                    f"innings of {min_bat_balls}+ balls."
                )
            deviation = min(35, rae * (0.95 if is_t20 else 0.65))
            leverage = 10 + (6 if won else 2) + (5 if num == 2 else 2)
            rarity = min(20, 20 if is_record else round(20 * (1.0 - top_pct / 100.0) ** 2))
            stability = min(20, round(min(1.0, s["balls"] / (min_bat_balls * 2.5)) * 12 + 8))
            points, total_score = _score(deviation, leverage, rarity, stability)
            findings.append(
                {
                    "topic": "impact_above_expected",
                    "role": "batting",
                    "is_record": is_record,
                    "match_id": meta["match_id"],
                    "team": team,
                    "player_id": people.get(player),
                    "player": player,
                    "innings": num,
                    "headline": headline,
                    "summary": summary,
                    "why": why,
                    "basis": f"Delivery-level expected-runs model ({len(bat_hist):,} historical innings)",
                    "points": points,
                    "score": total_score,
                    "calculation": {
                        "role": "batting",
                        "is_record": is_record,
                        "competition_matches": comp_record[1] if is_record else None,
                        "record_sample": comp_record[2] if is_record else None,
                        "player": player,
                        "player_id": people.get(player),
                        "team": team,
                        "opponent": opp,
                        "innings": num,
                        "runs": s["runs"],
                        "balls": s["balls"],
                        "not_out": player not in dismissed,
                        "expected_runs": round(s["xruns"], 1),
                        "rae": round(rae, 1),
                        "top_pct": top_pct,
                        "historical_sample": len(bat_hist),
                        "venue_par": vpar,
                        "team_won": won,
                    },
                    "peers": [],
                }
            )

        # Evaluate top bowling impact
        for bowler, s in bowl_stats.items():
            econ_saved = s["xruns"] - s["runs"]
            impact = econ_saved + s["wkt_val"]
            if s["legal"] < min_bowl_balls or impact < min_bowl_impact or len(bowl_hist) < 50:
                continue
            higher = sum(x >= impact for x in bowl_hist)
            top_pct = max(0.1, round(100.0 * higher / len(bowl_hist), 1))
            if top_pct > 10.0:
                continue
            won = meta.get("winner") == opp
            wkt_label = "wicket" if s["wickets"] == 1 else "wickets"
            headline = f"{team} scored {s['runs']} from {s['legal']} legal balls against {bowler}"
            wkt_clause = (
                f"That 1 bowler-credited wicket added +{s['wkt_val']:.1f} expected runs, for {impact:+.1f} total impact."
                if s["wickets"] == 1
                else f"Those {s['wickets']} bowler-credited wickets added +{s['wkt_val']:.1f} expected runs, for {impact:+.1f} total impact."
                if s["wickets"] > 1
                else f"With 0 wickets, that gave {impact:+.1f} total impact."
            )
            summary = (
                f"Across {s['legal']} legal balls against {team} (venue par {vpar}), {bowler} allowed "
                f"{s['runs']} team runs against {s['xruns']:.1f} expected ({econ_saved:+.1f} economy runs). "
                f"{wkt_clause}"
            )
            why = (
                f"Top {top_pct:.1f}% among {len(bowl_hist):,} earlier {scope_text} "
                f"spells of {min_bowl_balls}+ legal balls."
            )
            deviation = min(35, impact * (0.85 if is_t20 else 0.6))
            leverage = 10 + (6 if won else 2) + (5 if num == 2 else 2)
            rarity = min(20, round(20 * (1.0 - top_pct / 100.0) ** 2))
            stability = min(20, round(min(1.0, s["legal"] / (min_bowl_balls * 2)) * 12 + 8))
            points, total_score = _score(deviation, leverage, rarity, stability)
            findings.append(
                {
                    "topic": "impact_above_expected",
                    "role": "bowling",
                    "match_id": meta["match_id"],
                    "team": opp,
                    "player_id": people.get(bowler),
                    "player": bowler,
                    "innings": num,
                    "headline": headline,
                    "summary": summary,
                    "why": why,
                    "basis": f"Delivery-level expected-runs model ({len(bowl_hist):,} historical spells)",
                    "points": points,
                    "score": total_score,
                    "calculation": {
                        "role": "bowling",
                        "player": bowler,
                        "player_id": people.get(bowler),
                        "team": opp,
                        "opponent": team,
                        "innings": num,
                        "legal_balls": s["legal"],
                        "runs_allowed": s["runs"],
                        "expected_runs": round(s["xruns"], 1),
                        "econ_saved": round(econ_saved, 1),
                        "wickets": s["wickets"],
                        "wicket_value": round(s["wkt_val"], 1),
                        "impact": round(impact, 1),
                        "top_pct": top_pct,
                        "historical_sample": len(bowl_hist),
                        "venue_par": vpar,
                        "team_won": won,
                    },
                    "peers": [],
                }
            )
    findings.sort(key=lambda f: (-f["score"], f["headline"]))
    return findings


def detect_repeat_patterns(db, today, *, fixtures=(), min_games=6, lookback_days=240, max_games=15):
    """Detect recurring multi-match sub-phase tendencies from Schema 8 team_phases."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='team_phases'").fetchone():
        return []
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='match_context'").fetchone():
        return []

    since = (today - timedelta(days=lookback_days)).isoformat()
    baseline_since = (today - timedelta(days=3 * 365)).isoformat()
    cutoff = today.isoformat()

    # Determine target (scope, team) pairs: scheduled fixture sides if given, else active recent teams.
    target_teams = set()
    for row in fixtures:
        if row.get("kind") == "evergreen":
            continue
        cfmt = canonical_format(row.get("format"), row.get("level"))
        comp = row.get("competition") if row.get("level") == "club" else None
        for side in ("team", "opponent"):
            if row.get(side):
                tier = (
                    international_tier(row.get("gender"), row[side])
                    if row.get("level") == "international"
                    else "club"
                )
                target_teams.add((comp, row.get("level"), row.get("gender"), cfmt, tier, team_key(comp, row[side])))

    # Pull all completed sub-phase rows in the lookback window.
    rows = db.execute(
        """
        SELECT tp.match_id, m.date, m.competition, m.level, m.gender, m.format, mc.canonical_format,
               tp.phase, tp.start_over, tp.end_over, tp.team, tp.opponent,
               tp.runs, tp.wickets, tp.legal_balls, m.winner, m.result
        FROM team_phases tp
        JOIN matches m ON m.match_id=tp.match_id
        JOIN match_context mc ON mc.match_id=tp.match_id
        WHERE tp.complete=1 AND m.date >= ? AND m.date < ?
          AND mc.canonical_format IN ('T20', 'IT20', 'ODI', 'ODM')
          AND NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)
        ORDER BY m.date DESC, tp.match_id DESC
        """,
        (since, cutoff),
    ).fetchall()

    # Group recent games by (scope, phase, role, team_key).
    # For international top-tier sides, keep ONLY matches against top-tier opponents so baselines are fair.
    grouped = defaultdict(list)
    team_display = {}
    for mid, dt, comp, level, gender, raw_fmt, cfmt, phase, lo, hi, bat_team, bowl_team, runs, wkts, legal, winner, result in rows:
        scope_comp = comp if level == "club" and comp else None
        match_tier = international_tier(gender, bat_team, bowl_team) if level == "international" else "club"
        scope = (scope_comp, level, gender, cfmt, match_tier)
        for role, side in (("batting", bat_team), ("bowling", bowl_team)):
            # Do not compare a top-tier international side using associate-opponent matches.
            if level == "international" and international_tier(gender, side) == "top" and match_tier != "top":
                continue
            tk = team_key(scope_comp, side)
            if target_teams and (*scope, tk) not in target_teams:
                continue
            team_display[scope, tk] = side
            grouped[scope, phase, role, tk].append(
                {
                    "match_id": mid,
                    "date": dt,
                    "raw_format": raw_fmt,
                    "start_over": lo,
                    "end_over": hi,
                    "runs": runs,
                    "wickets": wkts,
                    "legal_balls": legal,
                    "rpo": 6.0 * runs / legal,
                    "won": int(result == "win" and winner == side),
                    "decided": int(result == "win"),
                }
            )

    # Cache competition/scope baselines over trailing 3 years (excluding the team being evaluated).
    baseline_cache = {}

    def scope_baseline(scope, phase, exclude_team_key):
        key = (scope, phase)
        if key not in baseline_cache:
            scope_comp, level, gender, cfmt, tier = scope
            if scope_comp:
                sql = "m.competition=? AND m.level=? AND m.gender=? AND mc.canonical_format=?"
                params = (scope_comp, level, gender, cfmt)
            else:
                sql = "m.level=? AND m.gender=? AND mc.canonical_format=?"
                params = (level, gender, cfmt)
                if tier == "top":
                    pool = sorted(TOP_WOMEN_INTL if gender == "female" else TOP_MEN_INTL)
                    ph = ",".join("?" for _ in pool)
                    sql += f" AND m.team1 IN ({ph}) AND m.team2 IN ({ph})"
                    params = (*params, *pool, *pool)
            baseline_cache[key] = db.execute(
                f"""SELECT tp.team, tp.opponent, tp.runs, tp.wickets, tp.legal_balls,
                           tp.match_id, tp.number, m.date
                    FROM team_phases tp
                    JOIN matches m ON m.match_id=tp.match_id
                    JOIN match_context mc ON mc.match_id=tp.match_id
                    WHERE tp.complete=1 AND tp.phase=? AND {sql}
                      AND m.date >= ? AND m.date < ?
                      AND NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)
                    ORDER BY m.date,tp.match_id,tp.number""",
                (phase, *params, baseline_since, cutoff),
            ).fetchall()
        scope_comp = scope[0]
        peers = [
            (r,w,b,mid,num,dt)
            for bt, bl, r, w, b,mid,num,dt in baseline_cache[key]
            if team_key(scope_comp, bt) != exclude_team_key and team_key(scope_comp, bl) != exclude_team_key
        ]
        peer_rows = [row[:3] for row in peers]
        if len(peer_rows) < 40:
            return None
        n = len(peer_rows)
        mean_runs = sum(r for r, _, _ in peer_rows) / n
        mean_rpo = sum(6.0 * r / b for r, _, b in peer_rows) / n
        mean_wkts = sum(w for _, w, _ in peer_rows) / n
        two_plus_rate = sum(w >= 2 for _, w, _ in peer_rows) / n
        return {
            "n": n,
            "peer_ids": [f"{mid}/{num}" for _,_,_,mid,num,_ in peers],
            "peer_dates": [peers[0][-1],peers[-1][-1]],
            "mean_runs": mean_runs,
            "mean_rpo": mean_rpo,
            "mean_wkts": mean_wkts,
            "two_plus_rate": two_plus_rate,
        }

    patterns = []
    for (scope, phase, role, tk), games in grouped.items():
        # Deduplicate by match_id and cap to trailing max_games.
        sample = []
        seen_mids = set()
        for g in games:
            if g["match_id"] not in seen_mids:
                seen_mids.add(g["match_id"])
                sample.append(g)
            if len(sample) >= max_games:
                break
        if len(sample) < min_games:
            continue

        base = scope_baseline(scope, phase, tk)
        if not base:
            continue

        scope_comp, level, gender, cfmt, tier = scope
        fmt_disp = display_format(sample[0]["raw_format"], level, gender)
        if scope_comp:
            scope_label = scope_comp
        elif tier == "top":
            scope_label = f"top-tier {fmt_disp}"
        else:
            scope_label = fmt_disp
        comp_display = scope_comp or (f"Top-tier {fmt_disp}" if tier == "top" else fmt_disp)
        team_name = team_display[scope, tk]
        lo, hi = sample[0]["start_over"], sample[0]["end_over"]
        phase_name = PHASE_LABELS.get(phase, phase)
        n = len(sample)
        latest_date = sample[0]["date"]
        first_date = sample[-1]["date"]
        is_t20 = cfmt in ("T20", "IT20")
        rpo_gate = 1.6 if is_t20 else 1.0

        # Check Pattern A: recurring 2+ wickets in powerplay / post-powerplay
        if phase in ("powerplay", "post_powerplay"):
            hits = [g for g in sample if g["wickets"] >= 2]
            hit_rate = len(hits) / n
            rate_gap = hit_rate - base["two_plus_rate"]
            if hit_rate >= 0.55 and rate_gap >= 0.25:
                decided_hits = [g for g in hits if g["decided"]]
                won_hits = sum(g["won"] for g in decided_hits)
                if role == "batting":
                    headline = f"{team_name} keep losing wickets in overs {lo}-{hi}"
                    verb = "lost 2+ wickets"
                    conseq = (
                        f" They lost {len(decided_hits) - won_hits} of the {len(decided_hits)} "
                        f"decided matches where that happened."
                        if decided_hits
                        else ""
                    )
                else:
                    headline = f"{team_name} repeatedly strike in overs {lo}-{hi}"
                    verb = "took 2+ wickets"
                    conseq = (
                        f" They won {won_hits} of the {len(decided_hits)} decided matches where they did."
                        if decided_hits
                        else ""
                    )
                summary = (
                    f"Across {n} recent {scope_label} matches ({first_date} to {latest_date}), "
                    f"{team_name} {verb} in the {phase_name} (overs {lo}-{hi}) {len(hits)} times "
                    f"({100 * hit_rate:.0f}%), compared with a {100 * base['two_plus_rate']:.0f}% "
                    f"rate across {base['n']:,} other innings.{conseq}"
                )
                why = (
                    f"{100 * rate_gap:+.0f} percentage points above the {scope_label} baseline "
                    f"across {n} completed {phase_name} stretches."
                )
                deviation = min(35, rate_gap * 85)
                leverage = min(25, 12 + (8 if phase == "post_powerplay" else 5) + (4 if decided_hits else 0))
                rarity = min(20, round(rate_gap * 42))
                stability = min(20, round(min(1.0, n / 10) * 14 + 6))
                points, total_score = _score(deviation, leverage, rarity, stability)
                patterns.append(
                    {
                        "topic": "repeat_pattern",
                        "pattern_type": "wicket_burst",
                        "role": role,
                        "phase": phase,
                        "team": team_name,
                        "competition": comp_display,
                        "gender": gender,
                        "format": "T20" if cfmt == "IT20" else cfmt,
                        "canonical_format": cfmt,
                        "level": level,
                        "date": latest_date,
                        "first_date": first_date,
                        "subject": f"pattern:{cfmt}:{gender}:{tier}:{tk}:{phase}:{role}:wkts",
                        "matches": [g["match_id"] for g in sample],
                        "headline": headline,
                        "summary": summary,
                        "why": why,
                        "basis": f"Multi-match sub-phase pattern ({n} games vs {base['n']:,} baseline innings)",
                        "points": points,
                        "score": total_score,
                        "calculation": {
                            "team": team_name,
                            "scope": scope_label,
                            "tier": tier,
                            "phase": phase,
                            "role": role,
                            "overs": f"{lo}-{hi}",
                            "games": n,
                            "hits": len(hits),
                            "hit_rate": round(hit_rate, 3),
                            "baseline_rate": round(base["two_plus_rate"], 3),
                            "baseline_n": base["n"],
                            "peer_ids": base["peer_ids"],
                            "peer_dates": base["peer_dates"],
                            "won_in_hits": won_hits,
                            "decided_in_hits": len(decided_hits),
                        },
                    }
                )

        # Check Pattern B: recurring scoring/conceding gap vs competition phase average
        team_mean_runs = sum(g["runs"] for g in sample) / n
        team_mean_rpo = sum(g["rpo"] for g in sample) / n
        rpo_diff = team_mean_rpo - base["mean_rpo"]
        if abs(rpo_diff) >= rpo_gate:
            above = rpo_diff > 0
            consistent = [g for g in sample if (g["runs"] > base["mean_runs"] if above else g["runs"] < base["mean_runs"])]
            cons_rate = len(consistent) / n
            if cons_rate < 0.72:
                continue
            decided_c = [g for g in consistent if g["decided"]]
            won_c = sum(g["won"] for g in decided_c)
            if role == "batting":
                headline = f"{team_name} averaged {round(team_mean_runs,1):g} runs in overs {lo}-{hi} across {n} matches"
                action = "averaged"
                conseq = (
                    f" They won {won_c} of {len(decided_c)} decided games when that held."
                    if decided_c
                    else ""
                )
            else:
                headline = f"{team_name} conceded {round(team_mean_runs,1):g} runs on average in overs {lo}-{hi} across {n} matches"
                action = "conceded an average of"
                conseq = (
                    f" They won {won_c} of {len(decided_c)} decided games when that held."
                    if decided_c
                    else ""
                )
            summary = (
                f"Across {n} recent {scope_label} matches ({first_date} to {latest_date}), "
                f"{team_name} {action} {team_mean_runs:.1f} runs in the {phase_name} (overs {lo}-{hi}) "
                f"versus {base['mean_runs']:.1f} across {base['n']:,} other innings "
                f"({'above' if above else 'below'} that average in {len(consistent)} of {n}).{conseq}"
            )
            why = (
                f"{rpo_diff:+.2f} runs per over vs {scope_label} baseline, repeated in "
                f"{len(consistent)} of {n} recent games."
            )
            deviation = min(35, abs(rpo_diff) * (12 if is_t20 else 18))
            leverage = min(25, 11 + (7 if phase in ("death", "post_powerplay") else 4) + (4 if decided_c else 0))
            rarity = min(20, round(cons_rate * 18))
            stability = min(20, round(min(1.0, n / 10) * 14 + 6))
            points, total_score = _score(deviation, leverage, rarity, stability)
            patterns.append(
                {
                    "topic": "repeat_pattern",
                    "pattern_type": "phase_scoring",
                    "role": role,
                    "phase": phase,
                    "team": team_name,
                    "competition": comp_display,
                    "gender": gender,
                    "format": "T20" if cfmt == "IT20" else cfmt,
                    "canonical_format": cfmt,
                    "level": level,
                    "date": latest_date,
                    "first_date": first_date,
                    "subject": f"pattern:{cfmt}:{gender}:{tier}:{tk}:{phase}:{role}:runs",
                    "matches": [g["match_id"] for g in sample],
                    "headline": headline,
                    "summary": summary,
                    "why": why,
                    "basis": f"Multi-match sub-phase pattern ({n} games vs {base['n']:,} baseline innings)",
                    "points": points,
                    "score": total_score,
                    "calculation": {
                        "team": team_name,
                        "scope": scope_label,
                        "tier": tier,
                        "phase": phase,
                        "role": role,
                        "overs": f"{lo}-{hi}",
                        "games": n,
                        "consistent": len(consistent),
                        "team_mean_runs": round(team_mean_runs, 1),
                        "baseline_mean_runs": round(base["mean_runs"], 1),
                        "rpo_diff": round(rpo_diff, 2),
                        "baseline_n": base["n"],
                        "peer_ids": base["peer_ids"],
                        "peer_dates": base["peer_dates"],
                        "won_in_consistent": won_c,
                        "decided_in_consistent": len(decided_c),
                    },
                }
            )

    patterns.sort(key=lambda p: (-p["score"], p["subject"]))
    # Do not let e.g. India's men displace India's women in the same window.
    best_by_team = []
    seen_tp = set()
    for pat in patterns:
        key = (pat["team"], pat["phase"], pat["gender"], pat["canonical_format"], pat["competition"])
        if key not in seen_tp:
            seen_tp.add(key)
            best_by_team.append(pat)
    return best_by_team


def detect_descriptive_insights(db, today, *, fixtures=()):
    """Surface fixture-relevant v0.7.1 descriptive insights (toss bias, knockouts, form cycles)."""
    if not fixtures:
        return []
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='match_context'"
    ).fetchone():
        return []

    results = []
    seen_toss = set()
    seen_ko = set()
    seen_form_scopes = set()
    cutoff_iso = today.isoformat()
    active_since = (today - timedelta(days=180)).isoformat()

    for row in fixtures:
        if row.get("kind") == "evergreen":
            continue
        level = row.get("level")
        fmt = row.get("format")
        gender = row.get("gender")
        comp = row.get("competition") if level == "club" else None
        if not level or not fmt or not gender:
            continue
        cfmt = canonical_format(fmt, level)
        scope_name = comp if comp else display_format(fmt, level, gender)

        # 1. Venue toss bias (limited-overs competitions/formats)
        toss_key = (cfmt, gender, comp)
        if cfmt in ("T20", "IT20", "ODI") and toss_key not in seen_toss:
            seen_toss.add(toss_key)
            try:
                t_res = da.toss_advantage(
                    db, cfmt, gender, competition=comp, before=today,
                    min_matches=40, min_venue_matches=20,
                )
            except ValueError:
                t_res = None
            if t_res and t_res["by_venue"]:
                best_v = max(t_res["by_venue"], key=lambda v: abs(v["chase_rate_vs_scope"]))
                delta = best_v["chase_rate_vs_scope"]
                if abs(delta) >= 0.08:
                    chase_bias = delta > 0
                    ov = t_res["overall"]
                    rate = best_v["chase_win_rate"] if chase_bias else best_v["bat_first_win_rate"]
                    base_rate = ov["chase_win_rate"] if chase_bias else ov["bat_first_win_rate"]
                    wins = round(rate * best_v["matches"])
                    latest_row = db.execute(
                        """SELECT max(m.date), min(m.date) FROM matches m
                           JOIN match_context mc USING(match_id)
                           WHERE mc.canonical_format=? AND m.gender=? AND mc.venue_key=?
                             AND (? IS NULL OR m.competition=?) AND m.date < ?""",
                        (cfmt, gender, best_v["venue"], comp, comp, cutoff_iso),
                    ).fetchone()
                    last_dt, first_dt = (latest_row[0], latest_row[1]) if latest_row and latest_row[0] else (cutoff_iso, cutoff_iso)
                    side_label = "Chasing" if chase_bias else "Batting first"
                    headline = f"{side_label} wins {rate * 100:.0f}% at {best_v['venue']} in {scope_name}"
                    summary = (
                        f"Across {best_v['matches']} decisive {scope_name} matches at {best_v['venue']}, "
                        f"{side_label.lower()} sides won {rate * 100:.1f}% ({wins}/{best_v['matches']}). "
                        f"That sits {abs(delta) * 100:.1f} points above the {scope_name} baseline of "
                        f"{base_rate * 100:.1f}% across {ov['matches']:,} matches."
                    )
                    why = (
                        f"Toss winners chose to field {best_v['chose_field_share'] * 100:.0f}% of the time "
                        f"at {best_v['venue']} (uncontested and revised games excluded)."
                    )
                    dev = min(35, abs(delta) * 180)
                    lev = 15
                    rar = min(20, round(abs(delta) * 110))
                    stab = min(20, round(min(1.0, best_v["matches"] / 50) * 15 + 5))
                    points, total_score = _score(dev, lev, rar, stab)
                    results.append(
                        {
                            "topic": "toss_bias",
                            "category": "Toss analysis",
                            "subject": f"toss:{cfmt}:{gender}:{comp or 'intl'}:{best_v['venue']}",
                            "team": row.get("team") or "",
                            "competition": scope_name,
                            "gender": gender,
                            "format": "T20" if cfmt == "IT20" else cfmt,
                            "level": level,
                            "date": last_dt,
                            "first_date": first_dt,
                            "matches": t_res["evidence_ids"],
                            "headline": headline,
                            "summary": summary,
                            "why": why,
                            "basis": f"Venue-matched toss outcomes ({best_v['matches']} decisive matches vs {ov['matches']:,} baseline)",
                            "points": points,
                            "score": total_score,
                            "calculation": {"venue": best_v, "overall": ov},
                        }
                    )

        # 2. Knockout vs group win-rate contrast for scheduled teams
        for side_key in ("team", "opponent"):
            team_name = row.get(side_key)
            if not team_name:
                continue
            ko_key = (cfmt, gender, comp, team_name)
            if ko_key in seen_ko:
                continue
            seen_ko.add(ko_key)
            try:
                k_res = da.knockout_performance(
                    db, canonical_fmt=cfmt, gender=gender, competition=comp,
                    team=team_name, before=today, min_ko_matches=5, min_group_matches=15,
                )
            except ValueError:
                k_res = None
            if k_res and k_res["eligible"] and k_res["knockout_minus_group_win_rate"] is not None:
                delta = k_res["knockout_minus_group_win_rate"]
                if abs(delta) >= 0.10:
                    ko, grp = k_res["knockout"], k_res["group"]
                    latest_row = db.execute(
                        """SELECT max(m.date), min(m.date) FROM matches m
                           JOIN match_context mc USING(match_id)
                           WHERE mc.canonical_format=? AND m.gender=?
                             AND (m.team1=? OR m.team2=?)
                             AND (? IS NULL OR m.competition=?) AND m.date < ?""",
                        (cfmt, gender, team_name, team_name, comp, comp, cutoff_iso),
                    ).fetchone()
                    last_dt, first_dt = (latest_row[0], latest_row[1]) if latest_row and latest_row[0] else (cutoff_iso, cutoff_iso)
                    verb = "lift" if delta > 0 else "drop"
                    headline = f"{team_name} {verb} their win rate in {scope_name} knockouts"
                    summary = (
                        f"In {scope_name} editions with recorded knockouts, {team_name} won "
                        f"{ko['wins']} of {ko['decisive_matches']} knockout games ({ko['win_rate'] * 100:.1f}%). "
                        f"Their group-stage win rate in those editions was "
                        f"{grp['win_rate'] * 100:.1f}% ({grp['wins']}/{grp['decisive_matches']})."
                    )
                    why = (
                        f"{delta * 100:+.1f} percentage-point knockout gap across "
                        f"{ko['decisive_matches']} knockout and {grp['decisive_matches']} group games."
                    )
                    dev = min(35, abs(delta) * 140)
                    lev = 18
                    rar = min(20, round(abs(delta) * 90))
                    stab = min(20, round(min(1.0, ko["decisive_matches"] / 15) * 14 + 6))
                    points, total_score = _score(dev, lev, rar, stab)
                    results.append(
                        {
                            "topic": "knockout_split",
                            "category": "Knockout analysis",
                            "subject": f"knockout:{cfmt}:{gender}:{comp or 'intl'}:{team_name}",
                            "team": team_name,
                            "competition": scope_name,
                            "gender": gender,
                            "format": "T20" if cfmt == "IT20" else cfmt,
                            "level": level,
                            "date": last_dt,
                            "first_date": first_dt,
                            "matches": k_res["evidence_ids"],
                            "headline": headline,
                            "summary": summary,
                            "why": why,
                            "basis": f"Edition-matched knockout vs group splits ({ko['decisive_matches']} KO / {grp['decisive_matches']} group)",
                            "points": points,
                            "score": total_score,
                            "calculation": k_res,
                        }
                    )

        # 3. Active rolling 10-innings form cycles for players on scheduled teams
        for side_key in ("team", "opponent"):
            team_name = row.get(side_key)
            if not team_name:
                continue
            f_key = (cfmt, gender, comp, team_name)
            if f_key in seen_form_scopes:
                continue
            seen_form_scopes.add(f_key)
            active_pids = [
                r[0]
                for r in db.execute(
                    """SELECT DISTINCT f2.player_id
                       FROM matches m2
                       JOIN figures f2 ON f2.match_id=m2.match_id
                       WHERE m2.date >= ? AND m2.date < ? AND f2.team=?""",
                    (active_since, cutoff_iso, team_name),
                )
            ]
            if not active_pids:
                continue
            ph_pids = ",".join("?" for _ in active_pids)
            cand_players = db.execute(
                f"""SELECT f.player_id, max(f.player), count(*) AS n, max(m.date) AS last_dt
                    FROM figures f
                    JOIN matches m USING(match_id)
                    JOIN match_context mc USING(match_id)
                    WHERE f.player_id IN ({ph_pids})
                      AND mc.canonical_format=? AND m.gender=?
                      AND (? IS NULL OR m.competition=?)
                      AND f.batted=1 AND (f.balls>0 OR f.outs>0 OR f.runs>0)
                      AND m.date < ?
                    GROUP BY f.player_id
                    HAVING n >= 25 AND last_dt >= ?
                    ORDER BY n DESC LIMIT 6""",
                (*active_pids, cfmt, gender, comp, comp, cutoff_iso, active_since),
            ).fetchall()
            gate = 13.0 if cfmt in ("ODI", "ODM", "Test", "MDM") else 8.5
            best_fc = None
            for pid, pname, _n, _last in cand_players:
                try:
                    fc = da.form_cycles(
                        db, pid, cfmt, gender=gender, competition=comp,
                        as_of=today, window=10, min_career_innings=25, role="batting",
                    )
                except ValueError:
                    continue
                lw = fc["latest_window"]
                delta = lw.get("delta_vs_prior_rpi")
                if delta is None or abs(delta) < gate:
                    continue
                if best_fc is None or abs(delta) > abs(best_fc[2]):
                    best_fc = (pid, pname, delta, fc)
            if best_fc:
                pid, pname, delta, fc = best_fc
                lw = fc["latest_window"]
                prior_n = lw["prior_self_innings"]
                peer_rpi = fc["peer_baseline"]["runs_per_innings"]
                headline = f"{pname} made {lw['runs']} runs in 10 {scope_name} innings"
                sr_part = f" (SR {lw['strike_rate']:.1f})" if lw.get("strike_rate") is not None else ""
                summary = (
                    f"Across their last 10 {scope_name} innings ({lw['start_date']} to {lw['end_date']}), "
                    f"{pname} averaged {lw['runs_per_innings']:.1f} runs per innings{sr_part}. "
                    f"Their prior baseline was {lw['prior_runs_per_innings']:.1f} runs per innings "
                    f"across {prior_n} earlier innings."
                )
                why = (
                    f"{delta:+.1f} runs per innings vs prior self-baseline "
                    f"({fc['career_innings']} career innings; peer baseline {peer_rpi})."
                )
                dev = min(35, abs(delta) * 2.1)
                lev = 14
                rar = min(20, round(abs(delta) * 1.2))
                stab = min(20, round(min(1.0, fc["career_innings"] / 50) * 14 + 6))
                points, total_score = _score(dev, lev, rar, stab)
                results.append(
                    {
                        "topic": "form_cycle",
                        "category": "Form analysis",
                        "subject": f"form:{cfmt}:{gender}:{comp or 'intl'}:{pid}",
                        "team": team_name,
                        "competition": scope_name,
                        "gender": gender,
                        "format": "T20" if cfmt == "IT20" else cfmt,
                        "level": level,
                        "date": lw["end_date"],
                        "first_date": lw["start_date"],
                        "matches": fc["evidence_ids"],
                        "headline": headline,
                        "summary": summary,
                        "why": why,
                        "basis": f"Rolling 10-innings form vs {prior_n} prior innings (Schema 9 completion cutoff)",
                        "points": points,
                        "score": total_score,
                        "calculation": {
                            "player": pname,
                            "player_id": pid,
                            "latest_window": lw,
                            "career_innings": fc["career_innings"],
                            "peer_baseline": fc["peer_baseline"],
                        },
                    }
                )

    results.sort(key=lambda r: (-r["score"], r["subject"]))
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    p.add_argument("--patterns", action="store_true", help="List top recent repeat patterns")
    p.add_argument("--as-of", type=date.fromisoformat, default=india_today())
    p.add_argument("--limit", type=int, default=8)
    args = p.parse_args()
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if args.patterns:
            rows = detect_repeat_patterns(db, args.as_of)[: args.limit]
            print(json.dumps(rows, indent=2))
            return
        p.error("Pass --patterns to inspect multi-match repeat patterns")


if __name__ == "__main__":
    main()
