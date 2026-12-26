"""Discover local preview requests from SportiCals UTC calendars."""

import argparse
import json
import re
import sqlite3
import sys
import time
from contextlib import closing
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from urllib.request import urlopen

FEEDS = {
    "ipl": ("Indian Premier League", "male", 6),
    "wpl": ("Women's Premier League", "female", 6),
    "bbl": ("Big Bash League", "male", 6),
    "wbbl": ("Women's Big Bash League", "female", 6),
    "the-hundred": ("The Hundred Men's Competition", "male", 5),
    "the-hundred-women": ("The Hundred Women's Competition", "female", 5),
    "internationals": (None, "male", 6),
    "womens-internationals": (None, "female", 6),
}


def events(text):
    """Read the provider's UTC, non-recurring VEVENT subset."""
    lines = re.sub(r"\r?\n[ \t]", "", text).splitlines()
    if not lines or lines[0] != "BEGIN:VCALENDAR" or lines[-1] != "END:VCALENDAR":
        raise ValueError("Invalid calendar")
    items = {}
    item = None
    for line in lines:
        if line == "BEGIN:VEVENT":
            item = {}
        elif line == "END:VEVENT":
            if not item or not item.get("UID"):
                raise ValueError("Missing event UID")
            items[item["UID"]] = item
            item = None
        elif item is not None:
            key, _, value = line.partition(":")
            item[key] = value
    if item is not None:
        raise ValueError("Incomplete event")
    return [e for e in items.values() if e.get("STATUS", "CONFIRMED") == "CONFIRMED"]


def calendar(slug, cache):
    path = cache / (slug + ".ics")
    if path.exists() and 0 <= time.time() - path.stat().st_mtime < 21600:
        return events(path.read_bytes().replace(b"\r\r\n", b"\r\n").decode("utf-8"))
    with urlopen(f"https://sporticals.com/cal/{slug}.ics", timeout=15) as response:
        text = response.read(4000001).decode("utf-8-sig")
    parsed = events(text)
    cache.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return parsed


def requests(db, slug, items, today, days, zone):
    competition, gender, bpo = FEEDS[slug]
    for event in items:
        try:
            if "DTSTART;VALUE=DATE" in event:
                day = datetime.strptime(event["DTSTART;VALUE=DATE"], "%Y%m%d").date()
            else:
                start = datetime.strptime(
                    event.get("DTSTART", ""), "%Y%m%dT%H%M%SZ"
                ).replace(tzinfo=UTC)
                day = start.astimezone(zone).date()
        except ValueError:
            print(slug, "unsupported start", file=sys.stderr)
            continue
        if not 0 <= (day - today).days < days:
            continue
        teams = event.get("SUMMARY", "").removeprefix("\U0001f3cf ").split(" v ")
        fmt = "T20"
        if not competition:
            desc = event.get("DESCRIPTION", "").split(r"\n")
            matches = set(
                re.findall(r"\b(T20I|ODI|Test)s?\b", desc[1] if len(desc) > 1 else "")
            )
            if len(matches) != 1:
                print(slug, day, "ambiguous format", file=sys.stderr)
                continue
            fmt = matches.pop()
            if fmt == "T20I":
                fmt = "T20"
        if gender == "female":
            teams = [t.removesuffix(" Women") for t in teams]
        level = "club" if competition else "international"
        if (
            len(teams) != 2
            or teams[0] == teams[1]
            or not db.execute(
                """SELECT 1 FROM matches WHERE date<? AND gender=? AND format=? AND level=? AND balls_per_over=?
            AND (? IS NULL OR competition=?) AND team1 IN (?,?) AND team2 IN (?,?) LIMIT 1""",
                (
                    today.isoformat(),
                    gender,
                    fmt,
                    level,
                    bpo,
                    competition,
                    competition,
                    *teams,
                    *teams,
                ),
            ).fetchone()
        ):
            print(
                slug, day, "no exact historical pairing", ascii(teams), file=sys.stderr
            )
            continue
        yield {
            "date": day.isoformat(),
            "competition": competition or "International head-to-head",
            "level": level,
            "format": fmt,
            "gender": gender,
            "balls_per_over": bpo,
            "team": teams[0],
            "opponent": teams[1],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feed", choices=FEEDS, action="append", required=True)
    parser.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument("--cache", type=Path, default=Path("data/fixture-cache"))
    parser.add_argument("--today", type=date.fromisoformat)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--offset-minutes", type=int, default=330)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        zone = timezone(timedelta(minutes=args.offset_minutes))
        today = args.today or datetime.now(zone).date()
        if args.days < 1 or args.out.exists():
            raise ValueError("Use positive days and a new output file")
        rows = []
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            for slug in dict.fromkeys(args.feed):
                for row in requests(
                    db, slug, calendar(slug, args.cache), today, args.days, zone
                ):
                    if row not in rows:
                        rows.append(row)
        rows.sort(key=lambda r: r["date"])
        with args.out.open("x", encoding="utf-8") as output:
            json.dump(rows, output, indent=2)
        print(f"SportiCals | {len(rows)} matched preview requests | {args.out}")
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
