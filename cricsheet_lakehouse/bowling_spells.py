"""Tactical bowling spell segmentation and state-matched pressure analysis.

Replays verified Cricsheet deliveries to compute bowler-credited wickets,
bowler-charged runs (batter runs + wides + noballs, excluding byes/legbyes),
legal deliveries, discrete spell breaks/returns, and match state at spell entry
(required run rate and wickets in hand). Handles standard, shortened/DLS,
interrupted, and mid-over-injury innings with explicit scope flags.
"""

import argparse
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from zipfile import BadZipFile

from .benchmarks import CREDIT
from .discover import sources
from .wickets import NOT_OUT

STANDARD_QUOTA = {"T20": 20, "IT20": 20, "ODI": 50, "ODM": 50}


def quota_to_balls(overs, balls_per_over=6):
    """Convert an integer or fractional over quota (e.g. 12.3 -> 75 balls) to legal balls."""
    if overs is None:
        return None
    whole = int(overs)
    frac = round((float(overs) - whole) * 10)
    if whole < 0 or frac < 0 or frac >= balls_per_over:
        raise ValueError(f"Invalid over quota {overs!r} for {balls_per_over}-ball overs")
    return whole * balls_per_over + frac


def rrr_band(rrr):
    """Bucket required run rate at spell entry for state-matched comparisons."""
    if rrr is None:
        return None
    if rrr < 6.0:
        return "<6"
    if rrr < 9.0:
        return "6-9"
    if rrr < 12.0:
        return "9-12"
    return "12+"


def wih_band(wickets_in_hand):
    """Bucket wickets in hand at spell entry."""
    if wickets_in_hand >= 7:
        return "7-10"
    if wickets_in_hand >= 4:
        return "4-6"
    return "1-3"


def phase_for_over(over_no, quota_overs):
    """Classify an over number into a coarse phase for first-innings / non-chase state matching."""
    if not quota_overs:
        if over_no <= 20:
            return "new_ball"
        if over_no <= 50:
            return "middle"
        if over_no <= 80:
            return "old_ball"
        return "second_new_ball"
    if quota_overs <= 20:
        pp = max(1, round(quota_overs * 0.30))
        mid = max(pp + 1, round(quota_overs * 0.75))
        if over_no <= pp:
            return "powerplay"
        if over_no <= mid:
            return "middle"
        return "death"
    pp = max(1, round(quota_overs * 0.20))
    mid = max(pp + 1, round(quota_overs * 0.80))
    if over_no <= pp:
        return "powerplay"
    if over_no <= mid:
        return "middle"
    return "death"


