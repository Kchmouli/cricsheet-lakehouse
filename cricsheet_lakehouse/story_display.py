"""Evidence-first display copy for review. Never change the underlying research."""

import json
import re
from copy import deepcopy
from zipfile import BadZipFile

from .discover import sources
from .eligibility import canonical_format, team_key
from .player_names import apply_to_daily_picks, match_display_map
from .wickets import NOT_OUT


def match_ids(item):
    ids = item.get("matches") or [
        e["match_id"]
        for e in item.get("evidence", ())
        if isinstance(e, dict) and e.get("match_id")
    ]
    if not ids and item["kind"] in {
        "match",
        "archive",
        "milestone",
        "critical",
        "discovery",
    }:
        ids = [item["subject"]]
    return sorted(set(ids))


def format_label(g):
    fmt = canonical_format(g.get("format"), g.get("level"))
    fmt = {"IT20": "T20I", "ODM": "one-day", "MDM": "multi-day"}.get(fmt, fmt)
    if g.get("scheduled") and fmt in {"one-day", "ODI"}:
        fmt = f"{fmt} ({g['scheduled']:g} overs)"
    gender = {"male": "Men's", "female": "Women's"}.get(g.get("gender"), "")
    return " ".join(filter(None, [gender, fmt]))


def context(item, games, fixtures):
    """Only show a fixture link supported by the actual evidence and playing scope."""
    game = games[0] if len(games) == 1 else None
    if game:
        sides = f"{game['team1']} v {game['team2']}"
        event = game["competition"]
        if event in (sides, f"{game['team2']} v {game['team1']}"):
            event = None
        source = " · ".join(filter(None, [sides, format_label(game), event]))
    else:
        # A matchup can span tours and a career can span competitions.
        events = {g["competition"] for g in games}
        formats = {format_label(g) for g in games}
        sides = (
            set.intersection(*[{g["team1"], g["team2"]} for g in games])
            if games
            else set()
        )
        event = next(iter(events)) if len(events) == 1 else None
        scope = (
            next(iter(formats)) if len(formats) == 1 else "Multiple playing conditions"
        )
        source = " · ".join(
            filter(
                None, [" v ".join(sorted(sides)), scope, event, f"{len(games)} matches"]
            )
        )
    links = []
    for i, fixture in enumerate(fixtures):
        if not (fixture.get("team") and fixture.get("opponent")):
            continue
        if fixture.get("kind") == "evergreen" or item["kind"] == "evergreen":
            continue
        comp = fixture.get("competition")
        sides = {team_key(comp, fixture[k]) for k in ("team", "opponent")}
        if len(sides) != 2:
            continue
        if not games or any(
            g["gender"] != fixture.get("gender")
            or (fixture.get("level") and g["level"] != fixture["level"])
            or canonical_format(g["format"], g["level"])
            != canonical_format(
                fixture.get("format"), fixture.get("level") or g["level"]
            )
            or (g["level"] == "club" and comp and comp != g["competition"])
            or fixture.get("balls_per_over", g["balls_per_over"]) != g["balls_per_over"]
            for g in games
        ):
            continue
        shared = (
            set.intersection(
                *[
                    {team_key(g["competition"], g[k]) for k in ("team1", "team2")}
                    for g in games
                ]
            )
            & sides
        )
        if shared:
            links.append((len(shared), i))
    links.sort(key=lambda x: (-x[0], x[1]))
    if not links:
        return dict(source=source, kind="Archive", links=[])
    strength, index = links[0]
    f = fixtures[index]
    return dict(
        source=source,
        kind="Head-to-head" if strength == 2 else "Team history",
        fixture=f"{f['team']} v {f['opponent']}",
        links=[i for _, i in links],
    )


def recovery(doc):
    """Find decisive stands in completed standard chases from actual ball states."""
    innings = doc["innings"]
    info = doc["info"]
    quota = info.get("overs")
    if (
        len(innings) != 2
        or quota not in (20, 50)
        or info.get("balls_per_over", 6) != 6
        or info.get("match_type") not in ("ODI", "ODM", "T20", "IT20")
        or any(
            i.get(k)
            for i in innings
            for k in ("penalty_runs", "forfeited", "super_over")
        )
    ):
        return
    first, chase = innings
    target = chase.get("target", {})
    outcome = info["outcome"]
    if (
        outcome.get("winner") != chase["team"]
        or outcome.get("method")
        or target.get("overs") != quota
        or "wickets" not in outcome.get("by", {})
    ):
        return
    runs_needed = 1 + sum(
        b["runs"]["total"] for o in first["overs"] for b in o["deliveries"]
    )
    if target.get("runs") != runs_needed:
        return
    runs = balls = lost = 0
    starts = []
    pair = None
    for over in chase["overs"]:
        for b in over["deliveries"]:
            partners = tuple(sorted([b["batter"], b["non_striker"]]))
            if pair != partners:
                starts.append((partners, runs, balls, lost))
                pair = partners
            runs += b["runs"]["total"]
            balls += not ({"wides", "noballs"} & b.get("extras", {}).keys())
            if b.get("wickets"):
                if len(b["wickets"]) != 1 or b["wickets"][0]["kind"] in NOT_OUT:
                    return
                lost += 1
                pair = None
    if (
        runs < runs_needed
        or balls > quota * 6
        or lost != 10 - outcome["by"]["wickets"]
        or len(starts) != lost + 1
    ):
        return
    for (players, r, b, w), (_, end, end_ball, _) in zip(
        starts, starts[1:] + [(None, runs, balls, lost)]
    ):
        late = w >= 7 and end == runs and balls > quota * 6 - 6
        rescue = w >= 2 and r * 4 <= runs_needed and (end - r) * 2 >= runs_needed
        if late or rescue:
            return dict(
                team=chase["team"],
                target=runs_needed,
                start=r,
                wickets=w,
                players=players,
                stand=end - r,
                legal=end_ball - b,
                end=end,
                final=late and balls == quota * 6,
                finished=end == runs,
                late=late,
            )


