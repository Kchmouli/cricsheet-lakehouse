"""Prepare one player story for X and Instagram without publishing."""

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from datetime import date
from html import escape
from pathlib import Path
from zipfile import BadZipFile

from . import brand
from .preview import preview, schedule
from .social import CREDIT, scoped_story
from .timing import away_option, india_today, window


def support(entry):
    return len({r["match_id"] for r in entry["story"]["evidence"]})


def choose(entries):
    """Prefer the largest match sample per topic, keeping input order on ties."""
    best = {}
    for entry in entries:
        topic = entry["story"]["topic"]
        if topic not in best or support(entry) > support(best[topic]):
            best[topic] = entry
    strong = [e for e in best.values() if support(e) >= 3]
    if len(strong) >= 2:
        return strong, "Distinct topics each draw on at least three matches."
    return [
        max(best.values(), key=support)
    ], "Fewer than two distinct topics have three supporting matches each."


def compose(db, rows, today, archives, history, thread, *, auto=False, away=()):
    selected = schedule(rows, today, window(today, away), away=away)
    enrich = False
    if auto:
        if thread or not 1 <= len(selected) <= 6:
            raise ValueError("Use --auto alone with one to six requests")
        if len(selected) == 1 and selected[0][1].get("profile") == "dependency":
            enrich = True
    elif not (2 <= len(selected) <= 6 if thread else len(selected) == 1):
        raise ValueError(
            "Select one request or use --thread with 2 to 6 distinct requests for today, tomorrow or an explicit away date"
        )
    evidence = []
    unavailable = []
    topics = set()
    identity = None
    for day, row in selected:
        if not row.get("player") or not (row.get("profile") or row.get("metric")):
            raise ValueError("Specify a player and one metric or profile per request")
        report = preview(db, row, today, archives, 1, history, fresh=True)
        if not report["candidates"]:
            if auto:
                unavailable.append(row)
                continue
            raise ValueError("No eligible unreviewed story for " + str(row))
        c = report["candidates"][0]
        scope = report["scope"]
        key = (
            day,
            row["competition"],
            row["gender"],
            row["level"],
            row["format"],
            row["balls_per_over"],
            c.get("player_id"),
        )
        if (
            not key[-1]
            or (identity and identity != key)
            or (not auto and c["topic"] in topics)
        ):
            raise ValueError(
                "Use distinct topics for the same player, fixture date and competition scope"
            )
        identity = key
        topics.add(c["topic"])
        evidence.append(
            {"scope": scope, "story": c, "catalog_version": report["catalog_version"]}
        )
    if enrich and evidence:
        # Use the resolved ID so a namesake cannot supply the second topic.
        player_id = evidence[0]["story"]["player_id"]
        extra = {**selected[0][1], "profile": "team-share", "last_seasons": 1}
        extra.pop("player")
        report = preview(db, extra, today, archives, sys.maxsize, history, fresh=True)
        candidate = next(
            (c for c in report["candidates"] if c["player_id"] == player_id), None
        )
        if candidate:
            report["scope"]["schedule"] = {**extra, "player": player_id}
            evidence.append(
                {
                    "scope": report["scope"],
                    "story": candidate,
                    "catalog_version": report["catalog_version"],
                }
            )
        else:
            unavailable.append({**extra, "player": player_id})
    if not evidence:
        raise ValueError("No eligible unreviewed stories")
    reason = "Format selected manually."
    counts = [{"topic": e["story"]["topic"], "matches": support(e)} for e in evidence]
    if auto:
        evidence, reason = choose(evidence)
        thread = len(evidence) > 1
    data = assemble(db, evidence, thread)
    data["selection"] = {
        "automatic": auto,
        "format": "thread" if thread else "single",
        "reason": reason,
        "samples": counts,
        "unavailable": unavailable,
    }
    return data


