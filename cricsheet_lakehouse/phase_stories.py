"""Compose independent league research cards from ranked phase evidence."""

from html import escape

from .story_graphics import number
from .strategy_views import story


def label(key):
    return key.capitalize()


def card(title, unit, detail, labels, values, layout="diverging", unit_code="net RPO"):
    return {
        "title": title,
        "unit": unit,
        "detail": detail,
        "labels": labels,
        "values": values,
        "display": [number(x, unit_code) for x in values],
        "focus": [i for i, x in enumerate(values) if x == max(values)],
        "chart": layout,
        "layout": layout,
        "finding": unit,
    }


def rank_name(e):
    rank = e["history"][-1]["rank"]["Net"]
    return ("joint " if e["ties"]["Net"] > 1 else "") + f"#{rank}"


def standouts(e):
    for role, records in e["players"].items():
        for item in records:
            p = item["last"]
            if not p or not p["eligible"] or p["share"] < 0.15:
                continue
            views = p["comparisons"]
            if not all(x and x["eligible"] for x in views.values()):
                continue
            advantage = min(
                x["differences"]["rate"] * (0.06 if role == "bat" else -1)
                for x in views.values()
            )
            if advantage < 0.5:
                continue
            yield (
                advantage * p["share"] * (1 - p["share"]) * min(1, p["balls"] / 60),
                role,
                item,
            )


def choose(data, used):
    choices = data["choices"]
    if not any(c["kind"] == "player" for c in choices):
        for key, e in data["evidence"].items():
            if e["recent_sample"] < 60:
                continue
            for score, role, p in standouts(e):
                view = p["last"]["comparisons"]["season"]
                dependency = view["share"]["runs" if role == "bat" else "wickets"]
                if score >= 0.5 or (dependency or 0) >= 0.35:
                    choices.append(
                        {
                            "kind": "player",
                            "phases": [key],
                            "score": round(4 * score, 4),
                            "angle": "dependency"
                            if (dependency or 0) >= 0.35
                            else "individual contrast"
                            if e["history"][-1]["Net"] < 0
                            else "individual performance",
                            "historical": False,
                            "role": role,
                            "player": p["id"],
                            "sample": p["last"]["balls"],
                        }
                    )
    for idea in choices:
        support = max((x[0] for x in support_for(data, idea)), default=0)
        idea["priority"] = round(
            idea["score"] + min(0.45, support) - min(1.25, 0.65 * used[idea["kind"]]), 3
        )
    choices.sort(key=lambda c: -c["priority"])
    seen = set()
    independent = []
    for c in choices:
        key = (
            ("player", c["player"], c["role"])
            if c["kind"] == "player"
            else (
                "historical" if c["historical"] else "current",
                tuple(sorted(c["phases"])),
            )
        )
        if key in seen:
            continue
        seen.add(key)
        independent.append(c)
    alternatives = []
    if independent:
        lead = independent[0]
        for alt in independent[1:]:
            if alt["kind"] in ("spread", "consistent", "start_finish") and set(
                alt["phases"]
            ).issubset(lead["phases"]):
                continue
            if any(
                prev["kind"] == alt["kind"] and alt["kind"] != "player"
                for prev in alternatives
            ):
                continue
            alternatives.append(alt)
    data["alternatives"] = alternatives[:3]
    return choices[0] if choices else None


def support_for(data, idea):
    # Only a positive contribution in the stronger phase can support this contrast.
    if idea["historical"] or idea["kind"] not in (
        "spread",
        "extremes",
        "start_finish",
        "offset",
    ):
        return []
    evidence = data["evidence"]
    keys = sorted(idea["phases"], key=lambda p: -evidence[p]["history"][-1]["Net"])
    key = keys[0]
    role = "bat"
    if len(keys) == 2:
        high, low = [evidence[p]["history"][-1] for p in keys]
        bat = high["Bat"] - low["Bat"]
        defence = low["against"] - high["against"]
        if abs(bat - defence) < 0.1:
            return []
        role = "bat" if bat > defence else "bowl"
    return [
        (score, key, discipline, item)
        for score, discipline, item in standouts(evidence[key])
        if discipline == role
    ]


