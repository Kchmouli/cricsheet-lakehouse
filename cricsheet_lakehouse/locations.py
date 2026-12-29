"""Research international player splits by verified match location."""
import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .timing import india_today


def report(db, player_id, fmt, start, before, evidence):
    if not start < before <= india_today():
        raise ValueError("Use an ordered historical match-start window")
    rows = db.execute("""
        SELECT m.match_id,m.date,m.venue,m.sha256,f.team,f.opponent,
               sum(f.batted),sum(f.runs),sum(f.outs),sum(f.legal_balls),
               sum(f.conceded),sum(f.wickets)
        FROM figures f JOIN matches m USING(match_id)
        WHERE f.player_id=? AND m.level='international' AND m.format=?
          AND m.date>=? AND m.date<?
        GROUP BY m.match_id,f.team,f.opponent ORDER BY m.date,m.match_id
    """, (player_id, "T20" if fmt == "T20I" else fmt,
          start.isoformat(), before.isoformat())).fetchall()
    if not rows:
        raise ValueError("No player figures in this window")
    refs = {}
    if not isinstance(evidence, list):
        raise ValueError("Supply a list of match classifications")
    for item in evidence:
        mid = item["match_id"]
        url = urlsplit(item["source"])
        if mid in refs or url.scheme != "https" or not url.hostname:
            raise ValueError("Use one HTTPS source per match")
        refs[mid] = item
    fields = ("batting_innings", "runs", "outs", "legal_balls", "conceded", "wickets")
    groups = {key: dict(matches=0, **dict.fromkeys(fields, 0))
              for key in ("home", "away", "neutral", "unknown")}
    audit = []
    seen = set()
    for mid, day, venue, digest, team, opponent, *values in rows:
        if mid in seen:
            raise ValueError("Conflicting player teams in one match")
        seen.add(mid)
        ref = refs.get(mid)
        location = "unknown"
        if ref:
            host = ref["home_team"]
            if (not digest or ref["sha256"] != digest
                    or host not in (team, opponent, "neutral") or not host):
                raise ValueError(f"Recheck host or match revision for {mid}")
            location = "neutral" if host == "neutral" else "home" if host == team else "away"
        group = groups[location]
        group["matches"] += 1
        for key, value in zip(fields, values):
            group[key] += value
        audit.append(dict(match_id=mid, date=day, venue=venue, sha256=digest,
                          team=team, opponent=opponent, location=location,
                          source=ref["source"] if ref else None))
    differences = {}
    for key, numerator, denominator in (("batting_average", "runs", "outs"),
                                        ("bowling_average", "conceded", "wickets")):
        rates = {}
        for location, group in groups.items():
            n = group[denominator]
            if n:
                rates[location] = group[numerator] / n
            group[key] = round(rates[location], 2) if n else None
        if not groups["unknown"]["matches"] and {"home", "away"} <= rates.keys():
            differences[key] = round(rates["home"] - rates["away"], 2)
    return dict(player_id=player_id, format=fmt, start=start.isoformat(), before=before.isoformat(),
                matches=len(rows), groups=groups, home_minus_away=differences, evidence=audit,
                status="research only", limits="Catalog figures only. Verify coverage and host sources manually.")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("player_id")
    parser.add_argument("format", choices=["Test", "ODI", "T20I"])
    parser.add_argument("start", type=date.fromisoformat)
    parser.add_argument("before", type=date.fromisoformat)
    parser.add_argument("--catalog", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args(argv)
    try:
        refs = json.loads(args.evidence.read_text(encoding="utf-8-sig")) if args.evidence else []
        with closing(sqlite3.connect(args.catalog.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            print(json.dumps(report(db, args.player_id, args.format, args.start, args.before, refs), indent=2))
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))
