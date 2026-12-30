"""Rule-level data-completeness eligibility gates and transparent provenance.

Enforces three strict accuracy guardrails across the insight generation and
editorial pipeline:

1. Competition scope gate:
   Allows all ``always_on_league`` and ``always_on_icc_tournament`` slices and
   blocks ``on_demand_bilateral`` insights unless explicitly matched by the
   active ``BilateralAllowlist``.
2. Streak & milestone continuity gate:
   Blocks consecutive-match streaks, droughts, career/competition milestones,
   "X short of milestone" alerts, "since [year]" claims, and multi-season
   rankings whenever coverage is ``partial_historical`` or
   ``in_progress_incomplete`` or continuity inside the active window is
   unverified. Safe single-match feats, in-match tactical swings, and
   match-relative comparisons remain allowed on partial data.
3. Superlative / all-time record protection & transparent provenance:
   Downgrades or blocks unqualified "all-time", "highest ever", "first ever",
   and "in [league] history" claims on incomplete slices, automatically
   qualifying allowed copy with "in recorded Cricsheet matches" and attaching
   full ``coverage`` provenance metadata to every surviving insight.
"""

from __future__ import annotations

import re
from copy import deepcopy

from .competition_policy import TIER_BILATERAL, CompetitionPolicy
from .coverage_profile import (
    STATUS_COMPLETE,
    STATUS_IN_PROGRESS,
    STATUS_PARTIAL,
    CoverageIndex,
)

# Insight topics that measure a single match, an in-match tactical swing,
# an in-match head-to-head spell, or a within-match relative comparison.
SAFE_ON_PARTIAL_TOPICS = frozenset(
    {
        "individual_score",
        "wicket_haul",
        "bowling_pair",
        "multi_century",
        "big_stand",
        "low_defence",
        "high_chase",
        "close_finish",
        "batting_share",
        "partnership",
        "wicketless_control",
        "losing_score",
        "losing_centuries",
        "turning_point_wpa",
        "impact_above_expected",
        "state_par_phase",
        "return_spell_impact",
        "pitch_relative_knock",
        "checkpoint_reversal",
        "wicket_cluster",
        "rebuild",
        "counterattack",
        "release",
        "squeeze",
        "rescue",
        "rotation",
        "breaker",
        "early_collapse",
        "late_surge",
        "last_ball",
        "chase_pressure",
        "chase_player",
        "five_over_response",
        "opposing_spells",
        "test_block_swing",
        "early_wickets",
        "death_bowling",
        "strike_bowling",
        "duel",
        "match_highlight",
    }
)

# Insight topics that depend on uninterrupted match/season continuity,
# career totals, consecutive streaks, or full-history rankings.
RESTRICTED_ON_PARTIAL_TOPICS = frozenset(
    {
        "milestone",
        "upcoming_milestone",
        "achieved_milestone",
        "drought_comeback",
        "team_streak",
        "repeat_pattern",
        "form_cycle",
        "repeat_share",
        "repeat_stands",
        "player_matchup",
        "bowling_matchup",
        "player_evolution",
        "opening_dependency",
        "championship_profile",
        "era_evolution",
        "team_identity",
        "season_leaderboard",
        "all_time_ranking",
        "runs",
        "wickets",
        "catches",
        "stumpings",
        "run_outs",
    }
)

SUPERLATIVE_RE = re.compile(
    r"\b("
    r"all[- ]time|"
    r"(?:highest|lowest|biggest|largest|smallest|fastest|slowest|most|fewest|best|worst|longest|shortest)\s+ever|"
    r"first\s+ever|"
    r"only\s+ever|"
    r"never\s+before|"
    r"(?:highest|lowest|most|best)\s+in\s+[A-Za-z0-9'\-\s]{2,40}\s+history|"
    r"(?:all[- ]time\s+)?(?:league|competition|tournament|world)\s+record"
    r")\b",
    re.IGNORECASE,
)

