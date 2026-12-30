"""Transparent ranking of checked research. Scores describe editorial utility only."""

import json
import re
from collections import Counter
from datetime import date

from . import storycraft
from .eligibility import team_key

WEIGHTS = {
    "surprise": 20,
    "significance": 15,
    "storytelling": 15,
    "relevance": 15,
    "simplicity": 10,
    "reliability": 10,
    "timeliness": 10,
    "visual": 5,
}
SHARES = {"simple": 35, "comparison": 35, "tactical": 20, "advanced": 10}
MODELS = {
    "checkpoint_reversal",
    "pitch_relative_knock",
    "return_spell_impact",
    "repeat_pattern",
    "turning_point_wpa",
    "impact_above_expected",
    "state_par_phase",
    "test_block_swing",
}
TACTICS = {
    "wicket_cluster",
    "rebuild",
    "counterattack",
    "release",
    "squeeze",
    "rescue",
    "return_spell_impact",
    "rotation",
    "breaker",
    "early_collapse",
    "late_surge",
    "last_ball",
    "checkpoint_reversal",
    "chase_pressure",
    "chase_player",
    "five_over_response",
}
STATS = {
    "losing_centuries",
    "batting_share",
    "partnership",
    "wicketless_control",
    "losing_score",
    "individual_score",
    "multi_century",
    "drought_comeback",
    "big_stand",
    "low_defence",
    "high_chase",
    "wicket_haul",
    "bowling_pair",
    "close_finish",
}
SERIES = ("Did You Know?", "Behind the Numbers", "Beyond the Scorecard")
SERIES_SHARES = {
    "Did You Know?": 40,
    "Behind the Numbers": 40,
    "Beyond the Scorecard": 20,
}
VIEWS = (
    "Editor's picks",
    "Upcoming fixtures",
    "Player matchups",
    "Records and milestones",
    "Surprising statistics",
    "Player form",
    "Tactical analysis",
    "Advanced analytics",
    "On this day",
    "Evergreen",
    "Series: Did You Know?",
    "Series: Behind the Numbers",
    "Series: Beyond the Scorecard",
    "Saved",
    "Connected stories",
)


def settings(root):
    path = root / "editorial-ranking.json"
    options = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    if not isinstance(options, dict) or options.keys() - {"weights", "shares", "floor"}:
        raise ValueError("Unknown editorial settings")
    for key, default in (("weights", WEIGHTS), ("shares", SHARES)):
        spec = options.setdefault(key, default)
        if (
            not isinstance(spec, dict)
            or spec.keys() != default.keys()
            or any(type(n) != int or n < 0 for n in spec.values())
            or sum(spec.values()) != 100
        ):
            raise ValueError(f"Supply all {key} as nonnegative integers summing to 100")
    floor = options.setdefault("floor", 52)
    if type(floor) != int or not 1 <= floor <= 100:
        raise ValueError("Invalid editorial floor")
    return options


def level(c):
    if c["topic"] in MODELS:
        return "advanced"
    if c["topic"] in TACTICS or c["kind"] == "bowling":
        return "tactical"
    if c.get("comparison") or c["topic"] in ("wicketless_control", "team_streak"):
        return "comparison"
    if c["topic"] in STATS or c["kind"] == "milestone":
        return "simple"
    return "comparison"


def series(c):
    """Map an item to one of the three CricByNumbers editorial series."""
    lvl = c.get("analysis_level") or level(c)
    if lvl == "advanced":
        return SERIES[2]
    if lvl == "simple":
        return SERIES[0]
    return SERIES[1]


