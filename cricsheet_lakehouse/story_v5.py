"""Interpret recorded T20 evidence. All differences are descriptive."""

from collections import Counter
from itertools import pairwise
from statistics import mean

from . import story_findings as sf
from .story_graphics import slide


def parts(a, b):
    """Each pair contains rates scored and allowed, each on its own denominator."""
    return [b[0] - a[0], a[1] - b[1]]


def pattern(v):
    if len(v) < 2 or None in v:
        return "insufficient"
    d = [b - a for a, b in pairwise(v)]
    if max(d) < 0:
        return "decline"
    if min(d) > 0:
        return "rise"
    if min(v) < min(v[0], v[-1]):
        return "recovery"
    return sf.trend(v)


def rates(g, p):
    return [sf.rate(g, p, s) for s in ("bat", "bowl")]


def card(f, title, label, note, **kw):
    c = slide(f, title, label, note, context=note, **kw)
    c["alt"] = (
        f"{title}. {label}. "
        + ", ".join(f"{k} {v}" for k, v in zip(c["labels"], c["display"]))
        + ". "
        + note
    )
    return c


def split(f, values, title):
    bat, defence = values
    total = sum(values)
    if abs(total) < 0.005:
        note = (
            "The two changes cancelled out."
            if abs(bat) > 0.005
            else "Neither rate changed materially."
        )
    elif abs(abs(bat) - abs(defence)) < 0.01:
        note = "The two components were similar in size."
    else:
        note = (
            "Runs conceded accounted for the larger movement."
            if abs(defence) > abs(bat)
            else "Scoring accounted for the larger movement."
        )
        if bat * defence < 0:
            note += " The other change offset part of it."
    if abs(total) > 0.005 and max(abs(bat), abs(defence)) > 0.005:
        note = f"Scoring {'rose' if bat > 0 else 'fell'} by {abs(bat):.2f} runs per over. Opponents scored {abs(defence):.2f} {'fewer' if defence > 0 else 'more'} per over."
    f["components"] = values
    return card(
        dict(f, values=values, comparison_group=["Scoring", "Runs saved"], rank=[]),
        title,
        "Change in net runs per over",
        note,
    )


def profile(pool, rows, team, name):
    league = [r for r in rows if r["team"] == team and r["stage_group"] == "group"]
    years = sf.group(league, "year")
    facts = {x["metric"]: x for x in pool if x["eligible"]}
    if not years or "League wins" not in facts:
        raise ValueError("No qualified league history")
    win = facts["League wins"]
    final = facts.get("Finals")
    squad = facts.get("Squad")
    titles = set(final["winning_years"]) if final else set()
    candidates = []

    def offer(f, score, cards):
        f["editorial_priority"] = round(score, 3)
        candidates.append((score, f["metric"], cards))

    a, b = win["values"][0], win["values"][-1]
    x, y = win["numerator"][0], win["numerator"][-1]
    record = card(
        win,
        f"{name} in the league",
        "League win rate",
        f"{name} won {x} of {win['denominator'][0]} in {min(years)} and {y} of {win['denominator'][-1]} in {max(years)}.",
    )
    offer(win, abs(a - b) / 20, [record])
    if final:
        n, t = final["values"]
        if not t and n >= 2:
            count = sum(win["numerator"])
            offer(
                final,
                n * 1.8,
                [
                    card(
                        final,
                        f"{n} finals, still waiting",
                        "Finals reached and titles won",
                        f"{name} lost all {n} finals. That small sample cannot explain why.",
                    ),
                    card(
                        win,
                        "Getting there was different",
                        "League win rate",
                        f"{name} won {count} of {len(league)} league matches across those seasons."
                        if n == len(years)
                        else f"{name} won {count} of {len(league)} league matches overall.",
                    ),
                ],
            )
    if squad:
        added, total = squad["numerator"], squad["denominator"]
        offer(
            squad,
            added / total * 7,
            [
                card(
                    squad,
                    f"{added} new faces at {name}",
                    "Post-auction squad",
                    f"{name} retained {total - added} players and added {added}. The starting XI remains open.",
                ),
                record,
            ],
        )
    for p, label in sf.PHASES.items():
        f = facts.get(label)
        if not f or len(years) < 2:
            continue
        v = f["values"]
        if max(v) == min(v):
            continue
        start, end = v[0], v[-1]
        shape = pattern(v)
        m = {"pp": "powerplay", "mid": "middle overs", "death": "death overs"}[p]
        groups = list(years.values())
        changes = parts(rates(groups[0], p), rates(groups[-1], p))
        crossed = start * end < 0
        steady = shape in ("rise", "decline") and len(v) >= 3
        aligned = min(len(titles), len(years) - len(titles)) >= 2 and all(
            (z > 0 if yr in titles else z < 0) for yr, z in zip(years, v)
        )
        score = abs(end - start) + steady + crossed * 0.7 + aligned * 3
        if len(years) < 3:
            score *= 0.5
        headline = f"{name} in the {m}"
        if aligned:
            headline = "The split between title seasons and the rest"
        elif steady:
            headline = (
                f"{name} {'gained' if end > start else 'lost'} ground every season"
            )
        elif crossed:
            headline = (
                f"A {m} deficit became a lead"
                if end > 0
                else f"The {m} lead disappeared"
            )
        elif shape == "recovery":
            headline = f"{name} recovered after a dip"
        note = f"{name} went from {start:+.2f} to {end:+.2f} runs per over in the {m}."
        if aligned:
            note = f"{name} outscored opponents in the {m} only in their title seasons."
        elif crossed:
            note = f"In the {m}, {name} went from {start:+.2f} in {min(years)} to {end:+.2f} runs per over in {max(years)}."
        c = card(f, headline, m.capitalize() + " · league net runs per over", note)
        if titles and c["chart"] == "diverging":
            c["labels"] = [str(k) + (" · title" if k in titles else "") for k in years]
            c["alt"] += (
                " Title seasons include " + ", ".join(map(str, sorted(titles))) + "."
            )
        c["focus"] = [len(v) - 1] if crossed or steady else []
        if aligned:
            vals = [
                [z for k, z in zip(years, v) if (k in titles) == flag]
                for flag in (True, False)
            ]
            means = list(map(mean, vals))
            extra = card(
                dict(
                    f,
                    values=means,
                    rank=[],
                    comparison_group=["Title seasons", "Other seasons"],
                ),
                "How far apart were they?",
                "Mean seasonal differential · runs per over",
                f"The gap was {means[0] - means[1]:.2f} runs per over. Just {len(v)} seasons inform the comparison.",
            )
        else:
            extra = split(
                f, changes, f"What changed from {min(years)} to {max(years)}?"
            )
        offer(f, score, [c, extra, record] if not aligned else [c, extra])
    return max(candidates, key=lambda x: x[:2])[2]