STREAK_OR_SINCE_RE = re.compile(
    r"\b("
    r"consecutive\s+(?:matches|games|innings|wins|losses|defeats|fifties|hundreds)|"
    r"in\s+a\s+row|"
    r"streak\s+of\s+\d+|"
    r"\d+[- ](?:match|game|innings)\s+(?:streak|drought|wait)|"
    r"(?:first|most|highest|lowest|fewest|best|worst)\s+since\s+\d{4}|"
    r"short\s+of\s+\d"
    r")\b",
    re.IGNORECASE,
)

RECORDED_QUALIFIER_RE = re.compile(r"recorded\s+(?:cricsheet|archive)", re.IGNORECASE)


def _qualify_text(text: str) -> tuple[str, bool]:
    """Downgrade unqualified all-time/history superlatives to recorded-Cricsheet wording."""
    if not text or not SUPERLATIVE_RE.search(text):
        return text, False
    if RECORDED_QUALIFIER_RE.search(text):
        return text, False
    updated = re.sub(
        r"\ball[- ]time\s+(?:league|competition|tournament|world)\s+record\b",
        "top mark in recorded Cricsheet matches",
        text,
        flags=re.IGNORECASE,
    )
    updated = re.sub(
        r"\b(highest|lowest|biggest|largest|smallest|fastest|slowest|most|fewest|best|worst|longest|shortest)\s+ever\b",
        r"\1 in recorded Cricsheet matches",
        updated,
        flags=re.IGNORECASE,
    )
    updated = re.sub(
        r"\bfirst\s+ever\b",
        "first in recorded Cricsheet matches",
        updated,
        flags=re.IGNORECASE,
    )
    updated = re.sub(
        r"\bonly\s+ever\b",
        "only instance in recorded Cricsheet matches",
        updated,
        flags=re.IGNORECASE,
    )
    updated = re.sub(
        r"\bnever\s+before\b",
        "not previously seen in recorded Cricsheet matches",
        updated,
        flags=re.IGNORECASE,
    )
    updated = re.sub(
        r"\ball[- ]time\b",
        "recorded Cricsheet",
        updated,
        flags=re.IGNORECASE,
    )
    updated = re.sub(
        r"\bin\s+([A-Za-z0-9'\-\s]{2,40}?)\s+history\b",
        r"in recorded Cricsheet \1 matches",
        updated,
        flags=re.IGNORECASE,
    )
    return updated, updated != text


def build_coverage_metadata(
    profile: dict | None,
    *,
    tier: str,
    sample_size: int | None = None,
    date_range: tuple[str, str] | None = None,
    qualification_applied: bool = False,
    qualification_note: str = "",
) -> dict:
    """Standardized coverage & provenance payload attached to every insight."""
    if profile:
        status = profile["coverage_status"]
        continuity = bool(profile["continuity_verified"])
        first_d = date_range[0] if date_range else profile["first_match_date"]
        last_d = date_range[1] if date_range else profile["last_match_date"]
        sample = sample_size if sample_size is not None else profile["match_count"]
        gaps = profile.get("known_gaps") or []
        missing_summary = "; ".join(gaps) if gaps else (
            f"{profile['missing_match_count']} unplayed/missing match number(s)"
            if profile.get("missing_match_count")
            else "No gaps flagged"
        )
        note = qualification_note or profile.get("provenance_note", "")
    else:
        status = STATUS_PARTIAL
        continuity = False
        first_d, last_d = date_range if date_range else ("", "")
        sample = sample_size or 0
        missing_summary = "No verified coverage profile available"
        note = qualification_note or "Coverage unverified; treat strictly as recorded Cricsheet sample."
    return {
        "competition_tier": tier,
        "coverage_status": status,
        "sample_size": int(sample),
        "date_range": {"first": first_d, "last": last_d},
        "continuity_verified": continuity,
        "qualification_applied": bool(qualification_applied),
        "qualification_note": note,
        "missing_summary": missing_summary,
    }