def views(c):
    tags = []
    topic = c["topic"]
    if c["kind"] == "linked":
        tags.append("Connected stories")
    if c.get("fixture_link") or c.get("matchup") or c["kind"] == "fixture":
        tags.append(VIEWS[1])
    if topic in {
        "duel",
        "rivalry",
        "bowler_profiles",
        "bowling_matchup",
        "player_matchup",
    } or any(e.get("duels") for e in c.get("evidence", []) if isinstance(e, dict)):
        tags.append(VIEWS[2])
    if c.get("history") or c.get("is_record") or c["kind"] == "milestone":
        tags.append(VIEWS[3])
    if c.get("strength", 0) >= 2 or c.get("points", {}).get("surprise", 0) >= 15:
        tags.append(VIEWS[4])
    if topic == "form_cycle" or any(
        e.get("recent_scores") for e in c.get("evidence", []) if isinstance(e, dict)
    ):
        tags.append(VIEWS[5])
    if level(c) in ("tactical", "advanced"):
        tags.append(VIEWS[6 if level(c) == "tactical" else 7])
    if c.get("anniversary"):
        tags.append(VIEWS[8])
    if c["kind"] == "evergreen" or c.get("throwback"):
        tags.append(VIEWS[9])
    tags.append("Series: " + series(c))
    return tags


def validate(c, valid, today):
    """Check source lineage after generator-specific gates, before any bonuses."""
    if (
        not c.get("summary")
        or not c.get("subject")
        or not c.get("date")
        or c["date"] >= today.isoformat()
    ):
        return False
    kind = c["kind"]
    if kind in ("fixture", "evergreen"):
        sources = c.get("source_revisions", {})
        return bool(
            c.get("story_id")
            and sources
            and len(sources) == c.get("evidence_matches")
            and all(sha and valid.get(mid) == sha for mid, sha in sources.items())
        )
    ids = c.get("matches") or [
        x["match_id"] for x in c.get("evidence", []) if "match_id" in x
    ]
    if kind in ("match", "milestone"):
        ids = [c["subject"]]
        if not c.get("sha256") or c["sha256"] != valid.get(c["subject"]):
            return False
    if not ids or any(mid not in valid for mid in ids):
        return False
    if kind == "linked":
        revisions = c.get("source_revisions", {})
        return (
            len(ids) == len(set(ids))
            and set(ids) == set(revisions)
            and bool(c.get("evidence"))
            and all(revisions[mid] and revisions[mid] == valid[mid] for mid in ids)
        )
    if kind == "archive":
        if not c.get("evidence") or c["evidence"][0].get("sha256") != valid.get(
            c["subject"]
        ):
            return False
        for r in c["history"].values():
            if (
                not r.get("membership")
                or not r.get("qualification")
                or not r.get("coverage")
                or not 1 <= r["rank"] <= r["denominator"]
                or not 0 <= r["prior_ties"] <= r["denominator"] - r["rank"]
                or r["denominator"] != r["prior"] + 1
                or not r["first"] <= r["last"] < c["date"]
            ):
                return False
    comp = c.get("comparison")
    if comp and (
        not comp.get("verified")
        or not 0 <= comp["hits"] <= comp["sample"]
        or len(comp.get("evidence_ids", [])) != comp["sample"]
    ):
        return False
    if any(key not in valid for key in c.get("peer_match_ids", [])):
        return False
    calc = c.get("calculation") or {}
    if any(
        key not in valid for key in (calc.get("record_sample") or {}).get("matches", [])
    ):
        return False
    if c["topic"] == "repeat_pattern" and (
        len(calc.get("peer_ids", [])) != calc.get("baseline_n")
        or any(key.split("/")[0] not in valid for key in calc["peer_ids"])
    ):
        return False
    return not (kind == "discovery" and storycraft.assess(c["calculation"]))


def _is_tour_label(comp):
    low = (comp or "").lower()
    return " tour of " in low or low.endswith(" tour")


