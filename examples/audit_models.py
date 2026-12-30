"""Recompute model inputs and peer statistics without using story generators."""

from functools import lru_cache
from statistics import mean

from cricsheet_lakehouse.eligibility import international_tier
from cricsheet_lakehouse.win_model import fit
from examples.validate_deliveries import CREDIT, EXEMPT


def repeat(db, c, day):
    """Independently reconstruct the opening-window run comparison from checkpoints."""
    calc = c["calculation"]
    if (
        calc.get("tier") != "all"
        or "rpo_diff" not in calc
        or calc["phase"] != "powerplay"
    ):
        return None
    team = c["team"]
    fmt = "IT20" if c["format"] == "T20" else c["format"]
    start, end = map(int, calc["overs"].split("-"))
    if start != 1:
        return None
    peers = []
    sample = []
    for mid, n, bat, bowl, runs, legal, winner, result, recent in db.execute(
        """
        SELECT a.match_id,i.number,i.team,i.opponent,p.score,p.legal,a.winner,a.result,
               a.date>=date(?,'-240 days')
        FROM audit_games a JOIN innings i USING(match_id) JOIN progression p USING(match_id,number)
        WHERE a.level='international' AND a.canonical_format=? AND a.gender=?
        AND a.date>=date(?,'-1095 days') AND a.end_date<? AND p.over_number=? AND p.legal=?
        ORDER BY a.date,a.match_id,i.number""",
        (day, fmt, c["gender"], day, day, end, 6 * end),
    ):
        if team not in (bat, bowl):
            peers.append((f"{mid}/{n}", runs, 6 * runs / legal))
        elif recent and (bat if calc["role"] == "batting" else bowl) == team:
            sample.append(
                (mid, runs, 6 * runs / legal, result == "win", winner == team)
            )
    sample = sample[::-1][:15]
    if [x[0] for x in peers] != calc["peer_ids"] or [x[0] for x in sample] != c[
        "matches"
    ]:
        return False
    par = mean(x[1] for x in peers)
    diff = mean(x[2] for x in sample) - mean(x[2] for x in peers)
    consistent = [x for x in sample if (x[1] - par) * diff > 0]
    facts = dict(
        games=len(sample),
        consistent=len(consistent),
        baseline_n=len(peers),
        baseline_mean_runs=round(par, 1),
        team_mean_runs=round(mean(x[1] for x in sample), 1),
        rpo_diff=round(diff, 2),
        decided_in_consistent=sum(x[3] for x in consistent),
        won_in_consistent=sum(x[3] and x[4] for x in consistent),
    )
    return all(calc[k] == v for k, v in facts.items())


@lru_cache(maxsize=6)
def training(db, fmt, gender, year, tier):
    # Both revisions use the same estimator. Restrict even matches straddling
    # New Year. Only this connection's match input changes during the refit.
    before = f"{year}-01-01"
    db.execute(
        "CREATE TEMP TABLE matches AS SELECT m.* FROM main.matches m JOIN match_dates d USING(match_id) WHERE d.end_date>=m.date AND d.end_date<?",
        (before,),
    )
    try:
        db.execute("CREATE UNIQUE INDEX temp.model_id ON matches(match_id)")
        try:
            return fit(db, fmt, gender, before, tier=tier)
        except ValueError:
            if tier != "top":
                raise
            return fit(db, fmt, gender, before, tier="all")
    finally:
        db.execute("DROP TABLE temp.matches")


def impact(db, game, calc, innings):
    """Replay expected runs at each ball and count the five-year percentile sample."""
    fmt = game["canonical_format"]
    gender = game["gender"]
    tier = (
        international_tier(gender, game["team1"], game["team2"])
        if game["level"] == "international"
        else "all"
    )
    model = training(db, fmt, gender, game["date"][:4], tier)
    venue = game["venue_key"]
    batting = calc["role"] == "batting"
    fallen = 0
    expected = value = 0.0
    for over in innings["overs"]:
        number = over["over"] + 1
        for ball in over["deliveries"]:
            extras = ball.get("extras", {})
            if calc["player"] == ball["batter" if batting else "bowler"]:
                if "wides" not in extras and (batting or "noballs" not in extras):
                    expected += model.expected_over_runs(number, fallen, venue) / 6
                if not batting:
                    for w in ball.get("wickets", []):
                        if w["kind"] in CREDIT:
                            value += model.wicket_run_value(number, fallen, venue)
            fallen += sum(w["kind"] not in EXEMPT for w in ball.get("wickets", []))
    if round(expected, 1) != calc["expected_runs"] or round(value, 1) != calc.get(
        "wicket_value", 0
    ):
        return False
    observed = (
        calc["runs"] - expected if batting else expected - calc["runs_allowed"] + value
    )
    if round(observed, 1) != calc["rae" if batting else "impact"]:
        return False
    rate = model.scope_par / (model.quota * 6)
    credit = model.wicket_run_value(model.quota // 2, 3, venue)
    n = above = 0
    for team1, team2, r, b, legal, conceded, wickets in db.execute(
        """
        SELECT a.team1,a.team2,f.runs,f.balls,f.legal_balls,f.conceded,f.wickets
        FROM audit_games a JOIN figures f USING(match_id)
        WHERE a.canonical_format=? AND a.gender=? AND a.balls_per_over=6
        AND a.date>=date(?,'-5 years') AND a.end_date<?""",
        (fmt, gender, game["date"], game["date"]),
    ):
        if model.tier == "top" and international_tier(gender, team1, team2) != "top":
            continue
        if (b if batting else legal) < (
            30 if model.quota == 50 else 15 if batting else 12
        ):
            continue
        peer = r - b * rate if batting else legal * rate - conceded + wickets * credit
        n += 1
        above += peer >= observed
    return (
        n == calc["historical_sample"]
        and max(0.1, round(100 * above / n, 1)) == calc["top_pct"]
    )