def replay_innings(doc, innings_number, *, expected=None):
    """Replay deliveries of one 1-indexed innings with charged runs and pre-delivery state.

    Returns None for super overs, forfeited innings, empty overs, or failed reconciliation.
    Explicitly flags shortened (DLS/reduced overs) and interrupted innings rather than
    silently miscalculating remaining balls.
    """
    info = doc.get("info", {})
    innings_list = doc.get("innings", [])
    if innings_number < 1 or innings_number > len(innings_list):
        return None
    inn = innings_list[innings_number - 1]
    if inn.get("super_over") or inn.get("forfeited"):
        return None
    overs = inn.get("overs") or []
    if not overs:
        return None

    bpo = int(info.get("balls_per_over") or 6)
    match_type = info.get("match_type")
    standard_overs = STANDARD_QUOTA.get(match_type)
    scheduled_overs = info.get("overs")
    target = inn.get("target") or {}
    target_runs = target.get("runs")
    target_overs = target.get("overs")
    method = info.get("outcome", {}).get("method")
    result_type = info.get("outcome", {}).get("result")

    effective_overs = target_overs if target_overs is not None else scheduled_overs
    quota_balls = quota_to_balls(effective_overs, bpo) if effective_overs is not None else None

    shortened = bool(
        method
        or (
            target_overs is not None
            and standard_overs is not None
            and float(target_overs) < float(standard_overs)
        )
        or (
            scheduled_overs is not None
            and standard_overs is not None
            and float(scheduled_overs) < float(standard_overs)
        )
    )

    pre_penalty = int((inn.get("penalty_runs") or {}).get("pre") or 0)
    post_penalty = int((inn.get("penalty_runs") or {}).get("post") or 0)
    score = pre_penalty
    fallen = 0
    legal = 0
    deliveries = []
    partial_overs = set()
    mid_innings_truncated = False

    for idx, over in enumerate(overs):
        over_no = int(over.get("over", idx)) + 1
        if over_no != idx + 1:
            return None
        over_bowlers = set()
        over_legal = 0
        for pos, ball in enumerate(over.get("deliveries") or [], 1):
            ex = ball.get("extras") or {}
            is_legal = "wides" not in ex and "noballs" not in ex
            runs_obj = ball["runs"]
            batter_runs = int(runs_obj.get("batter", 0))
            total_runs = int(runs_obj.get("total", 0))
            wides = int(ex.get("wides", 0))
            noballs = int(ex.get("noballs", 0))
            byes_legbyes = int(ex.get("byes", 0)) + int(ex.get("legbyes", 0))
            charged_runs = batter_runs + wides + noballs
            wk = ball.get("wickets") or []
            team_wkt = sum(1 for w in wk if w.get("kind") not in NOT_OUT)
            bowler_wkt = sum(1 for w in wk if w.get("kind") in CREDIT)

            wih_before = max(0, 10 - fallen)
            balls_rem = max(0, quota_balls - legal) if quota_balls is not None else None
            runs_need = max(0, target_runs - score) if target_runs is not None else None
            rrr_before = (
                round(bpo * runs_need / balls_rem, 2)
                if (runs_need is not None and runs_need > 0 and balls_rem is not None and balls_rem > 0)
                else None
            )

            deliveries.append(
                {
                    "over": over_no,
                    "event": pos,
                    "bowler": ball["bowler"],
                    "batter": ball["batter"],
                    "valid": is_legal,
                    "charged_runs": charged_runs,
                    "team_runs": total_runs,
                    "byes_legbyes": byes_legbyes,
                    "bowler_wicket": bowler_wkt,
                    "team_wicket": team_wkt,
                    "score": score,
                    "fallen": fallen,
                    "wickets_in_hand": wih_before,
                    "legal": legal,
                    "balls_remaining": balls_rem,
                    "runs_needed": runs_need,
                    "rrr": rrr_before,
                }
            )
            over_bowlers.add(ball["bowler"])
            if is_legal:
                legal += 1
                over_legal += 1
            score += total_runs
            fallen += team_wkt

        if len(over_bowlers) > 1:
            partial_overs.add(over_no)
        if idx < len(overs) - 1 and over_legal != bpo:
            # Mid-innings over truncated (e.g., rain interruption or data anomaly)
            partial_overs.add(over_no)
            mid_innings_truncated = True

    final_score = score + post_penalty
    if expected is not None and (final_score, fallen, legal) != tuple(expected):
        return None

    stopped_short = bool(
        quota_balls is not None
        and legal < quota_balls
        and fallen < 10
        and (target_runs is None or final_score < target_runs)
    )
    interrupted = bool(
        shortened or mid_innings_truncated or stopped_short or result_type == "no result"
    )

    batting_team = inn["team"]
    teams = info.get("teams") or []
    bowling_team = next((t for t in teams if t != batting_team), "")

    return {
        "innings": innings_number,
        "batting_team": batting_team,
        "bowling_team": bowling_team,
        "match_type": match_type,
        "balls_per_over": bpo,
        "scheduled_overs": scheduled_overs,
        "effective_overs": effective_overs,
        "quota_balls": quota_balls,
        "target_runs": target_runs,
        "method": method,
        "shortened": shortened,
        "interrupted": interrupted,
        "stopped_short": stopped_short,
        "partial_overs": sorted(partial_overs),
        "total_runs": final_score,
        "total_charged_runs": sum(d["charged_runs"] for d in deliveries),
        "total_wickets": fallen,
        "total_bowler_wickets": sum(d["bowler_wicket"] for d in deliveries),
        "total_legal_balls": legal,
        "deliveries": deliveries,
    }


