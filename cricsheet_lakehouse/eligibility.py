"""Franchise identity and coverage rules for catalog research and drafts."""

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


def team_key(competition, team):
    names = franchise_names(competition, team)
    return names[0].casefold() if names else ""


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
