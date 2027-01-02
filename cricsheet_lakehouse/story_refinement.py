"""Evidence-driven V5.1 presentation layer, independent of franchise identity."""

from collections import Counter
from itertools import pairwise
from math import isfinite

from .wpl_research import TEAM_SHORT


def layout(c, width=540):
    v = c["values"]
    labels = c["labels"]
    if not v or any(x is None or not isfinite(x) for x in v):
        raise ValueError("Missing chart observation")
    if c["chart"] == "venue":
        return "venue"
    if c["chart"] == "hero":
        if c["finding"].endswith("/Chases"):
            return "chase"
        return "question" if c["title"].endswith("?") else "hero"
    if c["chart"] == "timeline":
        return "timeline"
    if (
        c["chart"] == "stack"
        and len(v) == 2
        and all(isinstance(x, int) and x >= 0 for x in v)
        and 0 < sum(v) <= 24
    ):
        return "units"
    if labels == ["Boundaries", "Other runs"] and min(v) >= 0 and sum(v) > 0:
        return "stack"
    if c.get("axis") or labels == ["Scoring", "Runs saved"]:
        return "contribution"
    if c["chart"] == "diverging":
        if len(v) == 2:
            return (
                "paired"
                if max(map(len, labels)) <= 16 and width >= 420
                else "diverging"
            )
        if len(v) <= 4 and min(v) < 0 < max(v):
            if all(a > b for a, b in pairwise(v)) or all(a < b for a, b in pairwise(v)):
                return "signed"
            if v[0] * v[-1] < 0 and not any("title" in k for k in labels):
                return "change"
        return "diverging"
    return c["chart"]


def dominant(v):
    total = sum(v)
    if abs(total) < 0.005 or abs(total) < 0.9 * sum(map(abs, v)):
        return None
    i = max(range(len(v)), key=lambda i: v[i] / total)
    share = v[i] / total
    if 0.5 < share <= 1:
        return i, round(100 * share)


def refine(data, rows):
    cards = data["slides"]
    topic = data["topic"]
    name = TEAM_SHORT.get(topic, topic)
    cfg = data["wpl_draft"]
    cfg["engine"] = "5.1"
    lead = cards[0]
    labels = lead["labels"]
    v = lead["values"]
    metric = lead["finding"].split("/")[-1]
    phase = metric.lower() + (" overs" if metric.lower() != "powerplay" else "")
    if metric == "Titles" and data["findings"][0]["kind"] == "alternation":
        winners = list(dict.fromkeys(lead["display"]))
        lead["title"] = " and ".join(winners) + " traded titles"
        runners = data["findings"][0]["runners"]
        if len(set(runners)) == 1:
            lead["detail"] = (
                f"{runners[0]} lost every final, "
                + " and ".join(
                    f"{n} to {t}" for t, n in Counter(lead["display"]).items()
                )
                + "."
            )
            cards[:] = [lead]
    elif metric == "League finish":
        lead["title"] = "How often did league leaders win the title?"
        lead["detail"] = (
            "The champions’ league positions, in order, were "
            + ", ".join(cards[1]["display"])
            + "."
        )
        cards.pop(1)
        cards[-1]["labels"][1] = "Missed playoffs"
        cards[-1]["title"] = (
            f"Champions pulled ahead in the {cards[-1]['unit'].split(' ·')[0].lower()}"
        )
    elif metric == "Archive" and v.count(0) == 1 and len(v) == 2:
        i = v.index(0)
        lead.update(
            title=f"{labels[i]} awaits its first {data['competition']} match",
            chart="venue",
            unit="WPL matches before this season",
        )
    elif labels == ["Finals", "Titles"] and v[0]:
        lead.update(
            chart="hero",
            value=f"{v[1]}/{v[0]}",
            unit="finals won",
            title=f"{name} reached {v[0]} finals",
            detail=f"{name} won {v[1]} of {v[0]} finals. The sample is too small to explain why.",
        )
        finals = sorted(
            (r for r in rows if r["team"] == topic and r["stage"] == "Final"),
            key=lambda r: r["date"],
        )
        if (
            len(finals) == v[0]
            and len(finals) <= 5
            and all(r["winner"] for r in finals)
        ):
            results = [
                f"{r['year']} vs {TEAM_SHORT.get(r['opponent'], r['opponent'])}"
                for r in finals
            ]
            scores = [f"{r['runs_for']}–{r['runs_against']}" for r in finals]
            cards.insert(
                1,
                dict(
                    lead,
                    chart="results",
                    title=f"{name} in each final",
                    unit=f"Regulation runs · {name} first",
                    labels=results,
                    display=scores,
                    values=[r["runs_for"] for r in finals],
                    detail=cards.pop()["detail"],
                ),
            )
    elif metric == "Phase contributions":
        best = dominant(v)
        if best:
            i, pct = best
            lead["title"] = (
                f"{labels[i]} overs accounted for {pct}% of the scoring {'rise' if sum(v) > 0 else 'fall'}"
            )
        cards[1]["title"] = "How much came from boundaries?"
        cards[2]["title"] = "First-innings scores by season"
    elif lead["chart"] == "diverging" and len(v) == 2:
        a, b = labels
        high = b if v[1] > v[0] else a
        bat, defence = cards[1]["values"]
        lead["title"] = f"{a} v {b} in the {phase}"
        cards[1]["title"] = (
            f"{high} conceded fewer runs"
            if defence > abs(bat)
            else f"How {a} and {b} scored and defended"
        )
    elif lead["chart"] == "diverging" and len(v) > 2:
        if cards[1]["labels"] == ["Title seasons", "Other seasons"]:
            lead["title"] = f"{name} led in the {phase} only in title years"
            lead["detail"] = (
                f"{name}’s best return was {max(v):+.2f} runs per over in {labels[v.index(max(v))][:4]}."
            )
            cards[1]["title"] = f"{name} in the {phase}"
        elif all(a > b for a, b in pairwise(v)) or all(a < b for a, b in pairwise(v)):
            lead["title"] = (
                f"{name} {'lost' if v[-1] < v[0] else 'gained'} ground every year in the {phase}"
            )
        elif v[0] * v[-1] < 0:
            lead["title"] = (
                f"{name} turned a {phase} deficit into a lead"
                if v[-1] > 0
                else f"{name} lost their {phase} advantage"
            )
    for i, c in enumerate(cards):
        c["page"] = i + 1
        kind = c["layout"] = layout(c)
        c["purpose"] = (
            "cover"
            if not i
            else "explanation"
            if kind == "contribution"
            else "comparison"
            if kind == "paired"
            else "conclusion"
            if i == len(cards) - 1
            else "evidence"
        )
        c["variant"] = (
            "charcoal"
            if not i and kind in ("timeline", "signed")
            else "accent"
            if kind in ("question", "hero")
            else "cream"
        )
        if c["labels"] == ["Scoring", "Runs saved"]:
            bat, defence = c["values"]
            c["labels"] = ["Batting", "Defence"]
            c["unit"] = (
                "Contributions to the gap · runs per over"
                if len(v) == 2
                else "Change in net runs per over"
            )
            c["axis"] = ["Decrease", "Increase"]
            c["focus"] = [
                j
                for j, x in enumerate(c["values"])
                if abs(x) == max(map(abs, c["values"]))
            ]
            if len(v) > 2:
                if bat > 0 > defence:
                    c["title"] = "Scoring rose, but so did runs conceded"
                elif min(bat, defence) > 0:
                    c["title"] = f"{name} scored more and conceded less"
                else:
                    c["title"] = f"How {name} changed in the {phase}"
        if kind == "line" and c["finding"].endswith("/League wins"):
            first, last = c["values"][0], c["values"][-1]
            c["title"] = (
                f"{name} won more often"
                if last > first
                else f"{name} won less often"
                if last < first
                else f"{name}’s league record"
            )
            if lead["chart"] == "stack":
                c["title"] = f"Before the {name} squad changed"
        if kind == "diverging" and any("title" in k for k in c["labels"]):
            c["focus"] = [j for j, k in enumerate(c["labels"]) if "title" in k]
        values = (
            c["value"]
            if kind in ("hero", "question", "chase")
            else ", ".join(f"{a} {b}" for a, b in zip(c["labels"], c["display"]))
        )
        c["copy"] = c["detail"]
        c["alt"] = f"{c['title']}. {c['unit']}. {values}. {c['detail']}".replace(
            "?.", "?"
        )
    platforms(data)


