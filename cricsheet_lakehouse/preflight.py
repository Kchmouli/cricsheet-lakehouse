"""Read-only replay of dated evidence for owner review."""

import json
import sqlite3
import sys
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from .discover import sources
from .moments import moment
from .preview import preview
from .series import assemble
from .social import export_caption, format_label, scoped_story
from .timing import india_today
from .turning_point import draft
from .validate_week import portrait, read, require


def caption(folder, name, text, limit):
    require(
        (folder / name).read_text(encoding="utf-8") == text and len(text) <= limit,
        f"Check {name}",
    )


def replay(db, archives, entry, scope, today):
    end = date.fromisoformat(scope["last"])
    require(end < today, "Only dated historical analysis is supported")
    if "on_demand" in scope:
        from .context import context
        from .on_demand import checked_card

        request = scope["on_demand"]
        filters = request["filters"]
        allowed = {
            "team",
            "opponent",
            "both_sides",
            "competition",
            "gender",
            "level",
            "format",
            "player",
            "season",
            "match_id",
            "since",
            "as_of",
            "year",
            "last_seasons",
            "balls_per_over",
            "metric",
            "highlights",
            "response",
        }
        require(
            set(filters) <= allowed and date.fromisoformat(filters["as_of"]) < today,
            "Invalid on-demand filters",
        )
        report = checked_card(
            context(
                db, archives=archives if filters.get("response") else None, **filters
            ),
            filters,
            request["selection"],
            archives,
            today,
        )
        require(
            report["scope"] == scope and report["candidates"] == [entry["story"]],
            "On-demand evidence changed",
        )
        return end.isoformat()
    row = scope["schedule"]
    report = preview(
        db,
        row,
        end + timedelta(days=1),
        archives,
        sys.maxsize,
        Path("data/story-reviews.sqlite"),
    )
    actual = report["scope"]
    require(
        scope["preview"]
        in (actual["preview"], "From the archives. " + actual["preview"]),
        "Unexpected preview wording",
    )

    def scope_fields(data):
        return {k: v for k, v in data.items() if k not in ("as_of", "preview")}

    require(
        scope_fields(scope) == json.loads(json.dumps(scope_fields(actual))),
        "Changed evidence scope",
    )
    story = entry["story"]

    def normalize(item):
        return json.loads(
            json.dumps(
                {
                    k: v
                    for k, v in item.items()
                    if k not in ("id", "review_key", "reviewed")
                }
            )
        )

    require(
        any(normalize(c) == normalize(story) for c in report["candidates"]),
        "Statistics no longer match the catalog",
    )
    return end.isoformat()


def verify(folder, platform, root=Path("data")):
    archives = sorted(
        (root / "landing").glob("*/source.zip"), key=lambda p: -p.stat().st_size
    )
    require(archives, "Local Cricsheet source archives required")
    today = india_today()
    with closing(
        sqlite3.connect(
            (root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        db.execute("BEGIN")
        latest = db.execute("SELECT max(date) FROM matches").fetchone()[0]
        if (folder / "story.json").is_file():
            s = read(folder / "story.json")
            if "recap" in s:
                from .recap_draft import compose

                expected = compose(db, root, s["recap"], today, archives)
                require(expected == s, "Recap evidence or copy changed")
                # A recap caption covers the exact range. The replay above checks every source date.
                days = expected["evidence"]["dates"]
                dates = {days[0], days[-1]}
            elif "critical_draft" in s:
                from .critical_draft import compose as compose_critical

                cfg = s["critical_draft"]
                mid = cfg["match_id"]
                require(
                    date.fromisoformat(s["date"]) < today,
                    "Only historical matches are supported",
                )
                require(
                    db.execute(
                        "SELECT 1 FROM matches WHERE match_id=? AND sha256=?",
                        (mid, cfg["sha256"]),
                    ).fetchone(),
                    "Missing or revised match",
                )
                expected = compose_critical(
                    db,
                    mid,
                    archives,
                    today=date.fromisoformat(cfg["as_of"]),
                    single=bool(cfg.get("single")),
                )
                require(expected == s, "Critical insight evidence or copy changed")
                dates = {s["date"]}
            elif "match_id" in s:
                mid = s["match_id"]
                require(
                    date.fromisoformat(s["date"]) < today,
                    "Only historical matches are supported",
                )
                require(
                    db.execute(
                        "SELECT 1 FROM matches WHERE match_id=? AND sha256=?",
                        (mid, s["sha256"]),
                    ).fetchone(),
                    "Missing or revised match",
                )
                _, doc = next(sources({mid: s["sha256"]}, archives))
                expected = (
                    moment(mid, s["sha256"], doc, s["mode"] + ":" + s["player"])
                    if "mode" in s
                    else draft(mid, s["sha256"], doc)
                )
                require(expected == s, "Archive statistics or copy changed")
                dates = {s["date"]}
            else:
                entries = s["evidence"]
                require(entries, "No series evidence")
                dates = {replay(db, archives, e, e["scope"], today) for e in entries}
                expected = assemble(db, entries, len(s["posts"]) > 1)
                for k in (
                    "name",
                    "competition",
                    "date",
                    "slides",
                    "posts",
                    "instagram",
                ):
                    require(
                        json.loads(json.dumps(expected[k])) == s[k],
                        f"Changed series {k}",
                    )
            for i, text in enumerate(s["posts"], 1):
                caption(folder, f"x-{i:02}.txt", text, 280)
                portrait((folder / f"{i:02}.png").read_bytes())
            caption(folder, "instagram.txt", s["instagram"], 2200)
            text = " ".join(s["posts"]) if platform == "x" else s["instagram"]
        else:
            file = next(folder.glob("*.json"))
            entry = read(file)
            scope = entry["coverage"]
            c = entry["story"]
            dates = {replay(db, archives, entry, scope, today)}
            label = format_label(c, scope)
            period = scope["first"] + " to " + scope["last"]
            if "headline" in c:
                period = c["evidence"][0]["date"]
                dates = {period}
            text = export_caption(scoped_story(c, scope), label, period, c, scope)
            caption(folder, file.stem + ".txt", text, 280 if platform == "x" else 2200)
            for size, height in (("square", 1080), ("portrait", 1350)):
                portrait((folder / f"{file.stem}-{size}.png").read_bytes(), height)
        require(
            all(day in text for day in dates),
            "Include the evidence date in the caption",
        )
        return {
            "scope": "historical",
            "evidence_dates": sorted(dates),
            "latest_catalog_match": latest,
            "warnings": ["Review team wording"]
            if "s's 15-over" in text or "respectively" in text
            else [],
        }
