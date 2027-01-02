"""Comparable T20 observations and evidence-ranked angles for editorial series."""

import itertools
from collections import Counter, defaultdict
from math import isfinite
from statistics import mean

PHASES = {"pp": "Powerplay", "mid": "Middle", "death": "Death"}


def group(rows, key):
    out = defaultdict(list)
    for r in rows:
        out[r[key]].append(r)
    return dict(sorted(out.items()))


def results(rows):
    counts = Counter()
    for r in rows:
        if r["winner"]:
            key = "wins" if r["team"] == r["winner"] else "losses"
        elif r["result"] == "tie":
            key = "ties"
        elif r["result"] == "no result":
            key = "no_results"
        else:
            raise ValueError("Unknown result")
        counts[key] += 1
    return {k: counts[k] for k in ("wins", "losses", "ties", "no_results")}


def rate(rows, p, side):
    runs = sum(r[p + "_" + side + "_runs"] or 0 for r in rows)
    balls = sum(r[p + "_" + side + "_balls"] or 0 for r in rows)
    return 6 * runs / balls if balls else None


def differential(rows, p):
    a, b = (rate(rows, p, k) for k in ("bat", "bowl"))
    return a - b if None not in (a, b) else None


def finding(
    rows,
    subject,
    metric,
    kind,
    labels,
    values,
    unit,
    *,
    effect,
    relationship="series",
    direction=1,
    minimum=1,
    **extra,
):
    ids = sorted({r["match_id"] for r in rows})
    scope = sorted({r["year"] for r in rows})
    if len(values) != len(labels) or not values or not ids:
        raise ValueError("Missing evidence or labels")
    good = all(v is not None and isfinite(v) for v in values)
    complete = extra.pop("complete", True)
    valid = good and len(ids) >= minimum and complete
    base = (
        values[0]
        if len(values) > 1 and relationship in ("series", "comparison")
        else None
    )
    delta = values[-1] - base if good and base is not None else None
    rank = (
        [1 + sum((x - v) * direction > 0 for x in values) for v in values]
        if good and direction
        else []
    )
    scores = {
        "evidence": min(1, len(ids) / 16),
        "significance": min(1, abs(effect)),
        "originality": float(
            kind
            in {
                "reversal",
                "contradiction",
                "drought",
                "recovery",
                "identity",
                "alternation",
                "transformation",
            }
        ),
        "interest": min(1, abs(effect) * 1.3),
        "simplicity": 1 / len(values) ** 0.5,
        "visual": 1 if 2 <= len(values) <= 5 else 0.55,
        "relevance": float(extra.pop("relevance", 0.8)),
    }
    score = sum(scores[k] * w for k, w in zip(scores, (16, 30, 13, 12, 6, 8, 15)))
    return dict(
        id=f"{subject}/{metric}",
        subject=subject,
        competition=rows[0]["competition"],
        scope=scope,
        metric=metric,
        kind=kind,
        comparison_group=list(labels),
        values=list(values),
        unit=unit,
        sample=len(ids),
        direction=direction,
        rank=rank,
        baseline=base,
        difference=delta,
        absolute_difference=abs(delta) if delta is not None else None,
        percentage_points=delta if unit == "%" else None,
        relative_change=delta / base
        if delta is not None and base and base > 0 and unit not in ("net RPO", "%")
        else None,
        relationship=relationship,
        minimum_matches=minimum,
        coverage="verified" if valid else "insufficient",
        eligible=valid,
        publication="owner review required" if valid else "held",
        evidence=ids,
        uncertainty="small sample" if len(ids) < 10 else "descriptive",
        limitations="Historical sample only. No causal claim.",
        scores=scores,
        score=round(score, 3),
        **extra,
    )


def ranked(candidates):
    seen = set()
    for f in sorted(candidates, key=lambda f: (-f["score"], f["id"])):
        key = (
            f["subject"],
            tuple(f["evidence"]),
            tuple(f["comparison_group"]),
            tuple(f["values"]),
            f["unit"],
        )
        if f["eligible"] and key not in seen:
            seen.add(key)
            yield f


