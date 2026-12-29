"""Archive research cards. No posts, approvals or changes to the catalog."""

import argparse
import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from zipfile import BadZipFile

from .benchmarks import CREDIT
from .descriptive_analytics import reconstruct_batting_order
from .discover import sources
from .eligibility import team_key
from .player_names import load_player_names, resolve_name
from .timing import india_today
from .wickets import NOT_OUT

side_key = lru_cache(maxsize=4096)(team_key)


def rows(db, sql, args=()):
    cur = db.cursor()
    cur.row_factory = sqlite3.Row
    return cur.execute(sql, args)


def rank(value, sample, *, low=False, members=False):
    """Sample contains strictly prior (value, start date, evidence key) triples."""
    if not sample:
        return None
    better = sum((v < value if low else v > value) for v, _, _ in sample)
    ties = [key for v, _, key in sample if v == value]
    dates = [d for _, d, _ in sample]
    keys = [key for _, _, key in sample]
    return dict(
        value=value,
        order="lowest" if low else "highest",
        rank=1 + better,
        prior=len(sample),
        denominator=len(sample) + 1,
        prior_ties=len(ties),
        first=min(dates),
        last=max(dates),
        tied_ids=ties[:5],
        closest=sorted(sample, key=lambda x: abs(x[0] - value))[:3],
        coverage="available archive",
        membership=hashlib.sha256("\n".join(keys).encode()).hexdigest(),
        **({"evidence_ids": keys} if members else {}),
    )


def match_rows(db, before):
    # A catalog start date alone cannot establish that a Test had ended.
    return list(
        rows(
            db,
            """
        SELECT m.*, d.end_date, c.venue_key, c.canonical_format, c.stage,
               t.method, t.target_overs, t.target_runs, t.scheduled,
               a.team first_team, b.team second_team,
               a.runs first_runs, b.runs second_runs, b.legal_balls chase_balls
        FROM matches m JOIN match_dates d USING(match_id) JOIN match_context c USING(match_id)
        LEFT JOIN chase_targets t USING(match_id)
        LEFT JOIN innings a ON a.match_id=m.match_id AND a.number=1 AND a.forfeited=0
        LEFT JOIN innings b ON b.match_id=m.match_id AND b.number=2 AND b.forfeited=0
        WHERE d.end_date<? AND d.end_date>=m.date AND NOT EXISTS
          (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)
        ORDER BY m.date,m.match_id""",
            (before.isoformat(),),
        )
    )


def standard(m):
    quota = {"T20": 20, "IT20": 20, "ODI": 50, "ODM": 50}.get(m["canonical_format"])
    return bool(
        quota
        and m["balls_per_over"] == 6
        and m["result"] == "win"
        and m["winner"]
        and m["method"] is None
        and m["scheduled"] == m["target_overs"] == quota
        and m["first_runs"] is not None
        and m["target_runs"] == m["first_runs"] + 1
        and m["second_runs"] is not None
        and m["first_runs"] != m["second_runs"]
        and m["winner"]
        == (m["first_team"] if m["first_runs"] > m["second_runs"] else m["second_team"])
    )


def complete(cuts, start, end):
    return all(n in cuts and cuts[n][2] == n * 6 for n in range(start, end + 1))


QUALIFICATIONS = {
    "multi_century": "Individual centuries (100+ runs) recorded in a single match across all non-forfeited regulation innings.",
    "wicket_haul": "Bowler wickets per innings, including spells with at least one legal ball or wicket.",
    "big_stand": "Runs in a recorded partnership, including extras during the stand.",
    "low_defence": "First-innings runs successfully defended in standard, unadjusted games.",
    "high_chase": "First-innings runs successfully chased in standard, unadjusted games.",
    "early_collapse": "First-innings runs after six complete overs with at least three wickets down in standard T20s.",
    "late_surge": "First-innings runs in overs 16–20 with 90 legal balls at 15 and six in each remaining over in standard T20s.",
}


def _possessive(name):
    return f"{name}’" if str(name).endswith(("s", "S")) else f"{name}’s"


def _is_tournament(competition):
    """Exclude bilateral tour labels from multi-edition competition record headlines."""
    if not competition:
        return False
    low = competition.lower()
    return " tour of " not in low and not low.endswith(" tour")


def _format_plain(m):
    gender = "men's" if m["gender"] == "male" else "women's" if m["gender"] == "female" else ""
    fmt = m["canonical_format"]
    if m["level"] == "international":
        label = "T20I" if fmt in ("T20", "IT20") else "ODI" if fmt in ("ODI", "ODM") else fmt
    else:
        label = "T20" if fmt in ("T20", "IT20") else "one-day" if fmt in ("ODI", "ODM") else fmt
    return f"{gender} {label}".strip()


def _join_list(items):
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def scope(m):
    return m["gender"], m["level"], m["canonical_format"], m["balls_per_over"]