def assemble(db, evidence, thread):
    facts = []
    topics = {e["story"]["topic"] for e in evidence}
    for entry in evidence:
        scope = entry["scope"]
        c = entry["story"]
        row = scope["schedule"]
        day = row["date"]
        name = c["player"]
        event = row["competition"]
        period = scope["first"] + " to " + scope["last"]
        title, _, value, unit, detail, caption = scoped_story(c, scope)
        if c["topic"] == "dependency":
            totals = Counter()
            for item in c["evidence"]:
                season = db.execute(
                    "SELECT season FROM matches WHERE match_id=? AND sha256=?",
                    (item["match_id"], item["sha256"]),
                ).fetchone()
                if not season:
                    raise ValueError("Missing season evidence")
                totals[season[0]] += item["counts"]["runs"]
            if sum(totals.values()) != c["denominator"]:
                raise ValueError("Season totals disagree with player runs")
            if thread and 2 <= len(totals) <= 5:
                bars = [
                    (s, totals[s]) for s in reversed(scope["seasons"]) if s in totals
                ]
                breakdown = "\n".join(f"{s}   {n:,}" for s, n in bars)
                facts.append(
                    {
                        "title": "Runs by season",
                        "value": f"{c['denominator']:,}",
                        "unit": "runs",
                        "detail": breakdown,
                        "bars": bars,
                        "text": f"{name} scored {c['denominator']:,} runs in the {event} over these seasons.\n\n{breakdown}",
                    }
                )
            title = "Boundary share"
        if c["topic"] == "team-share":
            title = "Team share"
        if "profile" in row:
            caption = caption.removeprefix(
                f"{scope['preview']} History from {scope['first']} to {scope['last']}. "
            )
            if c["topic"] != "team-share":
                caption = period + ". " + caption
        else:
            caption = f"{title} ({period}). {name} recorded {value} {unit}. {detail}"
        facts.append(
            {
                "title": title,
                "value": value,
                "unit": unit,
                "detail": detail,
                "text": caption,
                "period": period,
            }
        )
    if thread:
        hook = f"What do the numbers tell us about {name}?"
        question = "Which of these numbers surprised you most?"
        if topics == {"dependency", "team-share"}:
            hook = f"How much did {name} rely on boundaries? And how much did the team rely on {name}?"
            question = "Which tells you more about a batter's role, boundary share or share of team runs?"
        facts.insert(
            0,
            {
                "title": event,
                "value": name,
                "unit": "In numbers",
                "detail": hook,
                "text": f"{event} | {hook}",
            },
        )
        facts.append(
            {
                "title": event,
                "value": name,
                "unit": "Your take",
                "detail": question,
                "text": question,
            }
        )
    posts = []
    for i, f in enumerate(facts, 1):
        text = f["text"]
        if i == len(facts):
            text += "\n\nCricsheet https://cricsheet.org/ | ODC-By https://opendatacommons.org/licenses/by/1-0/"
        if thread:
            text += f"\n\n{i}/{len(facts)}"
        if sum(1 if ord(ch) < 128 else 2 for ch in text) > 280:
            raise ValueError(
                f"Post {i} exceeds the conservative X text budget. Shorten the selection or wording."
            )
        posts.append(text)
    caption = (
        "\n\n".join(f["text"] for f in facts) + "\n\n" + CREDIT + "\n#CricketStats"
    )
    if len(caption) > 2200:
        raise ValueError("Instagram caption exceeds the local text budget")
    return {
        "name": name,
        "competition": event,
        "date": str(day),
        "slides": facts,
        "posts": posts,
        "instagram": caption,
        "evidence": evidence,
    }


