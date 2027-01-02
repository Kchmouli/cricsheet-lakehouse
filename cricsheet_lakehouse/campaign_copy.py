"""Apply a private campaign edit to a replayed draft, outside discovery."""

import itertools
import json
from hashlib import sha256

PUBLIC = {
    "League rankings": "Did You Know?",
    "Tournament history": "Did You Know?",
    "Player comparison": "Behind the Numbers",
    "History": "Behind the Numbers",
    "Phase contrast": "Behind the Numbers",
    "Contradiction": "Beyond the Scorecard",
    "Fixture preview": "Beyond the Scorecard",
    "Squad preview": "Beyond the Scorecard",
}


def edits(root):
    rows = json.loads((root / "wpl-2027/production.json").read_text(encoding="utf8"))
    result = {row[1]: row for row in rows}
    if len(rows) != len(result):
        raise ValueError("Duplicate shortlist ID")
    return result


PHASE = {
    "powerplay": "in the powerplay",
    "middle": "in the middle overs",
    "death": "at the death",
    "overall": "overall",
}


def rate(value):
    return "0.00" if abs(value) < 0.005 else f"{value:+.2f}"


def caption(d):
    """Write from the same comparison sample used by the graphic."""
    c = d["slides"][0]
    team = d["topic"]
    cfg = d["wpl_draft"]
    first, last = cfg["first_date"][:4], cfg["last_date"][:4]
    support = d["evidence"][0]["support"]
    if "comparison" in c:
        comp = c["comparison"]
        matched = comp["scope"].startswith("Matched")
        sample = support["matched" if matched else "season"]
        n = len(sample["matches"])
        scope = f"in the same {n} games" if matched else f"across all {n} league games"
        own, others = sample["player"], sample["rest"]
        name = c["labels"][0]
        phase = PHASE[comp["phase"]]
        if comp["role"] == "bat":
            return (
                (
                    f"{name} scored {own['runs']} off {own['balls']} {phase} in the WPL {last} league stage. "
                    f"The rest of {team} made {others['runs']} off {others['balls']} {scope}."
                ),
                f"{name} struck at {own['rate']:.2f}. The other batters scored at {others['rate']:.2f} runs per 100 balls.",
            )
        return (
            (
                f"{name} conceded {own['rate']:.2f} runs an over {phase} in the WPL {last} league stage. "
                f"The rest of {team}’s attack went for {others['rate']:.2f} {scope}."
            ),
            c["detail"],
        )
    if d["dependency"] == "Squad":
        return (
            f"{c['detail']} The WPL 2027 squad comparison draws on {first}–{last} records.",
            f"The squad list was checked on {cfg['retrieved'][:10]}.",
        )
    if d["series"] == "Tournament history":
        if c["unit"] == "Champions by season":
            return f"{d['name']} in the WPL from {first} to {last}.", c["detail"]
        if (
            c["display"]
            and all(str(x).isdigit() for x in c["display"])
            and c["labels"][0] == first
        ):
            count = c["display"].count("1")
            return (
                f"The league leaders won the WPL title in just {count} of {len(c['display'])} seasons from {first} to {last}.",
                c["detail"],
            )
        return (
            f"{d['name']} in the WPL league stage from {first} to {last}. {c['detail']}",
            d["slides"][-1]["detail"],
        )
    if first != last and isinstance(support, dict):
        phase, history = next(iter(support.items()))
        start, end = history[0]["Net"], history[-1]["Net"]

        def margin(v):
            if abs(v) < 0.005:
                return "finished within 0.01 runs an over of their opponents"
            return f"{'led' if v > 0 else 'trailed'} by {abs(v):.2f} runs an over"

        lead = (
            f"{team} {margin(start)} {PHASE[phase]} in the {first} WPL league stage. "
            f"By {last}, they {margin(end)}."
        )
        if d["series"] == "Contradiction":
            lead += " " + c["detail"]
        elif all(a["Net"] > b["Net"] for a, b in itertools.pairwise(history)):
            lead += " Their margin fell every season."
        return lead, d["slides"][-1]["detail"]
    if isinstance(support, dict) and len(support) >= 2:
        margins = [(PHASE[p], rows[-1]["Net"]) for p, rows in support.items()]
        if len(margins) == 2:

            def phrase(item):
                where, v = item
                return f"{'led' if v > 0 else 'trailed'} by {abs(v):.2f} runs an over {where}"

            return (
                f"{team} {phrase(margins[0])} and {phrase(margins[1])} in the WPL {last} league stage.",
                c["detail"],
            )
        rates = ", ".join(f"{rate(v)} {p}" for p, v in margins)
        return (
            f"{team} in the WPL {last} league stage: {d['name'].lower()}. Their margins in runs per over were {rates}.",
            c["detail"],
        )
    return f"{d['name']}. {team} · WPL {last} league stage.", c["detail"]


def revise(d, row=None):
    if row is None:
        row = [d["rank"], d["wpl_draft"]["deck_id"], d["name"], None, *caption(d)]
        for slide in d["slides"]:
            slide["display"] = [
                "0.00" if x in ("-0.00", "+0.00") else x for x in slide["display"]
            ]
            slide["alt"] = (
                slide["alt"].replace("-0.00", "0.00").replace("+0.00", "0.00")
            )
    rank, key, title, _day, lead, extra = row
    cfg = d["wpl_draft"]
    if (rank, key, title) != (d["rank"], cfg["deck_id"], d["name"]):
        raise ValueError(f"Selection changed for {key}")
    d["production"] = sha256(json.dumps(row).encode()).hexdigest()
    d["public_series"] = PUBLIC[d["series"]]
    d["campaign"] = "WPL 2027 Preseason"
    source = "Cricsheet.org (ODC-By 1.0)"
    if d["dependency"] != "Historical":
        source += " + WPL"
    line = f"WPL 2027 preview · {d['public_series']}"
    d["posts"] = [f"{lead}\n\n{line}\n{source}"]
    d["instagram"] = (
        f"{lead}\n\n{extra}\n\n{line}\n{cfg['first_date']} to {cfg['last_date']} · {source}"
    )
    for c in d["slides"]:
        if c["detail"].endswith("and conceded 0.00 fewer runs per over."):
            before = c["detail"]
            c["detail"] = before.replace(
                "and conceded 0.00 fewer runs per over.",
                "per over. Their opponents’ rate was unchanged.",
            )
            c["alt"] = c["alt"].replace(before, c["detail"])
    return d