def positions(stands):
    # Catalog stand names are unordered. Only infer a number for one new entrant.
    seen = {}
    for a, b in stands:
        fresh = {a, b} - seen.keys()
        slot = "opener" if not seen else len(seen) + 1 if len(fresh) == 1 else None
        seen.update(dict.fromkeys(fresh, slot))
    return seen


class History:
    """One format pool at a time, shared across all selected matches in that pool."""

    def __init__(self, db, matches, members):
        self.matches = matches
        self.members = members
        self.batting = []
        self.by_player = defaultdict(list)
        self.totals = []
        self.openings = []
        self.finishes = []
        self.bowling = []
        self.stands = []
        self.match_centuries = []
        for m in matches:
            mid = m["match_id"]
            centuries_in_match = 0
            for i in rows(
                db,
                "SELECT * FROM innings WHERE match_id=? AND forfeited=0 ORDER BY number",
                (mid,),
            ):
                n = i["number"]
                key = f"{mid}/{n}"
                args = mid, n
                stands = list(
                    rows(
                        db,
                        "SELECT first_batter,second_batter,runs,stand FROM partnerships "
                        "WHERE match_id=? AND number=? ORDER BY stand",
                        args,
                    )
                )
                slots = positions([s[:2] for s in stands])
                for a, b, runs, stand in stands:
                    self.stands.append((m, i, runs, f"{key}/stand{stand}"))
                for f in rows(
                    db,
                    "SELECT * FROM figures WHERE match_id=? AND number=? ORDER BY player_id",
                    args,
                ):
                    pid = f["player_id"]
                    if f["batted"]:
                        if f["runs"] >= 100:
                            centuries_in_match += 1
                        record = (m, i, f, slots.get(f["player"]), f"{key}/{pid}")
                        self.batting.append(record)
                        self.by_player[pid].append(record)
                    if f["legal_balls"] or f["wickets"]:
                        self.bowling.append((m, i, f, f"{key}/{pid}"))
                if n != 1 or not standard(m):
                    continue
                self.totals.append((m, i))
                if m["scheduled"] != 20:
                    continue
                cuts = {
                    o: (s, w, b)
                    for o, s, w, b in rows(
                        db,
                        """
                    SELECT over_number,score,fallen,legal FROM progression
                    WHERE match_id=? AND number=? AND (over_number<=6 OR over_number>=15)""",
                        args,
                    )
                }
                if complete(cuts, 1, 6):
                    self.openings.append((m, i, *cuts[6][:2]))
                if complete(cuts, 15, 20):
                    self.finishes.append((m, i, cuts[20][0] - cuts[15][0]))
            self.match_centuries.append((m, centuries_in_match, mid))

    def match_compare(self, m, value, observations, *, low=False):
        """Compare a match-level count against strictly earlier completed matches."""
        pools = defaultdict(list)
        for p, v, key in observations:
            if p["end_date"] >= m["date"]:
                continue
            row = v, p["date"], key
            pools["format"].append(row)
            if m["competition"] and m["competition"] == p["competition"]:
                pools["competition"].append(row)
                if m["season"] and m["season"] == p["season"]:
                    pools["season"].append(row)
            if m["level"] == "club" and m["competition"] != p["competition"]:
                continue
            if m["venue_key"] and m["venue_key"] == p["venue_key"]:
                pools["venue"].append(row)
        return {
            k: rank(value, v, low=low, members=self.members) for k, v in pools.items()
        }

    def compare(self, m, i, value, observations, *, low=False, bowling=False):
        pools = defaultdict(list)
        for p, other, v, key in observations:
            if p["end_date"] >= m["date"]:
                continue
            row = v, p["date"], key
            pools["format"].append(row)
            if m["competition"] and m["competition"] == p["competition"]:
                pools["competition"].append(row)
                if m["season"] and m["season"] == p["season"]:
                    pools["season"].append(row)
            if m["level"] == "club" and m["competition"] != p["competition"]:
                continue
            for key, label in (("team", "team"), ("opponent", "opposition")):
                if side_key(m["competition"], i[key]) == side_key(
                    p["competition"], other[key]
                ):
                    pools[
                        ("opposition" if key == "team" else "team")
                        if bowling
                        else label
                    ].append(row)
            if m["venue_key"] and m["venue_key"] == p["venue_key"]:
                pools["venue"].append(row)
        return {
            k: rank(value, v, low=low, members=self.members) for k, v in pools.items()
        }

    def batting_ranks(self, m, i, f, slot):
        value, pid = f["runs"], f["player_id"]
        pools = defaultdict(list)
        losing = m["result"] == "win" and m["winner"] == i["opponent"]
        successful_chase = i["number"] == 2 and standard(m) and m["winner"] == i["team"]

        def scores():
            for p, other, batter, position, key in self.batting:
                if p["end_date"] >= m["date"]:
                    continue
                v = batter["runs"]
                row = v, p["date"], key
                if batter["player_id"] == pid:
                    pools["career"].append(row)
                    if other["opponent"] == i["opponent"]:
                        pools["player vs opposition"].append(row)
                if slot and position == slot:
                    pools["position"].append(row)
                if losing and p["result"] == "win" and p["winner"] == other["opponent"]:
                    pools["losing scores"].append(row)
                    if m["competition"] and m["competition"] == p["competition"]:
                        pools["competition losing scores"].append(row)
                if (
                    successful_chase
                    and other["number"] == 2
                    and p["winner"] == other["team"]
                    and standard(p)
                ):
                    pools["successful chase"].append(row)
                yield p, other, v, key

        result = self.compare(m, i, value, scores())
        result.update(
            {k: rank(value, v, members=self.members) for k, v in pools.items()}
        )
        return result


