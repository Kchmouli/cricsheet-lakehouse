"""Plan a local editorial calendar from fixture previews."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date, timedelta
from html import escape
from pathlib import Path
from zipfile import BadZipFile

from . import brand
from .approval import claim_keys
from .eligibility import team_key
from .insight_rank import preview_angle, preview_score, recent_facts
from .preview import preview, schedule
from .social import CREDIT, render, scoped_story
from .timing import away_option, india_today, window


def pairing(row):
    sides = sorted(team_key(row["competition"], row.get(key)) for key in ("team", "opponent"))
    return (
        row["gender"],
        row["level"],
        row["format"],
        row["competition"].casefold(),
        *sides,
    )


def subjects(c):
    if c.get("player_id"):
        return {c["player_id"]}
    if c["topic"] == "rebuild":
        return set(c["evidence"][0]["player_ids"])
    return {"team:" + c["team"].casefold()}


def plan(db, rows, today, days, capacity, history, archives=None, *, away=(), recent=(), ranked=False):
    if capacity < 1:
        raise ValueError("Use a positive daily limit")
    dates = dict(db.execute("SELECT match_id,date FROM matches"))
    pending = {}
    for day, row in schedule(rows, today, days, away=away):
        pending.setdefault(day, []).append(row)
    genders = Counter()
    topics = Counter()
    seen = set()
    angles = set()
    result = []
    for offset in range(days):
        day = today + timedelta(days=offset)
        entries = []
        options = []
        for row in pending.get(day, []):
            entry = {"request": row}
            entries.append(entry)
            try:
                report = preview(db, row, today, archives, 30, history, fresh=True)
            except ValueError as exc:
                entry["reason"] = str(exc)
                continue
            if not report["candidates"]:
                entry["reason"] = "No eligible unreviewed story"
            start = len(options)
            for rank, c in enumerate(report["candidates"]):
                sample = len({e["match_id"] for e in c["evidence"]})
                if ranked and not preview_angle(c, sample):
                    continue
                latest = max(dates[e["match_id"]] for e in c["evidence"])
                historic = (today - date.fromisoformat(latest)).days > 365
                repeated = bool(recent and claim_keys([c]).intersection(recent))
                options.append((entry, report, c, rank, sample, latest, historic, repeated))
            if ranked and report["candidates"] and len(options) == start:
                entry["reason"] = "Only basic totals available. No supported comparison or standout innings."
        chosen = []
        covered = set()
        daily = Counter()
        evergreen_used = False

        def priority(option, daily=daily):
            entry, _, c, rank, sample, latest, historic, repeated = option
            if ranked:
                points = preview_score(c, sample, latest, today)
                return (12 * repeated - sum(points.values()), rank, c["id"])
            row = entry["request"]
            return (
                repeated,
                genders[row["gender"]],
                not bool(row.get("profile") or row.get("player")),
                sample < 3,
                historic,
                daily[c["topic"]],
                topics[c["topic"]],
                rank,
                -sample,
                c["id"],
            )

        while len(chosen) < capacity:
            allowed = [
                o
                for o in options
                if not (evergreen_used and o[0]["request"].get("kind") == "evergreen")
                and pairing(o[0]["request"]) not in covered
                and not subjects(o[2]) & seen
                and (pairing(o[0]["request"]), o[2]["topic"]) not in angles
            ]
            if not allowed:
                break
            # Prefer a fixture first, then one requested history story.
            preferred = [
                o
                for o in allowed
                if (o[0]["request"].get("kind") == "evergreen") == bool(chosen)
            ]
            entry, report, c, rank, sample, latest, historic, repeated = min(
                allowed if ranked else (preferred or allowed), key=priority
            )
            row = entry["request"]
            if row.get("kind") == "evergreen":
                evergreen_used = True
            key = pairing(row)
            covered.add(key)
            seen.update(subjects(c))
            angles.add((key, c["topic"]))
            genders[row["gender"]] += 1
            topics[c["topic"]] += 1
            daily[c["topic"]] += 1
            if historic and row.get("kind") != "evergreen":
                report["scope"]["preview"] = (
                    "From the archives. " + report["scope"]["preview"]
                )
            entry.update(
                latest_evidence=latest,
                historical=historic,
                slot=len(chosen) + 1,
                rank=rank + 1,
                evidence_matches=sample,
                caption=scoped_story(c, report["scope"])[-1],
                story=c,
                scope=report["scope"],
                catalog_version=report["catalog_version"],
            )
            if repeated:
                entry["recent_publication"] = True
            chosen.append(entry)
        skipped = []
        for e in entries:
            if "slot" not in e:
                e.setdefault(
                    "reason",
                    "Evergreen slot filled"
                    if evergreen_used and e["request"].get("kind") == "evergreen"
                    else "Matchup already covered"
                    if pairing(e["request"]) in covered
                    else "Daily limit"
                    if len(chosen) >= capacity
                    else "Repeated subject or matchup topic",
                )
                skipped.append(e)
        result.append({"date": day.isoformat(), "drafts": chosen, "skipped": skipped})
    return result


def publish_local(calendar, out, cards, channel, *, brand_dir=None):
    out.mkdir(parents=True, exist_ok=False)
    (out / "calendar.json").write_text(json.dumps(calendar, indent=2), encoding="utf-8")
    html = [
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Cricket editorial calendar</title><style>body{background:#eff4ee;color:#103d40;font:16px/1.5 system-ui;margin:4vw}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:24px}article{background:white;border-radius:14px;padding:18px;margin-bottom:14px;border-top:4px solid #16796f}b,a{color:#086058}section{overflow-wrap:anywhere}</style><h1>Cricket editorial calendar</h1>Local drafts. Verify fixture times, squads and statistics before posting.<main>'
    ]
    for day in calendar:
        html.append(f"<section><h2>{day['date']}</h2>")
        if not day["drafts"]:
            html.append("<p>No drafts selected.</p>")
        for e in day["drafts"]:
            c = e["story"]
            scope = e["scope"]
            html.append(
                f"<article><b>{e['slot']} / {escape(c['topic'])}</b> &middot; {e['evidence_matches']} source matches &middot; latest {escape(e['latest_evidence'])}<p>{escape(e['caption'])}</p>"
            )
            if e.get("recent_publication"):
                html.append("<p>Matching evidence logged as published in the last 14 days. Review before reuse.</p>")
            if cards:
                folder = f"{day['date']}-{e['slot']}"
                report = {
                    "scope": scope,
                    "topics": {c["topic"]: scope},
                    "catalog_version": e["catalog_version"],
                    "candidates": [c],
                }
                render(
                    report,
                    scope["first"][:4] + "-" + scope["last"][:4],
                    out / folder,
                    channel,
                    brand_dir=brand_dir,
                )
                html.append(
                    f'<a href="{folder}/index.html">Review graphics and evidence</a>'
                )
            html.append("</article>")
        for e in day["skipped"]:
            row = e["request"]
            label = " / ".join(
                str(row[k])
                for k in (
                    "competition",
                    "team",
                    "opponent",
                    "player",
                    "profile",
                    "metric",
                )
                if k in row
            )
            html.append(f"<p>Skipped {escape(label)} &mdash; {escape(e['reason'])}</p>")
        html.append("</section>")
    if cards:
        from .review import build

        build(out)
        html[0] = html[0].replace(
            "<main>",
            '<p><a href="review.html">Review X and Instagram status</a></p><main>',
        )
    html.append(f"</main><footer>{escape(CREDIT)}</footer>")
    (out / "index.html").write_text("".join(html), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schedule", type=Path)
    parser.add_argument("--today", type=date.fromisoformat, default=india_today())
    away_option(parser)
    parser.add_argument("--days", type=int, default=2)
    parser.add_argument("--daily", type=int, default=3)
    parser.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument(
        "--history", type=Path, default=Path("data/story-reviews.sqlite")
    )
    parser.add_argument("--archive", action="append", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--platform", choices=("x", "instagram"))
    parser.add_argument("--cards", action="store_true")
    parser.add_argument("--channel", default="msedge")
    brand.option(parser)
    args = parser.parse_args()
    if args.days < 1:
        parser.error("Positive days required")
    args.days = (
        max(args.days, window(args.today, args.away_date))
        if args.away_date
        else args.days
    )
    if args.today > india_today():
        parser.error(
            "Future --today is not allowed. Use --away-date for unavailable dates."
        )
    try:
        if args.daily < 1 or args.out.exists():
            raise ValueError("Choose a positive daily limit and new directory")
        rows = json.loads(args.schedule.read_text(encoding="utf-8-sig"))
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("BEGIN")
            calendar = plan(
                db,
                rows,
                args.today,
                args.days,
                args.daily,
                args.history,
                args.archive,
                away=args.away_date,
                recent=recent_facts(args.db.parent, args.today, args.platform),
            )
        publish_local(
            calendar, args.out, args.cards, args.channel, brand_dir=args.brand_dir
        )
        print(
            sum(len(d["drafts"]) for d in calendar), "drafts", args.out / "index.html"
        )
    except (ValueError, OSError, sqlite3.Error, ImportError, BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
