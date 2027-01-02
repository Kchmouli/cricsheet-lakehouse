"""Independent, replayable editorial drafts from existing phase research."""

import json
from collections import Counter
from copy import deepcopy
from pathlib import Path

from . import wpl_cards as w
from .league_strategy import PHASES, load, matrix
from .phase_research import players, research
from .phase_stories import choose, compose, league_cards
from .series import validate_slides
from .wpl_research import TEAM_SHORT


def distinct(data):
    seen = set()
    for idea in data["choices"]:
        kind = idea["kind"]
        key = (
            idea.get("player"),
            idea.get("role"),
            *sorted(idea["phases"]),
            "conflict"
            if kind == "conflict"
            else "history"
            if idea["historical"]
            else "current",
        )
        if key in seen:
            continue
        seen.add(key)
        yield idea


def player_proof(item, role, phase, season):
    p = item["last"]
    matched = p["comparisons"]["matched"]
    full = p["comparisons"]["season"]
    if not (matched["eligible"] and full["eligible"]):
        raise ValueError("Insufficient exposure")
    different = matched["matches"] != full["matches"]
    view = matched if different else full
    scope = "Matched appearances" if different else "Full league season"
    n = len(view["matches"])
    name = p["name"]
    own, rest = view["player"], view["rest"]
    bat = role == "bat"
    metric = "Strike rate" if bat else "Economy"
    if bat:
        if own["runs"] >= rest["runs"] and own["balls"] < rest["balls"]:
            hook = (
                f"{name} matched the rest in fewer balls"
                if own["runs"] == rest["runs"]
                else f"{name} outscored the rest in fewer balls"
            )
        elif own["runs"] >= 0.9 * rest["runs"] and own["balls"] <= 0.7 * rest["balls"]:
            hook = f"{name} nearly matched the rest"
        else:
            hook = f"{name} hit {own['runs']} off {own['balls']}"
        sentence = f"{name} scored {own['runs']} off {own['balls']}. The other batters made {rest['runs']} off {rest['balls']}."
    else:
        gap = rest["rate"] - own["rate"]
        hook = f"{name} conceded {gap:.2f} fewer per over"
        sentence = f"{name} conceded {own['runs']} in {own['balls']} legal balls. The other bowlers conceded {rest['runs']} in {rest['balls']}."
    from .phase_stories import card

    c = card(
        hook,
        f"{phase.capitalize()} · {metric} · {n} games",
        sentence,
        [name, "Other batters" if bat else "Other bowlers"],
        [own["rate"], rest["rate"]],
        "paired" if bat and len(name) <= 16 else "bars",
        "RPO",
    )
    c.update(
        focus=[0],
        comparison={"player": item["id"], "role": role, "phase": phase, "scope": scope},
    )
    text = f"{phase.capitalize()} · {n} games. {sentence} {metric} {own['rate']:.2f} vs {rest['rate']:.2f}."
    return c, text, scope


