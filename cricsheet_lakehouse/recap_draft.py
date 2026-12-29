"""Export local, dated recap drafts for owner review."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from zipfile import BadZipFile

from . import brand
from .discover import sources
from .player_names import load_player_names, match_display_map, replace_display_names
from .recaps import build
from .series import export
from .social import CREDIT
from .timing import india_today


def panel(lead, period):
    topic = lead["topic"]
    if "recovery" in lead:
        rebound = lead["recovery"]
        title = "Five overs to rebuild"
        value = f"{rebound['runs']}/0"
        unit = f"overs {rebound['first_over']}–{rebound['last_over']}"
    elif topic == "repeat_finish":
        r = lead["record"]
        title = r["name"]
        value = f"{r['better']} of {len(r['matches'])}"
        unit = "higher scoring rate" if r["role"] == "batting" else "lower economy rate"
    elif topic == "chase_player":
        p = lead["player"]
        title = p["name"]
        batting = lead["role"] == "batting"
        value = (
            f"{p['runs']} off {p['balls']}"
            if batting
            else f"{p['wickets']} for {p['conceded']}"
        )
        unit = (
            "from over 16" if batting else f"in {p['balls']} legal balls from over 16"
        )
    elif topic == "chase_pressure":
        title = "Thirty balls left"
        g = lead["sample"][lead["match_id"]]
        value = f"{g['need']} off 30"
        unit = f"{g['need'] / 5:.1f} runs per over required"
    elif topic == "finishing":
        title = "The final five overs"
        value = f"{lead['sample']['ranked'][0]['gap']:+g}"
        unit = "runs vs the matched median"
    elif topic == "five_over_response":
        title = "Five overs without another loss"
        value = f"{lead['sample']['clean']} of {lead['sample']['eligible']}"
        unit = "eligible innings"
    elif topic == "champion_windows":
        title = "Champions vs opponents"
        value = f"{lead['sample']['periods'][1]['margin']:+}"
        unit = "net runs in overs 7–12"
    elif topic == "tour_result":
        title = f"{lead['format']} series"
        value = lead["value"]
        unit = "match wins"
    elif topic == "tour_player":
        title = f"Top three for {lead['metric']}"
        value = str(len(lead["stats"]))
        unit = "formats"
    elif topic == "wicket_cluster":
        title = f"Overs {lead['first_over']}–{lead['last_over']}"
        value = str(lead["wickets"])
        unit = f"wickets for {lead['runs']} runs"
    elif topic == "partnership":
        title = "The biggest stand"
        value = str(lead["runs"])
        unit = f"runs in {lead['legal_balls']} legal balls"
    elif topic == "batting_share":
        title = "One batter’s share"
        value = f"{100 * lead['runs'] / lead['team_runs']:.1f}%"
        unit = "of the innings total"
    elif topic in ("share_history", "bowling_history", "partnership_history"):
        title = "How often does that happen?"
        value = lead["value"]
        unit = (
            "wicketless performances"
            if topic == "bowling_history"
            else "earlier innings"
        )
        period = lead["period"]
    elif topic == "wicketless_control":
        title = "Pressure without wickets"
        value = str(lead["conceded"])
        unit = f"runs off {lead['legal_balls']} legal balls"
    else:
        title = "When wickets fell together"
        value = f"{len(lead['matches'])} of {len(lead['eligible_matches'])}"
        unit = "eligible matches"
    return {
        **(
            {"windows": lead["sample"]["periods"]}
            if topic == "champion_windows"
            else {}
        ),
        "title": title,
        "value": value,
        "unit": unit,
        "detail": lead["summary"],
        "period": period,
    }


def compose(db, root, request, today, archives, *, player_names=None):
    kind, key, ranks = request["kind"], request["id"], request["ranks"]
    if (
        kind not in ("matches", "series", "tours")
        or not isinstance(ranks, list)
        or not 1 <= len(ranks) <= 5
        or any(type(r) != int or r < 1 for r in ranks)
        or len(set(ranks)) != len(ranks)
    ):
        raise ValueError("Select one to five distinct positive ranks")
    queue = json.loads((root / "recap-queue.json").read_text(encoding="utf8"))
    config = json.loads((root / "recap-series.json").read_text(encoding="utf-8-sig"))
    saved = queue.get(kind, {}).get(key)
    if not saved or saved["state"] != "ready":
        raise ValueError("Select a ready recap")
    current = build(db, config, today, queue)
    if current[kind].get(key) != saved:
        raise ValueError("Recap changed. Refresh the queue and review again.")
    ids = (
        [key]
        if kind == "matches"
        else sorted(f["match_id"] for f in saved["fixtures"] if f["state"] == "ready")
    )
    matches = {mid: current["matches"][mid] for mid in ids}
    if max(ranks) > len(saved["insights"]):
        raise ValueError("Requested rank unavailable")
    needed = {mid: m["sha256"] for mid, m in matches.items()}
    leads = [saved["insights"][r - 1] for r in ranks]
    compare = request.get("compare", False)
    if compare:
        if len(leads) != 1 or "comparison" not in leads[0]:
            raise ValueError(
                "Select one batting, bowling or partnership lead with at least 20 comparable performances"
            )
        history = leads[0]["comparison"]
        sample = history["sample"]
        needed.update({r["id"]: r["sha256"] for r in sample})
    else:
        leads = [{k: v for k, v in lead.items() if k != "comparison"} for lead in leads]
    dates = set()
    for mid, doc in sources(needed, archives):
        days = doc["info"]["dates"]
        if max(days) >= today.isoformat():
            raise ValueError("Use completed historical match dates only")
        if mid in matches:
            dates.update(days)
        elif max(days) >= matches[key]["date"]:
            raise ValueError("Comparison overlaps the match date")
    start, end = min(dates), max(dates)
    period = start if start == end else f"{start} to {end}"
    first = matches[ids[0]]
    event = first["competition"] or "International"
    gender = "Women" if first["gender"] == "female" else "Men"
    name = " vs ".join(first["teams"]) if kind == "matches" else key
    competition = f"{gender} / {first['format']} / {event}"
    if kind == "tours":
        competition = f"{gender} / Tour review"
    if compare:
        count = len(sample)
        hits = history["hits"]
        n = leads[0]["innings"]
        label = "first" if n == 1 else "second"
        span = f"{sample[-1]['date']} to {sample[0]['date']}"
        bowling = leads[0]["topic"] == "wicketless_control"
        partnership = leads[0]["topic"] == "partnership"
        if partnership:
            runs = leads[0]["runs"]
            summary = f"In {hits} of the last {count} eligible {label} innings of 100+ runs, a pair added at least {runs}."
        elif bowling:
            balls = leads[0]["legal_balls"]
            runs = leads[0]["conceded"]
            summary = f"Of {count} eligible wicketless {label}-innings performances of {balls} legal balls, {hits} cost at most {runs} runs."
        else:
            summary = f"A batter matched or beat that share in {hits} of the last {count} eligible {label} innings of 100+ runs."
        summary += " Standard targets only."
        leads.append(
            {
                "topic": "partnership_history"
                if partnership
                else "bowling_history"
                if bowling
                else "share_history",
                "summary": summary,
                "value": f"{hits} of {count}",
                "period": span,
            }
        )
    slides = []
    posts = []
    verified_names = (
        load_player_names(root / "player-names.json")
        if player_names is None
        else player_names
    )
    name_map = match_display_map(db, ids, verified_names) if verified_names else {}
    used_names = {}
    lines = []
    for i, lead in enumerate(leads, 1):
        slide = panel(lead, period)
        text = slide["detail"]
        if lead["topic"] in ("batting_share", "wicketless_control"):
            player = db.execute(
                "SELECT player FROM figures WHERE match_id=? AND number=? AND player_id=?",
                (key, lead["innings"], lead["player_id"]),
            ).fetchone()[0]
            if lead["topic"] == "batting_share":
                text = f"{player} made {lead['runs']} off {lead['balls_faced']} — {slide['value']} of the {lead['team_runs']} runs for {lead['team']}."
            else:
                text = f"{player} took 0 for {lead['conceded']} off {lead['legal_balls']} legal balls. Other bowlers conceded {lead['other_conceded']} off {lead['other_balls']}."
        elif lead["topic"] == "repeated_clusters":
            text = f"{lead['team']} lost 3+ wickets in two consecutive full overs across {slide['value']} eligible matches."
            slide["detail"] = text
        if "innings" in lead:
            text = f"Innings {lead['innings']} · {text}"
            slide["detail"] = text
        if lead["topic"] in ("share_history", "bowling_history", "partnership_history"):
            slide["scope_label"] = "Competition history"
            text = f"{competition} | {lead['period']}\n{text}"
        if name_map:
            slide["title"] = replace_display_names(slide["title"], name_map, verified_names, used_names)
            slide["detail"] = replace_display_names(slide["detail"], name_map, verified_names, used_names)
            text = replace_display_names(text, name_map, verified_names, used_names)
        slides.append(slide)
        lines.append(text)
        body = f"{name} | {period}\n{text}" if i == 1 else text
        if i == len(leads):
            body += "\n\nCricsheet https://cricsheet.org/ | ODC-By https://opendatacommons.org/licenses/by/1-0/"
        if len(leads) > 1:
            body += f"\n\n{i}/{len(leads)}"
        if sum(1 if ord(c) < 128 else 2 for c in body) > 280:
            raise ValueError("X text budget exceeded. Choose a different rank.")
        posts.append(body)
    caption = "\n\n".join(
        [f"{competition} | {name} | {period}", *lines, CREDIT, "#CricketStats"]
    )
    if len(caption) > 2200:
        raise ValueError("Instagram text budget exceeded")
    return {
        "recap": request,
        "name": name,
        "competition": competition,
        "date": end,
        "slides": slides,
        "posts": posts,
        "instagram": caption,
        "evidence": {"dates": sorted(dates), "sources": needed, "leads": leads},
        **({"player_names": dict(sorted(used_names.items()))} if used_names else {}),
        "selection": {
            "format": "thread" if len(leads) > 1 else "single",
            "reason": "Historical recap. Check context and evidence before approval.",
        },
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--match")
    group.add_argument("--series")
    group.add_argument("--tour")
    p.add_argument("--ranks", nargs="+", type=int)
    p.add_argument(
        "--compare",
        action="store_true",
        help="Add historical context to one eligible batting, bowling or partnership lead",
    )
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--channel", default="msedge")
    brand.option(p)
    args = p.parse_args()
    request = {
        "kind": "matches" if args.match else "tours" if args.tour else "series",
        "id": args.match or args.series or args.tour,
        "ranks": args.ranks or [1],
        "compare": args.compare,
    }
    try:
        if args.tour and not args.ranks:
            queue = json.loads(
                (args.root / "recap-queue.json").read_text(encoding="utf8")
            )
            total = len(queue.get("tours", {}).get(args.tour, {}).get("insights", []))
            request["ranks"] = list(range(1, min(total, 5) + 1)) or [1]
        with closing(
            sqlite3.connect(
                (args.root / "analytics.sqlite").resolve().as_uri() + "?mode=ro",
                uri=True,
            )
        ) as db:
            db.execute("BEGIN")
            data = compose(
                db,
                args.root,
                request,
                india_today(),
                sorted((args.root / "landing").glob("*/source.zip")),
            )
        export(data, args.out, args.channel, brand_dir=args.brand_dir)
    except (
        ValueError,
        KeyError,
        OSError,
        sqlite3.Error,
        ImportError,
        BadZipFile,
    ) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