def contextualize(pool):
    """Attach historical context only for an identical player, innings and score."""
    batting = {
        (c["subject"], c.get("player_id"), c["evidence"][0].get("innings")): c
        for c in pool
        if c["kind"] == "archive"
        and c["topic"] in ("individual_score", "losing_score")
        and c.get("evidence")
    }
    for c in pool:
        topic = c["topic"]
        if topic == "multi_century" and c.get("evidence"):
            ev = c["evidence"][0]
            if ev.get("five_wicket_hauls") and ev.get("prior_matches_with_combo") == 0:
                c["summary"] = (
                    ", ".join(
                        f"{b['display_name']} {b['runs']}{'*' if b['not_out'] else ''}"
                        for b in ev["centuries"]
                    )
                    + ". "
                    + ", ".join(
                        f"{f['display_name']} {f['wickets']}/{f['conceded']}"
                        for f in ev["five_wicket_hauls"]
                    )
                    + "."
                )
        if topic == "player_matchup" and c.get("evidence"):
            e = c["evidence"][0]
            if e["edge"] == "bowler" and e["other_balls"] >= 24:
                e["dismissal_share"] = round(
                    100 * e["dismissals"] / (e["dismissals"] + e["other_dismissals"]), 1
                )
                e["ball_share"] = round(
                    100 * e["balls"] / (e["balls"] + e["other_balls"]), 1
                )
                c["summary"] = (
                    f"Across {e['games']} meetings, {e['runs']} off {e['balls']} against {e['bowler']}. Against the other bowlers, {e['other_runs']} off {e['other_balls']}."
                )
                c["angle"] = (
                    f"{e['ball_share']:g}% of balls faced, {e['dismissal_share']:g}% of bowler-credited dismissals. Small sample, no forecast."
                )
        if topic == "drought_comeback" and c.get("evidence"):
            e = c["evidence"][0]
            if e.get("drought_length"):
                mark = "*" if "*" in c["headline"] else ""
                c["headline"] = (
                    f"{e['drought_length']} recorded innings without a fifty. Then {e['runs']}{mark} off {e['balls']}."
                )
                if e.get("maiden_fifty"):
                    c["summary"] += (
                        f" This was innings {e['drought_length'] + 1} in the archive."
                    )
        if topic != "impact_above_expected":
            continue
        calc = c.get("calculation") or {}
        if calc.get("role") == "bowling":
            c["summary"] = (
                f"The batting side scored {calc['runs_allowed']} in this spell. The model estimated about {round(calc['expected_runs'])} in those situations."
            )
            continue
        if calc.get("role") != "batting" or not calc.get("expected_runs"):
            continue
        player = calc["player"]
        c["headline"] = (
            f"How difficult was {player}’s {calc['runs']} off {calc['balls']}?"
        )
        c["summary"] = (
            f"Our model estimated about {round(calc['expected_runs'])} runs for a typical batter facing those situations. {player} scored {calc['runs']}."
        )
        a = batting.get((c["subject"], calc.get("player_id"), calc["innings"]))
        if (
            a
            and calc.get("player_id")
            and (calc["runs"], calc["balls"])
            == (a["evidence"][0]["runs"], a["evidence"][0]["balls"])
        ):
            rank = a["history"].get("successful chase")
            if rank and rank["prior"] >= 50 and rank["rank"] <= 3:
                c["history"] = {"successful chase": rank}
                c["evidence"] = a["evidence"]
                c["linked_chase"] = True
                c["angle"] = (
                    f"Rank {rank['rank']} of {rank['denominator']:,} recorded individual scores in successful chases through this game. {rank['prior_ties']} earlier ties."
                )
                c["visual"] = (
                    "Compare runs, balls and targets for the leading chases alongside the model estimate."
                )