def passage(inn, start, stop):
    dots = longest = runs = fallen = 0
    spells, wickets = Counter(), Counter()
    wicket_balls = []
    legal_count = 0
    for over in inn["overs"]:
        if not start <= over["over"] + 1 <= stop:
            continue
        for ball in over["deliveries"]:
            total = ball["runs"]["total"]
            runs += total
            extras = ball.get("extras", {})
            legal = "wides" not in extras and "noballs" not in extras
            legal_count += legal
            dots = dots + 1 if legal and not total else 0
            longest = max(longest, dots)
            name = ball["bowler"]
            spells[name] += (
                ball["runs"]["batter"]
                + extras.get("wides", 0)
                + extras.get("noballs", 0)
            )
            for w in ball.get("wickets", []):
                fallen += w["kind"] not in NOT_OUT
                if w["kind"] not in NOT_OUT:
                    wicket_balls.append(legal_count)
                wickets[name] += w["kind"] in CREDIT
    cluster = max(
        (sum(a <= b < a + 12 for b in wicket_balls) for a in wicket_balls), default=0
    )
    return {
        "runs": runs,
        "wickets": fallen,
        "longest_dot_sequence": longest,
        "wicket_legal_counts": wicket_balls,
        "most_wickets_within_12_balls": cluster,
        "bowlers": {b: {"runs": r, "wickets": wickets[b]} for b, r in spells.items()},
    }


def batting_detail(inn, name):
    fours = sixes = balls = runs = 0
    splits = []
    for over in inn["overs"]:
        for ball in over["deliveries"]:
            if ball["batter"] != name:
                continue
            n = ball["runs"]["batter"]
            runs += n
            if not ball["runs"].get("non_boundary"):
                fours += n == 4
                sixes += n == 6
            if "wides" not in ball.get("extras", {}):
                balls += 1
                if balls in (10, 20, 30, 40, 50) or balls % 50 == 0:
                    splits.append((balls, runs))
    return {
        "fours": fours,
        "sixes": sixes,
        "cumulative": splits,
        "balls": balls,
        "runs": runs,
    }


def streak(values):
    n = 0
    for value in values:
        if not value:
            break
        n += 1
    return n


def recovery_stand(inn):
    """Credit only runs actually scored after six, including by an incumbent pair."""
    stands = []
    for over in inn["overs"]:
        if over["over"] < 6:
            continue
        for ball in over["deliveries"]:
            pair = sorted((ball["batter"], ball["non_striker"]))
            if not stands or stands[-1]["pair"] != pair:
                stands.append({"pair": pair, "runs_after_six": 0, "legal_balls": 0})
            stands[-1]["runs_after_six"] += ball["runs"]["total"]
            stands[-1]["legal_balls"] += not {"wides", "noballs"}.intersection(
                ball.get("extras", {})
            )
    return max(stands, key=lambda r: r["runs_after_six"], default=None)