def team_ideas(data):
    for a in distinct(data):
        keys = a["phases"]
        kind = a["kind"]
        e = data["evidence"]
        year = data["season"]
        history = a["historical"]
        scope = "League · all opponents"
        evidence = {}
        if kind == "player":
            k = keys[0]
            item = next(x for x in e[k]["players"][a["role"]] if x["id"] == a["player"])
            c, copy, scope = player_proof(item, a["role"], k, year)
            cards = [c]
            evidence = item["last"]["comparisons"]
            ids = evidence["matched" if scope.startswith("Matched") else "season"][
                "matches"
            ]
            series = "Player comparison"
        else:
            cards = compose(data, a)
            # The library gives individual comparisons their own selectable drafts.
            cards = [c for c in cards if not c.get("comparison")]
            ids = sorted(
                {
                    m
                    for k in keys
                    for y, g in e[k]["matches"].items()
                    if history or y == year
                    for m in g
                }
            )
            evidence = {
                k: [r for r in e[k]["history"] if history or r["season"] == year]
                for k in keys
            }
            series = (
                "History"
                if history
                else "League rankings"
                if kind in ("overall", "consistent")
                else "Phase contrast"
            )
            if kind in ("conflict", "offset"):
                series = "Contradiction"
            first = cards[0]
            if kind == "spread":
                first["title"] = (
                    f"{keys[0].capitalize()} or {keys[1]}? A gap of {abs(evidence[keys[0]][-1]['Net'] - evidence[keys[1]][-1]['Net']):.2f} per over"
                )
            copy = first["detail"]
            if history:
                k = keys[0]
                lo, hi = evidence[k][0], evidence[k][-1]
                phrase = {
                    "death": "at the death",
                    "middle": "in the middle overs",
                    "powerplay": "in the powerplay",
                }.get(k, "overall")
                if kind != "conflict":
                    copy = f"Net runs per over {phrase} went from {lo['Net']:+.2f} in {lo['season']} to {hi['Net']:+.2f} in {hi['season']}."
                    if kind in ("change", "reversal"):
                        first["title"] = (
                            f"From deficit to lead {phrase}"
                            if lo["Net"] < 0 < hi["Net"]
                            else f"From lead to deficit {phrase}"
                            if lo["Net"] > 0 > hi["Net"]
                            else f"How scoring changed {phrase}"
                        )
                if kind == "joint" and k == "overall":
                    first["title"] = "A turnaround with bat and ball"
                if kind == "change":
                    first["title"] = (
                        f"{k.capitalize()} net rate {'rose' if e[k]['change'] > 0 else 'fell'} by {abs(e[k]['change']):.2f}"
                    )
                if kind == "concentration":
                    first["title"] = (
                        f"{k.capitalize()} gains came mainly from "
                        + (
                            "scoring"
                            if abs(e[k]["bat"]) > abs(e[k]["defence"])
                            else "fewer runs conceded"
                        )
                        if e[k]["change"] > 0
                        else f"Where the {k} rate slipped"
                    )
            elif kind in (
                "overall",
                "consistent",
                "extremes",
                "start_finish",
                "spread",
            ):
                copy = (
                    "Net runs per over · "
                    + ", ".join(f"{k} {evidence[k][-1]['Net']:+.2f}" for k in keys)
                    + "."
                )
            if kind == "offset":
                k = keys[0]
                row = evidence[k][-1]
                copy = f"The fastest scoring side in the {k} overs made {row['Bat']:.2f} runs per over but conceded {row['against']:.2f}."
            elif kind == "conflict":
                copy = (
                    f"{k.capitalize()} net rate went from {lo['Net']:+.2f} to {hi['Net']:+.2f} runs per over. "
                    + copy
                )
            elif kind in ("extremes", "spread", "start_finish") or kind in (
                "overall",
                "consistent",
            ):
                copy = first["title"] + ". " + copy
        yield a, series, scope, cards, copy, evidence, ids