def assess(c, today, config):
    topic = c["topic"]
    age = (today - date.fromisoformat(c["date"])).days
    text = c["summary"]
    comparison = c.get("comparison") or {}
    history = c.get("history") or {}
    is_tour = _is_tour_label(c.get("competition"))
    public_keys = (
        "format",
        "centuries and five-wicket haul",
        "competition",
        "competition losing scores",
        "losing scores",
        "successful chase",
    )
    broad_public = [
        r
        for key, r in history.items()
        if key in public_keys
        and r["prior"] >= 20
        and not (is_tour and key in ("competition", "competition losing scores"))
    ]
    broad = list(broad_public)
    if (
        "career" in history
        and history["career"]["prior"] >= 20
        and history["career"] not in broad
    ):
        broad.append(history["career"])
    max_prior = max((r["prior"] for r in broad_public), default=0)
    tail = min(
        ((r["rank"] + r["prior_ties"]) / r["denominator"] for r in broad_public),
        default=1.0,
    )
    tail_100 = min(
        (
            (r["rank"] + r["prior_ties"]) / r["denominator"]
            for r in broad_public
            if r["prior"] >= 100
        ),
        default=1.0,
    )
    tail_50 = min(
        (
            (r["rank"] + r["prior_ties"]) / r["denominator"]
            for r in broad_public
            if r["prior"] >= 50
        ),
        default=1.0,
    )
    ev0 = (c.get("evidence") or [{}])[0] if isinstance(c.get("evidence"), list) else {}
    calc = c.get("calculation") or {}
    duel = (
        topic == "player_matchup"
        and c.get("strength") == 3
        and ev0.get("games", 0) >= 4
        and ev0.get("other_balls", 0) >= 48
    )
    double = (
        topic == "losing_centuries"
        and ev0.get("unbeaten")
        and ev0.get("days", 999) <= 30
    )
    composite = (
        topic == "multi_century"
        and ev0.get("prior_matches_with_combo") == 0
        and max_prior >= 100
    )
    crossover = topic == "haul_contrast" and ev0.get("share", 0) >= 66
    impact = (
        topic == "impact_above_expected"
        and calc.get("historical_sample", 0) >= 100
        and calc.get("top_pct", 100) <= 1
    )
    connection = double or composite or c.get("linked_chase") or crossover or duel
    combined = topic in ("multi_century", "opposing_spells") or (
        topic == "bowling_pair" and c.get("strength", 0) >= 3
    )
    rare_exceptional = bool(
        c.get("is_record")
        or tail_100 <= 0.005
        or (combined and tail_50 <= 0.015)
        or (
            comparison
            and comparison.get("sample", 0) >= 45
            and comparison.get("hits", 1) == 0
            and c.get("strength", 0) >= 3
        )
    )
    rare_high = bool(tail_50 <= 0.015 or combined)
    century = topic == "multi_century" or (
        topic in {"individual_score", "losing_score"} and ev0.get("runs", 0) >= 100
    )
    five_fer = topic == "wicket_haul" and ev0.get("wickets", 0) >= 5
    lead = c.get("_lead") or {}
    high_share = bool(
        (topic in ("individual_score", "losing_score") and ev0.get("share", 0) >= 60)
        or (
            topic == "batting_share"
            and lead.get("team_runs", 0) > 0
            and 5 * lead.get("runs", 0) >= 3 * lead["team_runs"]
        )
    )
    narrative = bool(
        century
        or connection
        or impact
        or c["kind"] == "linked"
        or combined
        or high_share
        or topic == "drought_comeback"
        or (topic == "player_matchup" and c.get("strength", 0) >= 3)
        or c.get("story_points")
        or topic
        in {
            "close_finish",
            "rescue",
            "rebuild",
            "last_ball",
            "counterattack",
            "turning_point_wpa",
        }
        or (topic == "early_collapse" and c.get("strength") == 3)
    )
    sample_n = max(
        max_prior,
        calc.get("historical_sample", 0),
        ev0.get("player_seasons", 0),
        comparison.get("sample", 0),
        len(c.get("peer_match_ids", [])),
        c.get("calculation", {}).get("baseline_n", 0),
    )
    matchup_balls = ev0.get("balls", 0) if topic == "player_matchup" else 0
    if sample_n >= 200 or c.get("calculation", {}).get("baseline_n", 0) >= 100:
        reliability_score = 1.0
    elif (
        sample_n >= 50
        or comparison.get("sample", 0) >= 30
        or len(c.get("matches", [])) >= 10
        or (
            topic == "player_matchup"
            and matchup_balls >= 24
            and ev0.get("games", 0) >= 4
        )
    ):
        reliability_score = 0.8
    elif broad or c["kind"] in ("archive", "match", "milestone", "matchup"):
        reliability_score = 0.65
    else:
        reliability_score = 0.45

    if rare_exceptional or double or composite or duel:
        signal = 1.0
    elif (
        rare_high
        or impact
        or crossover
        or (topic == "drought_comeback" and ev0.get("drought_length", 0) >= 25)
    ):
        signal = 0.85
    elif (
        tail <= 0.04
        or c.get("strength", 0) >= 3
        or (
            comparison
            and comparison.get("sample", 0) >= 30
            and comparison.get("hits", 9) == 0
        )
    ):
        signal = 0.72
    elif (
        c.get("strength", 0) >= 2
        or (comparison and comparison.get("hits", 9) <= 1)
        or topic in ("form_cycle", "repeat_pattern")
    ):
        signal = 0.58
    elif narrative:
        signal = 0.52
    else:
        signal = 0.35

    if (
        combined
        or connection
        or c.get("is_record")
        or c.get("stage") == "Final"
        or tail_100 <= 0.005
    ):
        sig_score = 1.0
    elif (
        century or five_fer or tail_50 <= 0.02 or impact or topic == "drought_comeback"
    ):
        sig_score = 0.82
    elif narrative or high_share or c["kind"] == "milestone" or topic == "wicket_haul":
        sig_score = 0.68
    else:
        sig_score = 0.48

    words = len(text.split())
    if words <= 24:
        simp_score = 1.0
    elif words <= 38:
        simp_score = 0.82
    elif words <= 54:
        simp_score = 0.62
    else:
        simp_score = 0.40

    rich_visual = bool(
        combined
        or comparison
        or ev0.get("chase_bundle")
        or topic
        in {
            "batting_share",
            "late_surge",
            "early_collapse",
            "turning_point_wpa",
            "state_par_phase",
            "repeat_pattern",
            "toss_bias",
            "knockout_split",
            "form_cycle",
            "big_stand",
            "partnership",
            "player_matchup",
            "drought_comeback",
        }
    )
    vis_score = (
        1.0
        if rich_visual
        else 0.72
        if (c.get("visual") or re.search(r"\d", text))
        else 0.4
    )

    scheduled = bool(c.get("matchup") or c["kind"] == "fixture")
    context = (
        scheduled
        or c.get("anniversary")
        or (c["fixture_link"] and topic in ("form_cycle", "repeat_pattern"))
    )
    factors = {
        "surprise": signal,
        "significance": sig_score,
        "storytelling": 1.0
        if narrative
        else 0.78
        if c.get("angle") or c.get("comparison")
        else 0.5,
        "relevance": 1.0
        if scheduled
        else 0.8
        if c["fixture_link"]
        else 0.65
        if c["competition_link"] or context
        else 0.4,
        "simplicity": simp_score,
        "reliability": reliability_score,
        "timeliness": 1.0
        if age <= 7 or c.get("anniversary")
        else 0.7
        if age <= 30 or context
        else 0.2,
        "visual": vis_score,
    }
    c["generator_points"] = c.get("points", {})
    c["points"] = {k: round(v * config["weights"][k]) for k, v in factors.items()}
    c["score"] = sum(c["points"].values())
    c["analysis_level"] = level(c)
    c["series"] = series(c)
    costs = {}
    if (
        age > 30
        and not context
        and c["kind"] != "evergreen"
        and not (double and c["fixture_link"])
    ):
        costs["stale"] = -12 if age > 365 else -6
    if comparison and comparison["sample"] < 30:
        costs["thin comparison"] = -4
    if comparison and 4 * comparison["hits"] >= comparison["sample"]:
        costs["common in sample"] = -7
    if c.get("history") and not broad:
        costs["limited archive"] = -6
    if c.get("topic") in ("toss_bias", "form_cycle", "repeat_pattern"):
        costs["selected from multiple comparisons"] = -3
    if len(text.split()) > 60 or re.search(r"\b(WPA|xRuns|RAE)\b", text):
        costs["complex copy"] = -5
    if (
        c.get("arbitrary_filter")
        or c.get("misleading_scope")
        or re.search(r"\b(?:ever|in history|of all time)\b", text, re.IGNORECASE)
    ):
        costs["scope concern"] = -20
    if c.get("recent_publication_penalty"):
        costs["recent publication"] = -12
    if c.get("editorial_adjustment"):
        costs["editorial feedback"] = max(-12, min(3, c["editorial_adjustment"]))
    return costs