def _candidate_teams(item: dict, match_lookup: dict[str, dict] | None) -> tuple[str | None, str | None]:
    if item.get("team") and item.get("opponent"):
        return item["team"], item["opponent"]
    req = item.get("request") or {}
    if req.get("team") and req.get("opponent"):
        return req["team"], req["opponent"]
    if match_lookup:
        mids = item.get("matches") or ([item["subject"]] if item.get("kind") == "match" else [])
        for mid in mids:
            info = match_lookup.get(mid)
            if info:
                return info.get("team1"), info.get("team2")
    return item.get("team"), None


def _candidate_level_and_season(item: dict, match_lookup: dict[str, dict] | None) -> tuple[str | None, str | None]:
    level = item.get("level") or (item.get("request") or {}).get("level")
    season = item.get("season")
    if not level:
        ev = item.get("evidence")
        if isinstance(ev, list) and ev and isinstance(ev[0], dict):
            level = ev[0].get("level")
            season = season or ev[0].get("season")
    if match_lookup and (not level or not season):
        mids = item.get("matches") or (
            [item["subject"]]
            if item.get("kind") in ("match", "critical", "discovery", "bowling", "archive", "milestone")
            or item.get("subject") in match_lookup
            else []
        )
        for mid in mids:
            info = match_lookup.get(mid)
            if info:
                level = level or info.get("level")
                season = season or info.get("season")
                break
    return level, season


def _is_restricted_topic(item: dict) -> bool:
    topic = item.get("topic") or ""
    kind = item.get("kind") or ""
    if kind in ("milestone", "series", "tour") or topic in RESTRICTED_ON_PARTIAL_TOPICS:
        return True
    if topic in SAFE_ON_PARTIAL_TOPICS:
        return False
    # Check textual streak / "since YEAR" / milestone claims
    text = " ".join(
        str(item.get(k) or "")
        for k in ("headline", "summary", "why_selected", "angle")
    )
    if STREAK_OR_SINCE_RE.search(text):
        return True
    return False


