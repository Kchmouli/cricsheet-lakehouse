"""Standalone offline review. Only a whitelisted projection enters the page."""

import hashlib
import json
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.player_names import load_player_names
from cricsheet_lakehouse.story_display import prepare_display
from examples.benchmark_plan import database

RATINGS = (
    "Exceptional",
    "Worth developing",
    "Interesting but needs improvement",
    "Too obvious",
    "Repetitive",
    "Misleading",
    "Incorrect",
    "Irrelevant",
)


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def present(reports, root, out):
    """Apply current display names after selection, outside the as-of inputs."""
    plan = json.loads((out / "plan.json").read_text())
    archives = sorted(
        (root / "landing" / name / "source.zip" for name in plan["archives"]),
        key=lambda p: -p.stat().st_size,
    )
    names = load_player_names(root / "player-names.json")
    with closing(database(out / "inputs" / "analytics.sqlite")) as db:
        for report in reports:
            prepare_display(db, report["picks"], [report["fixture"]], names, archives)
            if any("story_context" not in c for c in report["picks"]):
                raise ValueError("Cannot identify all story sources")


def project(c, fixture):
    c = {**c, **c.get("display", {})}
    details = []
    for label, rank in c.get("history", {}).items():
        if label in (
            "format",
            "competition",
            "centuries and five-wicket haul",
            "competition losing scores",
            "successful chase",
            "career",
        ):
            details.append(
                f"{label.title()} · {rank['rank']:,} of {rank['denominator']:,} including this performance. Earlier ties {rank['prior_ties']:,}. {rank['qualification']}"
            )
    if comp := c.get("comparison"):
        details.append(
            f"{comp['hits']} of {comp['sample']} earlier observations met this comparison. {comp['criterion']}."
        )
    if c["topic"] == "player_matchup":
        e = c["evidence"][0]
        details.append(
            f"{e['games']} games. Against this bowler {e['runs']} off {e['balls']}, {e['dismissals']} dismissals. Rest of attack {e['other_runs']} off {e['other_balls']}, {e['other_dismissals']} dismissals. Small sample."
        )
    if c["topic"] == "impact_above_expected":
        details.append(
            "Expected runs are model estimates for the observed game states. Bowling comparisons count team runs. Historical percentiles use a simpler scoring baseline."
        )
    text = c.get("headline") or c["summary"]
    summary = c["summary"]
    if summary.startswith(text):
        summary = summary[len(text) :].lstrip(". ")
    card = {
        "date": fixture["date"],
        "fixture": f"{fixture['team']} v {fixture['opponent']} · {fixture['format']}",
        "evidence": c["date"],
        "context": " · ".join(
            filter(None, [c.get("competition"), c.get("gender"), c.get("format")])
        ),
        "title": text,
        "text": summary,
        "why": c.get("why_selected") or c.get("angle", ""),
        "details": details,
        "games": c.get("matches")
        or [e["match_id"] for e in c.get("evidence", []) if "match_id" in e],
    }
    if context := c.get("story_context"):
        card.update(
            fixture=context["source"],
            context=context.get("fixture", ""),
            relationship=context["kind"],
        )
    return card


def build(folder, reports, trial):
    cards = {}
    mapping = {}
    for report in reports:
        for i, c in enumerate(report["picks"], 1):
            view = project(c, report["fixture"])
            token = digest([trial, view])[:20]
            cards[token] = {"id": token, **view}
            mapping.setdefault(token, []).append(
                (report["arm"], report["fixture"]["date"], i)
            )
    deck = [cards[k] for k in sorted(cards)]
    return write_deck(folder, deck, mapping, trial)


def write_deck(folder, deck, mapping, trial):
    if not deck:
        raise ValueError("No cards to review")
    if len(deck) != len(mapping) or {c["id"] for c in deck} != set(mapping):
        raise ValueError("Invalid blind review key")
    payload = json.dumps(
        {"deck": deck, "choices": RATINGS, "study": digest([trial, deck])},
        ensure_ascii=True,
    ).replace("<", r"\u003c")
    template = Path(__file__).with_name("blind_review.html").read_text(encoding="utf8")
    if (folder / "review.html").exists() or (folder / "key.json").exists():
        if (folder / "review.html").is_file() and (folder / "key.json").is_file():
            if payload in (folder / "review.html").read_text(
                encoding="utf8"
            ) and json.loads((folder / "key.json").read_text()) == json.loads(
                json.dumps(mapping)
            ):
                return len(deck)
        raise ValueError(
            "A different review already exists. Use a fresh output folder."
        )
    (folder / "review.html").write_text(
        template.replace("{{DATA}}", payload), encoding="utf8"
    )
    (folder / "key.json").write_text(json.dumps(mapping, indent=2), encoding="utf8")
    return len(deck)