def investigate(
    db, history, m, doc, names, today, pair=None, linked=False, posting=None
):
    mid = m["match_id"]
    played = [
        i
        for i in rows(
            db,
            "SELECT * FROM innings WHERE match_id=? AND forfeited=0 ORDER BY number",
            (mid,),
        )
    ]
    replay = {i["innings"]: i for i in reconstruct_batting_order(doc)}
    if not played or set(replay) != {i["number"] for i in played}:
        return []
    if any(
        (i["runs"], i["wickets"], i["legal_balls"])
        != tuple(
            replay[i["number"]][k]
            for k in ("total_runs", "total_wickets", "total_legal_balls")
        )
        for i in played
    ):
        return []
    anniversary = m["date"][5:] == (posting or today).isoformat()[5:] and m["date"][
        :4
    ] < str((posting or today).year)
    findings = []
    outcome = (
        f"{m['winner']} won" if m["result"] == "win" and m["winner"] else m["result"]
    )
    results = [f"{i['team']} {i['runs']}/{i['wickets']}" for i in played]
    sides = {m["team1"], m["team2"]}
    previous = [
        p
        for p in reversed(history.matches)
        if p["end_date"] < m["date"]
        and (m["level"] != "club" or p["competition"] == m["competition"])
    ]
    meetings = [p for p in previous if {p["team1"], p["team2"]} == sides]
    match_centuries = []
    for i in played:
        n, side, other = i["number"], i["team"], i["opponent"]
        raw = doc["innings"][n - 1]
        args = mid, n
        figures = list(
            rows(
                db,
                "SELECT * FROM figures WHERE match_id=? AND number=? ORDER BY runs DESC,player_id",
                args,
            )
        )
        bat = [f for f in figures if f["batted"]]
        bowl = sorted((f for f in figures if f["wickets"]), key=lambda f: -f["wickets"])
        extras = i["runs"] - sum(f["runs"] for f in bat)
        if extras < 0:
            return []

        def display(f):
            return resolve_name(f["player"], f["player_id"], names)

        def add(
            topic,
            title,
            text,
            why,
            visual,
            ranks=None,
            *,
            pid=None,
            subject=side,
            detail=None,
            strength=1,
            innings=i,
            extras=extras,
            is_record=False,
        ):
            qualification = QUALIFICATIONS.get(
                topic,
                "Individual batting innings, including not-outs and adjusted games. Losing scores require a defeat.",
            )
            for record in (ranks or {}).values():
                record["qualification"] = qualification
            evidence = dict(
                match_id=mid,
                sha256=m["sha256"],
                innings=innings["number"] if innings is not None else None,
                date=m["date"],
                end=m["end_date"],
                scorecard=results,
                outcome=outcome,
                extras=extras,
                method=m["method"],
                scheduled=m["scheduled"],
                target=m["target_runs"],
                super_over=any(x.get("super_over") for x in doc["innings"]),
                previous_meetings=len(meetings),
                meeting_wins=dict(
                    Counter(p["winner"] for p in meetings if p["result"] == "win")
                ),
                meeting_ids=[p["match_id"] for p in meetings],
                location=m["venue_key"],
                season=m["season"],
                level=m["level"],
                format=m["canonical_format"],
                balls_per_over=m["balls_per_over"],
                opponent=(
                    innings["opponent"]
                    if innings is not None and subject == innings["team"]
                    else innings["team"]
                    if innings is not None
                    else (m["team2"] if subject == m["team1"] else m["team1"])
                ),
                **(detail or {}),
            )
            findings.append(
                {
                    "kind": "archive",
                    "topic": topic,
                    "category": "Archive research",
                    "rank": 1,
                    "subject": mid,
                    "gender": m["gender"],
                    "format": m["format"],
                    "competition": m["competition"] or "",
                    "date": m["date"],
                    "team": subject,
                    "player_id": pid,
                    "headline": title,
                    "summary": text,
                    "angle": why,
                    "visual": visual,
                    "history": ranks or {},
                    "evidence": [evidence],
                    "matches": [mid],
                    "research_only": True,
                    "fixture_link": bool(linked or pair),
                    "competition_link": False,
                    "matchup": pair,
                    "stage": m["stage"],
                    "is_record": bool(is_record),
                    "anniversary": anniversary,
                    "strength": strength,
                }
            )

        # One performance can answer several questions. Preserve separate denominators.
        for f in bat:
            runs = f["runs"]
            if runs < 50 or (runs < 100 and f != bat[0]):
                continue
            label = display(f)
            slot = next(
                (
                    x["position"]
                    for x in replay[n]["batters"]
                    if x["player"] == f["player"]
                ),
                None,
            )
            position = "opener" if slot in (1, 2) else slot
            ranks = history.batting_ranks(m, i, f, position)
            detail = batting_detail(raw, f["player"])
            if (runs, f["balls"]) != (detail["runs"], detail["balls"]):
                continue
            if runs >= 100:
                match_centuries.append(
                    {
                        "innings": n,
                        "team": side,
                        "player_id": f["player_id"],
                        "player": f["player"],
                        "display_name": label,
                        "runs": runs,
                        "balls": f["balls"],
                        "not_out": not f["outs"],
                        "fours": detail["fours"],
                        "sixes": detail["sixes"],
                        "won": bool(m["result"] == "win" and m["winner"] == side),
                    }
                )
            pid = f["player_id"]
            prior = [
                (p, b, key)
                for p, _, b, _, key in reversed(history.by_player[pid])
                if p["end_date"] < m["date"]
            ]
            past = [b["runs"] for _, b, _ in prior]
            dry = streak(v < 50 for v in past)
            fifty = streak(v >= 50 for v in past) + 1
            career = sum(past)
            crossings = [v for v in range(1000, career + runs + 1, 1000) if career < v]
            share = round(100 * runs / i["runs"], 1)
            rest = i["runs"] - runs - extras
            duels = [
                dict(r)
                for r in rows(
                    db,
                    "SELECT bowler,runs,balls,dismissals FROM duels "
                    "WHERE match_id=? AND number=? AND batter_id=? ORDER BY balls DESC",
                    (*args, pid),
                )
            ]
            detail.update(
                position=position,
                share=share,
                other_batters=rest,
                duels=duels,
                prior_runs=career,
                prior_innings=len(past),
                recent_scores=past[:5],
                recent_ids=[key for _, _, key in prior[:5]],
                previous_below_50=dry,
                consecutive_50s=fifty,
                crossings=crossings,
            )
            mark = str(runs) + ("" if f["outs"] else "*")
            lost = m["result"] == "win" and m["winner"] == other
            topic = "losing_score" if lost else "individual_score"
            peer = ranks.get("competition losing scores" if lost else "competition")
            chase_rank = ranks.get("successful chase")
            comp_record = bool(
                peer
                and peer["prior"] >= 200
                and peer["rank"] == 1
                and _is_tournament(m["competition"])
            )
            important = bool(
                peer
                and peer["prior"] >= 20
                and peer["rank"] <= 3
                and _is_tournament(m["competition"])
            )
            chase_top3 = bool(
                chase_rank and chase_rank["prior"] >= 50 and chase_rank["rank"] <= 3
            )
            dominant_share = share >= 60.0 and not comp_record and runs < 100
            if comp_record and lost:
                title = (
                    f"{label} made {mark} off {f['balls']}, the "
                    f"{'joint ' if peer['prior_ties'] else ''}highest recorded "
                    f"{m['competition']} score in defeat"
                )
            elif comp_record:
                title = (
                    f"{label} hit {mark} off {f['balls']}, the "
                    f"{'joint ' if peer['prior_ties'] else ''}highest recorded "
                    f"{m['competition']} score"
                )
            elif dominant_share:
                noun = "chase" if (m["winner"] == side and n == 2 and standard(m)) else "total"
                title = f"{label} scored {share:g}% of {_possessive(side)} {noun} ({mark} of {i['runs']})"
            elif m["winner"] == side and n == 2 and standard(m):
                title = f"{label} hit {mark} off {f['balls']} as {side} chased {m['target_runs']}"
            else:
                title = f"{label} made {mark} off {f['balls']}" + (
                    f" but {other} won" if lost else f" against {other}"
                )
            if dominant_share:
                text = (
                    f"{label} made {mark} off {f['balls']} against {other}. "
                    f"Everyone else, including {extras} extras, added just {i['runs'] - runs}."
                )
            else:
                text = (
                    f"{label} supplied {share:g}% of {_possessive(side)} {i['runs']}. "
                    f"The other batters made {rest} between them, with {extras} extras."
                )
            if n == 1 and standard(m) and lost:
                reply = list(
                    rows(
                        db,
                        "SELECT player,player_id,runs,balls FROM figures WHERE match_id=? "
                        "AND number=2 AND batted=1 ORDER BY runs DESC,player_id",
                        (mid,),
                    )
                )
                detail["reply"] = [dict(b) for b in reply]
                if reply:
                    text += f" {display(reply[0])} led the reply with {reply[0]['runs']} off {reply[0]['balls']}."
            reasons = []
            if crossings:
                reasons.append(
                    f"Passed {crossings[-1]:,} runs in recorded {m['canonical_format']} innings."
                )
            if fifty >= 3:
                reasons.append(f"{fifty} successive recorded innings of 50 or more.")
            elif dry >= 10:
                reasons.append(
                    f"The previous {dry} recorded innings were all below 50."
                )
            if len(past) >= 5:
                reasons.append(
                    f"Previous five scores, latest first: {', '.join(map(str, past[:5]))}."
                )
            detail["follow_ups"] = reasons
            if (
                runs >= 100
                or share >= 45
                or important
                or chase_top3
                or reasons[:-1]
                or crossings
                or fifty >= 3
                or dry >= 10
            ):
                b_runs = 4 * detail["fours"] + 6 * detail["sixes"]
                f4, s6 = detail["fours"], detail["sixes"]
                why = (
                    f"{f4} four{'s' if f4 != 1 else ''} and {s6} six{'es' if s6 != 1 else ''} "
                    f"accounted for {b_runs} runs."
                )
                if comp_record:
                    pool = "scores in defeat" if lost else "scores"
                    why = (
                        f"Rank 1 of {peer['denominator']:,} recorded {m['competition']} {pool} "
                        f"through this match ({peer['prior_ties']:,} earlier equal). " + why
                    )
                elif important and peer["rank"] == 1:
                    pool = "scores in defeat" if lost else "scores"
                    why = (
                        f"None of {peer['prior']:,} earlier recorded {m['competition']} {pool} were higher. "
                        f"{peer['prior_ties']:,} were level. " + why
                    )
                elif chase_top3:
                    place = ("Highest", "Second-highest", "Third-highest")[chase_rank["rank"] - 1]
                    prefix = "Joint " + place.lower() if chase_rank["prior_ties"] else place
                    why = (
                        f"{prefix} score among {chase_rank['denominator']:,} recorded "
                        f"{_format_plain(m)} innings in successful chases through this match. "
                        + why
                    )
                if reasons and (crossings or fifty >= 3 or dry >= 10):
                    why += " " + reasons[0]
                add(
                    topic,
                    title,
                    text,
                    why,
                    "Split the team total into this innings, other batters and extras.",
                    ranks,
                    pid=pid,
                    detail=detail,
                    strength=3 if (lost and runs >= 100) or important or chase_top3 else 2,
                    is_record=comp_record,
                )
        if len(bowl) >= 2 and bowl[0]["wickets"] + bowl[1]["wickets"] >= 6:
            a, b = bowl[:2]
            count = a["wickets"] + b["wickets"]
            add(
                "bowling_pair",
                f"{display(a)} and {display(b)} took {count} of {side}’s {i['wickets']} wickets",
                f"{display(a)} took {a['wickets']} for {a['conceded']}. {display(b)} took {b['wickets']} for {b['conceded']}.",
                f"Together they bowled {a['legal_balls'] + b['legal_balls']} of {i['legal_balls']} legal balls. {outcome}.",
                "Mark each bowler’s wickets on the innings timeline.",
                subject=other,
                detail={"bowler_ids": [a["player_id"], b["player_id"]]},
                strength=2,
            )
        if bowl and bowl[0]["wickets"] >= 4:
            b = bowl[0]
            ranks = history.compare(
                m,
                i,
                b["wickets"],
                ((p, j, y["wickets"], key) for p, j, y, key in history.bowling),
                bowling=True,
            )
            ranks["career"] = rank(
                b["wickets"],
                [
                    (y["wickets"], p["date"], key)
                    for p, j, y, key in history.bowling
                    if p["end_date"] < m["date"] and y["player_id"] == b["player_id"]
                ],
                members=history.members,
            )
            add(
                "wicket_haul",
                f"{display(b)} took {b['wickets']} for {b['conceded']} against {side}",
                f"{side} made {i['runs']}/{i['wickets']}. {outcome}.",
                f"{b['wickets']} wickets in {b['legal_balls']} legal balls.",
                "Show the wicket balls on a strip.",
                {k: v for k, v in ranks.items() if v},
                subject=other,
                pid=b["player_id"],
                strength=2,
            )
        stands = list(
            rows(
                db,
                "SELECT * FROM partnerships WHERE match_id=? AND number=? ORDER BY stand",
                args,
            )
        )
        if stands:
            best = max(stands, key=lambda r: r["runs"])
            if best["runs"] >= 100:
                pid_by_raw = {f["player"]: f["player_id"] for f in figures}
                b1 = resolve_name(best["first_batter"], pid_by_raw.get(best["first_batter"]), names)
                b2 = resolve_name(best["second_batter"], pid_by_raw.get(best["second_batter"]), names)
                add(
                    "big_stand",
                    f"{b1} and {b2} put on {best['runs']}",
                    f"They faced {best['legal_balls']} legal balls together against {other}. {outcome}.",
                    f"The stand supplied {100 * best['runs'] / i['runs']:.0f}% of {_possessive(side)} runs.",
                    "Highlight the stand on the score progression.",
                    history.compare(m, i, best["runs"], history.stands),
                    strength=2,
                )
        if m["result"] == "win" and len(played) == 2:
            seq = [p for p in previous if side in (p["team1"], p["team2"])]
            wins = side == m["winner"]
            length = 1 + streak(
                p["result"] == "win" and (p["winner"] == side) == wins for p in seq
            )
            if length >= 4 and all(
                p["date"] > q["end_date"] for p, q in pairwise(seq[:length])
            ):
                add(
                    "team_streak",
                    f"{side} {'won' if wins else 'lost'} {length} recorded matches in a row",
                    f"{outcome}. The sequence starts on {seq[length - 2]['date']}.",
                    "Ties, draws and abandoned matches break the sequence.",
                    "Show the results in date order.",
                    subject=side,
                    detail={"streak_ids": [p["match_id"] for p in seq[: length - 1]]},
                )
        if n != 1 or not standard(m):
            continue
        defended = m["winner"] == side
        same = [
            (p, j, j["runs"], p["match_id"] + "/1")
            for p, j in history.totals
            if (p["winner"] == j["team"]) == defended
        ]
        ranks = history.compare(
            m, i, i["runs"], same, low=defended, bowling=not defended
        )
        primary = ranks.get("competition" if m["level"] == "club" else "format")
        if (
            primary
            and primary["prior"] >= 20
            and primary["rank"] <= max(3, primary["prior"] // 20)
        ):
            add(
                "low_defence" if defended else "high_chase",
                f"{side} defended {i['runs']}"
                if defended
                else f"{other} chased {i['runs'] + 1}",
                f"{side} made {i['runs']}/{i['wickets']}. {other} replied with {m['second_runs']}.",
                f"Only {primary['rank'] - 1} earlier qualifying totals were {'lower and defended' if defended else 'higher and chased'} in this sample.",
                "Compare first-innings totals with the closest successful results.",
                ranks,
                subject=m["winner"],
                strength=3,
            )
        left = m["scheduled"] * 6 - m["chase_balls"]
        margin = i["runs"] - m["second_runs"]
        if (defended and 0 < margin <= 5) or (not defended and 0 <= left < 6):
            end = passage(doc["innings"][1], m["scheduled"], m["scheduled"])
            title = (
                f"{side} held on by {margin} run{'s' if margin != 1 else ''}"
                if defended
                else (
                    f"{other} won off the last ball"
                    if not left
                    else f"{other} won with {left:g} ball{'s' if left != 1 else ''} left"
                )
            )
            add(
                "close_finish",
                title,
                f"{other} needed {i['runs'] + 1} and finished on {m['second_runs']}.",
                f"The chase lasted {m['chase_balls']} legal balls.",
                "Trace runs needed after each ball.",
                subject=m["winner"],
                detail={"scheduled_final_over": end},
                strength=2,
            )
        if m["scheduled"] != 20:
            continue
        first = next(
            ((s, w) for p, j, s, w in history.openings if p["match_id"] == mid), None
        )
        if first and first[1] >= 3:
            s, w = first
            start = passage(raw, 1, 6)
            if (s, w) != (
                start["runs"] + raw.get("penalty_runs", {}).get("pre", 0),
                start["wickets"],
            ):
                continue
            earlier = [
                (p, j, v, p["match_id"] + "/1")
                for p, j, v, k in history.openings
                if k >= 3
            ]
            ranks = history.compare(m, i, s, earlier, low=True)
            recovery = recovery_stand(raw)
            detail = {
                "opening": start,
                "powerplays": raw.get("powerplays", []),
                "recovery": recovery,
                "next_runs": i["runs"] - s,
                "similar_recoveries": [
                    (p["match_id"], v, k, j["runs"], p["winner"])
                    for p, j, v, k in history.openings
                    if p["end_date"] < m["date"]
                    and p["competition"] == m["competition"]
                    and k >= 3
                    and abs(v - s) <= 5
                ][-5:],
            }
            add(
                "early_collapse",
                f"{side} went from {s}/{w} after six overs to {i['runs']}/{i['wickets']}",
                f"{side} added {i['runs'] - s} after the sixth over against {other}. {outcome}.",
                f"The longest scoreless sequence in the first six overs lasted {start['longest_dot_sequence']} balls.",
                "Plot the wickets and the largest recovery stand.",
                ranks,
                detail=detail,
                strength=3 if s <= 25 else 1,
            )
        last = next((v for p, j, v in history.finishes if p["match_id"] == mid), None)
        if last is not None and last >= 60:
            finish = passage(raw, 16, 20)
            if finish["runs"] == last:
                add(
                    "late_surge",
                    f"{side} scored {last} in the last five overs",
                    f"After 15 overs they had {i['runs'] - last - raw.get('penalty_runs', {}).get('post', 0)} against {other}. They finished on {i['runs']}/{i['wickets']}.",
                    f"{last} runs came from the final 30 legal balls. {outcome}.",
                    "Show the runs in each of the last five overs.",
                    history.compare(
                        m,
                        i,
                        last,
                        (
                            (p, j, v, p["match_id"] + "/1")
                            for p, j, v in history.finishes
                        ),
                    ),
                    detail={"finish": finish, "powerplays": raw.get("powerplays", [])},
                    strength=2,
                )
    # Match-level combined story: rare multi-century matches across innings.
    fmt = m["canonical_format"]
    mc_threshold = 2 if fmt in ("T20", "IT20") else 3 if fmt in ("ODI", "ODM") else 5
    if len(match_centuries) >= mc_threshold:
        n_c = len(match_centuries)
        count_word = {2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six"}.get(n_c, str(n_c))
        teams_with_100 = {c["team"] for c in match_centuries}
        both_sides = len(teams_with_100) >= 2
        if both_sides and m["result"] == "win" and m["winner"]:
            loser = m["team2"] if m["winner"] == m["team1"] else m["team1"]
            title = f"{count_word} centuries in one match as {m['winner']} beat {loser}"
        elif both_sides:
            title = f"{count_word} centuries in one match between {m['team1']} and {m['team2']}"
        else:
            only_team = next(iter(teams_with_100))
            opp_team = m["team2"] if only_team == m["team1"] else m["team1"]
            title = f"{count_word} {only_team} centuries in one match against {opp_team}"
        cent_list = _join_list(
            [
                f"{c['display_name']} ({c['runs']}{'*' if c['not_out'] else ''} off {c['balls']})"
                for c in match_centuries
            ]
        )
        score_txt = "; ".join(results)
        text = f"{cent_list} all hit centuries. {score_txt}."
        ranks = history.match_compare(m, n_c, history.match_centuries)
        fmt_rank = ranks.get("format")
        fmt_plain = _format_plain(m)
        if fmt_rank:
            prior_ge = (fmt_rank["rank"] - 1) + fmt_rank["prior_ties"]
            if prior_ge == 0:
                why = (
                    f"First recorded {fmt_plain} in this archive with {n_c} or more centuries "
                    f"({fmt_rank['denominator']:,} matches through this game)."
                )
            else:
                why = (
                    f"Only {prior_ge:,} of {fmt_rank['prior']:,} earlier recorded "
                    f"{fmt_plain} matches had {n_c} or more centuries."
                )
        else:
            prior_ge = None
            why = f"{n_c} individual centuries recorded in one {fmt_plain} match."
        is_mc_record = bool(fmt_rank and fmt_rank["prior"] >= 20 and fmt_rank["rank"] == 1)
        add(
            "multi_century",
            title,
            text,
            why,
            "Compare each centurion's score alongside both innings totals.",
            ranks,
            subject=m["winner"] or m["team1"],
            innings=None,
            extras=sum(
                inn["runs"]
                - sum(
                    r[0]
                    for r in rows(
                        db,
                        "SELECT runs FROM figures WHERE match_id=? AND number=? AND batted=1",
                        (mid, inn["number"]),
                    )
                )
                for inn in played
            ),
            detail={
                "centuries": match_centuries,
                "centuries_count": n_c,
                "both_sides": both_sides,
                "prior_matches_with_as_many": prior_ge,
            },
            strength=3,
            is_record=is_mc_record,
        )
    return findings


def select_matches(matches, pairs, teams, posting, losing_centuries=()):
    """Bound archive I/O, including candidates outside the fixture bubble."""
    chosen = []
    counts = Counter()
    for m in reversed(matches):
        mid = m["match_id"]
        routes = [("latest", 10)]
        if mid in pairs:
            routes.append((pairs[mid], 6))
        if m["date"][5:] == posting.isoformat()[5:]:
            routes.append(("anniversary", 4))
        if any(
            (m["gender"], m["format"], team_key(m["competition"], side)) in teams
            for side in (m["team1"], m["team2"])
        ):
            routes.append(("scheduled", 6))
            if mid in losing_centuries:
                routes.append((("century in defeat", scope(m), m["competition"]), 2))
        if any(counts[k] < cap for k, cap in routes):
            counts.update(k for k, _ in routes)
            chosen.append(m)
        if len(chosen) >= 40:
            break
    return chosen


def research(
    db,
    archives,
    today,
    *,
    ids=None,
    pairs=None,
    teams=(),
    posting=None,
    names=None,
    members=False,
):
    pairs = pairs or {}
    matches = match_rows(db, today)
    if ids is not None:
        chosen = [m for m in matches if m["match_id"] in ids]
    else:
        centuries = (
            {
                mid
                for (mid,) in rows(
                    db,
                    """
            SELECT f.match_id FROM figures f JOIN innings i USING(match_id,number)
            JOIN matches m USING(match_id) WHERE f.batted AND f.runs>=100
            AND m.result='win' AND i.opponent=m.winner AND i.forfeited=0""",
                )
            }
            if teams
            else set()
        )
        chosen = select_matches(matches, pairs, teams, posting or today, centuries)
    hashes = {m["match_id"]: m["sha256"] for m in chosen}
    docs = {}
    try:
        for mid, doc in sources(hashes, archives):
            docs[mid] = doc
            if len(docs) == len(hashes):
                break
    except (ValueError, OSError, BadZipFile):
        # Missing/changed evidence is never substituted with another revision.
        pass
    issues = {
        mid: "missing or mismatched archive" for mid in hashes.keys() - docs.keys()
    }
    if ids is not None:
        issues.update(
            {mid: "unknown, incomplete or excluded" for mid in set(ids) - hashes.keys()}
        )
    cards = []
    for group in sorted({scope(m) for m in chosen if m["match_id"] in docs}):
        history = History(db, [p for p in matches if scope(p) == group], members)
        for m in chosen:
            mid = m["match_id"]
            if scope(m) != group or mid not in docs:
                continue
            linked = any(
                (m["gender"], m["format"], team_key(m["competition"], s)) in teams
                for s in (m["team1"], m["team2"])
            )
            findings = investigate(
                db,
                history,
                m,
                docs[mid],
                names or {},
                today,
                pairs.get(mid),
                linked,
                posting,
            )
            if not findings:
                issues[mid] = "no qualifying angle or unreconciled innings"
            cards.extend(findings)
        del history
    return cards, issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="+")
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--before", type=date.fromisoformat, default=india_today())
    parser.add_argument("--members", action="store_true")
    args = parser.parse_args()
    archives = sorted(
        (args.root / "landing").glob("*/source.zip"), key=lambda p: -p.stat().st_size
    )
    with closing(
        sqlite3.connect(
            (args.root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        cards, issues = research(
            db,
            archives,
            args.before,
            ids=args.ids,
            members=args.members,
            names=load_player_names(args.root / "player-names.json"),
        )
    print(json.dumps({"stories": cards, "issues": issues}, indent=2))


if __name__ == "__main__":
    main()