def library(root=Path("data"), as_of=None):
    original, reg, fixtures, digest = w.load(root)
    day = as_of or w.india_today().isoformat()
    comp = reg["competition"]
    short = reg["provider"]
    campaign = f"{short} {fixtures[0]['date'][:4]}"
    db = root / "wpl-2027/wpl.sqlite"
    rows, meta = load(db, root, comp)
    dates = {x["match_id"]: x["date"] for x in original}
    if meta["revisions"] != {x["match_id"]: x["sha256"] for x in original}:
        raise ValueError("Archive changed")
    table = matrix(rows)
    season = rows[-1]["season"]
    teams = research(table, rows, players(db, root, rows, comp), comp, PHASES, season)
    used = Counter()
    pool = []

    def add(
        key,
        topic,
        series,
        scope,
        cards,
        copy,
        evidence,
        ids,
        priority,
        dependency="Historical",
        tags=(),
    ):
        ids = sorted(set(ids))
        first, last = min(dates[m] for m in ids), max(dates[m] for m in ids)
        years = first[:4] if first[:4] == last[:4] else first[:4] + "–" + last[:4]
        cards = deepcopy(cards)
        for i, c in enumerate(cards, 1):
            c["page"] = i
            c["alt"] = (
                f"{c['title']}. {c['unit']}. "
                + ", ".join(f"{k} {v}" for k, v in zip(c["labels"], c["display"]))
                + ". "
                + c["detail"]
            )
            if c["layout"] == "league":
                c["alt"] = (
                    c["title"]
                    + ". "
                    + " ".join(c["labels"])
                    + ". "
                    + " / ".join(c["display"])
                )
        headline = cards[0]["title"]
        source = "Cricsheet.org (ODC-By 1.0)"
        if dependency != "Historical":
            source += f" + {short} registry"
        lead = f"{short} {years} · {topic} · {scope}"
        if series == "Player comparison":
            lead = f"{short} {years} · {topic} · " + (
                "Matched league appearances"
                if scope.startswith("Matched")
                else "Full league season"
            )
        if dependency == "Squad":
            lead = f"{campaign} · {topic} · post-auction squad (history through {last[:4]})"
        if (
            dependency == "Historical"
            and series == "Tournament history"
            and topic in TEAM_SHORT.values()
        ):
            copy = headline + ". " + copy
        if series == "Tournament history" and topic not in TEAM_SHORT.values():
            lead = f"{short} {years} · {headline}"
        x = f"{lead}\n{copy}\n{source}"
        if sum(1 + (ord(ch) > 127) for ch in x) > 280:
            x = f"{short} {years} · {topic}\n{copy}\n{source}"
        ig = f"{campaign} · {topic}\n\n{copy}"
        if len(cards) > 1 and cards[-1]["detail"] != copy:
            ig += "\n\n" + cards[-1]["detail"]
        ig += f"\n\n{scope} · {len(ids)} matches · {first} to {last}\n{source}"
        if dependency == "Squad":
            cards[0]["registry_label"] = (
                f"{campaign} · squad checked {reg['retrieved'][:10]}"
            )
        if dependency != "Historical":
            ig += f" · checked {reg['retrieved'][:10]}"
        cfg = {
            "engine": 6,
            "deck_id": key,
            "as_of": day,
            "first_date": first,
            "last_date": last,
            "registry_sha256": digest,
            "retrieved": reg["retrieved"],
            "sources": [reg["source"], *reg["sources"]],
        }
        data = {
            "selection": {
                "format": "carousel" if len(cards) > 1 else "single graphic",
                "reason": series,
            },
            "name": headline,
            "topic": topic,
            "competition": short,
            "campaign": campaign + " Library",
            "scope": f"{years} · {scope}",
            "series": series,
            "dependency": dependency,
            "priority": round(priority, 3),
            "date": last,
            "wpl_draft": cfg,
            "slides": cards,
            "posts": [x],
            "x_media": [list(range(1, len(cards) + 1))],
            "instagram": ig,
            "evidence": [
                {
                    "story": {"id": key, "claim": key, "competition": comp},
                    "support": evidence,
                }
            ],
            "revisions": {mid: meta["revisions"][mid] for mid in ids},
            "tags": list(tags),
        }
        if sum(1 + (ord(ch) > 127) for ch in x) > 280 or len(ig) > 2200:
            raise ValueError(x)
        validate_slides(data)
        pool.append(data)

    for team, d in teams.items():
        selected = choose(d, used)
        if selected:
            used[selected["kind"]] += 1
        for a, series, scope, cards, copy, proof, ids in team_ideas(d):
            alias = TEAM_SHORT[team]
            key = "-".join(
                [
                    alias.lower(),
                    a["kind"],
                    *a["phases"],
                    *([a["player"], a["role"]] if "player" in a else []),
                ]
            )
            add(
                key,
                alias,
                series,
                scope,
                cards,
                copy,
                proof,
                ids,
                a["priority"],
                tags=[alias + "/" + k for k in a["phases"]],
            )
    league = league_cards(table, PHASES, season, TEAM_SHORT)
    current = [r for r in table if r["season"] == season]
    ids = [r["mid"] for r in rows if r["season"] == season and r["league"]]
    add(
        "phase-table",
        "League comparison",
        "League rankings",
        "League · all opponents",
        league,
        league[0]["title"]
        + ". Each phase compares the rate scored with the rate conceded.",
        current,
        ids,
        league[0]["angles"][0][0] if league[0]["angles"] else 1,
        tags=[t + "/overall" for t in TEAM_SHORT.values()],
    )
    for slug in w.DECK_SLUGS:
        d = w.compose(slug, root, engine="5.1", as_of=day)
        cards = d["slides"]
        dep = "Historical"
        scope = "All stages"
        topic = d["topic"]
        match_ids = list(dates)
        if topic in teams:
            if cards[0]["layout"] == "units":
                dep = "Squad"
                cards = cards[:1]
                scope = "Post-auction squad"
            elif cards[0]["layout"] == "hero":
                scope = "Finals and league"
            elif (
                any("title" in k for k in cards[0]["labels"])
                and cards[0]["layout"] == "diverging"
            ):
                scope = "League · title seasons"
                match_ids = [r["mid"] for r in rows if r["league"]]
            else:
                continue
            topic = TEAM_SHORT[topic]
        elif slug.startswith("opener") or slug == "venues":
            dep = "Fixture"
            scope = (
                "All stages · all opponents"
                if slug.startswith("opener")
                else "Venue history"
            )
        elif slug == "intro":
            scope = "Finals"
            match_ids = [r["mid"] for r in rows if r["stage"] == "Final"]
        elif slug == "champions":
            scope = "League and playoffs"
        series = "Tournament history" if dep == "Historical" else dep + " preview"
        add(
            slug,
            topic,
            series,
            scope,
            cards,
            cards[0]["detail"],
            d["findings"],
            match_ids,
            max(f["score"] for f in d["findings"]) / 16,
            dep,
            tags=[topic + "/overall"],
        )
    ordered = sorted(pool, key=lambda x: (-x["priority"], x["wpl_draft"]["deck_id"]))
    for i, d in enumerate(ordered, 1):
        d["rank"] = i
        d["related"] = [
            j
            for j, other in enumerate(ordered, 1)
            if i != j and set(d["tags"]) & set(other["tags"])
        ]
    return json.loads(json.dumps(ordered, allow_nan=False))


def replay(deck_id, root, as_of):
    for d in library(root, as_of):
        if d["wpl_draft"]["deck_id"] == deck_id:
            return d
    raise ValueError("Story no longer eligible")
