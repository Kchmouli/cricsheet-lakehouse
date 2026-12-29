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
SERIES_SHARES = {"Did You Know?": 40, "Behind the Numbers": 40, "Beyond the Scorecard": 20}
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
    if c.get("fixture_link") or c.get("matchup") or c["kind"] == "fixture":
        tags.append(VIEWS[1])
    if topic in {"duel", "rivalry", "bowler_profiles", "bowling_matchup", "player_matchup"} or any(
        e.get("duels") for e in c.get("evidence", []) if isinstance(e, dict)
    ):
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
    combined = topic in ("multi_century", "opposing_spells") or (
        topic == "bowling_pair" and c.get("strength", 0) >= 3
    )
    rare_exceptional = bool(
        c.get("is_record")
        or tail_100 <= 0.005
        or (combined and tail_50 <= 0.015)
        or (comparison and comparison.get("sample", 0) >= 45 and comparison.get("hits", 1) == 0 and c.get("strength", 0) >= 3)
    )
    rare_high = bool(tail_50 <= 0.015 or combined)
    rare = bool(rare_exceptional or tail <= 0.03)
    century = (
        topic == "multi_century"
        or (
            topic in {"individual_score", "losing_score"}
            and ev0.get("runs", 0) >= 100
        )
    )
    five_fer = topic == "wicket_haul" and ev0.get("wickets", 0) >= 5
    high_share = bool(
        (topic in ("individual_score", "losing_score") and ev0.get("share", 0) >= 60)
        or (topic == "batting_share" and "%" in text)
    )
    narrative = bool(
        century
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
        or (topic == "player_matchup" and matchup_balls >= 24 and ev0.get("games", 0) >= 4)
    ):
        reliability_score = 0.8
    elif broad or c["kind"] in ("archive", "match", "milestone", "matchup"):
        reliability_score = 0.65
    else:
        reliability_score = 0.45

    if rare_exceptional:
        signal = 1.0
    elif rare_high:
        signal = 0.85
    elif tail <= 0.04 or c.get("strength", 0) >= 3 or (comparison and comparison.get("sample", 0) >= 30 and comparison.get("hits", 9) == 0):
        signal = 0.72
    elif c.get("strength", 0) >= 2 or (comparison and comparison.get("hits", 9) <= 1) or topic in ("form_cycle", "repeat_pattern"):
        signal = 0.58
    elif narrative:
        signal = 0.52
    else:
        signal = 0.35

    if combined or c.get("is_record") or c.get("stage") == "Final" or tail_100 <= 0.005:
        sig_score = 1.0
    elif century or five_fer or tail_50 <= 0.02:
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
    vis_score = 1.0 if rich_visual else 0.72 if (c.get("visual") or re.search(r"\d", text)) else 0.4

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
    if age > 30 and not context and c["kind"] != "evergreen":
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


def dimensions(c):
    return {
        "team": team_key(c["competition"], c["team"]) if c.get("team") else None,
        "player": c.get("player_id"),
        "format": c.get("format"),
        "gender": c.get("gender"),
        "competition": c.get("competition"),
        "topic": c["topic"],
        "narrative": narrative(c),
        "category": c["kind"],
        "opening": " ".join((c.get("headline") or c["summary"]).lower().split()[:3]),
        "opponents": c.get("matchup"),
    }


def adjustments(c, counts, size, config):
    costs = dict(c["_costs"])
    for key, weight in {
        "topic": 9,
        "team": 5,
        "player": 9,
        "competition": 3,
        "gender": 2,
        "format": 2,
        "category": 3,
        "opening": 5,
        "opponents": 6,
    }.items():
        val = c["_dimensions"][key]
        if val and counts[key, val]:
            costs["repeated " + key] = -min(15, counts[key, val] * weight)
    # Charge only for repeats across different topic IDs.
    dims = c["_dimensions"]
    repeats = counts["narrative", dims["narrative"]] - counts["topic", dims["topic"]]
    if repeats > 0:
        costs["repeated narrative"] = -min(6 * repeats, 15 + costs.get("repeated topic", 0))
    lev = c["analysis_level"]
    gap = config["shares"][lev] * (size + 1) / 100 - counts["level", lev]
    costs["mix balance"] = max(-5, min(5, round(4 * gap)))
    return costs


def prepare(pool, today, valid, config, topic_costs, holds):
    qualified = []
    for c in pool:
        if not validate(c, valid, today):
            holds["Missing, incomplete or inconsistent evidence"] += 1
            continue
        costs = assess(c, today, config)
        topic = (
            "asking rate" if c["topic"] in ("squeeze", "counterattack") else c["topic"]
        )
        if topic_costs[topic]:
            costs["recently reviewed angle"] = -min(18, topic_costs[topic])
        if c["score"] + sum(costs.values()) < config["floor"]:
            holds["Below editorial floor"] += 1
            continue
        c["_dimensions"] = dimensions(c)
        c["_costs"] = costs
        qualified.append(c)
    return qualified


def choose(pool, today, config, reviews, holds, subject, reason, limit):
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
                or (narrative(alt) == narrative(c)
                    and (not alt.get("player_id") or not c.get("player_id")
                         or alt["player_id"] == c["player_id"]))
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

    while pool and len(picks) < limit:

        def order(c):
            delta = adjustments(c, counts, len(picks), config)
            return (
                -c["score"] - sum(delta.values()),
                -date.fromisoformat(c["date"]).toordinal(),
                c["kind"],
                c["subject"],
                c["rank"],
                c["topic"],
            )

        best = min(pool, key=order)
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
        counts.update(best["_dimensions"].items())
        counts["level", best["analysis_level"]] += 1
        picks.append(best)
        represented.add(subject(best))
        pool = [c for c in pool if subject(c) != subject(best)]
    # Supply browseable alternatives even if the first page has only five picks.
    browse = Counter()
    for c in sorted(pool, key=lambda c: -(c["score"] + sum(c["_costs"].values()))):
        if len(library) >= 30:
            break
        if (today - date.fromisoformat(c["date"])).days > 30:
            c["throwback"] = True
        # A topical lead can still be useful after broad views like Evergreen fill up.
        losing = c.get("history", {}).get("competition losing scores", {})
        notable = losing.get("rank") == 1 and losing["prior"] >= 100
        if (
            subject(c) in represented
            or not views(c)
            or (
                not notable
                and browse["topic", c["topic"]]
                and not any(browse[k] < 4 for k in views(c))
            )
        ):
            continue
        c["why_selected"] = reason(c)
        c["editorial"] = storycraft.critique(c, picks + library, reviews)
        if c["editorial"]["decision"] == "hold":
            holds.update(c["editorial"]["actions"])
            continue
        c["adjustments"] = c["_costs"]
        c["selection_score"] = c["score"] + sum(c["_costs"].values())
        library.append(c)
        browse.update(views(c))
        browse["topic", c["topic"]] += 1
        represented.add(subject(c))
    for c in picks + library:
        c["related"] = supporting(c)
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
