"""Shortlist stored historical leads for human review, without producing drafts."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from . import critical_insights, situations, storycraft, editorial_rank
from .eligibility import team_key
from .insight_store import RULES, past_actions
from .timing import india_today


def milestone_candidates(achievements, today):
    """Shortlist replayed competition samples for research, never career records."""
    for hit in achievements:
        age = (today - date.fromisoformat(hit["date"])).days
        if not (
            1 <= age <= 30 and hit["source"] == "figures"
            and hit["level"] == "club" and hit["format"] == "T20"
            and hit["balls_per_over"] == 6 and hit["competition"]
        ):
            continue
        for crossing in hit["crossings"]:
            metric = crossing["metric"]
            if metric not in ("runs", "fours", "sixes", "wickets") or crossing.get("pace_warning"):
                continue
            bowling = metric == "wickets"
            pace = crossing.get("bowling_pace" if bowling else "batting_pace")
            if not pace:
                continue
            # A large tie for first can hide a sample with no meaningful contrast.
            options = [
                u for u in ("innings", "balls") if u in pace
                and pace[u]["players"] >= 10 and pace[u]["rank"] <= 3
                and 2 * pace[u]["slower"] >= pace[u]["players"]
            ]
            if not options:
                continue
            unit = min(options, key=lambda u: (pace[u]["rank"], -pace[u]["slower"]))
            result = pace[unit]
            rank, players = result["rank"], result["players"]
            label = ("bowling innings" if bowling else "batting innings") if unit == "innings" else (
                "legal balls bowled" if bowling else "balls faced"
            )
            position = "joint rank" if result["tied"] else "rank"
            points = {
                "pace rank": 35 - 5 * rank,
                "comparison size": min(15, players // 2),
                "recency": max(0, 25 - age),
            }
            yield {
                "category": "Milestone research", "kind": "milestone", "subject": hit["match_id"],
                "date": hit["date"], "team": hit["team"], "gender": hit["gender"],
                "competition": hit["competition"], "format": hit["format"],
                "topic": metric, "player_id": hit["player_id"], "sha256": hit["sha256"],
                "crossing": crossing, "pace_unit": unit, "rank": rank,
                "points": points, "score": sum(points.values()), "research_only": True,
                "summary": (
                    f"{hit['player']} reached {crossing['target']:,} {metric} in "
                    f"{result['count']:,} {label} in the recorded sample. "
                    f"That was {position} {rank} of {players} qualifiers through {hit['date']}. "
                    f"{result['slower']} needed more {unit}."
                ),
            }


def preview_angle(story, matches):
    """Give a daily preview a specific, evidence-backed reason for selection."""
    if lead := story.get("edition_lead"):
        return f"The {lead['year']} season lead was checked against the reviewed edition."
    if "priority" in story:
        return (
            f"Ranked {story['topic_rank']} of {story['topic_size']} for this measure "
            f"with a sample of {story['sample']} {story['sample_unit']}."
        )
    if "headline" in story or "sample_note" in story or story["topic"].startswith(("odi-", "odm-")):
        return "A specialist performance with its own match or sample context."
    if (story["topic"] in ("runs", "wickets") and matches >= 5
            and story.get("total", 0) > 0 and 2 * story["best"] >= story["total"]):
        share = 100 * story["best"] / story["total"]
        return (
            f"One innings accounted for {share:.1f}% of this total "
            f"across {matches} contributing matches."
        )
    return None


def selection_reason(item):
    if item.get("angle"):
        return item["angle"]
    if item["kind"] == "milestone":
        return "Top three in a replayed sample with at least ten qualifiers."
    if history := item.get("comparison"):
        benchmark = {
            "partnership": "had a partnership at least this large",
            "batting_share": "had a batter contribute at least this share",
        }.get(item["topic"])
        if item["topic"] == "wicketless_control":
            if not history["hits"]:
                return (
                    f"Across {history['sample']} previous wicketless spells of the same length, "
                    "none conceded as few runs or fewer."
                )
            return (
                f"Across {history['sample']} previous wicketless spells of the same length, "
                f"{history['hits']} conceded as few runs or fewer."
            )
        if item["topic"] == "batting_share" and not history["hits"]:
            return f"No batter matched that share of the total in the previous {history['sample']} comparable innings."
        hits = history["hits"] or "None"
        return f"{hits} of {history['sample']} earlier comparable innings {benchmark}."
    lead = item["_lead"]
    topic = item["topic"]
    if topic == "partnership":
        return f"The stand accounted for {100 * lead['runs'] / lead['team_runs']:.1f}% of the innings total."
    if topic == "batting_share":
        return "One batter contributed at least 40% of a team total of 100 or more."
    if topic == "wicketless_control":
        return "The bowler conceded at most half the runs per legal ball of the other bowlers."
    if topic == "wicket_cluster":
        return "At least three wickets fell across two consecutive six-ball overs."
    if topic == "repeated_clusters":
        return f"The collapse recurred in {len(lead['matches'])} of {len(lead['eligible_matches'])} eligible matches."
    if topic == "chase_player":
        if lead["role"] == "batting":
            return "The largest individual contribution from over 16 in tracked wins needing at least 50 off 30."
        return "The most wickets from over 16 in tracked successful defences of at least 50 off 30."
    if topic == "chase_pressure":
        return "The largest requirement after 15 overs overcome in this sample of successful chases."
    if topic == "five_over_response":
        return "The comparison follows the same five overs after each qualifying collapse."
    if topic == "finishing":
        return "First innings are compared with teams that had the same wickets left after 15 overs."
    if topic == "repeat_finish":
        return "The comparison uses teammates in the same phase across multiple matches."
    if topic == "champion_windows":
        return "The comparison tracks how the champions performed across different phases of matches."
    if topic == "tour_player":
        return "The same player ranked across multiple formats on the tour."
    if item["kind"] == "tour":
        return "The result combines completed series while keeping their formats separate."
    return "A competition comparison from a checked series or tournament."


def preview_score(story, matches, latest, today):
    """Reward evidence, never infer rarity from a position in a totals table."""
    age = (today - date.fromisoformat(latest)).days
    if age < 1 or matches < 1:
        raise ValueError("Preview needs completed historical evidence")
    points = {"recency": max(0, 25 - age), "context": min(15, matches)}
    if story.get("edition_lead"):
        points["checked season lead"] = 30
    elif "priority" in story:
        points["specialist ranking"] = round(0.3 * min(100, max(0, story["priority"])))
    elif story.get("topic") in ("runs", "wickets") and preview_angle(story, matches):
        points["single innings share"] = 15
    elif "headline" in story or story.get("topic", "").startswith(("odi-", "odm-")):
        points["performance detail"] = 10
    return points


def score(lead, age):
    """Editorial weights only. No inference about significance or causation."""
    topic = lead["topic"]
    history = lead.get("comparison")
    rarity = 0
    support = 0
    if history:
        n = len(history["sample"])
        hits = history["hits"]
        if not 20 <= n <= 50 or not 0 <= hits <= n:
            raise ValueError("Invalid comparison sample")
        rarity = round(30 * (1 - hits / n) ** 8)
        support = round(15 * n / 50)
    if topic in ("batting_share", "partnership"):
        share = lead["runs"] / lead["team_runs"]
        impact = 30 * min(1, share / (0.75 if topic == "batting_share" else 1))
    elif topic == "wicketless_control":
        ratio = (
            lead["conceded"]
            * lead["other_balls"]
            / (lead["legal_balls"] * lead["other_conceded"])
        )
        impact = 30 * (1 - ratio)
    elif topic == "wicket_cluster":
        impact = 5 * lead["wickets"]
        if "recovery" in lead:
            support = 15
            impact += lead["recovery"]["runs"] / 10
    elif topic == "tour_player":
        impact = 30 - 5 * (max(s["rank"] for s in lead["stats"].values()) - 1)
        support = min(15, sum(len(s["matches"]) for s in lead["stats"].values()))
    elif topic == "tour_result":
        impact = 10
        support = min(15, len(lead["matches"]))
    elif topic == "repeat_finish":
        record = lead["record"]
        support = min(15, len(record["matches"]) * 2)
        impact = 20 * record["better"] / len(record["matches"])
    elif topic == "chase_player":
        player = lead["player"]
        impact = (
            player["runs"] / 2 if lead["role"] == "batting" else 7 * player["wickets"]
        )
        support = min(15, player["balls"])
    elif topic == "chase_pressure":
        support = min(15, len(lead["sample"]))
        impact = lead["sample"][lead["match_id"]]["need"] / 3
    elif topic == "finishing":
        top = lead["sample"]["ranked"][0]
        support = min(15, len(top["peers"]))
        impact = top["gap"]
    elif topic == "five_over_response":
        sample = lead["sample"]
        support = min(15, sample["eligible"])
        impact = 15
    elif topic == "champion_windows":
        sample = lead["sample"]
        n = len(sample["games"])
        impact = (
            3 * abs(sample["periods"][1]["margin"] - sample["periods"][0]["margin"]) / n
        )
        support = min(15, n)
    elif topic == "repeated_clusters":
        count = len(lead["eligible_matches"])
        impact = 30 * len(lead["matches"]) / count
        support = min(15, count)
    else:
        raise ValueError(f"Unknown topic {topic}")
    return {
        "rarity": rarity,
        "context": support,
        "magnitude": min(30, round(impact)),
        "recency": max(0, 25 - age),
    }


def recent_facts(root, today, platform):
    """Read the last 14 India calendar days of indexed publication records."""
    path = root / "owner-decisions.sqlite"
    if not path.is_file():
        return set()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='published_insights'"
        ).fetchone():
            return set()
        return {row[0] for row in db.execute(
            """SELECT p.fact FROM published_insights p
               JOIN decisions d USING(platform, version)
               WHERE d.action='published' AND (? IS NULL OR p.platform=?)
               AND date(d.recorded, '+330 minutes') BETWEEN ? AND ?""",
            (platform, platform, (today - timedelta(days=13)).isoformat(), today.isoformat()),
        )}


def matchup_links(catalog, fixtures, today):
    """Use both sides from one fixture, allowing international meetings across events."""
    def key(event, gender, fmt, level, balls, a, b):
        competition = None if level == "international" else event
        return gender, fmt, level, balls, competition, tuple(sorted(
            (team_key(event, a), team_key(event, b))
        ))

    pairs = {
        key(r.get("competition"), r["gender"], r["format"], r.get("level"),
            r.get("balls_per_over"), r["team"], r["opponent"])
        for r in fixtures if r.get("kind") != "evergreen" and r.get("team") and r.get("opponent")
    }
    if not pairs:
        return {}
    matches = {}
    for mid, *fields in catalog.execute(
        """SELECT match_id,competition,gender,format,level,balls_per_over,team1,team2
           FROM matches WHERE date < ?""", (today.isoformat(),)
    ):
        pair = key(*fields)
        if pair in pairs:
            matches[mid] = pair
    return matches


def match_story(data, lead):
    """Describe the recorded result without inferring cause or a normal target."""
    innings = data.get("innings", [])
    winner = data.get("winner")
    if data.get("result") != "win" or len(innings) != 2 or not winner:
        return "", 0
    first, second = innings
    if {first["team"], second["team"]} != set(data["teams"]) or winner not in data["teams"]:
        return "", 0
    scores = " vs ".join(f"{i['team']} {i['runs']}/{i['wickets']}" for i in innings)
    outcome = f"{scores}. {winner} won."
    if lead["topic"] in ("batting_share", "partnership"):
        if (lead["topic"] == "partnership" and second["team"] == winner == lead["team"]
                and second["wickets"] == 0 and second["runs"] == lead["runs"]):
            return f"{first['team']} made {first['runs']}/{first['wickets']}. {winner} won without losing a wicket.", 12
        if lead["runs"] * 2 >= lead["team_runs"]:
            if lead["team"] != winner:
                return f"{winner} still won. {scores}.", 10
            return outcome, 8
    return outcome, 0


def daily_story(data, lead, *, stage=None, scores=None, standard_target=True):
    """Compose one review angle from the same match, leaving stored leads intact."""
    outcome, points = match_story(data, lead)
    if not outcome:
        return lead["summary"], 0
    first, second = data["innings"]
    winner, side = data["winner"], lead["team"]
    topic = lead["topic"]
    final_suffix = (
        f" to win the {data.get('competition') or ''} final and the title"
        if stage == "Final" and side == winner
        else ""
    ).replace("  ", " ")
    if topic == "partnership":
        names = " and ".join(
            f"{b} ({scores[b]})" if scores and scores.get(b) else b
            for b in lead["batters"]
        )
        if points == 12:
            fmt = data.get("format")
            quota = 120 if fmt in ("T20", "IT20") else 300 if fmt in ("ODI", "ODM") else 0
            balls_used = second.get("balls") or lead.get("legal_balls") or 0
            balls_left = quota - balls_used if standard_target and quota and 0 < balls_used <= quota else None
            spare = (
                f" with {balls_left} {'ball' if balls_left == 1 else 'balls'} left"
                if balls_left is not None and balls_left > 0
                else ""
            )
            if final_suffix:
                return (
                    f"{first['team']} made {first['runs']}/{first['wickets']}. "
                    f"{names} chased {lead['runs']}{final_suffix} "
                    f"by 10 wickets{spare}.", points
                )
            return (
                f"{first['team']} made {first['runs']}/{first['wickets']}. "
                f"{names} saw {winner} home by 10 wickets{spare}, adding "
                f"{lead['runs']} in {lead['legal_balls']} legal balls.", points
            )
        if points == 10 and first["team"] == side and second["runs"] > first["runs"]:
            return (
                f"{names} put on {lead['runs']} of the {first['runs']} runs for {side}. "
                f"{winner} still won, reaching {second['runs']}/{second['wickets']} "
                f"in {second['balls']} legal balls.", points
            )
    if (topic == "batting_share" and points == 10 and side == second["team"]
            and first["runs"] > second["runs"] and 2 * lead["runs"] > second["runs"]):
        name, sep, _ = lead["summary"].partition(" scored ")
        if sep:
            return (
                f"{name} made {lead['runs']} off {lead['balls_faced']}, more than half of "
                f"the {second['runs']} runs {side} scored in reply to "
                f"{first['runs']}/{first['wickets']} from {winner}.", points
            )
    if topic == "batting_share" and side == winner == second["team"] and points:
        name, sep, _ = lead["summary"].partition(" scored ")
        if sep:
            share_pct = round(100 * lead["runs"] / lead["team_runs"], 1) if lead.get("team_runs") else 0.0
            rest = lead["team_runs"] - lead["runs"]
            if share_pct >= 60.0:
                poss = f"{side}’" if side.endswith(("s", "S")) else f"{side}’s"
                return (
                    f"{name} scored {share_pct:g}% of {poss} {lead['team_runs']} "
                    f"({lead['runs']} off {lead['balls_faced']}) as {side} beat {first['team']}. "
                    f"Everyone else, including extras, added {rest}.",
                    points,
                )
            return (
                f"{name} made {lead['runs']} off {lead['balls_faced']} as {side} beat {first['team']}. "
                f"The rest of the side, including extras, added {rest}.", points
            )
    if topic == "wicketless_control":
        name, sep, _ = lead["summary"].partition(" took no wickets")
        if sep and lead["legal_balls"] and lead["other_balls"]:
            opponent = first["team"] if first["team"] != side else second["team"]
            return (
                f"{name} went wicketless against {opponent} but conceded just {lead['conceded']} "
                f"off {lead['legal_balls']} legal balls. Per six balls, that works out to "
                f"{6 * lead['conceded'] / lead['legal_balls']:.2f} runs versus "
                f"{6 * lead['other_conceded'] / lead['other_balls']:.2f} for the other {side} bowlers.", 8
            )
    if topic == "wicket_cluster" and lead.get("recovery") and side == second["team"] != winner:
        finish = f"{second['runs']} all out" if second["wickets"] == 10 else f"{second['runs']}/{second['wickets']}"
        return (
            f"{side} lost {lead['wickets']} wickets for {lead['runs']} runs in overs "
            f"{lead['first_over']} and {lead['last_over']}. The next five brought "
            f"{lead['recovery']['runs']} without loss, but {side} finished on "
            f"{finish} in reply to {first['runs']}/{first['wickets']} from {winner}.", 12
        )
    return lead["summary"] + " " + outcome, points


def phase_angles(catalog, mid, pair, day, competition):
    """Fixed over windows, independent of competition fielding restrictions."""
    rows = catalog.execute(
        """SELECT p.number,p.phase,p.player_id,f.player,f.team,f.opponent,
                  p.legal_balls,p.conceded,p.wickets,i.legal_balls,
                  f.wickets,f.conceded,m.winner,m.result,a.team,a.runs,b.runs,b.wickets
           FROM phases p JOIN figures f USING(match_id,number,player_id)
           JOIN innings i USING(match_id,number)
           JOIN matches m USING(match_id)
           JOIN chase_targets t USING(match_id)
           JOIN innings a ON a.match_id=t.match_id AND a.number=1
           LEFT JOIN innings b ON b.match_id=t.match_id AND b.number=2
           WHERE p.match_id=? AND p.number IN (1,2) AND p.phase IN (1,3)
             AND f.team=i.opponent AND f.opponent=i.team AND i.forfeited=0
             AND a.forfeited=0 AND t.scheduled=20 AND t.target_overs=20
             AND t.method IS NULL AND t.target_runs=a.runs+1
             AND p.legal_balls<=f.legal_balls AND p.conceded<=f.conceded
             AND p.wickets<=f.wickets
           ORDER BY p.number,p.phase,p.player_id""", (mid,)
    ).fetchall()
    for (number, phase, pid, name, team, opponent, balls, runs, wk, length,
         full_wk, full_runs, winner, result, first_team, first_runs, second_runs, second_wkts) in rows:
        if not pid or not name or balls < 12 or balls > 18:
            continue
        peers = [r for r in rows if r[:2] == (number, phase) and r[2] != pid]
        rest, charged, others = (sum(r[i] for r in peers) for i in (6, 7, 8))
        if length > 120 or rest + balls != (36 if phase == 1 else 30) or length < (36 if phase == 1 else 120):
            continue
        extra_bits = []
        if full_wk > wk or full_runs > runs:
            extra_bits.append(f"He finished with {full_wk}-{full_runs}." if pair[0] == "male" else f"Finished with {full_wk}-{full_runs}.")
        if result == "win" and winner and second_runs is not None:
            if winner == first_team and first_runs is not None:
                margin = f"{first_runs - second_runs} runs"
            elif second_wkts is not None:
                margin = f"{10 - second_wkts} wickets"
            else:
                margin = ""
            if margin:
                extra_bits.append(f"{winner} won by {margin}.")
        suffix = (" " + " ".join(extra_bits)) if extra_bits else ""
        if phase == 1:
            if wk < 2 or wk < others or runs * rest > charged * balls:
                continue
            topic, window = "early_wickets", "overs 1-6"
            headline = (
                f"{name} took {wk}-{runs} in the first six overs, finished {full_wk}-{full_runs}"
                if (full_wk > wk or full_runs > runs)
                else f"{name} took {wk}-{runs} in the first six overs against {opponent}"
            )
            summary = (f"{name} bowled {balls} of the first 36 legal balls against {opponent} "
                       f"and took {wk} for {runs}.{suffix}")
            reason = (f"The other {team} bowlers took {others} "
                      f"{'wicket' if others == 1 else 'wickets'} for {charged} in that stretch.")
        else:
            if runs > balls or charged == 0 or 2 * runs * rest > charged * balls:
                continue
            topic, window = "death_bowling", "overs 16-20"
            headline = f"{name} conceded {runs} off {balls} in the final five overs"
            summary = (f"In the final five overs against {opponent}, {name} conceded "
                       f"{runs} off {balls} legal balls. The other {team} bowlers gave up "
                       f"{charged} off {rest}.{suffix}")
            reason = (f"{name} conceded {6 * runs / balls:.2f} runs per over while teammates "
                      f"conceded {6 * charged / rest:.2f} in the same phase.")
        points = {"complete phase": 15, "wickets": min(30, 10 * wk),
                  "economy gap": min(30, round(5 * (charged * 6 / rest - runs * 6 / balls)))}
        yield dict(kind="bowling", category="Bowling research", topic=topic, window=window,
                   headline=headline,
                   subject=mid, team=team, player_id=pid, gender=pair[0], format=pair[1],
                   competition=competition, date=day, matchup=pair, fixture_link=True,
                   competition_link=False, rank=1, summary=summary, angle=reason, points=points,
                   score=sum(points.values()), research_only=True, matches=[mid], first=day,
                   spells=[dict(match=mid, innings=number, balls=balls, runs=runs, wickets=wk,
                                other_balls=rest, other_runs=charged, other_wickets=others)])


def bowling_angles(catalog, pairs, today):
    """Research only. Compare credited wickets and charged runs in matched innings."""
    groups = {}
    cutoff = today.replace(year=today.year - 5, day=28 if (today.month, today.day) == (2, 29) else today.day)
    for mid, pair in pairs.items():
        gender, fmt, level, balls, event, _ = pair
        if fmt != "T20" or balls != 6:
            continue
        rows = catalog.execute(
            """SELECT m.date,m.competition,f.team,f.opponent,f.player_id,f.player,
                      f.legal_balls,f.conceded,f.wickets,i.legal_balls
               FROM figures f JOIN matches m USING(match_id)
               JOIN innings i USING(match_id,number)
               WHERE f.match_id=? AND m.date>=? AND f.number IN (1,2)
                 AND i.opponent=f.team AND i.team=f.opponent AND i.forfeited=0
                 AND NOT EXISTS (SELECT 1 FROM lineup_conflicts WHERE match_id=m.match_id)
               ORDER BY f.number,f.player_id""", (mid, cutoff.isoformat())
        ).fetchall()
        if rows:
            yield from phase_angles(catalog, mid, pair, rows[0][0], rows[0][1])
        for day, competition, team, opponent, pid, name, legal, cost, wickets, total in rows:
            if not pid or not name or legal < 12 or total - legal < 36:
                continue
            others = [r for r in rows if r[2] == team and r[4] != pid]
            rest = sum(r[6] for r in others)
            if rest + legal != total:
                continue
            charged = sum(r[7] for r in others)
            other_wickets = sum(r[8] for r in others)
            key = (pair, team_key(event, team), pid)
            groups.setdefault(key, []).append((day, mid, name, team, opponent, legal, cost,
                                               wickets, rest, charged, other_wickets, competition))
    for (pair, _, pid), spells in groups.items():
        spells.sort()
        samples = [[s] for s in spells if s[7] >= 3]
        if pair[2] == "club" and len({s[1] for s in spells}) == len(spells) >= 3:
            samples.append(spells)
        for sample in samples:
            day, mid, name, team, opponent, *_ = sample[-1]
            legal, cost, wickets, rest, charged, others = (
                sum(s[i] for s in sample) for i in range(5, 11)
            )
            n = len(sample)
            if n > 1:
                if legal < 54 or wickets < 5 or sum(s[7] > 0 for s in sample) < 3:
                    continue
                if 2 * wickets * rest < 3 * others * legal:
                    continue
                topic = "bowling_matchup"
                headline = f"{name} took {wickets} wickets in {n} games against {opponent}"
                summary = (f"{name} took {wickets} wickets in {legal} legal balls for {team} "
                           f"against {opponent} across {n} qualifying games. "
                           f"That is a wicket every {legal / wickets:.1f} balls.")
                reason = (f"Other {team} bowlers needed {rest / others:.1f} balls per wicket "
                          "in those innings." if others else f"No other {team} bowler took a wicket in those innings.")
            else:
                if cost * rest > charged * legal or wickets < others:
                    continue
                topic = "strike_bowling"
                headline = f"{name} took {wickets}-{cost} against {opponent}"
                summary = (f"{name} took {wickets} for {cost} in {legal} legal balls against {opponent}. "
                           f"The other {team} bowlers conceded {charged} in {rest} legal balls "
                           f"and took {others} {'wicket' if others == 1 else 'wickets'}.")
                reason = f"{wickets} of {wickets + others} bowler-credited wickets from {legal} of {legal + rest} legal balls."
            points = {"wicket share": round(40 * wickets / (wickets + others)),
                      "sample": min(20, 5 * n), "wickets": min(25, 5 * wickets),
                      "recency": max(0, 10 - (today - date.fromisoformat(day)).days // 90)}
            yield dict(kind="bowling", category="Bowling research", topic=topic,
                       headline=headline,
                       subject=mid if n == 1 else f"{pid}-{mid}", team=team, player_id=pid,
                       gender=pair[0], format=pair[1], competition=sample[-1][-1], date=day,
                       matchup=pair, fixture_link=True, competition_link=False, rank=1,
                       summary=summary, angle=reason, points=points, score=sum(points.values()),
                       research_only=True, matches=[s[1] for s in sample], first=sample[0][0],
                       spells=[dict(match=s[1], balls=s[5], runs=s[6], wickets=s[7],
                                    other_balls=s[8], other_runs=s[9], other_wickets=s[10]) for s in sample])


def fixture_matchups(catalog, pairs, today):
    """Discover active head-to-head batter-vs-bowler matchups for scheduled fixtures."""
    if not pairs:
        return
    cutoff = today.replace(
        year=today.year - 5,
        day=28 if (today.month, today.day) == (2, 29) else today.day,
    ).isoformat()
    active_since = (today - timedelta(days=540)).isoformat()
    by_pair = {}
    for mid, pair in pairs.items():
        gender, fmt, level, balls_per_over, event, _ = pair
        if fmt not in ("T20", "IT20", "ODI", "ODM") or balls_per_over != 6:
            continue
        by_pair.setdefault(pair, []).append(mid)
    for pair, mids in by_pair.items():
        gender, fmt, level, _, event, _ = pair
        placeholders = ",".join("?" for _ in mids)
        rows = catalog.execute(
            f"""SELECT m.match_id, m.date, m.competition,
                       f.player_id, f.player, f.team, f.opponent,
                       d.bowler_id, d.bowler, d.runs, d.balls, d.dismissals
                FROM duels d
                JOIN matches m USING(match_id)
                JOIN innings i ON i.match_id=d.match_id AND i.number=d.number
                JOIN figures f ON f.match_id=d.match_id AND f.number=d.number AND f.player_id=d.batter_id
                WHERE d.match_id IN ({placeholders})
                  AND m.date >= ? AND m.date < ?
                  AND i.forfeited = 0
                  AND NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)
                ORDER BY m.date, m.match_id""",
            (*mids, cutoff, today.isoformat()),
        ).fetchall()
        if not rows:
            continue
        duel_agg = {}
        batter_by_match = {}
        candidate_pids = set()
        for mid, day, comp, bat_id, bat_name, bat_team, bowl_team, bowl_id, bowl_name, r, b, w in rows:
            if not bat_id or not bowl_id or not bat_name or not bowl_name:
                continue
            bkey = (bat_id, team_key(event, bat_team), team_key(event, bowl_team), mid)
            bt = batter_by_match.setdefault(bkey, [0, 0, 0])
            bt[0] += r
            bt[1] += b
            bt[2] += w
            dkey = (bat_id, bowl_id, team_key(event, bat_team), team_key(event, bowl_team))
            agg = duel_agg.setdefault(
                dkey,
                {
                    "batter_id": bat_id,
                    "batter": bat_name,
                    "batter_team": bat_team,
                    "bowler_id": bowl_id,
                    "bowler": bowl_name,
                    "bowler_team": bowl_team,
                    "runs": 0,
                    "balls": 0,
                    "dismissals": 0,
                    "matches": set(),
                    "dates": [],
                    "competition": comp,
                },
            )
            agg["runs"] += r
            agg["balls"] += b
            agg["dismissals"] += w
            agg["matches"].add(mid)
            agg["dates"].append(day)
            agg["competition"] = comp
            agg["batter"] = bat_name
            agg["bowler"] = bowl_name
            agg["batter_team"] = bat_team
            agg["bowler_team"] = bowl_team
            candidate_pids.add(bat_id)
            candidate_pids.add(bowl_id)

        # Keep only matchups where both players are recently active for their scheduled sides.
        active = set()
        if candidate_pids:
            pid_list = sorted(candidate_pids)
            p_ph = ",".join("?" for _ in pid_list)
            for pid, side_team in catalog.execute(
                f"""SELECT DISTINCT f.player_id, f.team
                    FROM figures f JOIN matches m USING(match_id)
                    WHERE f.player_id IN ({p_ph})
                      AND m.date >= ? AND m.date < ?
                      AND m.gender = ? AND m.level = ?""",
                (*pid_list, active_since, today.isoformat(), gender, level),
            ):
                active.add((pid, team_key(event, side_team)))

        scope_label = (
            event
            if level == "club" and event
            else f"{'women' if gender == 'female' else 'men'}'s {'T20I' if fmt in ('T20', 'IT20') else fmt}"
        )
        qualified = []
        for dkey, agg in duel_agg.items():
            bat_id, bowl_id, bat_tk, bowl_tk = dkey
            if (bat_id, bat_tk) not in active or (bowl_id, bowl_tk) not in active:
                continue
            balls = agg["balls"]
            games = len(agg["matches"])
            if balls < 24 or games < 3:
                continue
            runs = agg["runs"]
            wkts = agg["dismissals"]
            sr = round(100.0 * runs / balls, 1)
            avg = round(runs / wkts, 1) if wkts else None
            bowler_edge = wkts >= 3 and ((runs / wkts) <= 22.0 or (balls / wkts) <= 15.0)
            batter_edge = runs >= 45 and sr >= 150.0 and wkts <= 2
            if not (bowler_edge or batter_edge):
                continue
            edge = "bowler" if bowler_edge else "batter"
            tot_r = tot_b = tot_w = 0
            for m_id in agg["matches"]:
                bm = batter_by_match.get((bat_id, bat_tk, bowl_tk, m_id))
                if bm:
                    tot_r += bm[0]
                    tot_b += bm[1]
                    tot_w += bm[2]
            other_runs = tot_r - runs
            other_balls = tot_b - balls
            other_wkts = tot_w - wkts
            other_sr = round(100.0 * other_runs / other_balls, 1) if other_balls else None
            dates = sorted(agg["dates"])
            first_day, last_day = dates[0], dates[-1]
            span = first_day[:4] if first_day[:4] == last_day[:4] else f"{first_day[:4]}–{last_day[:4]}"
            bat_name, bowl_name = agg["batter"], agg["bowler"]
            bat_team, bowl_team = agg["batter_team"], agg["bowler_team"]
            if edge == "bowler":
                strength = 3 if (wkts >= 4 and ((runs / wkts) <= 15.0 or (balls / wkts) <= 10.0)) else 2
                headline = f"{bowl_name} has dismissed {bat_name} {wkts} times in {balls} balls"
                summary = (
                    f"Across {games} {scope_label} meetings ({span}), {bowl_name} ({bowl_team}) "
                    f"has dismissed {bat_name} ({bat_team}) {wkts} times in {balls} balls "
                    f"for {runs} runs (average {avg:.1f}, SR {sr:.1f})."
                )
                if other_balls >= 24 and other_sr is not None:
                    summary += (
                        f" Against all other {bowl_team} bowlers in those games, {bat_name} "
                        f"scored {other_runs} off {other_balls} (SR {other_sr:.1f}, "
                        f"{other_wkts} {'dismissal' if other_wkts == 1 else 'dismissals'})."
                    )
                angle = (
                    f"Dismissed once every {balls / wkts:.1f} balls across {games} meetings "
                    f"between scheduled opponents."
                )
                rank_key = (strength, wkts, -(runs / wkts), balls)
            else:
                strength = 3 if (sr >= 180.0 and runs >= 50 and games >= 4) else 2
                headline = f"{bat_name} strikes at {sr:.1f} against {bowl_name} ({runs} off {balls})"
                summary = (
                    f"Across {games} {scope_label} meetings ({span}), {bat_name} ({bat_team}) "
                    f"has scored {runs} off {balls} balls against {bowl_name} ({bowl_team}) "
                    f"at SR {sr:.1f} ({wkts} {'dismissal' if wkts == 1 else 'dismissals'})."
                )
                if other_balls >= 24 and other_sr is not None:
                    summary += (
                        f" Against all other {bowl_team} bowlers in those games, {bat_name} "
                        f"struck at {other_sr:.1f} ({other_runs} off {other_balls})."
                    )
                angle = (
                    f"{runs} runs off {balls} balls (SR {sr:.1f}) across {games} meetings "
                    f"between scheduled opponents."
                )
                rank_key = (strength, sr, runs, balls)

            ev = {
                "batter_id": bat_id,
                "batter": bat_name,
                "batter_team": bat_team,
                "bowler_id": bowl_id,
                "bowler": bowl_name,
                "bowler_team": bowl_team,
                "runs": runs,
                "balls": balls,
                "dismissals": wkts,
                "games": games,
                "sr": sr,
                "avg": avg,
                "edge": edge,
                "other_runs": other_runs,
                "other_balls": other_balls,
                "other_dismissals": other_wkts,
                "other_sr": other_sr,
                "match_ids": sorted(agg["matches"]),
            }
            points = {
                "sample": min(25, balls // 2 + games * 2),
                "edge": 30 if strength == 3 else 20,
                "recency": max(0, 15 - (today - date.fromisoformat(last_day)).days // 60),
            }
            qualified.append(
                (
                    edge,
                    rank_key,
                    dict(
                        kind="matchup",
                        category="Player matchup",
                        topic="player_matchup",
                        headline=headline,
                        subject=f"{bat_id}-vs-{bowl_id}",
                        team=bowl_team if edge == "bowler" else bat_team,
                        player_id=bowl_id if edge == "bowler" else bat_id,
                        gender=gender,
                        format="T20" if fmt == "IT20" else fmt,
                        competition=agg["competition"] or event,
                        date=last_day,
                        first=first_day,
                        matchup=pair,
                        fixture_link=True,
                        competition_link=False,
                        rank=1,
                        strength=strength,
                        summary=summary,
                        angle=angle,
                        points=points,
                        score=sum(points.values()),
                        research_only=True,
                        matches=sorted(agg["matches"]),
                        evidence=[ev],
                    ),
                )
            )
        if not qualified:
            continue
        # Keep up to 2 best head-to-head duels per fixture pair (prefer 1 bowler + 1 batter edge).
        picked = []
        for want_edge in ("bowler", "batter"):
            subset = [q for q in qualified if q[0] == want_edge]
            if subset:
                picked.append(max(subset, key=lambda q: q[1]))
        if len(picked) < 2:
            chosen_keys = {p[2]["subject"] for p in picked}
            rest_q = sorted(
                (q for q in qualified if q[2]["subject"] not in chosen_keys),
                key=lambda q: q[1],
                reverse=True,
            )
            picked.extend(rest_q[: 2 - len(picked)])
        for _, _, item in picked:
            yield item


def competition_links(catalog, fixtures, today):
    """Match recent historical evidence to a scheduled side, never infer live status."""
    sides = {}
    for row in fixtures:
        if row.get("kind") == "evergreen" or not row.get("competition"):
            continue
        scope = tuple(row.get(k) for k in (
            "competition", "gender", "format", "level", "balls_per_over"
        ))
        for side in ("team", "opponent"):
            if row.get(side):
                sides.setdefault(scope, set()).add(team_key(scope[0], row[side]))
    if not sides:
        return {}
    links = {}
    for mid, a, b, *scope in catalog.execute(
        """SELECT match_id,team1,team2,competition,gender,format,level,balls_per_over
           FROM matches WHERE date>=? AND date<?""",
        ((today - timedelta(days=30)).isoformat(), today.isoformat()),
    ):
        linked = sides.get(tuple(scope), set()).intersection((team_key(scope[0], a), team_key(scope[0], b)))
        if linked:
            links[mid] = linked
    return links


def story_subject(c):
    if c["kind"] == "linked" and len(c["matches"]) == 1:
        return "match", c["matches"][0]
    if c["kind"] == "bowling" and len(c["matches"]) == 1:
        return "match", c["subject"]
    if c["kind"] == "critical" and c["topic"] == "repeat_pattern":
        return "pattern", c["subject"]
    if c["kind"] == "critical" and c["topic"] in ("toss_bias", "knockout_split", "form_cycle"):
        return "descriptive", c["subject"]
    kind = "match" if c["kind"] in ("milestone", "discovery", "critical", "archive") else c["kind"]
    return kind, c["subject"]


def story_angle(topic):
    return editorial_rank.story_family(topic)


def review_history(root, today):
    subjects = set()
    penalties = Counter()
    for age in range(1, 8):
        day = (today - timedelta(days=age)).isoformat()
        path = root / "idea-history" / (day + ".json")
        if path.is_file():
            history = json.loads(path.read_text(encoding="utf8"))
            if isinstance(history, list):  # Earlier snapshots saved only subjects.
                history = {"subjects": history, "topics": []}
            subjects.update(tuple(row) for row in history["subjects"])
            if age <= 3:
                for angle in {story_angle(topic) for topic in history["topics"]}:
                    penalties[angle] += (12, 6, 3)[age - 1]
    return subjects, penalties


def reviewed_subjects(root, today):
    return review_history(root, today)[0]


def shortlist(
    root, limit=5, term="", platform=None, days=None, *, mix=False, fixtures=(), recent=None, scheduled=(), achievements=(), archives=(), review_day=None,
    replay_day=None, model_cache=None, policy=None, bilateral_allowlist=None
):
    if not 1 <= limit <= 10:
        raise ValueError("Choose 1 to 10 leads")
    if days is not None and days < 1:
        raise ValueError("Use a positive lookback")
    today = replay_day or india_today()
    if replay_day and (scheduled or achievements or (review_day and review_day != replay_day)):
        raise ValueError("Historical replay accepts fixture metadata only for the replay day")
    if replay_day:
        review_day = replay_day
    queue_path = root / "recap-queue.json"
    if not replay_day and (root / "recap-series.json").exists() and not queue_path.is_file():
        raise ValueError("Refresh the configured recap queue first")
    queue = (
        json.loads(queue_path.read_text(encoding="utf8"))
        if not replay_day and queue_path.is_file()
        else {}
    )
    reviewed = not replay_day and (root / "owner-decisions.sqlite").is_file()
    if replay_day:
        recent = set()
    if recent is None:
        recent = recent_facts(root, today, platform)
    teams = {
        (r["gender"], r["format"], team_key(r.get("competition"), team))
        for r in fixtures
        if r.get("kind") != "evergreen"
        for team in (r.get("team"), r.get("opponent"))
        if team
    }
    reviews = storycraft.feedback(root) if mix and not replay_day else {}
    diagnostics = {}
    preferences = storycraft.preferences(reviews)
    discovery, diagnosis = [], {}
    critical = []
    archive = []
    library = []
    candidates = []
    queue_meta = {}
    stage_map = {}
    unbeaten_scores = {}
    standard_targets = set()
    match_lookup = {}
    coverage_index = None
    active_policy = None
    if replay_day is None or policy is not None or bilateral_allowlist is not None:
        from .competition_policy import load_policy as _load_policy
        active_policy = (
            policy.with_allowlist(bilateral_allowlist)
            if policy is not None
            else _load_policy(root, bilateral_allowlist=bilateral_allowlist)
        )
    with closing(
        sqlite3.connect(
            (root / "insights.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        db.execute("BEGIN")
        sync = db.execute(
            "SELECT synced,catalog_version,rules FROM checkpoint"
        ).fetchone()
        if not sync or sync[2] != RULES:
            raise ValueError("Refresh the insight repository first")
        with closing(
            sqlite3.connect(
                (root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True
            )
        ) as catalog:
            catalog.execute("BEGIN")
            if replay_day:
                from .research_cutoff import restrict
                restrict(catalog, db, today.isoformat())
            latest = catalog.execute("SELECT max(date) FROM matches").fetchone()[0]
            if catalog.execute("SELECT version FROM checkpoint").fetchone() != (
                sync[1],
            ):
                raise ValueError("Insight repository is behind the catalog")
            linked = competition_links(catalog, fixtures, today)
            pairs = matchup_links(catalog, fixtures, today) if mix else {}
            # Older research catalogs lack the completion dates required by the evidence gate.
            editorial = mix and catalog.execute("PRAGMA user_version").fetchone()[0] >= 9
            if editorial:
                from .record_research import research
                from .player_names import load_player_names
                config = editorial_rank.settings(root)
                completed = dict(catalog.execute("SELECT match_id,end_date FROM match_dates"))
                standard_targets = {mid for mid, in catalog.execute(
                    """SELECT match_id FROM chase_targets t JOIN innings i USING(match_id)
                       JOIN matches m USING(match_id)
                       WHERE i.number=1 AND m.balls_per_over=6 AND t.method IS NULL
                       AND t.target_runs=i.runs+1 AND t.scheduled=t.target_overs
                       AND t.scheduled=CASE WHEN m.format IN ('T20','IT20') THEN 20
                                            WHEN m.format IN ('ODI','ODM') THEN 50 END""")}
                valid = dict(catalog.execute(
                    """SELECT m.match_id,m.sha256 FROM matches m JOIN match_dates d USING(match_id)
                       WHERE d.end_date>=m.date AND d.end_date<?
                       AND NOT EXISTS (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)""",
                    (today.isoformat(),)))
            bowling = list(bowling_angles(catalog, pairs, today)) if not (term or days) else []
            matchups = list(fixture_matchups(catalog, pairs, today)) if (mix and not (term or days)) else []
            if mix and archives and not (term or days):
                facts, diagnosis = situations.research(
                    catalog, archives, pairs, today, situations.Rules.load(root))
                discovery, diagnosis["rejected"] = storycraft.evaluate(facts, pairs)
            if mix and not (term or days):
                critical = critical_insights.daily_candidates(
                    catalog, pairs, linked, teams, today, archives, fixtures=fixtures,
                    diagnostics=diagnostics if editorial else None, model_cache=model_cache
                )
                if editorial and archives:
                    archive, diagnosis["archive_issues"] = research(
                        catalog,archives,today,pairs=pairs,teams=teams,posting=review_day,
                        names=load_player_names(root/"player-names.json"))
            queue_ids = sorted({
                f["match_id"]
                for group in ("series", "tours")
                for entry in queue.get(group, {}).values()
                for f in entry.get("fixtures", [])
                if "match_id" in f
            })
            if queue_ids:
                queue_meta = {
                    mid: (g, fmt)
                    for mid, g, fmt in catalog.execute(
                        "SELECT match_id, gender, format FROM matches "
                        "WHERE match_id IN (SELECT value FROM json_each(?))",
                        (json.dumps(queue_ids),),
                    )
                }
            if catalog.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='match_context'"
            ).fetchone():
                stage_map = {
                    mid: stage
                    for mid, stage in catalog.execute(
                        "SELECT match_id, stage FROM match_context WHERE stage IS NOT NULL"
                    )
                }
            if mix:
                for mid, player, runs, outs in catalog.execute(
                    """SELECT f.match_id, f.player, f.runs, f.outs
                       FROM figures f
                       JOIN innings i ON i.match_id=f.match_id AND i.number=f.number
                       WHERE i.number=2 AND i.wickets=0 AND i.forfeited=0 AND f.batted=1"""
                ):
                    unbeaten_scores.setdefault(mid, {})[player] = f"{runs}{'*' if outs == 0 else ''}"
            if active_policy is not None:
                from .coverage_profile import CoverageIndex, build_coverage_profiles

                for mid, comp, lvl, ssn, t1, t2 in catalog.execute(
                    "SELECT match_id, competition, level, season, team1, team2 FROM matches"
                ):
                    match_lookup[mid] = {"competition": comp, "level": lvl, "season": ssn, "team1": t1, "team2": t2}
                coverage_index = CoverageIndex(
                    build_coverage_profiles(
                        catalog,
                        policy=active_policy,
                        archives=archives,
                        as_of=today,
                    )
                )
        for kind, key, revision, payload in db.execute(
            "SELECT kind,subject,id,payload FROM latest"
        ):
            data = json.loads(payload)
            if data["state"] != "ready" or not data["insights"]:
                continue
            queued = queue.get(
                {"match": "matches", "tour": "tours", "series": "series"}[kind], {}
            ).get(key)
            if kind != "match" and queued is None:
                continue
            if queued is not None and queued != data:
                continue
            day = (
                data["date"]
                if kind == "match"
                else max(f["date"] for f in data["fixtures"] if f["state"] == "ready")
            )
            age = (today - date.fromisoformat(day)).days
            if age <= 0 or (days is not None and age > days):
                continue
            event = data.get("competition") or (key if kind != "match" else "")
            item_gender = data.get("gender")
            item_format = data.get("format")
            if kind != "match" and (item_gender is None or item_format is None):
                meta_pairs = [
                    queue_meta[f["match_id"]]
                    for f in data.get("fixtures", [])
                    if f.get("match_id") in queue_meta
                ]
                if meta_pairs:
                    genders = {g for g, _ in meta_pairs if g}
                    formats = {fmt for _, fmt in meta_pairs if fmt}
                    if item_gender is None and len(genders) == 1:
                        item_gender = next(iter(genders))
                    if item_format is None and formats:
                        item_format = next(iter(formats)) if len(formats) == 1 else "multi-format"
            for rank, lead in enumerate(data["insights"], 1):
                text = " ".join(
                    [key, event, *data.get("teams", []), lead["summary"], lead["topic"]]
                )
                if term.casefold() not in text.casefold():
                    continue
                points = score(lead, age)
                relevant = (
                    item_gender,
                    item_format,
                    team_key(event, lead["team"]),
                ) in teams
                story = {}
                stage = stage_map.get(key) if kind == "match" else None
                if mix and kind == "match":
                    summary, impact = daily_story(
                        data, lead, stage=stage, scores=unbeaten_scores.get(key),
                        standard_target=not editorial or key in standard_targets,
                    )
                    story = {"summary": summary, "story_points": impact, "matchup": pairs.get(key), "stage": stage}
                history = lead.get("comparison")
                candidates.append(
                    {
                        "fixture_link": relevant,
                        "competition_link": kind == "match" and team_key(event, lead["team"])
                        in linked.get(key, ()),
                        "kind": kind,
                        "subject": key,
                        "revision": revision,
                        "sha256": data.get("sha256"),
                        "matches": [key] if kind == "match" else [
                            f["match_id"] for f in data["fixtures"] if f.get("state")=="ready" and f.get("match_id")],
                        "rank": rank,
                        "in_recap_queue": queued is not None,
                        "suggested_format": "comparison pair"
                        if history and points["rarity"] >= 15
                        else "single",
                        "date": day,
                        "competition": event,
                        "gender": item_gender,
                        "format": item_format,
                        "topic": lead["topic"],
                        "player_id": lead.get("player_id"),
                        "team": lead["team"],
                        "summary": lead["summary"],
                        **story,
                        "points": points,
                        "score": sum(points.values()),
                        "comparison": {
                            "criterion": {
                                "partnership": "innings with an equal or larger stand (100+ team runs)",
                                "batting_share": "innings with an equal or higher individual share (100+ team runs)",
                                "wicketless_control": "wicketless performances conceding as few or fewer in the same legal balls",
                            }[lead["topic"]],
                            "innings": lead["innings"],
                            "first": history["sample"][-1]["date"],
                            "last": history["sample"][0]["date"],
                            "hits": history["hits"],
                            "sample": len(history["sample"]),
                            "evidence_ids": [s.get("id") for s in history["sample"]],
                            "verified": all(s.get("sha256") and valid.get(s.get("id"))==s["sha256"]
                                            and s["date"]<day and completed[s["id"]]<day
                                            for s in history["sample"]) if editorial else None,
                        }
                        if history
                        else None,
                        "_lead": lead if editorial or reviewed or recent or (
                            mix and not history and lead["topic"] in ("partnership", "repeated_clusters", "chase_player")
                        ) else None,
                        "past_exports": [],
                    }
                )
    if reviewed:
        past_actions(root, candidates)
    pool = [
        c
        for c in candidates
        if not any(
            platform is None or a["platform"] == platform for a in c["past_exports"]
        )
    ]
    if recent:
        from .approval import claim_keys

        for candidate in pool:
            lead = candidate["_lead"]
            variants = [lead]
            if "comparison" in lead:
                variants.append({k: v for k, v in lead.items() if k != "comparison"})
            if recent.intersection(claim_keys(variants)):
                candidate["recent_publication_penalty"] = 12
    # Publication history for calendar stories was checked during planning.
    pool.extend(scheduled)
    if recent:
        overlap = {c["subject"] for c in candidates if c.get("recent_publication_penalty")}
        for item in bowling + matchups + discovery + critical + archive:
            ids = item.get("matches") or [s["match_id"] for s in item.get("evidence",[]) if "innings" in s]
            if overlap.intersection(ids):
                item["recent_publication_penalty"] = 12
    pool.extend(bowling)
    pool.extend(matchups)
    pool.extend(discovery)
    pool.extend(critical)
    exported = {c["subject"] for c in candidates if c["kind"]=="match" and any(
        platform is None or a["platform"]==platform for a in c["past_exports"])}
    pool.extend(c for c in archive if c["subject"] not in exported)
    milestones = list(milestone_candidates(achievements, today))
    for candidate in milestones:
        team = team_key(candidate["competition"], candidate["team"])
        candidate["fixture_link"] = (candidate["gender"], candidate["format"], team) in teams
        candidate["competition_link"] = team in linked.get(candidate["subject"], ())
    pool.extend(milestones)
    seen, topic_costs = review_history(root, review_day or today) if mix and not replay_day else (set(), Counter())
    excluded = {story_subject(c) for c in pool if story_subject(c) in seen} if seen else set()
    if excluded:
        pool = [c for c in pool if story_subject(c) not in excluded]
    coverage_suppressions = Counter()
    suppressed_samples = []
    catalog_lag = (today - date.fromisoformat(latest)).days if latest else None
    if active_policy is not None and coverage_index is not None:
        from .coverage_guardrails import evaluate_insight

        guarded = []
        for c in pool:
            ok, annotated, reason = evaluate_insight(
                c,
                policy=active_policy,
                coverage_index=coverage_index,
                match_lookup=match_lookup,
                catalog_lag_days=catalog_lag,
            )
            if ok and annotated is not None:
                guarded.append(annotated)
            elif reason:
                coverage_suppressions[reason] += 1
                if len(suppressed_samples) < 25:
                    suppressed_samples.append(
                        {
                            "subject": c.get("subject"),
                            "competition": c.get("competition"),
                            "topic": c.get("topic"),
                            "kind": c.get("kind"),
                            "reason": reason,
                        }
                    )
        pool = guarded
    eligible = len(pool)
    offered = Counter(c["kind"] for batch in (candidates, scheduled, milestones, bowling, matchups, discovery, critical, archive)
                      for c in batch)
    admitted = Counter(c["kind"] for c in pool)
    holds = Counter()
    reviewed_topics = {r["topic"] for r in reviews.values()}
    for item in pool:
        if preferences.get(item["topic"]):
            item["editorial_adjustment"] = preferences[item["topic"]]
        if item["topic"] in reviewed_topics:
            if editorial:
                item.setdefault("previous_key", storycraft.fingerprint(item))
                continue
            mark = storycraft.review_mark(item, reviews)
            if mark in ("explore", "interesting", "unclear"):
                item["editorial_adjustment"] = {"explore": 6, "interesting": 3, "unclear": -6}[mark]
    selected = []
    counts = Counter()

    def source(c):
        if c["kind"] == "discovery":
            return "discovery", c["category"]
        return c["kind"], c.get("in_recap_queue")

    def adjustments(c):
        result = {}
        if topic_costs and (cost := topic_costs[story_angle(c["topic"])]):
            result["recently reviewed angle"] = -cost
        if c.get("editorial_adjustment"):
            result["editorial feedback"] = c["editorial_adjustment"]
        if c.get("recent_publication_penalty"):
            result["recent publication"] = -c["recent_publication_penalty"]
        if pair := c.get("matchup"):
            result["same opponents"] = 25
            if counts["matchup", pair]:
                result["repeated matchup"] = -12 * counts["matchup", pair]
        elif c["fixture_link"]:
            result["scheduled team"] = (
                18 if c["topic"] in ("repeat_pattern", "toss_bias", "knockout_split", "form_cycle") else 12
            )
        if mix and c["kind"] == "match":
            if c["story_points"]:
                result["story context"] = c["story_points"]
            if c["points"]["rarity"]:
                result["rarity discount"] = -round(c["points"]["rarity"] / 3)
        if c.get("is_record"):
            result["competition record"] = 14
        if c.get("stage") == "Final" and (
            c["date"] >= recent_final or c["fixture_link"] or c.get("matchup")
        ):
            result["final / title"] = 14
        if c["competition_link"]:
            result["recent competition"] = 6
        if discovery and pairs and c["kind"] == "match" and not c.get("matchup"):
            if not c["fixture_link"]:
                if c["date"] < year_ago:
                    result["older outside fixture"] = -20
                else:
                    result["outside fixture"] = -12
            elif c["date"] < year_ago:
                result["older meeting with another opponent"] = -18
        if c["kind"] == "discovery" and c.get("matchup") and c["topic"] in (
                "duel", "squeeze", "counterattack", "breaker", "last_ball", "rebuild"):
            result["specific match situation"] = 10
        if c["kind"] == "critical" and (thread := c.get("deep_thread")) and thread.get("eligible"):
            result["compound thread"] = 8 if thread["card_count"] >= 4 else 5
        for k, weight in (("topic", 12), ("team", 10), ("competition", 6), ("gender", 3)):
            value = team_key(c["competition"], c[k]) if k == "team" else c[k]
            if value and counts[k, value]:
                result["repeated " + k] = -weight * counts[k, value]
        if mix and counts["source", source(c)]:
            weight = 5 if c["kind"] in ("discovery", "critical") else 12
            result["repeated category"] = -weight * counts["source", source(c)]
        return result

    # Leave dated evergreen requests and recent direct meetings eligible independently.
    year_ago = (today - timedelta(days=365)).isoformat()
    five_years_ago = (today - timedelta(days=5 * 365)).isoformat()
    recent_final = (today - timedelta(days=30)).isoformat()
    dated = (today - timedelta(days=7)).isoformat()
    def outside_batting(c):
        return (bool(discovery and pairs) and c["kind"] == "match" and not c["fixture_link"]
                and not c.get("matchup") and c["date"] < dated
                and c["topic"] in ("batting_share", "partnership"))

    def clears_floor(c, total):
        older = teams and c["date"] < dated and c["kind"] in ("match", "series", "tour", "milestone", "discovery", "critical")
        recent_matchup = bool(c.get("matchup")) and c["date"] >= five_years_ago
        return total > 0 and (not older or recent_matchup or total >= 60)

    stopped_early = False
    below_floor = False
    if editorial:
        pool = editorial_rank.prepare(pool,today,valid,config,topic_costs,holds,diagnostics,reviews)
        eligible = len(pool)
        admitted = Counter(c["kind"] for c in pool)
        selected, library = editorial_rank.choose(
            pool,today,config,reviews,holds,story_subject,selection_reason,limit,diagnostics)
        stopped_early = len(selected)<limit
        below_floor = stopped_early and bool(holds["Below editorial floor"] or pool) and not diagnostics.get("only_repeated_stories")
        pool = []
    while pool and len(selected) < limit:
        best = min(
            pool,
            key=lambda c: (
                -c["score"] - sum(adjustments(c).values()),
                -date.fromisoformat(c["date"]).toordinal(),
                c["kind"],
                c["subject"],
                c["rank"],
            ),
        )
        best["adjustments"] = adjustments(best)
        best["selection_score"] = best["score"] + sum(best["adjustments"].values())
        if mix:
            if not clears_floor(best, best["selection_score"]):
                stopped_early = True
                if best["selection_score"] <= 0:
                    break
                below_floor = True
                pool = [c for c in pool if clears_floor(c, c["score"] + sum(adjustments(c).values()))]
                continue
            best["why_selected"] = selection_reason(best)
            if best["topic"] == "wicket_cluster" and best.get("story_points"):
                best["why_selected"] = "The batting side stopped losing wickets for five overs but still lost the chase."
            best["editorial"] = storycraft.critique(best, selected, reviews)
            if best["editorial"]["decision"] == "hold":
                holds.update(best["editorial"]["actions"])
                pool.remove(best)
                continue
            if best.get("matchup"):
                counts["matchup", best["matchup"]] += 1
        for k in ("topic", "team", "competition", "gender"):
            value = team_key(best["competition"], best[k]) if k == "team" else best[k]
            counts[k, value] += 1
        counts["source", source(best)] += 1
        selected.append(best)
        limit_outside = outside_batting(best)
        pool = [
            c
            for c in pool
            if story_subject(c) != story_subject(best)
            and not (limit_outside and outside_batting(c))
            and not (best["kind"] == c["kind"] == "discovery" and (
                best["topic"] == c["topic"] or
                {best["topic"], c["topic"]} <= {"squeeze", "counterattack"}))
            and not (best["kind"] == c["kind"] == "bowling" and (
                best["topic"] == c["topic"] or best["player_id"] == c["player_id"]))
            and not (best["kind"] == c["kind"] == "critical" and best["topic"] == c["topic"]
                     and best["topic"] != "repeat_pattern")
            and not (mix and best.get("story_points") and c["kind"] == "match"
                     and c["topic"] == best["topic"])
        ]
    for c in selected:
        c.pop("_lead", None)
        if (
            c["kind"] in ("match", "critical", "discovery", "bowling", "milestone")
            and c.get("topic") not in ("repeat_pattern", "toss_bias", "knockout_split", "form_cycle")
            and c.get("date")
            and (today - date.fromisoformat(c["date"])).days > 30
        ):
            c["throwback"] = True
    return {
        "latest_catalog_date": latest,
        "catalog_lag_days": (today - date.fromisoformat(latest)).days
        if latest
        else None,
        "eligible": eligible,
        "reviewed_subjects_excluded": len(excluded),
        "discovery": diagnosis,
        "editorial_holds": dict(holds),
        "stopped_early": stopped_early and len(selected) < limit,
        "below_floor": below_floor,
        "synced": sync[0],
        "catalog_version": sync[1],
        "as_of": today.isoformat(),
        "candidates": sum(offered.values()),
        "source_counts": {
            "candidates": dict(offered),
            "eligible": dict(admitted),
            "selected": dict(Counter(c["kind"] for c in selected)),
        },
        "milestone_candidates": len(milestones),
        "research_library": library,
        "advanced_diagnostics": diagnostics,
        "ranking_policy": config if editorial else None,
        "competition_policy": active_policy.to_summary() if active_policy is not None else None,
        "coverage_summary": coverage_index.summary() if coverage_index is not None else None,
        "coverage_suppressions": {
            "total": sum(coverage_suppressions.values()),
            "by_reason": dict(coverage_suppressions),
            "samples": suppressed_samples,
        }
        if active_policy is not None
        else None,
        "picks": selected,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--limit", type=int, default=5)
    p.add_argument(
        "--days", type=int, help="Only matches starting in the preceding N days (IST)"
    )
    p.add_argument("--find", default="")
    p.add_argument("--platform", choices=("x", "instagram"))
    args = p.parse_args()
    try:
        print(
            json.dumps(
                shortlist(args.root, args.limit, args.find, args.platform, args.days),
                indent=2,
            )
        )
    except (ValueError, sqlite3.Error, OSError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
