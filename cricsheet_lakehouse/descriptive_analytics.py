"""Descriptive analytics for P2 roadmap gaps (rows 22, 24, 26, 27).

Covers:
- Row 22: Batting order reconstruction (including retired-hurt returns) separating
  opportunity (entry position, entry over, remaining balls, DNB) from performance.
- Row 24: Toss advantage & decision splits matched by canonical venue and format,
  excluding uncontested tosses and (by default) revised targets.
- Row 26: Knockout vs group-stage performance using an explicit verified stage map,
  restricting group-stage baselines strictly to editions with recorded knockouts.
- Row 27: Rolling form cycles comparing chronological W-innings windows against
  strictly prior self-baselines and format peer baselines.
"""

import argparse
import json
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import date
from pathlib import Path

from .benchmarks import CREDIT
from .eligibility import canonical_venue
from .timing import india_today
from .wickets import NOT_OUT

# Explicit verified stage classification for Row 26 (Knockout performance).
KNOCKOUT_STAGES = frozenset({
    "Final",
    "Semi Final",
    "Semi-Final",
    "Quarter Final",
    "Quarter-Final",
    "Eliminator",
    "Qualifier 1",
    "Qualifier 2",
    "Qualifier",
    "Challenger",
    "Play-off",
    "Knockout",
})

PLACEMENT_STAGES = frozenset({
    "3rd Place Play-Off",
    "4th Place Play-Off",
    "Shield 3rd Place Play-Off",
    "Trophy 3rd Place Play-Off",
    "5th Place Play-Off",
    "5th place playoff",
    "5th Place Play-Off Semi Final",
    "7th Place Play-Off",
    "7th place playoff",
    "9th Place Play-Off",
    "11th Place Play-Off",
    "13th Place Play-Off",
    "15th Place Play-Off",
})

GROUP_STAGES = frozenset({
    "Group Stage",
    "Super League",
    "Super Eight",
    "Super Sixes",
    "Super 10",
    "First Round",
    None,
})

LIMITED_FORMATS = frozenset({"T20", "IT20", "ODI", "ODM"})


_STAGE_TYPES = {
    label.lower() if label else label: category
    for category, labels in (
        ("knockout", KNOCKOUT_STAGES),
        ("placement", PLACEMENT_STAGES),
        ("group", GROUP_STAGES),
    )
    for label in labels
}


def classify_stage(stage):
    """Map a recorded match_context.stage label into knockout, group, placement, or other."""
    return _STAGE_TYPES.get(stage.lower() if stage else stage, "other")


def position_bucket(pos):
    """Group 1-indexed batting entry position into standard tactical roles."""
    if pos <= 2:
        return "opener"
    if pos <= 4:
        return "top_order"
    if pos <= 6:
        return "middle_order"
    return "lower_order"


# ---------------------------------------------------------------------------
# Row 22: Batting order (opportunity vs performance, including retirements)
# ---------------------------------------------------------------------------


