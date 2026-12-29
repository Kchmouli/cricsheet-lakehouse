"""Research player splits by verified match location and host country."""
import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .timing import india_today

INTL_FORMATS = ("Test", "ODI", "T20I")
CLUB_FORMATS = ("T20", "ODI", "ODM", "MDM")


def _valid_country(value):
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or value.strip().casefold() == "unknown":
        raise ValueError("Use a non-empty verified country name")
    return value.strip()


def venue_index(rules):
    """Index reviewed schedules without inferring hosts or countries from team order."""
    index = {}
    if not isinstance(rules, list):
        raise ValueError("Supply a list of venue rules")
    for rule in rules:
        teams, venues = rule["teams"], rule["venues"]
        def distinct(items):
            return (isinstance(items, list) and items
                    and all(isinstance(x, str) and x.strip() for x in items)
                    and len(set(items)) == len(items))
        level = rule.get("level", "international")
        competition = rule.get("competition")
        valid_formats = INTL_FORMATS if level == "international" else CLUB_FORMATS
        url = urlsplit(rule["source"])
        start, before = (date.fromisoformat(rule[k]) for k in ("start", "before"))
        _valid_country(rule.get("country"))
        if (level not in ("international", "club")
                or (level == "club" and (not isinstance(competition, str) or not competition.strip()))
                or (level == "international" and competition is not None)
                or not distinct(teams) or len(teams) < 2 or not distinct(venues)
                or rule["home_team"] not in [*teams, "neutral"]
                or rule["format"] not in valid_formats
                or rule["gender"] not in ("male", "female")
                or url.scheme != "https" or not url.hostname
                or not start < before <= india_today()):
            raise ValueError("Check venue rule scope, host and schedule source")
        comp_key = competition.strip() if competition else None
        team_set = frozenset(teams)
        for venue in venues:
            key = (level, comp_key, rule["format"], rule["gender"], venue)
            index.setdefault(key, []).append((start, before, team_set, rule))
    return index


def _finalize_averages(bucket):
    for key, numerator, denominator in (("batting_average", "runs", "outs"),
                                        ("bowling_average", "conceded", "wickets")):
        n = bucket[denominator]
        bucket[key] = round(bucket[numerator] / n, 2) if n else None