def split_spells(replayed, *, max_over_gap=2):
    """Separate a replayed innings into discrete bowler spells with entry/exit match state.

    A bowler stays in the same spell while returning within `max_over_gap` overs
    (gap <= 2 covers standard alternating-end bowling). A larger gap — or leaving
    mid-over due to injury and returning later — starts a new spell.
    """
    deliveries = replayed["deliveries"]
    if not deliveries:
        return []
    bpo = replayed["balls_per_over"]
    quota_balls = replayed["quota_balls"]
    effective_overs = replayed["effective_overs"]
    target_runs = replayed["target_runs"]
    partial_set = set(replayed["partial_overs"])

    # Precompute over totals for prior-tempo context.
    over_team_runs = defaultdict(int)
    over_legal = defaultdict(int)
    for d in deliveries:
        over_team_runs[d["over"]] += d["team_runs"]
        over_legal[d["over"]] += int(d["valid"])

    # Group contiguous deliveries per bowler in chronological order, breaking spells when
    # over gap > max_over_gap OR when the bowler left mid-over and returned in a later over.
    by_bowler = defaultdict(list)
    for idx, d in enumerate(deliveries):
        by_bowler[d["bowler"]].append((idx, d))

    raw_spells = []
    for bowler, items in by_bowler.items():
        current = []
        last_over = None
        last_idx = None
        for idx, d in items:
            ov = d["over"]
            left_mid_over = (
                last_over is not None
                and ov != last_over
                and last_over in partial_set
                and any(deliveries[j]["over"] == last_over and deliveries[j]["bowler"] != bowler for j in range(last_idx + 1, idx))
            )
            if current and (ov - last_over > max_over_gap or left_mid_over):
                raw_spells.append((bowler, current))
                current = [d]
            else:
                current.append(d)
            last_over = ov
            last_idx = idx
        if current:
            raw_spells.append((bowler, current))

    # Order all spells chronologically by first delivery (over, event, bowler).
    raw_spells.sort(key=lambda pair: (pair[1][0]["over"], pair[1][0]["event"], pair[0]))

    spell_counts = defaultdict(int)
    prev_exit_over = {}
    result = []

    for bowler, balls in raw_spells:
        spell_counts[bowler] += 1
        sp_no = spell_counts[bowler]
        first = balls[0]
        last = balls[-1]
        overs = sorted({b["over"] for b in balls})
        overs_gap = (overs[0] - prev_exit_over[bowler] - 1) if bowler in prev_exit_over else None
        prev_exit_over[bowler] = overs[-1]

        legal = sum(int(b["valid"]) for b in balls)
        charged = sum(b["charged_runs"] for b in balls)
        team_r = sum(b["team_runs"] for b in balls)
        byes_lb = sum(b["byes_legbyes"] for b in balls)
        wkts = sum(b["bowler_wicket"] for b in balls)
        dots = sum(1 for b in balls if b["valid"] and b["charged_runs"] == 0)
        econ = round(bpo * charged / legal, 2) if legal else None
        dot_pct = round(100.0 * dots / legal, 1) if legal else None

        exit_score = last["score"] + last["team_runs"]
        exit_fallen = last["fallen"] + last["team_wicket"]
        exit_legal = last["legal"] + int(last["valid"])
        exit_wih = max(0, 10 - exit_fallen)
        exit_rrr = None
        if target_runs is not None and quota_balls is not None:
            rem_after = max(0, quota_balls - exit_legal)
            need_after = max(0, target_runs - exit_score)
            if need_after > 0 and rem_after > 0:
                exit_rrr = round(bpo * need_after / rem_after, 2)
        entry_rrr = first["rrr"]
        rrr_delta = (
            round(exit_rrr - entry_rrr, 2)
            if (entry_rrr is not None and exit_rrr is not None)
            else None
        )

        # Prior 3-over tempo immediately before this spell began.
        prior_overs = [o for o in range(max(1, overs[0] - 3), overs[0]) if over_legal[o]]
        prior_3over_rpo = (
            round(bpo * sum(over_team_runs[o] for o in prior_overs) / sum(over_legal[o] for o in prior_overs), 2)
            if prior_overs
            else None
        )

        entry_phase = phase_for_over(overs[0], effective_overs)
        entry_wih = first["wickets_in_hand"]
        r_band = rrr_band(entry_rrr)
        w_band = wih_band(entry_wih)
        state_bucket = (
            f"chase:rrr={r_band}|wih={w_band}"
            if r_band is not None
            else f"inn{replayed['innings']}:phase={entry_phase}|wih={w_band}"
        )

        result.append(
            {
                "bowler": bowler,
                "innings": replayed["innings"],
                "batting_team": replayed["batting_team"],
                "bowling_team": replayed["bowling_team"],
                "spell_number": sp_no,
                "is_return": sp_no >= 2,
                "overs": overs,
                "start_over": overs[0],
                "end_over": overs[-1],
                "overs_gap": overs_gap,
                "partial_overs": [o for o in overs if o in partial_set],
                "start_score": first["score"],
                "start_wickets": first["fallen"],
                "entry_wickets_in_hand": entry_wih,
                "entry_legal_balls": first["legal"],
                "entry_balls_remaining": first["balls_remaining"],
                "entry_runs_needed": first["runs_needed"],
                "entry_rrr": entry_rrr,
                "entry_rrr_band": r_band,
                "entry_wih_band": w_band,
                "entry_phase": entry_phase,
                "state_bucket": state_bucket,
                "prior_3over_rpo": prior_3over_rpo,
                "exit_score": exit_score,
                "exit_wickets": exit_fallen,
                "exit_wickets_in_hand": exit_wih,
                "exit_rrr": exit_rrr,
                "rrr_delta": rrr_delta,
                "legal_balls": legal,
                "charged_runs": charged,
                "runs": charged,
                "team_runs": team_r,
                "byes_legbyes": byes_lb,
                "wickets": wkts,
                "dots": dots,
                "economy": econ,
                "dot_pct": dot_pct,
                "balls_per_over": bpo,
                "shortened": replayed["shortened"],
                "interrupted": replayed["interrupted"],
                "method": replayed["method"],
            }
        )
    return result