def player_card(key, role, item, year):
    p = item["last"]
    name = p["name"]
    view = p["comparisons"]["season"]
    other = view["rest"]
    bat = role == "bat"
    title = (
        f"{name} scored {p['runs']} off {p['balls']}"
        if bat
        else f"{name} conceded {p['runs']} in {p['balls']} balls"
    )
    if bat:
        note = f"Teammates scored {other['runs']} off {other['balls']} balls. {name} faced {p['share']:.0%} of the balls."
    else:
        note = f"Other bowlers conceded {other['runs']} in {other['balls']} legal balls. {name} bowled {p['share']:.0%} of the team’s legal deliveries."
    c = card(
        title,
        f"{label(key)} · {year} · {'Strike rate' if bat else 'Economy'} · full league sample",
        note,
        [name, "Teammates"],
        [view["player"]["rate"], other["rate"]],
        "paired" if bat and len(name) <= 16 else "bars",
        "RPO",
    )
    c["comparison"] = {
        "player": item["id"],
        "phase": key,
        "role": role,
        "scope": "season",
    }
    c["focus"] = [0]
    return c


def compose(data, idea):
    keys = idea["phases"]
    ev = data["evidence"]
    season = data["season"]
    kind = idea["kind"]
    k = keys[0]
    e = ev[k]
    a, b = e["history"][0], e["history"][-1]
    if kind == "player":
        role = idea["role"]
        item = next(p for p in e["players"][role] if p["id"] == idea["player"])
        primary = player_card(k, role, item, season)
        context = card(
            f"The team ranked {rank_name(e)}",
            f"{label(k)} · team runs per over",
            f"The side finished {abs(b['Net']):.2f} runs per over {'ahead' if b['Net'] >= 0 else 'behind'} in this comparison.",
            ["Scored", "Conceded"],
            [b["Bat"], b["against"]],
            "paired",
            "RPO",
        )
        views = item["last"]["comparisons"]
        full, matched = views["season"], views["matched"]
        if abs(full["rest"]["rate"] - matched["rest"]["rate"]) >= (
            10 if role == "bat" else 0.6
        ):
            n = len(matched["matches"])
            unit = "Strike rate" if role == "bat" else "Economy"
            c = card(
                f"Only the {n} games they played",
                f"{label(k)} · {season} · {unit}",
                f"Teammates recorded {matched['rest']['runs']} runs from {matched['rest']['balls']} balls in these matches.",
                [item["last"]["name"], "Teammates"],
                [matched["player"]["rate"], matched["rest"]["rate"]],
                "bars",
                "RPO",
            )
            c["comparison"] = dict(primary["comparison"], scope="matched")
            return [primary, c]
        if b["Net"] < -0.25:
            context["title"] = (
                f"The team still trailed in the {k}"
                if k not in ("overall", "death")
                else "The team still finished behind"
            )
            return [primary, context]
        return [primary]
    if idea["historical"]:
        x = dict(
            e,
            phase=k,
            steady=kind == "sustained",
            cross=a["Net"] * b["Net"] < 0,
            rank=b["rank"]["Net"],
            gap=b["Net"],
            opposite=e["bat"] * e["defence"] < 0,
        )
        cards = story(x)
        if kind == "reversal":
            cards[0]["title"] = f"{label(k)} · from {a['Net']:+.2f} to {b['Net']:+.2f}"
        cards[0]["detail"] = (
            f"From {a['season']} to {season}, the net rate changed by {e['change']:+.2f} runs per over."
        )
        if kind == "reversal":
            cards[0]["detail"] = (
                f"That put them {rank_name(e)} in the league in {season}."
            )
        if kind == "concentration":
            cards[0]["title"] = f"{label(k)} · " + (
                "scoring changed most"
                if abs(e["bat"]) > abs(e["defence"])
                else "runs conceded changed most"
            )
        if kind == "joint":
            cards[0]["title"] = (
                f"A turnaround in the {k}"
                if k != "death"
                else "A turnaround at the death"
            )
            cards[0]["detail"] = (
                f"Scoring rose and opponents scored less. The team ranked {rank_name(e)} in {season}."
            )
        if kind == "conflict":
            cards[0]["title"] = (
                f"{label(k)} gains, fewer wins"
                if e["change"] > 0
                else f"More wins despite a weaker {k} rate"
            )
            cards[0]["detail"] = (
                f"League wins went from {a['Win %']:.1f}% to {b['Win %']:.1f}% across the same period."
            )
        if len(e["history"]) == 2:
            cards[0]["layout"] = "change"
    elif kind == "offset":
        title = (
            "Fastest scoring, yet still behind"
            if e["ties"]["Bat"] == 1
            else "Joint fastest, yet still behind"
        )
        cards = [
            card(
                title,
                f"{label(k)} · runs per over",
                f"Opponents scored {-b['Net']:.2f} more runs per over.",
                ["Scored", "Conceded"],
                [b["Bat"], b["against"]],
                "paired",
                "RPO",
            )
        ]
    else:
        vals = [ev[p]["history"][-1]["Net"] for p in keys]
        labels = [label(p) + " " + rank_name(ev[p]) for p in keys]
        if kind == "overall":
            title = (
                "Top overall without leading a phase"
                if ev["overall"]["ties"]["Net"] == 1
                else "Joint leaders without a phase win"
            )
            note = "The overall rate pools league deliveries, giving each phase its actual weight."
            ranks = [ev[p]["history"][-1]["rank"]["Net"] for p in keys[:-1]]
            if len(set(ranks)) == 1 and all(ev[p]["ties"]["Net"] == 1 for p in keys):
                title = f"#{ranks[0]} in every phase, #1 overall"
        elif kind == "consistent":
            title = "Ahead in every phase" if min(vals) > 0 else "Behind in every phase"
            note = f"The narrowest gap was {min(map(abs, vals)):.2f} runs per over."
        else:

            def phrase(p):
                return {
                    "powerplay": "in the powerplay",
                    "middle": "in the middle",
                    "death": "at the death",
                }.get(p, f"in {p}")

            title = {
                "extremes": f"First {phrase(k)}, last {phrase(keys[1])}"
                if all(ev[p]["ties"]["Net"] == 1 for p in keys)
                else f"Opposite ends of the {k} and {keys[1]} tables",
                "spread": f"Stronger in the {k} than the {keys[1]}",
                "start_finish": "Strong start, tough finish"
                if vals[0] > 0
                else "A slow start, a strong finish",
            }[kind]
            note = f"The gap between the two net rates was {abs(vals[0] - vals[1]):.2f} runs per over."
        cards = [card(title, f"{season} · net runs per over", note, labels, vals)]
        if kind == "start_finish" and len(keys) == 2:
            cards[0]["layout"] = "paired"
        if kind in ("spread", "extremes", "start_finish"):
            other = ev[keys[1]]["history"][-1]
            high, low = sorted([b, other], key=lambda r: -r["Net"])
            bat = high["Bat"] - low["Bat"]
            defence = low["against"] - high["against"]
            c = card(
                f"{label(high['phase'])} scoring stood out"
                if bat > abs(defence)
                else "Runs conceded made the difference",
                f"{label(high['phase'])} versus {low['phase']} · net rate",
                f"They scored {abs(bat):.2f} {'more' if bat >= 0 else 'fewer'} and conceded {abs(defence):.2f} {'fewer' if defence >= 0 else 'more'} per over.",
                ["Batting", "Defence"],
                [bat, defence],
            )
            if min(bat, defence) > 0:
                c.update(
                    layout="stack",
                    unit=f"{label(high['phase'])} advantage · runs per over",
                )
            else:
                c.update(layout="contribution", axis=True)
            cards.append(c)
    players = support_for(data, idea)
    if players and max(p[0] for p in players) >= 0.35:
        _, key, role, item = max(players, key=lambda t: t[0])
        cards.append(player_card(key, role, item, season))
    return cards


