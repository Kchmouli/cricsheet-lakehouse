"""Reconcile regulation and tie-break scorecards with ball records."""
from collections import Counter

from .benchmarks import CREDIT, figures


def innings_card(doc, inn):
    if inn.get("forfeited"):
        if inn.get("overs"):
            raise ValueError("Forfeited innings contains overs")
        return dict(team=inn["team"], forfeited=True, score=None,
                    bat={}, bowl={}, extras={}, fall=[])
    registry = doc["info"]["registry"]["people"]
    batters, bowlers = set(), set()
    extras = Counter()
    fall = []
    penalties = inn.get("penalty_runs", {})
    score = penalties.get("pre", 0)
    if penalties:
        extras["penalty"] += sum(penalties.values())
    legal = credited = 0
    for over in inn["overs"]:
        for ball in over["deliveries"]:
            batters.update([ball["batter"], ball["non_striker"]])
            bowlers.add(ball["bowler"])
            extra = ball.get("extras", {})
            runs = ball["runs"]
            if runs["batter"] + sum(extra.values()) != runs["total"]:
                raise ValueError("Unbalanced delivery")
            score += runs["total"]
            extras.update(extra)
            legal += "wides" not in extra and "noballs" not in extra
            for wicket in ball.get("wickets", []):
                if wicket["kind"] in {"retired hurt", "retired not out"}:
                    continue
                fall.append([wicket["player_out"], score])
                credited += wicket["kind"] in CREDIT
    score += penalties.get("post", 0)
    # The career scorer skips tie-breaks. Score one requested innings in
    # isolation without mutating the source or including it in regulation.
    single = {"info": doc["info"], "innings": [dict(inn, super_over=False)]}

    def lines(names, fields):
        result = {}
        for name in sorted(names):
            stats = figures(single, registry[name])
            if stats is None:
                raise ValueError(f"Missing participation record for {name}")
            result[name] = [stats[field] for field in fields]
        return result

    bat = lines(batters, ("runs", "balls", "fours", "sixes"))
    bowl = lines(bowlers, ("legal_balls", "conceded", "wickets"))
    if sum(line[0] for line in bat.values()) + sum(extras.values()) != score:
        raise ValueError("Batting does not balance")
    uncharged = sum(extras[k] for k in ("byes", "legbyes", "penalty"))
    if [sum(line[i] for line in bowl.values()) for i in range(3)] != [legal, score - uncharged, credited]:
        raise ValueError("Bowling does not balance")
    return dict(team=inn["team"], score=[score, len(fall), legal],
                extras=dict(extras), bat=bat, bowl=bowl, fall=fall)


def cards(doc, *, super_overs=False):
    return [innings_card(doc, inn) for inn in doc["innings"]
            if bool(inn.get("super_over")) == super_overs]