def slide(data, f, index):
    bars = f.get("bars", [])
    detail = escape(f["detail"])
    if bars:
        peak = max(n for _, n in bars)
        detail = "".join(
            f'<div class="row">{escape(s)}<i style="width:{max(1, round(n * 100 / peak))}%"></i><b>{n:,}</b></div>'
            for s, n in bars
        )
    heading = (
        escape(data["competition"])
        + " &middot; "
        + escape(f.get("scope_label", data["name"]))
        if "period" in f or bars
        else ""
    )
    visual = ""
    if "windows" in f:
        visual = (
            '<table style="text-align:right"><tr><th>Overs</th><th>Scored</th><th>Against</th><th>Net</th></tr>'
            + "".join(
                f"<tr><td>{label}</td><td>{int(row['runs'])}</td><td>{int(row['conceded'])}</td><td>{row['margin']:+}</td></tr>"
                for label, row in zip(("1–6", "7–12"), f["windows"], strict=True)
            )
            + "</table>"
        )
    elif f["title"] == "Team share" and f["value"].endswith("%"):
        pct = float(f["value"][:-1])
        visual = f'<div class="ring" style="background:conic-gradient(#cafa70 {pct}%,#44656a 0)"><span>Team runs</span></div>'
    elif f["title"] == "Boundary share" and f["value"].endswith("%"):
        detail += (
            f'<aside><i style="width:{float(f["value"].rstrip("%"))}%"></i></aside>'
        )
    number = f"{index:02} / {len(data['slides']):02}"
    return f"""<!doctype html><meta charset="utf-8"><style>
    *{{box-sizing:border-box}}body{{margin:0;font:38px/1.25 Arial;background:radial-gradient(circle at 94% 0%,#17635c,#082f36 55%);color:#f5f8ef}}
    main{{height:1350px;padding:78px;display:flex;flex-direction:column;justify-content:space-between;overflow-wrap:anywhere}}
    header,footer,.row{{display:flex;align-items:center;justify-content:space-between}}
    header,footer{{font-size:25px;font-weight:bold;letter-spacing:1px}}
    header b{{color:#cafa70}}h1{{font-size:52px;margin:20px 0}}strong{{font-size:150px;line-height:1.06;color:#cafa70;letter-spacing:-5px}}
    h2{{font-size:51px;margin:18px 0}}section{{border-left:9px solid #ff896e;padding-left:30px}}
    .ring{{width:285px;height:285px;border-radius:50%;display:grid;place-items:center;margin:28px auto 0}}
    .ring span{{background:#092f36;border-radius:50%;width:211px;line-height:211px;text-align:center;font-size:32px}}
    .row{{display:grid;grid-template-columns:170px 1fr 100px;gap:16px;padding:10px 0;font-size:34px}}
    aside{{margin-top:44px;background:#44656a}}aside i{{display:block}}i{{background:#cafa70;height:22px;border-radius:3px}}footer{{border-top:2px solid #598784;padding-top:26px}}
    </style><main><header><b>CRICSHEET LAKEHOUSE</b>{number}</header>
    <div>{heading}<h1>{escape(f["title"])}</h1>
    <strong>{escape(f["value"])}</strong><h2>{escape(f["unit"])}</h2></div>
    {visual}<section>{detail}</section><small>{escape(f.get("period", ""))}</small>
    <footer>Cricsheet.org <span>Open Data Commons Attribution 1.0</span></footer></main>"""


def validate_slides(data):
    """Validate ordered media coverage and page numbers before export."""
    slides = data.get("slides")
    posts = data.get("posts")
    if not isinstance(slides, list) or not slides:
        raise ValueError("Story export requires at least one slide")
    if data.get("wpl_draft", {}).get("engine") in ("5.1", 6):
        groups = data.get("x_media")
        if (not isinstance(posts, list) or not isinstance(groups, list)
                or len(groups) != len(posts)
                or any(not isinstance(g, list) or not 1 <= len(g) <= 4
                       or any(type(i) is not int for i in g) for g in groups)
                or [i for group in groups for i in group] != list(range(1, len(slides)+1))):
            raise ValueError("Invalid X media mapping")
    elif not isinstance(posts, list) or len(slides) != len(posts):
        raise ValueError("Slide count must match post count")
    expected = list(range(1, len(slides) + 1))
    if any(isinstance(s, dict) and ("page" in s or "card" in s) for s in slides):
        pages = []
        for idx, s in enumerate(slides, 1):
            p = s.get("page", s.get("card")) if isinstance(s, dict) else None
            if type(p) is not int or p < 1:
                raise ValueError(f"Slide {idx} has a missing or invalid page number")
            pages.append(p)
        if len(set(pages)) != len(pages):
            raise ValueError(f"Duplicate slide page numbers: {pages}")
        if pages != expected:
            raise ValueError(
                f"Slide page numbers must be sequential {expected}, got {pages}"
            )