def trend(v):
    moves = {a < b for a, b in itertools.pairwise(v) if a != b}
    if len(moves) == 2:
        return "reversal"
    if not moves:
        return "flat"
    return "rise" if True in moves else "decline"


def evolution(rows):
    years = group(rows, "year")
    for metric, unit, scale, direction in [
        ("First innings", "runs", 18, 1),
        ("Overs 16–20", "RPO", 1, 1),
        ("Dot balls", "%", 5, -1),
    ]:
        nums = []
        dens = []
        for rr in years.values():
            if metric == "First innings":
                vals = [r["runs_for"] for r in rr if r["innings"] == 1]
                num, den = sum(vals), len(vals)
            elif metric == "Dot balls":
                num, den = (
                    sum(r["dots"] for r in rr),
                    sum(r["legal_balls_faced"] for r in rr),
                )
            else:
                num, den = (
                    sum(r["death_bat_runs"] or 0 for r in rr),
                    sum(r["death_bat_balls"] or 0 for r in rr),
                )
            nums.append(num)
            dens.append(den)
        if not all(dens):
            continue
        values = [
            n / d * {"%": 100, "RPO": 6, "runs": 1}[unit] for n, d in zip(nums, dens)
        ]
        yield finding(
            rows,
            "Scoring",
            metric,
            trend(values),
            years,
            values,
            unit,
            effect=(max(values) - min(values)) / scale,
            direction=direction,
            numerator=nums,
            denominator=dens,
            minimum=10,
        )


def profile(rows, team, squad):
    rr = [r for r in rows if r["team"] == team]
    league = [r for r in rr if r["stage_group"] == "group"]
    years = group(league, "year")
    if not years:
        return
    counts = [results(g) for g in years.values()]
    wins = [c["wins"] for c in counts]
    games = list(map(len, years.values()))
    rates = [100 * w / n for w, n in zip(wins, games)]
    finals = [r for r in rr if r["stage"] == "Final"]
    titles = sum(r["winner"] == team for r in finals)
    if finals:
        yield finding(
            finals,
            team,
            "Finals",
            "drought" if not titles else "repeat" if titles > 1 else "title",
            ["Finals", "Titles"],
            [len(finals), titles],
            "count",
            relationship="counts",
            effect=len(finals) / len(years),
            winning_years=[r["year"] for r in finals if r["winner"] == team],
            years=[r["year"] for r in finals],
            numerator=titles,
            denominator=len(finals),
        )
    change = rates[-1] - rates[0]
    kind = trend(rates)
    if change >= 25:
        kind = "transformation"
    elif rates[-1] > rates[0] and min(rates) < rates[0]:
        kind = "recovery"
    yield finding(
        league,
        team,
        "League wins",
        kind,
        years,
        rates,
        "%",
        effect=change / 50,
        counts=counts,
        numerator=wins,
        denominator=games,
        minimum=6,
    )
    for p, name in PHASES.items():
        history = differential(league, p)
        vals = [differential(g, p) for g in years.values()]
        if history is None or None in vals:
            continue
        switch = history * vals[-1] < 0
        yield finding(
            league,
            team,
            name,
            "identity"
            if switch
            else "advantage"
            if history > 0
            else "weakness"
            if history < 0
            else "level",
            years,
            vals,
            "net RPO",
            effect=abs(history) / 2 if not switch else abs(history - vals[-1]) / 3,
            aggregate=history,
            persistent=history * vals[-1] > 0,
            minimum=8,
        )
    if squad:
        if any(x["status"] not in {"retained", "trade", "addition"} for x in squad):
            raise ValueError("Unverified squad status")
        added = sum(x["status"] != "retained" for x in squad)
        yield finding(
            league,
            team,
            "Squad",
            "rebuild",
            ["New", "Retained"],
            [added, len(squad) - added],
            "players",
            effect=added / len(squad) * 1.6,
            relationship="composition",
            numerator=added,
            denominator=len(squad),
            direction=0,
        )
    if all(r.get("top1_bat_share") is not None for r in league):
        for key, metric in [
            ("top1_bat_share", "Top scorer"),
            ("top2_bat_share", "Top two"),
        ]:
            vals = [mean(r[key] for r in g) for g in years.values()]
            yield finding(
                league,
                team,
                metric,
                "dependency",
                years,
                vals,
                "%",
                effect=(max(vals) - min(vals)) / 35,
                minimum=12,
                direction=0,
            )