def reconstruct_batting_order(doc):
    """Reconstruct 1-indexed entry positions per innings, preserving retired-hurt returns.

    Returns a list of innings dicts containing per-batter entry opportunity
    (position, entry_over, entry_score, entry_wickets_lost, balls_available_at_entry,
    retired_hurt, returned_after_retirement) alongside batting performance and DNB list.
    """
    info = doc.get("info", {})
    bpo = int(info.get("balls_per_over") or 6)
    sched_overs = info.get("overs")
    players_by_team = info.get("players") or {}
    out = []

    for num, inn in enumerate(doc.get("innings") or [], 1):
        if inn.get("super_over") or inn.get("forfeited"):
            continue
        overs = inn.get("overs") or []
        if not overs:
            continue
        team = inn["team"]
        target = inn.get("target") or {}
        eff_overs = target.get("overs") if target.get("overs") is not None else sched_overs
        quota_balls = (
            int(eff_overs) * bpo + round((float(eff_overs) - int(eff_overs)) * 10)
            if eff_overs is not None
            else None
        )

        score = int((inn.get("penalty_runs") or {}).get("pre") or 0)
        fallen = 0
        legal = 0
        order = []
        entries = {}
        active_retired_hurt = set()

        def register(name, over_no):
            if name not in entries:
                pos = len(order) + 1
                order.append(name)
                entries[name] = {
                    "player": name,
                    "position": pos,
                    "position_bucket": position_bucket(pos),
                    "entry_over": over_no,
                    "entry_legal_balls": legal,
                    "entry_score": score,
                    "entry_wickets_lost": fallen,
                    "balls_available_at_entry": max(0, quota_balls - legal) if quota_balls is not None else None,
                    "runs": 0,
                    "balls_faced": 0,
                    "fours": 0,
                    "sixes": 0,
                    "dismissed": False,
                    "dismissal_kind": None,
                    "retired_hurt": False,
                    "returned_after_retirement": False,
                }
            elif name in active_retired_hurt:
                # Batter resumed their innings after retiring hurt: keep original position!
                entries[name]["returned_after_retirement"] = True
                active_retired_hurt.remove(name)

        for idx, over in enumerate(overs):
            over_no = int(over.get("over", idx)) + 1
            for ball in over.get("deliveries") or []:
                ex = ball.get("extras") or {}
                is_legal = "wides" not in ex and "noballs" not in ex
                faced = "wides" not in ex
                striker = ball["batter"]
                non_striker = ball["non_striker"]
                register(striker, over_no)
                register(non_striker, over_no)

                b_runs = int(ball["runs"].get("batter", 0))
                t_runs = int(ball["runs"].get("total", 0))
                st = entries[striker]
                st["runs"] += b_runs
                if faced:
                    st["balls_faced"] += 1
                if b_runs == 4 and not ball["runs"].get("non_boundary"):
                    st["fours"] += 1
                elif b_runs == 6 and not ball["runs"].get("non_boundary"):
                    st["sixes"] += 1

                for w in ball.get("wickets") or []:
                    p_out = w.get("player_out")
                    kind = w.get("kind")
                    if p_out and p_out not in entries:
                        register(p_out, over_no)
                    if kind == "retired hurt":
                        if p_out in entries:
                            entries[p_out]["retired_hurt"] = True
                            active_retired_hurt.add(p_out)
                    elif kind not in NOT_OUT:
                        fallen += 1
                        if p_out in entries:
                            entries[p_out]["dismissed"] = True
                            entries[p_out]["dismissal_kind"] = kind

                score += t_runs
                if is_legal:
                    legal += 1

        squad = list(players_by_team.get(team) or [])
        dnb = [p for p in squad if p not in entries]
        out.append(
            {
                "innings": num,
                "team": team,
                "total_runs": score,
                "total_wickets": fallen,
                "total_legal_balls": legal,
                "batters": [entries[name] for name in order],
                "did_not_bat": dnb,
            }
        )
    return out


def batting_order_splits(docs, *, player=None, min_innings=3):
    """Aggregate batting opportunity vs performance by entry position across replayed docs."""
    by_pos = defaultdict(lambda: {
        "innings": 0, "dismissals": 0, "not_outs": 0, "retired_hurts": 0,
        "returned_after_retirement": 0, "runs": 0, "balls_faced": 0,
        "fours": 0, "sixes": 0, "entry_overs": [], "balls_available": [],
    })
    dnb_count = 0
    matches_listed = 0

    for doc in docs:
        for inn in reconstruct_batting_order(doc):
            if player is not None:
                if player in inn["did_not_bat"]:
                    dnb_count += 1
                    matches_listed += 1
                    continue
                matched = [b for b in inn["batters"] if b["player"] == player]
                if not matched:
                    continue
                matches_listed += 1
            else:
                matched = inn["batters"]

            for b in matched:
                g = by_pos[b["position"]]
                g["innings"] += 1
                g["dismissals"] += int(b["dismissed"])
                g["not_outs"] += int(not b["dismissed"])
                g["retired_hurts"] += int(b["retired_hurt"])
                g["returned_after_retirement"] += int(b["returned_after_retirement"])
                g["runs"] += b["runs"]
                g["balls_faced"] += b["balls_faced"]
                g["fours"] += b["fours"]
                g["sixes"] += b["sixes"]
                g["entry_overs"].append(b["entry_over"])
                if b["balls_available_at_entry"] is not None:
                    g["balls_available"].append(b["balls_available_at_entry"])

    positions = []
    for pos in sorted(by_pos):
        g = by_pos[pos]
        if g["innings"] < min_innings:
            continue
        inns = g["innings"]
        balls = g["balls_faced"]
        outs = g["dismissals"]
        b_runs = 4 * g["fours"] + 6 * g["sixes"]
        positions.append(
            {
                "position": pos,
                "position_bucket": position_bucket(pos),
                "opportunity": {
                    "innings": inns,
                    "not_outs": g["not_outs"],
                    "retired_hurts": g["retired_hurts"],
                    "returned_after_retirement": g["returned_after_retirement"],
                    "mean_entry_over": round(sum(g["entry_overs"]) / inns, 2),
                    "mean_balls_available": (
                        round(sum(g["balls_available"]) / len(g["balls_available"]), 1)
                        if g["balls_available"]
                        else None
                    ),
                    "mean_balls_faced": round(balls / inns, 1),
                },
                "performance": {
                    "runs": g["runs"],
                    "balls_faced": balls,
                    "dismissals": outs,
                    "runs_per_innings": round(g["runs"] / inns, 2),
                    "batting_average": round(g["runs"] / outs, 2) if outs else None,
                    "strike_rate": round(100.0 * g["runs"] / balls, 2) if balls else None,
                    "boundary_run_pct": round(100.0 * b_runs / g["runs"], 1) if g["runs"] else None,
                },
            }
        )
    return {
        "player": player,
        "matches_listed": matches_listed if player is not None else None,
        "did_not_bat": dnb_count if player is not None else None,
        "min_innings": min_innings,
        "positions": positions,
        "status": "research only",
    }