def evaluate_insight(
    item: dict,
    *,
    policy: CompetitionPolicy,
    coverage_index: CoverageIndex,
    match_lookup: dict[str, dict] | None = None,
    catalog_lag_days: int | None = None,
) -> tuple[bool, dict | None, str | None]:
    """Apply scope + data-completeness guardrails to one insight candidate.

    Returns ``(allowed, annotated_copy_or_None, suppression_reason_or_None)``.
    """
    comp = item.get("competition") or ""
    gender = item.get("gender")
    fmt = item.get("format")
    level, season = _candidate_level_and_season(item, match_lookup)
    team1, team2 = _candidate_teams(item, match_lookup)
    match_date = item.get("date")
    # Series/tour recaps often store an edition ID (e.g. "Cup 2025") in `competition`;
    # resolve the underlying catalog competition name from its matches when needed.
    lookup_comp = comp
    if match_lookup and not coverage_index.lookup(
        competition=lookup_comp, season="__ALL__", gender=gender, level=level, fmt=fmt
    ):
        for mid in item.get("matches") or ():
            info = match_lookup.get(mid)
            if info and info.get("competition"):
                lookup_comp = info["competition"]
                break

    allowed_scope, tier, scope_reason = policy.is_allowed(
        competition=lookup_comp,
        level=level,
        gender=gender,
        fmt=fmt,
        team1=team1,
        team2=team2,
        match_date=match_date,
    )
    if not allowed_scope:
        return False, None, f"competition_scope:{scope_reason}"

    # Look up both season-level profile (for season streaks / in-progress detection)
    # and competition-wide rollup (for all-time / career / multi-season claims).
    season_profile = (
        coverage_index.lookup(competition=lookup_comp, season=season, gender=gender, level=level, fmt=fmt)
        if season
        else None
    )
    comp_profile = coverage_index.lookup(competition=lookup_comp, season="__ALL__", gender=gender, level=level, fmt=fmt)
    active_profile = comp_profile or season_profile

    # If the specific season is in_progress_incomplete or partial, surface that accurately
    effective_profile = active_profile
    if season_profile and season_profile["coverage_status"] != STATUS_COMPLETE:
        if not comp_profile or comp_profile["coverage_status"] == STATUS_COMPLETE:
            effective_profile = season_profile

    status = effective_profile["coverage_status"] if effective_profile else STATUS_PARTIAL
    continuity = bool(effective_profile["continuity_verified"]) if effective_profile else False
    restricted = _is_restricted_topic(item)

    # Gate 2: Streak, drought, milestone & multi-season continuity protection.
    max_lag = int(policy.guardrails.get("milestone_max_catalog_lag_days", 1))
    if restricted and policy.guardrails.get("require_complete_for_streaks_and_milestones", True):
        if item.get("kind") == "milestone" or item.get("topic") in ("milestone", "upcoming_milestone", "achieved_milestone"):
            if catalog_lag_days is not None and catalog_lag_days > max_lag:
                return False, None, f"milestone_blocked:catalog_lag_{catalog_lag_days}d"
        if status != STATUS_COMPLETE or not continuity:
            return False, None, f"restricted_on_{status}:{item.get('topic') or item.get('kind')}"
        # Also block if a multi-match window references a season that is itself partial/in-progress
        if season_profile and (season_profile["coverage_status"] != STATUS_COMPLETE or not season_profile["continuity_verified"]):
            return False, None, f"restricted_season_{season_profile['coverage_status']}:{item.get('topic') or item.get('kind')}"

    # Gate 3: All-time / superlative record protection on incomplete slices.
    updated = deepcopy(item)
    qualification_applied = False
    qual_notes: list[str] = []

    if status != STATUS_COMPLETE:
        comp_status = comp_profile["coverage_status"] if comp_profile else status
        severe_gap = (
            comp_status != STATUS_COMPLETE
            and effective_profile is not None
            and (
                effective_profile.get("missing_match_count", 0) >= 5
                or any(
                    "afghanistan" in g or "missing_earlier" in g or "partial" in g or "structurally" in g
                    for g in (effective_profile.get("known_gaps") or ())
                )
            )
        )
        # If the item's entire value is an unqualified all-time record on a severely incomplete slice, block it.
        if item.get("topic") in ("all_time_ranking", "season_leaderboard"):
            return False, None, f"record_blocked_incomplete:{status}"

        # Downgrade competition-record boost and re-scope copy on partial/in-progress data.
        if updated.get("is_record"):
            updated["is_record"] = False
            qualification_applied = True
            qual_notes.append("Downgraded all-time record boost due to incomplete coverage.")

        for field in ("headline", "summary", "why_selected", "angle"):
            val = updated.get(field)
            if isinstance(val, str):
                new_val, changed = _qualify_text(val)
                if changed:
                    updated[field] = new_val
                    qualification_applied = True

        # Also qualify any nested deep_thread cards if present.
        thread = updated.get("deep_thread")
        if isinstance(thread, dict) and isinstance(thread.get("cards"), list):
            for card in thread["cards"]:
                for k in ("headline", "body"):
                    if isinstance(card.get(k), str):
                        new_val, changed = _qualify_text(card[k])
                        if changed:
                            card[k] = new_val
                            qualification_applied = True

        if qualification_applied:
            qual_notes.append(
                f"Scoped to recorded Cricsheet matches ({status}; "
                + (effective_profile["provenance_note"] if effective_profile else "coverage unverified")
                + ")."
            )
        elif severe_gap and any(
            SUPERLATIVE_RE.search(str(updated.get(k) or "")) for k in ("headline", "summary")
        ):
            return False, None, f"superlative_invalidated:{status}"

    sample_n = effective_profile["match_count"] if effective_profile else len(item.get("matches") or ())
    date_range = (
        (effective_profile["first_match_date"], effective_profile["last_match_date"])
        if effective_profile
        else (match_date or "", match_date or "")
    )
    updated["coverage"] = build_coverage_metadata(
        effective_profile,
        tier=tier,
        sample_size=sample_n,
        date_range=date_range,
        qualification_applied=qualification_applied,
        qualification_note=" ".join(qual_notes) if qual_notes else (
            effective_profile["provenance_note"] if effective_profile else ""
        ),
    )
    if tier == TIER_BILATERAL:
        updated["coverage"]["activation_reason"] = scope_reason
    return True, updated, None