def evolution(rows, pool, root):
    import sqlite3
    from contextlib import closing

    g = sf.group(rows, "year")
    first, last = min(g), max(g)
    a, b = g[first], g[last]

    def contributions(rs):
        balls = sum(r["legal_balls_faced"] for r in rs)
        return [6 * sum(r[p + "_bat_runs"] or 0 for r in rs) / balls for p in sf.PHASES]

    changes = [y - x for x, y in zip(contributions(a), contributions(b))]
    delta = sum(changes)
    f = sf.finding(
        a + b,
        "Scoring",
        "Phase contributions",
        "change",
        sf.PHASES.values(),
        changes,
        "net RPO",
        effect=abs(delta),
        relationship="components",
    )
    pool.append(f)
    key = max(range(len(changes)), key=lambda i: changes[i] * (1 if delta >= 0 else -1))
    title = (
        f"The {list(sf.PHASES.values())[key].lower()} overs made the biggest difference"
        if len(set(map(abs, changes))) == len(changes) and abs(delta) > 0.005
        else "How the scoring rate changed"
    )
    c = card(
        f,
        title,
        "Contribution to overall runs per over",
        f"Scoring {'rose' if delta > 0 else 'fell'} by {abs(delta):.2f} runs per over from {first} to {last}."
        if abs(delta) > 0.005
        else "The overall rate barely changed.",
    )
    c["focus"] = [key]
    c["axis"] = ["Decrease", "Increase"]
    with closing(
        sqlite3.connect(
            (root / "wpl-2027" / "wpl.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        boundary = dict(
            db.execute(
                "select match_id,sum(boundary_runs) from gold_team_match_phase group by match_id"
            )
        )

    def br(rs):
        return (
            6
            * sum(boundary[r["match_id"]] for r in rs if r["innings"] == 1)
            / sum(r["legal_balls_faced"] for r in rs)
        )

    diff = br(b) - br(a)
    h = sf.finding(
        a + b,
        "Scoring",
        "Boundary contributions",
        "change",
        ["Boundaries", "Other runs"],
        [diff, delta - diff],
        "net RPO",
        effect=abs(delta),
        relationship="components",
    )
    pool.append(h)
    other = card(
        h,
        "Where did the runs come from?",
        "Change in runs per over",
        f"Boundary runs {'rose' if diff > 0 else 'fell'} by {abs(diff):.2f} per over. Other runs include extras.",
    )
    other["axis"] = c["axis"]
    trend = next(x for x in pool if x["metric"] == "First innings")
    vals = trend["values"]
    low = vals.index(min(vals))
    t = card(
        trend,
        "The first innings tells another story",
        "Mean first-innings score",
        f"The lowest average came in {trend['scope'][low]}. The last season averaged {vals[-1]:.1f}.",
    )
    t["focus"] = [low]
    return [c, other, t]


def revise(data, rows, root):
    pool = data["findings"]
    cfg = data["wpl_draft"]
    deck = cfg["deck_id"]
    cards = data["slides"]
    topic = data["topic"]
    method = "Rates use regulation deliveries only. Short chases can change the sample."
    if deck.startswith("profile_"):
        from .wpl_research import TEAM_SHORT

        cards = profile(pool, rows, topic, TEAM_SHORT[topic])
        method = "League phase rates subtract runs conceded per over from runs scored per over. Results include tie-break winners."
    elif deck == "evolution":
        cards = evolution(rows, pool, root)
        method = "Each phase’s runs are divided by all legal balls in that season and multiplied by six. The comparison includes changes in phase length."
    elif deck == "champions":
        f = pool[0]
        n = f["denominator"]
        k = f["numerator"]
        cards[0].update(
            title="What was first place worth?",
            unit="titles won by league leaders",
            detail=f"Only {k} of {n} league leaders won the title."
            if k < n / 2
            else f"League leaders won {k} of {n} titles.",
        )
        cards[1]["detail"] = (
            f"The champions started the playoffs outside first place {n - k} times."
        )
        cards[-1]["detail"] = (
            f"In the {cards[-1]['unit'].split(' ·')[0].lower()}, the league-stage gap was {abs(cards[-1]['values'][0] - cards[-1]['values'][1]):.2f} runs per over."
        )
        method = f"Only {n} editions are available. Rates pool actual deliveries. Eliminated teams missed the playoffs."
    elif deck.startswith("opener"):
        f = max((x for x in pool if "bat" in x), key=lambda z: abs(z["difference"]))
        cards = [c for c in cards if c["finding"] == f["id"]]
        if len(cards) < 2:
            cards.append(cards[0].copy())
        order = sorted(range(2), key=lambda i: f["values"][i])
        low, high = [f["comparison_group"][i] for i in order]
        v = parts(*[(f["bat"][i], f["against"][i]) for i in order])
        cards[0]["title"] = (
            "Runs conceded separated them"
            if abs(v[1]) > abs(v[0])
            else "The bigger gap was in scoring"
        )
        if abs(sum(v)) < 0.005:
            cards[0]["title"] = "The components balanced out"
        cards[0]["detail"] = (
            f"In the {f['metric'].lower()} overs, {high} held a {abs(sum(v)):.2f} run-per-over edge over {low} against all opponents."
        )
        cards[1] = split(f, v, f"Inside the gap for {high}")
        cards[1]["detail"] = (
            f"{high} scored {abs(v[0]):.2f} {'more' if v[0] >= 0 else 'fewer'} and conceded {abs(v[1]):.2f} {'fewer' if v[1] >= 0 else 'more'} runs per over."
        )
        if abs(sum(v)) < 0.005:
            cards[0]["detail"] = (
                f"{high} and {low} finished level to two decimal places."
            )
        cards = cards[:2]
    elif deck == "intro":
        f = pool[0]
        if len(set(f["runners"])) == 1 and f["kind"] == "alternation":
            cards[0]["title"] = "The winners alternated"
            cards[0]["detail"] = (
                " and ".join(f["comparison_group"])
                + f" traded titles. Both beat {f['runners'][0]} in the final."
            )
            cards[1]["title"] = f"{f['runners'][0]} reached every final"
            cards[1]["detail"] = (
                f"{f['runners'][0]} lost "
                + " and ".join(f"{n} to {t}" for t, n in Counter(f["winners"]).items())
                + "."
            )
        method = "Finals count once per completed edition."
    elif deck == "venues":
        cards[0]["detail"] = cards[0]["detail"].replace(" · ", ", and ")
        if len(cards) > 1:
            cards[1]["detail"] = (
                f"Chasing teams won {pool[1]['numerator']} of {pool[1]['denominator']} at {pool[1]['subject']}. The toss is a separate question."
            )
        method = "Scheduled fixtures are separate from completed games. Chase results do not measure the effect of winning the toss."
    posts = []
    for i, c in enumerate(cards, 1):
        c["page"] = i
        c["copy"] = c["detail"]
        c["context"] = method
        c["alt"] = (
            c["title"]
            + ". "
            + c["unit"]
            + ". "
            + ", ".join(f"{k} {z}" for k, z in zip(c["labels"], c["display"]))
            + ". "
            + c["detail"]
        )
        lead = f"{topic} | {data['competition']} {data['period']}\n" if i == 1 else ""
        source = "Cricsheet.org (ODC-By 1.0)" + (
            " + league registry" if c["chart"] == "stack" or deck == "venues" else ""
        )
        posts.append(f"{i}/{len(cards)} {lead}{c['detail']}\n{source}")
    cfg["engine"] = 5
    data.update(
        slides=cards,
        posts=posts,
        name=cards[0]["title"],
        instagram=f"{data['campaign']} · {topic}\n\n{cards[0]['detail']} {cards[-1]['detail']}\n\n{method}\n\n{cfg['first_date']} to {cfg['last_date']} · Cricsheet.org (ODC-By 1.0). League registry checked {cfg['retrieved'][:10]}.",
    )
    if any(len(p) > 280 for p in posts):
        raise ValueError(posts)
    return data