# ---------------------------------------------------------------------------
# Row 24: Toss advantage (matched by canonical venue & conditions)
# ---------------------------------------------------------------------------


def wilson95(wins, matches):
    """Two-sided Wilson score interval for a binomial proportion, in fractions."""
    if not 0 <= wins <= matches:
        raise ValueError("Invalid win count")
    if not matches:
        return None
    z = 1.959963984540054
    denominator = matches + z * z
    center = (wins + z * z / 2) / denominator
    margin = z * math.sqrt(wins * (matches - wins) / matches + z * z / 4) / denominator
    return [round(max(0, center - margin), 4), round(min(1, center + margin), 4)]


class InsufficientTossHistory(ValueError):
    """Too few decisive matches for the requested toss comparison."""


def toss_advantage(
    db,
    canonical_fmt,
    gender,
    *,
    competition=None,
    venue=None,
    start=None,
    before=None,
    min_matches=20,
    min_venue_matches=10,
    exclude_revised=True,
    explorer_scope=None,
    year=None,
):
    """Analyze toss outcomes by venue.

    By default, limited-overs matches require a verified full quota and a
    target one above the first innings. Missing targets also fail this check.
    """
    where = [
        "mc.canonical_format=?",
        "m.gender=?",
        "mc.toss_winner IS NOT NULL",
        "mc.toss_decision IN ('bat', 'field')",
        "COALESCE(mc.toss_uncontested, 0)=0",
        "NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)",
    ]
    params = [canonical_fmt, gender]
    if explorer_scope:
        where.extend(["m.level=?", "m.format=?", "m.balls_per_over=?"])
        params.extend(explorer_scope)
    if year is not None:
        where.append("m.year=?")
        params.append(year)
    if competition is not None:
        where.append("m.competition=?")
        params.append(competition)
    if venue is not None:
        where.append("mc.venue_key=?")
        params.append(canonical_venue(venue))
    if start is not None:
        where.append("m.date>=?")
        params.append(start.isoformat() if isinstance(start, date) else str(start))
    if before is not None:
        where.append("m.date<?")
        params.append(before.isoformat() if isinstance(before, date) else str(before))
    if exclude_revised and canonical_fmt in LIMITED_FORMATS:
        where.append(
            """EXISTS (SELECT 1 FROM chase_targets ct
                       WHERE ct.match_id=m.match_id AND ct.method IS NULL
                         AND ct.scheduled=? AND ct.target_overs=ct.scheduled
                         AND ct.target_runs=i1.runs+1)"""
        )
        params.append(20 if canonical_fmt in ("IT20", "T20") else 50)

    rows = db.execute(
        f"""
        SELECT m.match_id, mc.venue_key, mc.toss_winner, mc.toss_decision,
               m.winner, m.result, i1.team
        FROM match_context mc
        JOIN matches m USING(match_id)
        LEFT JOIN innings i1 ON i1.match_id=m.match_id AND i1.number=1
        WHERE {' AND '.join(where)}
        """,
        params,
    ).fetchall()

    excluded_non_results = 0
    decisive = []
    for mid, vkey, tw, dec, winner, res, bat1 in rows:
        if res != "win" or not winner or not bat1:
            excluded_non_results += 1
            continue
        decisive.append((mid, vkey or "Unknown", tw, dec, winner, bat1))

    if len(decisive) < min_matches:
        raise InsufficientTossHistory(
            f"Only {len(decisive)} decisive contested-toss matches found; require at least {min_matches}"
        )

    def summarize(group):
        n = len(group)
        tw_wins = sum(1 for _, _, tw, _, w, _ in group if tw == w)
        bat_rows = [r for r in group if r[3] == "bat"]
        fld_rows = [r for r in group if r[3] == "field"]
        bat_wins = sum(1 for _, _, tw, _, w, _ in bat_rows if tw == w)
        fld_wins = sum(1 for _, _, tw, _, w, _ in fld_rows if tw == w)
        bat1_wins = sum(1 for _, _, _, _, w, b1 in group if w == b1)
        chase_wins = n - bat1_wins
        return {
            "matches": n,
            "toss_winner_wins": tw_wins,
            "toss_win_rate": round(tw_wins / n, 4),
            "toss_win_rate_ci95": wilson95(tw_wins, n),
            "chose_bat_win_rate_ci95": wilson95(bat_wins, len(bat_rows)),
            "chose_field_win_rate_ci95": wilson95(fld_wins, len(fld_rows)),
            "chase_win_rate_ci95": wilson95(chase_wins, n),
            "chose_bat_matches": len(bat_rows),
            "chose_bat_wins": bat_wins,
            "chose_bat_win_rate": round(bat_wins / len(bat_rows), 4) if bat_rows else None,
            "chose_field_matches": len(fld_rows),
            "chose_field_wins": fld_wins,
            "chose_field_win_rate": round(fld_wins / len(fld_rows), 4) if fld_rows else None,
            "chose_field_share": round(len(fld_rows) / n, 4),
            "bat_first_win_rate": round(bat1_wins / n, 4),
            "chase_win_rate": round(chase_wins / n, 4),
        }

    overall = summarize(decisive)
    by_v = defaultdict(list)
    for r in decisive:
        by_v[r[1]].append(r)

    venues = []
    for vkey, group in sorted(by_v.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if len(group) < min_venue_matches:
            continue
        s = summarize(group)
        s["venue"] = vkey
        s["chase_rate_vs_scope"] = round(s["chase_win_rate"] - overall["chase_win_rate"], 4)
        s["toss_win_vs_scope"] = round(s["toss_win_rate"] - overall["toss_win_rate"], 4)
        venues.append(s)

    return {
        "scope": {
            "canonical_format": canonical_fmt,
            "gender": gender,
            "competition": competition,
            "venue": canonical_venue(venue) if venue else None,
            "start": str(start) if start else None,
            "before": str(before) if before else None,
            "exclude_revised": exclude_revised,
        },
        "excluded_non_results": excluded_non_results,
        "overall": overall,
        "by_venue": venues,
        "evidence_ids": [r[0] for r in decisive],
        "status": "research only",
        "limits": "Descriptive historical outcomes excluding uncontested tosses and non-results; team strength and pitch/dew conditions vary.",
    }


# ---------------------------------------------------------------------------
# Row 26: Knockout vs group-stage performance (verified stage map)
# ---------------------------------------------------------------------------


def knockout_performance(
    db,
    *,
    canonical_fmt,
    gender,
    competition=None,
    player_id=None,
    team=None,
    start=None,
    before=None,
    min_ko_matches=5,
    min_group_matches=10,
    explorer_scope=None,
    year=None,
    opponent=None,
):
    """Compare knockout vs group-stage outcomes strictly inside editions with recorded knockouts."""
    if not player_id and not team:
        raise ValueError("Supply player_id or team for knockout performance analysis")
    ko_ph = ",".join("?" for _ in KNOCKOUT_STAGES)
    ko_list = sorted(KNOCKOUT_STAGES)
    edition_scope = ""
    if explorer_scope:
        edition_scope = "AND m.level=? AND m.format=? AND m.balls_per_over=?"
        ko_list.extend(explorer_scope)
    where = [
        "mc.canonical_format=?",
        "m.gender=?",
        "NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)",
    ]
    params = [canonical_fmt, gender]
    if explorer_scope:
        where.extend(["m.level=?", "m.format=?", "m.balls_per_over=?"])
        params.extend(explorer_scope)
    if year is not None:
        where.append("m.year=?")
        params.append(year)
    if opponent:
        if not team or team == opponent or player_id:
            raise ValueError("Choose two distinct teams")
        where.append("(m.team1=? OR m.team2=?)")
        params.extend([opponent, opponent])
    if competition is not None:
        where.append("m.competition=?")
        params.append(competition)
    if start is not None:
        where.append("m.date>=?")
        params.append(start.isoformat() if isinstance(start, date) else str(start))
    if before is not None:
        where.append("m.date<?")
        params.append(before.isoformat() if isinstance(before, date) else str(before))

    # Only include group/league matches from (competition, season, canonical_format, gender)
    # editions that actually have at least one recorded knockout match.
    edition_cte = f"""
        WITH ko_editions AS (
            SELECT DISTINCT m.competition, m.season, mc.canonical_format, m.gender
            FROM matches m JOIN match_context mc USING(match_id)
            WHERE m.competition IS NOT NULL AND mc.stage COLLATE NOCASE IN ({ko_ph})
              {edition_scope}
        )
    """

    if player_id is not None:
        rows = db.execute(
            f"""
            {edition_cte}
            SELECT m.match_id, m.date, m.competition, m.season, mc.stage,
                   sum(f.batted), sum(f.runs), sum(f.balls), sum(f.outs),
                   sum(f.legal_balls), sum(f.conceded), sum(f.wickets)
            FROM figures f
            JOIN matches m USING(match_id)
            JOIN match_context mc USING(match_id)
            JOIN ko_editions ke
              ON ke.competition=m.competition AND ke.season=m.season
             AND ke.canonical_format=mc.canonical_format AND ke.gender=m.gender
            WHERE f.player_id=? AND {' AND '.join(where)}
            GROUP BY m.match_id
            ORDER BY m.date, m.match_id
            """,
            (*ko_list, player_id, *params),
        ).fetchall()

        buckets = {"knockout": [], "group": [], "placement": [], "other": []}
        for r in rows:
            buckets[classify_stage(r[4])].append(r)

        def agg_player(items):
            m_n = len(items)
            b_inns = sum(r[5] for r in items)
            runs = sum(r[6] for r in items)
            balls = sum(r[7] for r in items)
            outs = sum(r[8] for r in items)
            legal = sum(r[9] for r in items)
            conc = sum(r[10] for r in items)
            wkts = sum(r[11] for r in items)
            return {
                "matches": m_n,
                "batting_innings": b_inns,
                "runs": runs,
                "balls_faced": balls,
                "outs": outs,
                "batting_average": round(runs / outs, 2) if outs else None,
                "strike_rate": round(100.0 * runs / balls, 2) if balls else None,
                "legal_balls": legal,
                "conceded": conc,
                "wickets": wkts,
                "economy": round(6.0 * conc / legal, 2) if legal else None,
                "bowling_average": round(conc / wkts, 2) if wkts else None,
            }

        ko_stats = agg_player(buckets["knockout"])
        grp_stats = agg_player(buckets["group"])
        eligible = ko_stats["matches"] >= min_ko_matches and grp_stats["matches"] >= min_group_matches
        deltas = {}
        if eligible:
            if ko_stats["batting_innings"] >= min_ko_matches and grp_stats["batting_innings"] >= min_group_matches:
                for metric in ("batting_average", "strike_rate"):
                    if ko_stats[metric] is not None and grp_stats[metric] is not None:
                        deltas[metric] = round(ko_stats[metric] - grp_stats[metric], 2)
            if ko_stats["legal_balls"] >= 30 and grp_stats["legal_balls"] >= 60:
                for metric in ("economy", "bowling_average"):
                    if ko_stats[metric] is not None and grp_stats[metric] is not None:
                        deltas[metric] = round(ko_stats[metric] - grp_stats[metric], 2)
        return {
            "subject_type": "player",
            "player_id": player_id,
            "scope": {"canonical_format": canonical_fmt, "gender": gender, "competition": competition},
            "thresholds": {"min_ko_matches": min_ko_matches, "min_group_matches": min_group_matches},
            "eligible": eligible,
            "knockout": ko_stats,
            "group": grp_stats,
            "excluded_stage_counts": {"placement": len(buckets["placement"]), "other": len(buckets["other"])},
            "knockout_minus_group": deltas,
            "status": "research only",
        }

    # Team knockout vs group comparison
    rows = db.execute(
        f"""
        {edition_cte}
        SELECT m.match_id, m.date, m.competition, m.season, mc.stage, m.winner, m.result
        FROM matches m
        JOIN match_context mc USING(match_id)
        JOIN ko_editions ke
          ON ke.competition=m.competition AND ke.season=m.season
         AND ke.canonical_format=mc.canonical_format AND ke.gender=m.gender
        WHERE (m.team1=? OR m.team2=?) AND {' AND '.join(where)}
        ORDER BY m.date, m.match_id
        """,
        (*ko_list, team, team, *params),
    ).fetchall()

    buckets = {"knockout": [], "group": [], "placement": [], "other": []}
    for r in rows:
        buckets[classify_stage(r[4])].append(r)

    def agg_team(items):
        dec = [r for r in items if r[6] == "win" and r[5]]
        wins = sum(1 for r in dec if r[5] == team)
        return {
            "matches": len(items),
            "decisive_matches": len(dec),
            "wins": wins,
            "win_rate": round(wins / len(dec), 4) if dec else None,
            "win_rate_ci95": wilson95(wins, len(dec)),
        }

    ko_stats = agg_team(buckets["knockout"])
    grp_stats = agg_team(buckets["group"])
    eligible = ko_stats["decisive_matches"] >= min_ko_matches and grp_stats["decisive_matches"] >= min_group_matches
    delta = (
        round(ko_stats["win_rate"] - grp_stats["win_rate"], 4)
        if (eligible and ko_stats["win_rate"] is not None and grp_stats["win_rate"] is not None)
        else None
    )
    return {
        "subject_type": "team",
        "team": team,
        "scope": {"canonical_format": canonical_fmt, "gender": gender, "competition": competition},
        "thresholds": {"min_ko_matches": min_ko_matches, "min_group_matches": min_group_matches},
        "eligible": eligible,
        "knockout": ko_stats,
        "group": grp_stats,
        "excluded_stage_counts": {"placement": len(buckets["placement"]), "other": len(buckets["other"])},
        "knockout_minus_group_win_rate": delta,
        "evidence_ids": [r[0] for stage in ("group","knockout") for r in buckets[stage]
                         if r[6]=="win" and r[5]],
        "status": "research only",
    }


# ---------------------------------------------------------------------------
# Row 27: Form cycles (rolling W-innings windows vs prior self & peer baselines)
# ---------------------------------------------------------------------------


class InsufficientFormHistory(ValueError):
    """The selected scope has too few qualifying innings for a comparison."""


def form_cycles(
    db,
    player_id,
    canonical_fmt,
    *,
    gender=None,
    competition=None,
    as_of=None,
    window=10,
    min_career_innings=25,
    role="batting",
    explorer_scope=None,
):
    """Compare rolling windows to prior innings and report a separate full-period benchmark."""
    if window < 3:
        raise ValueError("Use a rolling window of at least 3 innings")
    if min_career_innings < window * 2:
        raise ValueError("min_career_innings must be at least 2 * window")
    if role not in ("batting", "bowling"):
        raise ValueError("Choose batting or bowling role")

    cutoff = (as_of or india_today()).isoformat() if isinstance(as_of or india_today(), date) else str(as_of)
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='match_dates'").fetchone() or (
        db.execute("SELECT 1 FROM matches LEFT JOIN match_dates USING(match_id) WHERE end_date IS NULL LIMIT 1").fetchone()
    ):
        raise ValueError("Missing match end dates. Refresh the catalog with python -m cricsheet_lakehouse.catalog")
    where = [
        "mc.canonical_format=?",
        "md.end_date<?",
        "NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)",
    ]
    params = [canonical_fmt, cutoff]
    if explorer_scope:
        where.extend(["m.level=?", "m.format=?", "m.balls_per_over=?"])
        params.extend(explorer_scope)
    if gender is not None:
        where.append("m.gender=?")
        params.append(gender)
    if competition is not None:
        where.append("m.competition=?")
        params.append(competition)

    if role == "batting":
        rows = db.execute(
            f"""
            SELECT m.match_id, m.date, f.number, f.runs, f.balls, f.outs, m.gender, md.end_date
            FROM figures f
            JOIN matches m USING(match_id)
            JOIN match_dates md USING(match_id)
            JOIN match_context mc USING(match_id)
            WHERE f.player_id=? AND f.batted=1 AND (f.balls>0 OR f.outs>0 OR f.runs>0)
              AND {' AND '.join(where)}
            ORDER BY m.date, m.match_id, f.number
            """,
            (player_id, *params),
        ).fetchall()
    else:
        rows = db.execute(
            f"""
            SELECT m.match_id, m.date, f.number, f.conceded, f.legal_balls, f.wickets, m.gender, md.end_date
            FROM figures f
            JOIN matches m USING(match_id)
            JOIN match_dates md USING(match_id)
            JOIN match_context mc USING(match_id)
            WHERE f.player_id=? AND f.legal_balls>0
              AND {' AND '.join(where)}
            ORDER BY m.date, m.match_id, f.number
            """,
            (player_id, *params),
        ).fetchall()

    if len(rows) < min_career_innings:
        raise InsufficientFormHistory(
            f"Only {len(rows)} qualifying {role} innings found; require at least {min_career_innings}"
        )

    eff_gender = gender or rows[0][6]
    first_date, last_date = rows[0][1], max(r[7] for r in rows)
    peer_where = [
        "mc.canonical_format=?",
        "m.gender=?",
        "m.date>=?",
        "md.end_date<=?",
        "NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)",
    ]
    peer_params = [canonical_fmt, eff_gender, first_date, last_date]
    if explorer_scope:
        peer_where.extend(["m.level=?", "m.format=?", "m.balls_per_over=?"])
        peer_params.extend(explorer_scope)
    if competition is not None:
        peer_where.append("m.competition=?")
        peer_params.append(competition)

    if role == "batting":
        measures = "sum(f.runs), sum(f.balls), sum(f.outs)"
        peer_where.append("f.batted=1 AND (f.balls>0 OR f.outs>0 OR f.runs>0)")
    else:
        measures = "sum(f.conceded), sum(f.legal_balls), sum(f.wickets)"
        peer_where.append("f.legal_balls>0")

    # Aggregate once. Keep the player in the historical full-span summary only.
    daily = db.execute(
        f"""
        SELECT md.end_date, f.player_id=? AS is_self, count(*), {measures}
        FROM figures f JOIN matches m USING(match_id) JOIN match_context mc USING(match_id)
        JOIN match_dates md USING(match_id)
        WHERE {' AND '.join(peer_where)}
        GROUP BY md.end_date, is_self ORDER BY md.end_date
        """,
        (player_id, *peer_params),
    ).fetchall()

    def peer_rates(n, runs, balls, dismissals):
        if role == "batting":
            return {
                "innings": n,
                "runs_per_innings": round(runs / n, 2) if n else None,
                "batting_average": round(runs / dismissals, 2) if dismissals else None,
                "strike_rate": round(100.0 * runs / balls, 2) if balls else None,
            }
        return {
            "innings": n,
            "economy": round(6.0 * runs / balls, 2) if balls else None,
            "wickets_per_innings": round(dismissals / n, 2) if n else None,
            "bowling_average": round(runs / dismissals, 2) if dismissals else None,
        }

    peer_baseline = peer_rates(*(sum(day[i] for day in daily) for i in range(2, 6)))
    peer_days = iter(day for day in daily if not day[1])
    day = next(peer_days, None)
    totals = [0, 0, 0, 0]
    metric = "runs_per_innings" if role == "batting" else "economy"

    def summarize_slice(sl):
        n = len(sl)
        a = sum(r[3] for r in sl)
        b = sum(r[4] for r in sl)
        c = sum(r[5] for r in sl)
        if role == "batting":
            return {
                "start_date": sl[0][1],
                "end_date": max(r[7] for r in sl),
                "innings": n,
                "runs": a,
                "balls": b,
                "outs": c,
                "runs_per_innings": round(a / n, 2),
                "batting_average": round(a / c, 2) if c else None,
                "strike_rate": round(100.0 * a / b, 2) if b else None,
            }
        return {
            "start_date": sl[0][1],
            "end_date": max(r[7] for r in sl),
            "innings": n,
            "conceded": a,
            "legal_balls": b,
            "wickets": c,
            "economy": round(6.0 * a / b, 2) if b else None,
            "wickets_per_innings": round(c / n, 2),
            "bowling_average": round(a / c, 2) if c else None,
        }

    series = []
    for end_idx in range(window, len(rows) + 1):
        sl = rows[end_idx - window : end_idx]
        w_stat = summarize_slice(sl)
        # Window starts are chronological. Exclude the entire opening date.
        while day is not None and day[0] < w_stat["start_date"]:
            for i, value in enumerate(day[2:]):
                totals[i] += value
            day = next(peer_days, None)
        peers = peer_rates(*totals)
        w_stat["prior_peer_baseline"] = {
            "start_date": first_date,
            "before": w_stat["start_date"],
            "includes_player": False,
            **peers,
        }
        w_stat["delta_vs_prior_peers"] = (
            round(w_stat[metric] - peers[metric], 2) if peers[metric] is not None else None
        )
        prior = [r for r in rows[: end_idx - window] if r[7] < w_stat["start_date"]]
        w_stat["prior_self_innings"] = len(prior)
        if len(prior) >= window:
            p_stat = summarize_slice(prior)
            if role == "batting":
                w_stat["prior_runs_per_innings"] = p_stat["runs_per_innings"]
                w_stat["delta_vs_prior_rpi"] = round(
                    w_stat["runs_per_innings"] - p_stat["runs_per_innings"], 2
                )
            else:
                w_stat["prior_economy"] = p_stat["economy"]
                w_stat["delta_vs_prior_econ"] = (
                    round(w_stat["economy"] - p_stat["economy"], 2)
                    if (w_stat["economy"] is not None and p_stat["economy"] is not None)
                    else None
                )
        series.append(w_stat)

    if role == "batting":
        peak = max(series, key=lambda w: (w["runs_per_innings"], w["strike_rate"] or 0.0))
        trough = min(series, key=lambda w: (w["runs_per_innings"], w["strike_rate"] or 0.0))
    else:
        peak = max(series, key=lambda w: (w["wickets_per_innings"], -(w["economy"] or 99.0)))
        trough = min(series, key=lambda w: (w["wickets_per_innings"], -(w["economy"] or 0.0)))

    return {
        "player_id": player_id,
        "role": role,
        "scope": {
            "canonical_format": canonical_fmt,
            "gender": eff_gender,
            "competition": competition,
            "as_of": cutoff,
            "window": window,
        },
        "career_innings": len(rows),
        "evidence_ids": list(dict.fromkeys(r[0] for r in rows)),
        "career_summary": summarize_slice(rows),
        "peer_baseline": {
            "period": "full_selected_span",
            "start_date": first_date,
            "end_date": last_date,
            "includes_player": True,
            **peer_baseline,
        },
        "latest_window": series[-1],
        "peak_window": peak,
        "trough_window": trough,
        "windows_evaluated": len(series),
        "series": series,
        "status": "research only",
        "limits": "Prior comparisons use matches whose last recorded day precedes the window start. Peer deltas compare runs per innings or economy. The full-span baseline includes the player and later results.",
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--catalog", type=Path, default=Path("data/analytics.sqlite"))
    sub = p.add_subparsers(dest="cmd", required=True)

    pt = sub.add_parser("toss")
    pt.add_argument("format")
    pt.add_argument("gender", choices=("male", "female"))
    pt.add_argument("--competition")
    pt.add_argument("--venue")
    pt.add_argument("--min-matches", type=int, default=20)
    pt.add_argument("--min-venue-matches", type=int, default=10)

    pk = sub.add_parser("knockout")
    pk.add_argument("format")
    pk.add_argument("gender", choices=("male", "female"))
    pk.add_argument("--competition")
    pk.add_argument("--player-id")
    pk.add_argument("--team")
    pk.add_argument("--min-ko", type=int, default=5)
    pk.add_argument("--min-group", type=int, default=10)

    pf = sub.add_parser("form")
    pf.add_argument("player_id")
    pf.add_argument("format")
    pf.add_argument("--gender", choices=("male", "female"))
    pf.add_argument("--competition")
    pf.add_argument("--as-of", type=date.fromisoformat, metavar="YYYY-MM-DD",
                    help="Include only matches ending before this date (default today in India)")
    pf.add_argument("--role", choices=("batting", "bowling"), default="batting")
    pf.add_argument("--window", type=int, default=10)
    pf.add_argument("--min-innings", type=int, default=25)

    args = p.parse_args(argv)
    with closing(sqlite3.connect(args.catalog.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if args.cmd == "toss":
            res = toss_advantage(
                db, args.format, args.gender, competition=args.competition,
                venue=args.venue, min_matches=args.min_matches,
                min_venue_matches=args.min_venue_matches,
            )
        elif args.cmd == "knockout":
            res = knockout_performance(
                db, canonical_fmt=args.format, gender=args.gender,
                competition=args.competition, player_id=args.player_id,
                team=args.team, min_ko_matches=args.min_ko,
                min_group_matches=args.min_group,
            )
        else:
            res = form_cycles(
                db, args.player_id, args.format, gender=args.gender,
                competition=args.competition, role=args.role, as_of=args.as_of,
                window=args.window, min_career_innings=args.min_innings,
            )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
