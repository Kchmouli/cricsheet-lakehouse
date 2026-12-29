"""Franchise identity and coverage rules for catalog research and drafts."""

from collections import Counter
from fractions import Fraction
from functools import lru_cache
from typing import NamedTuple


class RateRule(NamedTuple):
    numerator: str
    denominator: str
    scale: int
    season_min: int
    pooled_min: int
    lower_better: bool


# Editorial thresholds, independent of official tournament award rules.
RATE_RULES = {
    "strike_rate": RateRule("runs", "balls", 100, 100, 500, False),
    "batting_average": RateRule("runs", "outs", 1, 5, 20, False),
    "economy": RateRule("conceded", "legal_balls", 6, 60, 300, True),
    "bowling_average": RateRule("conceded", "wickets", 1, 5, 25, True),
    "bowling_strike_rate": RateRule("legal_balls", "wickets", 1, 5, 25, True),
}


def qualified_rates(scope, people, metric, player_filter):
    """Compare exact ratios before rounding or truncating the leaderboard."""
    if not (
        scope["competition"] and scope["level"] == "club"
        and scope["format"] == "T20" and scope["balls_per_over"] == 6
    ):
        raise ValueError("Rate research requires a named six-ball club T20 competition")
    rule = RATE_RULES[metric]
    single = scope["season"] is not None or scope["last_seasons"] == 1
    minimum = rule.season_min if single else rule.pooled_min
    qualified = []
    for pid, records in people.items():
        sample = sum(r[rule.denominator] for r in records)
        if sample < minimum:
            continue
        count = sum(r[rule.numerator] for r in records)
        rate = Fraction(rule.scale * count, sample)
        qualified.append((rate, {
            "player_id": pid, "player": records[-1]["player"], "topic": metric,
            "value": round(float(rate), 2), rule.numerator: count, rule.denominator: sample,
        }))
    qualified.sort(key=lambda pair: (
        pair[0] if rule.lower_better else -pair[0], pair[1]["player_id"]
    ))
    if not player_filter:
        counts = Counter(rate for rate, _ in qualified)
        for i, (rate, row) in enumerate(qualified):
            if not i or qualified[i - 1][0] != rate:
                rank = i + 1
            row.update(sample_rank=rank, tied=counts[rate] > 1,
                       joint_leaders=counts[rate] if rank == 1 else 0)
    scope["research_only"] = "Qualified rates are for research only."
    scope["qualification"] = {
        "metric": metric, "minimum": minimum, "unit": rule.denominator,
        "window": "single season" if single else "pooled",
        "qualified": len(qualified), "below_minimum": len(people) - len(qualified),
        "lower_better": rule.lower_better,
    }
    return [row for _, row in qualified]


IPL_ALIASES = {"Delhi Daredevils": "Delhi Capitals", "Kings XI Punjab": "Punjab Kings",
           "Royal Challengers Bangalore": "Royal Challengers Bengaluru",
           "Rising Pune Supergiants": "Rising Pune Supergiant"}
WPL_ALIASES = {"Royal Challengers Bangalore": "Royal Challengers Bengaluru"}


def franchise_names(competition, team):
    """Expand only within a known competition. Keep source scorecards intact."""
    if not team:
        return ()
    aliases = {
        "indian premier league": IPL_ALIASES,
        "women's premier league": WPL_ALIASES,
    }.get((competition or "").casefold(), {})
    for old, current in aliases.items():
        if team.casefold() in (old.casefold(), current.casefold()):
            return current, old
    return (team,)


@lru_cache(maxsize=4096)
def team_key(competition, team):
    names = franchise_names(competition, team)
    return names[0].casefold() if names else ""


# Explicit city-rename map only. Never strip cities generically (e.g. County Ground).
VENUE_ALIASES = {
    "M Chinnaswamy Stadium, Bangalore": "M Chinnaswamy Stadium, Bengaluru",
    "Zahur Ahmed Chowdhury Stadium, Chittagong": "Zahur Ahmed Chowdhury Stadium, Chattogram",
    "St George's Park, Port Elizabeth": "St George's Park, Gqeberha",
    "Buffalo Park, KuGumpo City": "Buffalo Park, East London",
}


@lru_cache(maxsize=4096)
def canonical_venue(venue):
    """Map reviewed city renames while preserving distinct grounds with shared prefixes."""
    if not venue:
        return ""
    text = venue.strip()
    for old, current in VENUE_ALIASES.items():
        if text.casefold() == old.casefold():
            return current
    return text


def venue_key(venue):
    return canonical_venue(venue).casefold()


def canonical_format(fmt, level):
    """Unify international T20s stored under both T20 and IT20 labels."""
    if level == "international" and fmt in ("T20", "IT20"):
        return "IT20"
    return fmt or ""


TOP_WOMEN_INTL = frozenset({
    "Australia", "England", "India", "South Africa",
    "New Zealand", "West Indies", "Sri Lanka", "Pakistan",
})

TOP_MEN_INTL = frozenset({
    "Australia", "England", "India", "South Africa",
    "New Zealand", "West Indies", "Sri Lanka", "Pakistan",
    "Bangladesh", "Afghanistan", "Ireland", "Zimbabwe",
})


def international_tier(gender, *teams):
    """Return 'top' when all participating sides belong to the top international tier."""
    pool = TOP_WOMEN_INTL if gender == "female" else TOP_MEN_INTL
    valid = [t for t in teams if t]
    return "top" if valid and all(t in pool for t in valid) else "all"


def display_format(raw_format, level, gender=None):
    """Honest user-facing format label: never call official T20Is 'IT20'."""
    prefix = f"{'women\'s ' if gender == 'female' else 'men\'s ' if gender == 'male' else ''}"
    if level == "international" and raw_format == "T20":
        return f"{prefix}T20I".strip()
    if level == "international" and raw_format == "IT20":
        return f"{prefix}international T20".strip()
    return f"{prefix}{raw_format}".strip()


def aggregate_restriction(scope):
    """A date range or an event name alone cannot certify international totals."""
    if scope.get("level") != "international" or scope.get("fixtures", 0) <= 1:
        return None
    if (
        (scope.get("competition") or "").casefold() == "icc cricket world cup"
        and scope.get("gender") == "male"
        and scope.get("format") == "ODI"
        and scope["first"][:4] == scope["last"][:4] == "2023"
    ):
        return "Research only. The 2023 men's ODI World Cup archive lacks Afghanistan fixtures."
    return "Research only. International totals lack verified fixture coverage. Select a single match."


def require_draft(scope):
    if scope and scope.get("research_only"):
        raise ValueError(scope["research_only"])