def analyze_match_spells(doc, *, expected_by_innings=None):
    """Replay every eligible innings of a match and return structured spell summaries."""
    out = []
    for num in range(1, len(doc.get("innings") or []) + 1):
        exp = expected_by_innings.get(num) if expected_by_innings else None
        rep = replay_innings(doc, num, expected=exp)
        if not rep:
            continue
        spells = split_spells(rep)
        out.append({**{k: v for k, v in rep.items() if k != "deliveries"}, "spells": spells})
    return out


def compare_state_matched_spells(
    spells,
    *,
    min_legal_balls=12,
    min_peer_balls=24,
    allow_shortened=False,
    return_only=False,
):
    """Compare bowlers strictly within matching (entry RRR / phase, wickets-in-hand) buckets.

    Excludes shortened/DLS spells from standard peer pools by default (`allow_shortened=False`)
    so reduced-over chases are never silently compared against full-quota baselines.
    """
    filtered = [
        sp
        for sp in spells
        if sp["legal_balls"] > 0
        and (allow_shortened or not sp["shortened"])
        and (not return_only or sp["is_return"])
    ]
    by_bucket = defaultdict(list)
    for sp in filtered:
        by_bucket[(sp["balls_per_over"], sp["shortened"], sp["state_bucket"])].append(sp)

    rows = []
    for (bpo, is_short, bucket), bucket_spells in sorted(by_bucket.items()):
        total_balls = sum(s["legal_balls"] for s in bucket_spells)
        total_charged = sum(s["charged_runs"] for s in bucket_spells)
        total_wkts = sum(s["wickets"] for s in bucket_spells)

        by_bowler = defaultdict(list)
        for sp in bucket_spells:
            by_bowler[sp["bowler"]].append(sp)

        for bowler, b_spells in sorted(by_bowler.items()):
            balls = sum(s["legal_balls"] for s in b_spells)
            if balls < min_legal_balls:
                continue
            peer_balls = total_balls - balls
            if peer_balls < min_peer_balls:
                continue
            charged = sum(s["charged_runs"] for s in b_spells)
            wkts = sum(s["wickets"] for s in b_spells)
            dots = sum(s["dots"] for s in b_spells)
            peer_charged = total_charged - charged
            peer_wkts = total_wkts - wkts

            econ = bpo * charged / balls
            peer_econ = bpo * peer_charged / peer_balls
            econ_saved = peer_econ - econ
            wkts_per_100 = 100.0 * wkts / balls
            peer_wkts_per_100 = 100.0 * peer_wkts / peer_balls

            rrrs = [s["entry_rrr"] for s in b_spells if s["entry_rrr"] is not None]
            deltas = [s["rrr_delta"] for s in b_spells if s["rrr_delta"] is not None]
            rows.append(
                {
                    "bowler": bowler,
                    "state_bucket": bucket,
                    "shortened": is_short,
                    "spells": len(b_spells),
                    "return_spells": sum(1 for s in b_spells if s["is_return"]),
                    "legal_balls": balls,
                    "charged_runs": charged,
                    "wickets": wkts,
                    "economy": round(econ, 2),
                    "peer_economy": round(peer_econ, 2),
                    "economy_saved": round(econ_saved, 2),
                    "wickets_per_100": round(wkts_per_100, 2),
                    "peer_wickets_per_100": round(peer_wkts_per_100, 2),
                    "dot_pct": round(100.0 * dots / balls, 1),
                    "mean_entry_rrr": round(sum(rrrs) / len(rrrs), 2) if rrrs else None,
                    "mean_entry_wih": round(sum(s["entry_wickets_in_hand"] for s in b_spells) / len(b_spells), 1),
                    "mean_rrr_delta": round(sum(deltas) / len(deltas), 2) if deltas else None,
                    "peer_legal_balls": peer_balls,
                }
            )
    rows.sort(key=lambda r: (-r["economy_saved"], -r["wickets"], r["bowler"]))
    return rows