def league_angles(block, phases, names):
    """Only use complete team tables. Shared leaders never become sole leaders."""
    rows = {(x["team"], x["phase"]): x for x in block}
    ideas = []
    if len(names) < 3 or any(
        (t, p) not in rows
        or rows[t, p]["Net"] is None
        or min(rows[t, p]["faced"], rows[t, p]["bowled"]) < 60
        for t in names
        for p in (*phases, "overall")
    ):
        return ideas
    leaders = {
        p: [t for t in names if rows[t, p]["rank"]["Net"] == 1]
        for p in (*phases, "overall")
    }
    for t, abbr in names.items():
        vals = [rows[t, p]["Net"] for p in phases]
        ranks = [rows[t, p]["rank"]["Net"] for p in phases]
        if leaders["overall"] == [t] and min(ranks) > 1:
            text = f"{abbr} led overall without topping a phase"
            if len(set(ranks)) == 1 and all(sum(rows[t,p]["rank"]["Net"]==ranks[0] for t in names)==1 for p in phases):
                text = f"{abbr} ranked #{ranks[0]} in every phase and #1 overall"
            ideas.append((8, t, text))
        if min(vals) > 0.1:
            ideas.append(
                (3 + min(vals), t, f"{abbr} outscored opponents in every phase")
            )
        if max(vals) < -0.1:
            ideas.append((3 - max(vals), t, f"{abbr} trailed in every phase"))
        spread = max(vals) - min(vals)
        if (
            spread >= 1
            and max(ranks) == len(names)
            and min(ranks) == 1
            and len(leaders[phases[ranks.index(1)]]) == 1
        ):
            ideas.append(
                (
                    5 + min(2, spread / 2),
                    t,
                    f"{abbr} went from first to last across phases",
                )
            )
        if spread >= 1:
            ideas.append(
                (
                    min(4, spread),
                    t,
                    f"{abbr}’s phase gap reached {spread:.2f} runs per over",
                )
            )
    if all(len(leaders[p]) == 1 for p in phases) and len(
        {leaders[p][0] for p in phases}
    ) == len(phases):
        ideas.append((4, None, "A different leader in every phase"))
    return sorted(ideas, key=lambda x: -x[0])