def narrative(c):
    """Group equivalent pitches even when generators use different topic IDs."""
    topic = c["topic"]
    if topic in {"individual_score", "losing_score", "batting_share"}:
        return "individual batting"
    if topic in {"partnership", "big_stand"}:
        return "partnership"
    return topic


def story_family(topic):
    """Group repeatable headline structures across the different generators."""
    if topic in {"opposing_spells", "bowling_pair"}:
        return "two bowlers"
    if topic in {"squeeze", "counterattack"}:
        return "asking rate"
    return narrative({"topic": topic})


def dimensions(c):
    return {
        "team": team_key(c["competition"], c["team"]) if c.get("team") else None,
        "player": c.get("player_id"),
        "format": c.get("format"),
        "gender": c.get("gender"),
        "competition": c.get("competition"),
        "topic": c["topic"],
        "narrative": narrative(c),
        "opening": " ".join((c.get("headline") or c["summary"]).lower().split()[:3]),
        "opponents": c.get("matchup"),
    }


def adjustments(c, counts, size, config):
    costs = dict(c["_costs"])
    for key, weight in {
        "topic": 9,
        "team": 3,
        "player": 7,
        "competition": 2,
        "gender": 1,
        "format": 1,
        "opening": 5,
        "opponents": 3,
    }.items():
        val = c["_dimensions"][key]
        if val and counts[key, val]:
            costs["repeated " + key] = -min(15, counts[key, val] * weight)
    # Charge only for repeats across different topic IDs.
    dims = c["_dimensions"]
    repeats = counts["narrative", dims["narrative"]] - counts["topic", dims["topic"]]
    if repeats > 0:
        costs["repeated narrative"] = -min(
            6 * repeats, 15 + costs.get("repeated topic", 0)
        )
    lev = c["analysis_level"]
    gap = config["shares"][lev] * (size + 1) / 100 - counts["level", lev]
    costs["mix balance"] = max(-5, min(5, round(4 * gap)))
    label = c.get("series") or series(c)
    gap = SERIES_SHARES[label] * (size + 1) / 100 - counts["series", label]
    costs["series balance"] = max(-4, min(4, round(4 * gap)))
    return costs