def frame(item, fact, aliases=None):
    """Reframe an existing card only when the evidence belongs to this chase."""
    if not fact:
        return
    topic = item["topic"]
    side = fact["team"]
    pair = " and ".join(fact["players"])
    start = f"{fact['start']}/{fact['wickets']}"
    if topic in ("partnership", "big_stand"):
        copy = (item.get("headline") or "") + " " + item["summary"]
        innings = (item.get("comparison") or {}).get("innings")
        if topic == "big_stand" and item.get("evidence"):
            innings = item["evidence"][0].get("innings")
        labels = aliases or {}
        if (
            innings not in (None, 2)
            or item.get("team") != side
            or not re.search(rf"(?<!\d){fact['stand']}(?!\d)", copy)
            or not all(
                name in copy or labels.get(name, (name, None))[0] in copy
                for name in fact["players"]
            )
        ):
            return
    elif topic not in ("early_collapse", "close_finish", "high_chase"):
        return
    if fact["late"]:
        ending = " on the final ball" if fact["final"] else " in the last over"
        title = f"{side} were {start} chasing {fact['target']}. They won{ending}."
    else:
        title = f"{side} went from {start} to victory chasing {fact['target']}"
    stand = f"{pair} added {fact['stand']} in {fact['legal']} legal balls"
    if fact["finished"]:
        stand += f" to take {side} home."
    else:
        stand += f". The next wicket fell at {fact['end']}/{fact['wickets'] + 1}."
    if topic == "early_collapse":
        stand += " " + item["headline"].rstrip(".") + "."
    item.update(headline=title, summary=stand)


def bowling_contrast(item, game):
    """When the innings and result tell different stories, show both."""
    if item["topic"] not in ("bowling_pair", "opposing_spells") or not item.get(
        "evidence"
    ):
        return
    ev = item["evidence"][0]
    if item["topic"] == "bowling_pair":
        wickets = ev.get("pair_wickets")
        if (
            wickets
            and game["result"] == "win"
            and game["winner"] == ev.get("opponent")
            and game["winner"] != item.get("team")
            and item.get("team")
        ):
            item["headline"] = (
                f"Two {item['team']} bowlers took {wickets} wickets in an innings. {game['winner']} still won."
            )
        elif (
            wickets
            and ev.get("other_bowlers_wickets") == 0
            and ev.get("other_bowlers_balls")
        ):
            item["headline"] = (
                f"Two bowlers took {wickets} wickets. The rest of the attack went wicketless in {ev['other_bowlers_balls']} legal balls."
            )
    elif ev.get("combined_boundaries") == 1:
        item["summary"] = item["summary"].replace(" 1 boundaries", " 1 boundary")
    elif ev.get("combined_boundaries") == 0 and ev.get("combined_legal_balls"):
        item["headline"] = (
            f"One bowler on each side, {ev['combined_legal_balls']} legal balls between them and no boundaries"
        )


def prepare_display(db, items, fixtures, names, archives=()):
    """Attach presentation overlays only. Keep copy, evidence and feedback keys intact."""
    if not items:
        return
    ids = [match_ids(item) for item in items]
    needed = {mid for group in ids for mid in group}

    rows = db.execute(
        """SELECT m.match_id,m.team1,m.team2,m.gender,m.format,m.level,
        m.competition,m.balls_per_over,m.sha256,t.scheduled,m.result,m.winner FROM matches m
        LEFT JOIN chase_targets t USING(match_id)
        WHERE m.match_id IN (SELECT value FROM json_each(?))""",
        (json.dumps(sorted(needed)),),
    )
    keys = [col[0] for col in rows.description]
    games = {row[0]: dict(zip(keys, row)) for row in rows}
    hashes = {
        group[0]: games[group[0]]["sha256"]
        for item, group in zip(items, ids, strict=True)
        if len(group) == 1
        and group[0] in games
        and item["topic"]
        in {"early_collapse", "close_finish", "high_chase", "big_stand", "partnership"}
    }
    recoveries = {}
    if hashes and archives:
        try:
            for mid, doc in sources(hashes, archives):
                recoveries[mid] = recovery(doc)
                if len(recoveries) == len(hashes):
                    break
        except (ValueError, OSError, BadZipFile):
            # Missing/mismatched raw revisions never supply a new angle.
            pass
    formatted = deepcopy(items)
    for item, shown, group in zip(items, formatted, ids, strict=True):
        evidence = [games[mid] for mid in group if mid in games]
        if len(evidence) == len(group) and evidence:
            item["story_context"] = context(item, evidence, fixtures)
        if len(group) == 1 and evidence:
            if recovery_fact := recoveries.get(group[0]):
                frame(shown, recovery_fact, match_display_map(db, group, names))
            bowling_contrast(shown, evidence[0])
        for key in ("headline", "summary", "why_selected", "angle"):
            if shown.get(key):
                shown[key] = (
                    shown[key]
                    .replace(" MDM ", " multi-day ")
                    .replace(" ODM ", " one-day ")
                )
    apply_to_daily_picks(db, formatted, names, strict=True)
    for item, shown in zip(items, formatted, strict=True):
        item["display"] = {
            k: shown[k]
            for k in ("headline", "summary", "why_selected", "deep_thread", "angle")
            if k in shown and shown[k] != item.get(k)
        }