def league_cards(table, phases, season, aliases=None):
    block = [r for r in table if r["season"] == season]
    teams = sorted(
        (x for x in block if x["phase"] == "overall"),
        key=lambda x: x["rank"]["Net"] or 999,
    )
    names = [t["team"] for t in teams]
    initials = [(aliases or {}).get(t, "".join(s[0] for s in t.split())) for t in names]
    angles = league_angles(block, phases, dict(zip(names, initials)))
    peak = max(
        (abs(r["Net"]) for r in block if r["Net"] is not None),
        default=0,
    )
    cards = []
    for start in range(0, len(names), 5):
        for j in range(0, len(phases), 3):
            part = [*phases[j : j + 3],"overall"]
            cells = []
            for i in range(start, min(start + 5, len(names))):
                row = [initials[i] if initials.count(initials[i]) == 1 else names[i]]
                for p in part:
                    x = next(
                        r for r in block if r["team"] == names[i] and r["phase"] == p
                    )
                    row.append(
                        ("0.00" if abs(x["Net"])<.005 else number(x["Net"],"net RPO")) if x["Net"] is not None else "—"
                    )
                cells.append(row)
            headline = next(
                (
                    text
                    for _, team, text in angles
                    if team in names[start : start + 5] or (not team and not start)
                ),
                "Where each side led or trailed",
            )
            c = card(
                headline,
                "Net runs per over",
                "Charcoal shows a lead and red a deficit. Darker cells show larger gaps.",
                [label(k) for k in part],
                [0],
                "league",
            )
            c.update(
                peak=peak,
                angles=angles,
                cells=cells,
                display=[" ".join(row) for row in cells],
            )
            cards.append(c)
    return cards


def grid(c):
    text = (
        '<div class="viz"><div class="measure">'
        + escape(c["unit"])
        + '</div><table style="border-spacing:4px;width:100%;text-align:center;font-size:20px"><tr><th>Team</th>'
    )
    text += "".join(f"<th>{escape(k)}</th>" for k in c["labels"]) + "</tr>"
    for team, *values in c["cells"]:
        text += f"<tr><th>{escape(team)}</th>"
        for v in values:
            scale = abs(float(v)) / c["peak"] if v != "—" and c["peak"] else 0
            idx = min(2, int(scale * 3))
            color = (
                ("#e8deca", "#706053", "#211d19")[idx]
                if v.startswith("+")
                else ("#ffdfd4", "#f1977e", "#a1200f")[idx]
            )
            ink = "#fff" if idx == 2 or (idx == 1 and v.startswith("+")) else "#171410"
            style = f"background:{color};color:{ink}" if scale else ""
            text += f'<td style="padding:6px 3px;{style}">{escape(v)}</td>'
        text += "</tr>"
    return text + "</table></div>"