def prepare(
    pool, today, valid, config, topic_costs, holds, diagnostics=None, reviews=None
):
    qualified = []
    checked = []
    if diagnostics is not None:
        diagnostics["routes"] = {}
    for c in pool:
        route = None
        if diagnostics is not None and c["topic"] in MODELS:
            role = (c.get("calculation") or {}).get("role")
            label = c["topic"] + (" / " + role if role else "")
            route = diagnostics["routes"].setdefault(label, Counter())
            c["route"] = label
            route["candidates"] += 1
        if not validate(c, valid, today):
            if route is not None:
                route["evidence hold"] += 1
            holds["Missing, incomplete or inconsistent evidence"] += 1
            continue
        checked.append((c, route))
    # Never enrich a valid model lead using an unverified archive row.
    contextualize([c for c, _ in checked])
    for c, route in checked:
        if reviews:
            mark = storycraft.review_mark(c, reviews)
            if mark in ("explore", "interesting", "unclear"):
                c["editorial_adjustment"] = {
                    "explore": 6,
                    "interesting": 3,
                    "unclear": -6,
                }[mark]
        costs = assess(c, today, config)
        topic = story_family(c["topic"])
        if topic_costs[topic]:
            costs["recently reviewed angle"] = -min(5, topic_costs[topic])
        if c["score"] + sum(costs.values()) < config["floor"]:
            if route is not None:
                route["below floor"] += 1
            holds["Below editorial floor"] += 1
            continue
        c["_dimensions"] = dimensions(c)
        if route is not None:
            route["qualified"] += 1
        c["_costs"] = costs
        qualified.append(c)
    return qualified