class SpellSourceUnavailable(Exception):
    """A requested match cannot be verified against its local archive."""


def scorecard_spells(db, mid, landing):
    """Return verified limited-overs innings, with peers drawn from that innings only."""
    row = db.execute("SELECT sha256,format,balls_per_over FROM matches WHERE match_id=?", (mid,)).fetchone()
    if not row or row[1] not in STANDARD_QUOTA or row[2] != 6:
        return []
    expected = {
        number: (runs, wickets, balls)
        for number, runs, wickets, balls in db.execute(
            "SELECT number,runs,wickets,legal_balls FROM innings WHERE match_id=? AND forfeited=0",
            (mid,),
        )
    }
    if not expected:
        return []
    try:
        archives = sorted(landing.glob("*/source.zip"), key=lambda p: -p.stat().st_size)
        doc = dict(sources({mid: row[0]}, archives))[mid]
        innings = analyze_match_spells(doc, expected_by_innings=expected)
    except (ValueError, BadZipFile, OSError, KeyError) as exc:
        raise SpellSourceUnavailable from exc
    if {i["innings"] for i in innings} != set(expected):
        raise SpellSourceUnavailable
    result = []
    for inn in innings:
        spells = sorted(inn["spells"], key=lambda s: s["entry_legal_balls"])
        result.append({
            "innings": inn["innings"], "batting_team": inn["batting_team"],
            "shortened": inn["shortened"], "interrupted": inn["interrupted"],
            "spells": spells,
            "comparisons": [] if inn["interrupted"] else compare_state_matched_spells(spells),
        })
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--match", nargs="+", required=True, help="Match IDs to inspect")
    p.add_argument("--allow-shortened", action="store_true")
    args = p.parse_args(argv)
    archives = sorted((args.root / "landing").glob("*/source.zip"), key=lambda path: (-path.stat().st_size, str(path)))
    with closing(sqlite3.connect((args.root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        hashes = {}
        expected = {}
        for mid in args.match:
            row = db.execute("SELECT sha256 FROM matches WHERE match_id=?", (mid,)).fetchone()
            if not row:
                p.error(f"Unknown match ID: {mid}")
            hashes[mid] = row[0]
            expected[mid] = {
                num: (r, w, b)
                for num, r, w, b in db.execute(
                    "SELECT number, runs, wickets, legal_balls FROM innings WHERE match_id=?", (mid,)
                )
            }
    try:
        docs = dict(sources(hashes, archives))
    except (ValueError, BadZipFile, OSError) as exc:
        p.error(str(exc))
    report = {}
    all_spells = []
    for mid, doc in docs.items():
        innings = analyze_match_spells(doc, expected_by_innings=expected.get(mid))
        report[mid] = innings
        for inn in innings:
            all_spells.extend(inn["spells"])
    print(
        json.dumps(
            {
                "matches": report,
                "state_matched": compare_state_matched_spells(
                    all_spells, min_legal_balls=6, min_peer_balls=12, allow_shortened=args.allow_shortened
                ),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