def platforms(data):
    cards = data["slides"]
    cfg = data["wpl_draft"]
    scope = f"{data['competition']} {data['period']}"
    source = "Cricsheet.org (ODC-By 1.0)"
    if any(c["chart"] == "stack" or c["finding"].startswith("Venues/") for c in cards):
        source += " + league registry"
    hook = cards[0]["title"]
    prefix = f"{scope} · {hook}"
    groups = [list(range(1, len(cards) + 1))]
    lines = [c["detail"] for c in cards]
    body = " ".join(lines)
    if (
        (len(cards) > 2 and cards[0]["layout"] == "contribution")
        or len(f"{prefix}\n{body}\n{source}") > 280
        or len(cards) > 4
    ):
        if len(cards) > 2 and cards[0]["layout"] == "contribution":
            groups = [[1, 2], list(range(3, len(cards) + 1))]
        else:
            body = lines[0]
    posts = []
    for i, g in enumerate(groups):
        head = prefix if not i else scope
        text = body if len(groups) == 1 else " ".join(lines[j - 1] for j in g)
        post = f"{head}\n{text}\n{source}"
        if len(post) > 280:
            raise ValueError(post)
        posts.append(post)
    data.update(
        name=hook,
        posts=posts,
        x_media=groups,
        instagram=f"{data['campaign']} · {data['topic']}\n\n{hook}\n\n"
        + " ".join(dict.fromkeys(lines))
        + f"\n\n{cards[0]['context']}\n\n{cfg['first_date']} to {cfg['last_date']} · {source}. Registry checked {cfg['retrieved'][:10]}.",
    )
    data["selection"].update(
        format="thread"
        if len(posts) > 1
        else "comparison"
        if cards[0]["layout"] == "paired"
        else "single",
        instagram="carousel" if len(cards) > 1 else "graphic",
    )


def audit(decks):
    slides = [c for d in decks for c in d["slides"]]
    fields = {
        "covers": [d["slides"][0]["layout"] for d in decks],
        "charts": [c["layout"] for c in slides],
        "openings": [" ".join(c["title"].split()[:2]) for c in slides],
        "explanations": [c["detail"] for c in slides],
        "conclusions": [(c["unit"], tuple(c["display"])) for c in slides],
    }
    result = {
        k: {str(x): n for x, n in Counter(items).items() if n > 1}
        for k, items in fields.items()
    }
    result["adjacent"] = [
        a["title"] for a, b in pairwise(slides) if a["layout"] == b["layout"]
    ]
    return result