def choose(
    pool, today, config, reviews, holds, subject, reason, limit, diagnostics=None
):
    """Greedy soft targets. No under-floor rescue, even for an empty category."""
    counts = Counter()
    picks, library = [], []
    represented = set()
    grouped = {}
    for c in pool:
        grouped.setdefault(subject(c), []).append(c)

    def supporting(c):
        related = []
        for alt in sorted(grouped[subject(c)], key=lambda a: -a["score"]):
            if (
                alt is c
                or alt["summary"] == c["summary"]
                or (
                    narrative(alt) == narrative(c)
                    and (
                        not alt.get("player_id")
                        or not c.get("player_id")
                        or alt["player_id"] == c["player_id"]
                    )
                )
                or alt["topic"] == c["topic"]
                or any(narrative(a) == narrative(alt) for a in related)
            ):
                continue
            alt["why_selected"] = reason(alt)
            if storycraft.critique(alt, [c], reviews)["decision"] == "hold":
                continue
            related.append(
                {
                    "topic": alt["topic"],
                    "headline": alt.get("headline") or alt["why_selected"],
                    "summary": alt["summary"],
                    "source": alt["subject"],
                    "history": alt.get("history", {}),
                    "explanation": alt["why_selected"],
                    "evidence": alt.get("evidence", []),
                    "comparison": alt.get("comparison"),
                    "calculation": alt.get("calculation"),
                }
            )
            if len(related) == 3:
                break
        return related

    def lead_key(c):
        # Among comparable pitches prefer the connected, verified achievement.
        value = c["score"] + sum(c["_costs"].values())
        topic = c["topic"]
        richer = (
            c.get("linked_chase")
            or c.get("is_record")
            or topic == "drought_comeback"
            or topic == "multi_century"
            and c.get("strength") == 3
        )
        return (-value - 10 * bool(richer), -value, c["rank"], topic)

    def first_ok(group):
        for c in sorted(group, key=lead_key):
            c["why_selected"] = reason(c)
            c["editorial"] = storycraft.critique(c, [], reviews)
            if c["editorial"]["decision"] != "hold":
                return c
            holds.update(c["editorial"]["actions"])

    leads = []
    for group in grouped.values():
        # Do not run lint on thousands of old stored alternatives until shortlisted.
        if len(group) == 1:
            leads.append(min(group, key=lead_key))
        elif (best := first_ok(group)) is not None:
            leads.append(best)
    primary = {subject(c): c for c in leads}
    pool = leads
    last_counts = Counter()

    def order(c):
        return (
            -c["score"] - sum(adjustments(c, counts, len(picks), config).values()),
            -date.fromisoformat(c["date"]).toordinal(),
            c["kind"],
            c["subject"],
            c["rank"],
            c["topic"],
        )

    # The shortlist has limited space. Keep a second instance of the same
    # narrative available to browse, including when it has a different topic.
    used_families = set()
    while pool and len(picks) < limit:
        best = min(
            (c for c in pool if story_family(c["topic"]) not in used_families),
            key=order,
            default=None,
        )
        if best is None:
            if diagnostics is not None:
                diagnostics["only_repeated_stories"] = True
            break
        pool.remove(best)
        best["adjustments"] = adjustments(best, counts, len(picks), config)
        best["selection_score"] = best["score"] + sum(best["adjustments"].values())
        if best["selection_score"] < config["floor"]:
            pool.append(best)
            break
        best["why_selected"] = reason(best)
        best["editorial"] = storycraft.critique(best, picks, reviews)
        if best["editorial"]["decision"] == "hold":
            holds.update(best["editorial"]["actions"])
            continue
        last_counts = counts.copy()
        counts.update(best["_dimensions"].items())
        counts["level", best["analysis_level"]] += 1
        counts["series", best["series"]] += 1
        picks.append(best)
        used_families.add(story_family(best["topic"]))
        represented.add(subject(best))
    # Compare reserves at the last contested slot, before its winner was added.
    full = len(picks) == limit
    against = last_counts if full else counts
    slot = len(picks) if full else len(picks) + 1
    cutoff = picks[-1]["selection_score"] if full else config["floor"]
    browse = Counter()

    def reserve(c, blocked=None):
        c["why_selected"] = reason(c)
        c["editorial"] = storycraft.critique(c, picks + library, reviews)
        if c["editorial"]["decision"] == "hold":
            holds.update(c["editorial"]["actions"])
            return False
        c["adjustments"] = adjustments(c, against, slot - 1, config)
        c["selection_score"] = c["score"] + sum(c["adjustments"].values())
        c["outside_picks"] = {
            "slot": slot,
            "cutoff": cutoff,
            "competing_angle": blocked,
            "winner": picks[-1]["subject"] if full else None,
            "repeated_story": story_family(c["topic"]) in used_families,
        }
        library.append(c)
        browse[c["topic"]] += 1
        represented.add(subject(c))
        return True

    for c in sorted(pool, key=lambda c: -c["score"] - sum(c["_costs"].values())):
        if len(library) >= 30:
            break
        if subject(c) in represented or browse[c["topic"]] >= 3:
            continue
        reserve(c)
    # Expose one independent example of each qualified analytical route,
    # including models for a match won by another pitch.
    shown = {c.get("route") for c in picks + library}
    for group in grouped.values():
        for c in group:
            if c["topic"] == "haul_contrast" and c not in picks + library:
                winner = next(
                    (a for a in picks + library if subject(a) == subject(c)), None
                )
                if winner and browse[c["topic"]] < 3:
                    reserve(c, winner["topic"])
    for c in sorted(
        (c for g in grouped.values() for c in g if c.get("route")), key=lead_key
    ):
        if c["route"] in shown:
            continue
        winner = primary.get(subject(c))
        if winner is c:
            winner = None
        if reserve(c, winner["topic"] if winner else None):
            shown.add(c["route"])
    if diagnostics is not None:
        for view, items in (("picks", picks), ("explorer", library)):
            for c in items:
                if c.get("route"):
                    diagnostics["routes"][c["route"]][view] += 1
        for c in (c for group in grouped.values() for c in group if c.get("route")):
            if c in picks or c in library:
                continue
            if c.get("editorial", {}).get("decision") == "hold":
                reason_key = "copy hold"
            elif primary.get(subject(c)) is not c:
                reason_key = "other angle"
            else:
                reason_key = "capacity"
            diagnostics["routes"][c["route"]][reason_key] += 1
    for c in picks + library:
        c["related"] = supporting(c)
        if len(grouped[subject(c)]) > 1 and primary.get(subject(c)) is c:
            priority, base, _, _ = lead_key(c)
            c["lead_choice"] = {
                "candidates": len(grouped[subject(c)]),
                "bonus": base - priority,
            }
    for c in picks + library:
        if not c.get("headline") and c["kind"] == "match":
            c["headline"] = c["summary"].split(". ")[0].rstrip(".")
        c.setdefault(
            "visual",
            "Compare the two samples side by side."
            if level(c) == "comparison"
            else "Show the turning points on a score timeline."
            if level(c) in ("tactical", "advanced")
            else "Pair the headline number with its scorecard.",
        )
        c.setdefault("before_copy", plain_explanation(c))
        for k in ("_costs", "_dimensions", "_lead"):
            c.pop(k, None)
        if (today - date.fromisoformat(c["date"])).days > 30:
            c["throwback"] = True
        c["views"] = views(c)
    return picks, library


def plain_explanation(c):
    if c.get("comparison"):
        sample = c["comparison"]
        return f"Of {sample['sample']} earlier examples, {sample['hits']} matched or beat this figure."
    if c["topic"] in MODELS:
        return "The model compares similar match situations. Its estimate can differ from the actual score or result."
    if c["topic"] == "repeat_pattern":
        return "These games are compared with other teams over the same overs. The comparison excludes both sides of this team's matches."
    if c.get("history"):
        history = c["history"]
        key = next(
            (
                k
                for k in ("competition losing scores", "competition", "format")
                if k in history
            ),
            next(iter(history)),
        )
        r = history[key]
        return (
            f"Among {r['prior']:,} earlier observations ({key}), {r['rank'] - 1:,} were "
            f"{'lower' if r['order'] == 'lowest' else 'higher'} and {r['prior_ties']:,} were level."
        )
    return c["why_selected"]