def report(
    db,
    player_id,
    fmt,
    start,
    before,
    evidence,
    rules=None,
    *,
    opponent=None,
    level="international",
    competition=None,
    gender=None,
):
    if not start < before <= india_today():
        raise ValueError("Use an ordered historical match-start window")
    if level not in ("international", "club"):
        raise ValueError("Choose international or club level")
    valid_formats = INTL_FORMATS if level == "international" else CLUB_FORMATS
    if fmt not in valid_formats:
        raise ValueError(f"Format {fmt!r} is not supported for {level} location splits")
    if level == "club":
        if not isinstance(competition, str) or not competition.strip():
            raise ValueError("Supply a competition name for club location splits")
        competition = competition.strip()
    elif competition is not None:
        raise ValueError("Do not mix competition filters with international location splits")
    if opponent is not None:
        if not isinstance(opponent, str) or not opponent.strip():
            raise ValueError("Supply a non-empty opponent name")
        opponent = opponent.strip()
    if gender is not None and gender not in ("male", "female"):
        raise ValueError("Choose male or female gender")

    db_fmt = "T20" if (level == "international" and fmt == "T20I") else fmt
    where = [
        "f.player_id=?",
        "m.level=?",
        "m.format=?",
        "m.date>=?",
        "m.date<?",
    ]
    params = [player_id, level, db_fmt, start.isoformat(), before.isoformat()]
    if competition is not None:
        where.append("m.competition=?")
        params.append(competition)
    if opponent is not None:
        where.append("f.opponent=?")
        params.append(opponent)
    if gender is not None:
        where.append("m.gender=?")
        params.append(gender)

    rows = db.execute(f"""
        SELECT m.match_id,m.date,m.venue,m.sha256,f.team,f.opponent,m.gender,
               sum(f.batted),sum(f.runs),sum(f.outs),sum(f.legal_balls),
               sum(f.conceded),sum(f.wickets)
        FROM figures f JOIN matches m USING(match_id)
        WHERE {' AND '.join(where)}
        GROUP BY m.match_id,f.team,f.opponent ORDER BY m.date,m.match_id
    """, params).fetchall()
    if not rows:
        raise ValueError("No player figures in this window")
    refs = {}
    if not isinstance(evidence, list):
        raise ValueError("Supply a list of match classifications")
    for item in evidence:
        mid = item["match_id"]
        url = urlsplit(item["source"])
        _valid_country(item.get("country"))
        if mid in refs or url.scheme != "https" or not url.hostname:
            raise ValueError("Use one HTTPS source per match")
        refs[mid] = item
    fields = ("batting_innings", "runs", "outs", "legal_balls", "conceded", "wickets")
    groups = {key: dict(matches=0, **dict.fromkeys(fields, 0))
              for key in ("home", "away", "neutral", "unknown")}
    by_country = {}
    schedules = venue_index([] if rules is None else rules)
    audit = []
    seen = set()
    for mid, day, venue, digest, team, opp, row_gender, *values in rows:
        if mid in seen:
            raise ValueError("Conflicting player teams in one match")
        seen.add(mid)
        ref = refs.get(mid)
        location = "unknown"
        country = "unknown"
        method = "match" if ref else "unknown"
        if ref and (not digest or ref["sha256"] != digest):
            raise ValueError(f"Recheck host or match revision for {mid}")
        if not ref and schedules:
            key = (level, competition, fmt, row_gender, venue)
            when = date.fromisoformat(day)
            pair = frozenset((team, opp))
            matches = [
                rule
                for lo, hi, team_set, rule in schedules.get(key, [])
                if lo <= when < hi
                and pair <= team_set
                and (rule["home_team"] == "neutral" or rule["home_team"] in pair)
            ]
            if len(matches) > 1:
                raise ValueError(f"Overlapping venue rules for {mid}")
            if matches:
                ref = matches[0]
                method = "schedule"
        if ref:
            host = ref["home_team"]
            if host not in (team, opp, "neutral") or not host:
                raise ValueError(f"Recheck host for {mid}")
            location = "neutral" if host == "neutral" else "home" if host == team else "away"
            if ref.get("country"):
                country = _valid_country(ref["country"])
        group = groups[location]
        group["matches"] += 1
        c_group = by_country.setdefault(country, dict(matches=0, **dict.fromkeys(fields, 0)))
        c_group["matches"] += 1
        for key, value in zip(fields, values):
            group[key] += value
            c_group[key] += value
        audit.append(dict(match_id=mid, date=day, venue=venue, sha256=digest,
                          team=team, opponent=opp, gender=row_gender, location=location,
                          country=country, method=method,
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
    for c_group in by_country.values():
        _finalize_averages(c_group)
    by_country = dict(sorted(by_country.items(), key=lambda kv: (kv[0] == "unknown", kv[0])))
    result = dict(
        player_id=player_id,
        level=level,
        competition=competition,
        format=fmt,
        opponent=opponent,
        gender=gender,
        start=start.isoformat(),
        before=before.isoformat(),
        matches=len(rows),
        groups=groups,
        by_country=by_country,
        home_minus_away=differences,
        evidence=audit,
        status="research only",
        limits="Catalog figures only. Verify coverage, opponent scope, host and country sources manually.",
    )
    return result


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("player_id")
    parser.add_argument("format", choices=["Test", "ODI", "T20I", "T20", "ODM", "MDM"])
    parser.add_argument("start", type=date.fromisoformat)
    parser.add_argument("before", type=date.fromisoformat)
    parser.add_argument("--opponent", help="Filter to matches against one opponent")
    parser.add_argument("--level", choices=["international", "club"], default="international")
    parser.add_argument("--competition", help="Competition name (required when --level club)")
    parser.add_argument("--gender", choices=["male", "female"])
    parser.add_argument("--catalog", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--venues", type=Path, help="Reviewed venue rules for historical tours or competitions")
    args = parser.parse_args(argv)
    try:
        refs = json.loads(args.evidence.read_text(encoding="utf-8-sig")) if args.evidence else []
        rules = json.loads(args.venues.read_text(encoding="utf-8-sig")) if args.venues else []
        with closing(sqlite3.connect(args.catalog.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            print(
                json.dumps(
                    report(
                        db,
                        args.player_id,
                        args.format,
                        args.start,
                        args.before,
                        refs,
                        rules,
                        opponent=args.opponent,
                        level=args.level,
                        competition=args.competition,
                        gender=args.gender,
                    ),
                    indent=2,
                )
            )
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))