def filter_milestones(
    milestones: dict,
    *,
    policy: CompetitionPolicy,
    coverage_index: CoverageIndex,
    catalog_lag_days: int | None = None,
) -> tuple[dict, list[dict]]:
    """Filter upcoming milestones, all-rounder doubles, and record watch through policy & continuity gates."""
    suppressed: list[dict] = []
    out = {}
    max_lag = int(policy.guardrails.get("milestone_max_catalog_lag_days", 1))
    require_complete = bool(policy.guardrails.get("require_complete_for_streaks_and_milestones", True))

    for key in ("milestones", "all_rounder_milestones", "record_watch"):
        kept = []
        for entry in milestones.get(key, ()):
            comp = entry.get("competition") or ""
            level = entry.get("level")
            gender = entry.get("gender")
            fmt = entry.get("format")
            allowed, tier, scope_reason = policy.is_allowed(
                competition=comp, level=level, gender=gender, fmt=fmt
            )
            if not allowed:
                suppressed.append({"group": key, "player": entry.get("player"), "competition": comp, "reason": f"competition_scope:{scope_reason}"})
                continue
            prof = coverage_index.lookup(competition=comp, season="__ALL__", gender=gender, level=level, fmt=fmt)
            status = prof["coverage_status"] if prof else STATUS_PARTIAL
            continuity = bool(prof["continuity_verified"]) if prof else False
            if require_complete and (status != STATUS_COMPLETE or not continuity):
                suppressed.append({"group": key, "player": entry.get("player"), "competition": comp, "reason": f"milestone_blocked_coverage:{status}"})
                continue
            if catalog_lag_days is not None and catalog_lag_days > max_lag:
                suppressed.append({"group": key, "player": entry.get("player"), "competition": comp, "reason": f"milestone_blocked_catalog_lag:{catalog_lag_days}d"})
                continue
            kept.append(entry)
        out[key] = kept
    return out, suppressed


def filter_achieved_milestones(
    achievements: list[dict],
    *,
    policy: CompetitionPolicy,
    coverage_index: CoverageIndex,
) -> tuple[list[dict], list[dict]]:
    """Filter replayed milestone crossings through competition scope and continuity gates."""
    kept = []
    suppressed = []
    require_complete = bool(policy.guardrails.get("require_complete_for_streaks_and_milestones", True))
    for entry in achievements:
        comp = entry.get("competition") or ""
        level = entry.get("level")
        gender = entry.get("gender")
        fmt = entry.get("format")
        allowed, tier, scope_reason = policy.is_allowed(
            competition=comp, level=level, gender=gender, fmt=fmt, match_date=entry.get("date")
        )
        if not allowed:
            suppressed.append({"player": entry.get("player"), "competition": comp, "reason": f"competition_scope:{scope_reason}"})
            continue
        prof = coverage_index.lookup(competition=comp, season="__ALL__", gender=gender, level=level, fmt=fmt)
        status = prof["coverage_status"] if prof else STATUS_PARTIAL
        continuity = bool(prof["continuity_verified"]) if prof else False
        if require_complete and (status != STATUS_COMPLETE or not continuity):
            suppressed.append({"player": entry.get("player"), "competition": comp, "reason": f"achieved_milestone_blocked:{status}"})
            continue
        copy_entry = deepcopy(entry)
        copy_entry["coverage"] = build_coverage_metadata(prof, tier=tier)
        kept.append(copy_entry)
    return kept, suppressed