def contrasts(a, b, left, right):
    for p, name in PHASES.items():
        pair = [differential(x, p) for x in (a, b)]
        if None in pair or min(len(a), len(b)) < 5:
            continue
        yield finding(
            a + b,
            left + " v " + right,
            name,
            "contradiction" if pair[0] * pair[1] < 0 else "contrast",
            [left, right],
            pair,
            "net RPO",
            relationship="comparison",
            effect=abs(pair[0] - pair[1]) / 3,
            minimum=5,
            samples=[len(a), len(b)],
            bat=[rate(x, p, "bat") for x in (a, b)],
            against=[rate(x, p, "bowl") for x in (a, b)],
        )


def honours(rows, aliases):
    finals = [r for r in rows if r["stage"] == "Final" and r["winner"] == r["team"]]
    years = [r["year"] for r in finals]
    winners = [aliases[r["team"]] for r in finals]
    runners = [aliases[r["opponent"]] for r in finals]
    count = Counter(winners)
    alternating = (
        len(years) >= 3
        and len(count) == 2
        and all(a != b for a, b in itertools.pairwise(winners))
    )
    yield finding(
        finals,
        "Finals",
        "Titles",
        "alternation" if alternating else "dominance",
        count,
        list(count.values()),
        "titles",
        relationship="categories",
        effect=max(count.values()) / len(years) + 0.25,
        years=years,
        winners=winners,
        runners=runners,
    )
    for t in sorted(set(runners) - set(winners)):
        lost = [r for r in finals if aliases[r["opponent"]] == t]
        yield finding(
            lost,
            t,
            "Final defeats",
            "drought",
            ["Finals"],
            [len(lost)],
            "finals",
            effect=len(lost) / len(years),
            minimum=2,
            years=[r["year"] for r in lost],
        )


def championship(rows, aliases):
    champions = []
    out = []
    leaders = []
    seeds = []
    years = []
    for year, rr in group(rows, "year").items():
        (final,) = [r for r in rr if r["stage"] == "Final" and r["winner"] == r["team"]]
        champion = final["team"]
        qualified = {r["team"] for r in rr if r["stage_group"] != "group"}
        league = group([r for r in rr if r["stage_group"] == "group"], "team")

        def key(t, league=league, rr=rr):
            g = league[t]

            # League standings use the full allocation when an innings is exhausted.
            def nrr(side):
                return (
                    6
                    * sum(r["runs_for"] for r in side)
                    / sum(
                        120
                        if r["wickets_lost"] == 10
                        or (r["innings"] == 2 and r["runs_for"] < r["runs_against"])
                        else r["legal_balls_faced"]
                        for r in side
                    )
                )

            opp = [r for r in rr if r["opponent"] == t and r["stage_group"] == "group"]
            return results(g)["wins"], nrr(g) - nrr(opp)

        order = sorted(league, key=key, reverse=True)
        if len(set(map(key, order))) != len(order):
            raise ValueError("Unresolved league tie")
        leaders.append(aliases[order[0]])
        seeds.append(order.index(champion) + 1)
        years.append(year)
        champions.extend(league[champion])
        out.extend(r for t in league.keys() - qualified for r in league[t])
    yield finding(
        rows,
        "Champions",
        "League finish",
        "knockout",
        years,
        seeds,
        "rank",
        direction=-1,
        effect=1 - seeds.count(1) / len(seeds),
        leaders=leaders,
        numerator=seeds.count(1),
        denominator=len(seeds),
        relationship="sequence",
    )
    yield from contrasts(champions, out, "Champions", "Eliminated")