def export(data, out, channel, *, brand_dir=None, browser=None):
    from contextlib import nullcontext
    owned = browser is None
    validate_slides(data)
    theme = brand.local_theme(brand_dir)
    from playwright.sync_api import sync_playwright

    out.mkdir(parents=True, exist_ok=False)
    links = []
    seen_hashes = {}
    seen_stamps = set()
    try:
        with (sync_playwright() if owned else nullcontext()) as driver:
            if owned:
                browser = driver.chromium.launch(channel=channel)
            page = browser.new_page(viewport={"width": 1080, "height": 1350})
            total = len(data["slides"])
            groups = data.get("x_media") or [[i+1] for i in range(total)]
            captions = {group[0]: (j, post) for j, (group, post) in
                        enumerate(zip(groups, data["posts"], strict=True), 1)}
            for i, fact in enumerate(data["slides"], 1):
                j, post = captions.get(i, (None, ""))
                stamp = f"{i:02} / {total:02}"
                if stamp in seen_stamps:
                    raise ValueError(f"Duplicate slide stamp {stamp}")
                seen_stamps.add(stamp)
                if theme:
                    brand.show(page, theme.slide(data, fact, i))
                else:
                    page.set_content(slide(data, fact, i))
                    if page.evaluate(
                        "document.body.scrollHeight>1350 || document.body.scrollWidth>1080"
                    ):
                        raise ValueError(f"Slide {i} overflows")
                img_path = out / f"{i:02}.png"
                page.screenshot(path=img_path)
                digest = hashlib.sha256(img_path.read_bytes()).hexdigest()
                if digest in seen_hashes:
                    raise ValueError(
                        f"Duplicate slide image detected: slide {i:02} matches slide {seen_hashes[digest]:02}"
                    )
                seen_hashes[digest] = i
                if j is not None:
                    (out / f"x-{j:02}.txt").write_text(post, encoding="utf-8")
                links.append(
                    f'<article><img alt="{escape(fact.get("alt",fact["title"]))}" src="{i:02}.png"><p>{escape(post)}</p></article>'
                )
            if owned:
                browser.close()
            else:
                page.close()
    except Exception:
        shutil.rmtree(out, ignore_errors=True)
        raise
    (out / "instagram.txt").write_text(data["instagram"], encoding="utf-8")
    (out / "story.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    brand.mark_export(out, theme)
    (out / "index.html").write_text(
        """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Story review</title>
    <style>body{font:18px/1.5 Arial;margin:4vw;background:#edf2eb;color:#092a30}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,330px),1fr));gap:20px}article{background:white;padding:16px}img{width:100%}p{white-space:pre-wrap;overflow-wrap:anywhere}</style>
    <h1>Local story review</h1><a href="instagram.txt">Instagram caption</a> / <a href="story.json">Evidence</a><main>"""
        + f'<p style="grid-column:1/-1"><b>{escape(data["selection"]["format"].title())}</b> &middot; {escape(data["selection"]["reason"])}</p>'
        + "".join(links)
        + "</main>",
        encoding="utf-8",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schedule", type=Path)
    parser.add_argument("--today", type=date.fromisoformat, default=india_today())
    away_option(parser)
    formats = parser.add_mutually_exclusive_group()
    formats.add_argument("--thread", action="store_true")
    formats.add_argument(
        "--auto",
        action="store_true",
        help="Choose a single or a thread from unreviewed evidence",
    )
    parser.add_argument("--archive", type=Path, action="append")
    parser.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument(
        "--history", type=Path, default=Path("data/story-reviews.sqlite")
    )
    parser.add_argument("--channel", default="msedge")
    parser.add_argument("--out", type=Path, required=True)
    brand.option(parser)
    args = parser.parse_args()
    if args.today > india_today():
        parser.error(
            "Future --today is not allowed. Use --away-date for unavailable dates."
        )
    try:
        rows = json.loads(args.schedule.read_text(encoding="utf-8-sig"))
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("BEGIN")
            data = compose(
                db,
                rows,
                args.today,
                args.archive,
                args.history,
                args.thread,
                auto=args.auto,
                away=args.away_date,
            )
        print(data["selection"]["format"], data["selection"]["reason"])
        export(data, args.out, args.channel, brand_dir=args.brand_dir)
        print(len(data["posts"]), "drafts", args.out / "index.html")
    except (ValueError, OSError, sqlite3.Error, ImportError, BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
