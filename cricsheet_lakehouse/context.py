"""Select cricket stories from a single compatible catalog scope."""

import argparse
import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import date
from pathlib import Path
from zipfile import BadZipFile

from . import brand
from .coverage import FIELDS
from .discover import shortlist
from .edition_checks import verify_edition
from .eligibility import RATE_RULES, aggregate_restriction, franchise_names, qualified_rates

METRICS = ("runs", "wickets", "catches", "stumpings", "run_outs")
LABELS = {
    "runs": "runs scored",
    "wickets": "bowling wickets",
    "catches": "catches",
    "stumpings": "stumpings",
    "run_outs": "run-out involvements",
}


def context(
    db,
    *,
    competition=None,
    gender=None,
    level=None,
    format=None,
    balls_per_over=None,
    team=None,
    opponent=None,
    both_sides=False,
    player=None,
    season=None,
    last_seasons=None,
    year=None,
    since=None,
    as_of=None,
    metric=None,
    response=None,
    match_id=None,
    highlights=False,
    odi=None,
    domestic_one_day=None,
    international_one_day=None,
    hundred=None,
    domestic_multi_day=None,
    international_multi_day=None,
    fourth_innings=None,
    test_recovery=False,
    test_bowling=None,
    archives=None,
    result=None,
):
    if domestic_one_day and international_one_day:
        raise ValueError("Choose either domestic or international one-day cricket")
    one_day = domestic_one_day or international_one_day
    if hundred:
        if (
            not competition
            or one_day
            or odi
            or domestic_multi_day
            or international_multi_day
            or fourth_innings
            or test_bowling
            or test_recovery
            or metric
            or highlights
            or format not in (None, "T20")
            or level not in (None, "club")
            or balls_per_over not in (None, 5)
        ):
            raise ValueError(
                "Select one five-ball Hundred competition without other story modes"
            )
        format, level, balls_per_over = "T20", "club", 5
    if domestic_multi_day and international_multi_day:
        raise ValueError("Choose one multi-day level")
    multi_day = domestic_multi_day or international_multi_day
    if multi_day:
        selected_level = "club" if domestic_multi_day else "international"
        if (
            not competition
            or fourth_innings
            or test_recovery
            or test_bowling
            or one_day
            or odi
            or metric
            or highlights
            or format not in (None, "MDM")
            or level not in (None, selected_level)
        ):
            raise ValueError(
                "Select one named multi-day competition without other story modes"
            )
        format, level = "MDM", selected_level
        if multi_day in ("fourth-runs", "fourth-balls"):
            fourth_innings = multi_day.removeprefix("fourth-")
        elif multi_day == "recovery":
            test_recovery = True
        elif multi_day in ("workload", "pressure"):
            test_bowling = multi_day
        else:
            raise ValueError("Unknown multi-day profile")
    if result and not fourth_innings:
        raise ValueError("Use --result with a fourth-innings profile")
    needs_deliveries = test_recovery or test_bowling
    if response is not None:
        if (
            response not in ("dots", "boundaries")
            or not competition
            or not archives
            or any(
                (
                    needs_deliveries,
                    hundred,
                    one_day,
                    odi,
                    multi_day,
                    metric,
                    highlights,
                    fourth_innings,
                    match_id,
                )
            )
            or format not in (None, "T20", "IT20")
            or balls_per_over not in (None, 6)
        ):
            raise ValueError(
                "Responses need a named six-ball T20 competition and local archives without other analysis modes"
            )
        balls_per_over = 6
    if bool(archives) != bool(needs_deliveries or hundred or response):
        raise ValueError(
            "Supply --archive only for recovery, workload, pressure or Hundred profiles"
        )
    if sum(map(bool, (test_recovery, test_bowling, fourth_innings))) > 1:
        raise ValueError("Choose one Test story mode")
    if not multi_day and (fourth_innings or needs_deliveries):
        if (
            odi
            or one_day
            or highlights
            or metric
            or format not in (None, "Test")
            or level not in (None, "international")
        ):
            raise ValueError("Select international Tests without other story modes")
        format, level = "Test", "international"
    if one_day:
        selected_level = "club" if domestic_one_day else "international"
        if (
            odi
            or not competition
            or metric
            or highlights
            or match_id is not None
            or format not in (None, "ODM")
            or level not in (None, selected_level)
            or balls_per_over not in (None, 6)
        ):
            raise ValueError(
                "Select one named six-ball one-day competition without other story modes"
            )
        format, level, balls_per_over = "ODM", selected_level, 6
    if odi:
        if (
            metric
            or highlights
            or match_id is not None
            or format not in (None, "ODI")
            or level not in (None, "international")
            or balls_per_over not in (None, 6)
        ):
            raise ValueError(
                "ODI profiles require six-ball international ODIs without a metric or match filter"
            )
        format, level, balls_per_over = "ODI", "international", 6
    if sum(x is not None for x in (season, last_seasons, year, since)) > 1:
        raise ValueError("Select one time window")
    if last_seasons is not None and (last_seasons < 1 or not competition):
        raise ValueError("Use a named competition and positive season count")
    if opponent and not team:
        raise ValueError("Select a team with an opponent")
    if match_id is not None:
        if last_seasons is not None:
            raise ValueError("Select either a match or a season window")
        if not competition:
            event = db.execute(
                "SELECT competition FROM matches WHERE match_id=?", (match_id,)
            ).fetchone()
            if event:
                competition = event[0]
        highlights = not (fourth_innings or needs_deliveries or hundred)
    if highlights and metric:
        raise ValueError("Use --metric for aggregate stories only")
    where = ["1=1"]
    values = []
    if response:
        where.append("m.format IN ('T20','IT20')")
    if match_id is not None:
        where.append("m.match_id=?")
        values.append(str(match_id))
    for field, value in zip(
        (*FIELDS, "competition", "year", "season"),
        (gender, level, format, balls_per_over, competition, year, season),
        strict=True,
    ):
        if value is not None:
            where.append(f"m.{field}=? COLLATE NOCASE")
            values.append(value)
    for op, day in ((">=", since), ("<=", as_of)):
        if day:
            where.append(f"m.date{op}?")
            values.append(date.fromisoformat(day).isoformat())
    selection = " AND ".join(where)
    scopes = db.execute(
        f"SELECT DISTINCT gender,level,format,balls_per_over FROM matches m WHERE {selection}",
        values,
    ).fetchall()
    if not scopes:
        raise ValueError("No matching fixtures. Check the coverage inventory.")
    if len(scopes) > 1:
        raise ValueError(
            f"Choose one gender, level, format and balls per over from {sorted(scopes)}"
        )
    scope = dict(zip(FIELDS, scopes[0], strict=True))
    if last_seasons:
        seasons = db.execute(
            f"SELECT season FROM matches m WHERE {selection} GROUP BY season ORDER BY max(date) DESC,season DESC LIMIT ?",
            [*values, last_seasons],
        ).fetchall()
        if len(seasons) < last_seasons:
            raise ValueError(f"Only {len(seasons)} recorded seasons available")
        where.append("m.season IN (" + ",".join("?" for _ in seasons) + ")")
        values.extend(r[0] for r in seasons)
    sides = [franchise_names(competition, side) for side in (team, opponent)]
    if team and opponent and sides[0][0].casefold() == sides[1][0].casefold():
        raise ValueError("Choose distinct teams")
    for names in sides:
        if names:
            marks = ",".join("?" for _ in names)
            where.append(
                f"(m.team1 COLLATE NOCASE IN ({marks}) OR m.team2 COLLATE NOCASE IN ({marks}))"
            )
            values.extend(names * 2)
    if len(sides[0]) > 1:
        team = sides[0][0]
    if len(sides[1]) > 1:
        opponent = sides[1][0]
    selection = " AND ".join(where)
    fixtures = db.execute(
        f"SELECT count(*),min(date),max(date) FROM matches m WHERE {selection}", values
    ).fetchone()
    if not fixtures[0]:
        raise ValueError("No fixtures for these teams or dates")
    if needs_deliveries or hundred:
        needed = dict(
            db.execute(
                f"SELECT m.match_id,m.sha256 FROM matches m WHERE {selection}", values
            )
        )
    if both_sides:
        if not team or not opponent:
            raise ValueError("Select two teams for a matchup")
        scope["both_sides"] = True
    elif team:
        marks = ",".join("?" for _ in sides[0])
        selection += f" AND f.team COLLATE NOCASE IN ({marks})"
        values.extend(sides[0])
    if fourth_innings:
        from .fourth import build as fourth_report

        return fourth_report(
            db,
            scope,
            selection,
            values,
            fixtures,
            player,
            fourth_innings,
            result,
            competition,
            team,
            opponent,
        )
    fields = METRICS
    if highlights or metric in RATE_RULES:
        fields += ("balls", "conceded", "legal_balls")
    if metric in RATE_RULES:
        fields += ("outs",)
    columns = ",".join("f." + k for k in fields)
    rows = db.execute(
        f"""SELECT f.player_id,f.player,m.match_id,m.date,m.sha256,f.team,f.opponent,f.number,{columns}
        FROM matches m CROSS JOIN figures f USING(match_id) WHERE {selection} ORDER BY m.date,m.match_id,f.number,f.team,f.player_id""",
        values,
    )
    people = defaultdict(list)
    names = defaultdict(set)
    for pid, name, mid, day, digest, side, other, number, *counts in rows:
        names[pid].add(name)
        people[pid].append(
            {
                "match_id": mid,
                "date": day,
                "sha256": digest,
                "team": side,
                "opponent": other,
                "innings": number,
                "player": name,
                **dict(zip(fields, counts, strict=True)),
            }
        )
    ambiguous = {
        pid
        for pid, records in people.items()
        if len({(r["match_id"], r["team"]) for r in records})
        > len({r["match_id"] for r in records})
    }
    if player:
        found = [pid for pid in names if pid == player] or [
            pid
            for pid in names
            if any(player.casefold() in n.casefold() for n in names[pid])
        ]
        if len(found) != 1:
            options = [(pid, sorted(names[pid])) for pid in found[:12]]
            raise ValueError(
                f"Expected one player in scope, found {len(found)}. Choose an ID from {options}"
            )
        if found[0] in ambiguous:
            raise ValueError(
                "Player ID occurs on both sides in one match. Select a team."
            )
        people = {found[0]: people[found[0]]}
    else:
        for pid in ambiguous:
            del people[pid]
    scope.update(
        competition=competition,
        team=team,
        opponent=opponent,
        season=season,
        last_seasons=last_seasons,
        year=year,
        since=since,
        as_of=as_of,
        ambiguous_player_ids=sorted(ambiguous),
        fixtures=fixtures[0],
        first=fixtures[1],
        last=fixtures[2],
    )
    if metric in RATE_RULES:
        return {
            "scope": scope,
            "candidates": qualified_rates(scope, people, metric, bool(player)),
        }
    if response:
        from .responses import scoped_responses

        return scoped_responses(db, scope, people, response, archives)
    if test_bowling:
        from .pressure import build

        return build(
            db,
            scope,
            needed,
            archives,
            next(iter(people)) if player else None,
            test_bowling,
        )
    if test_recovery:
        from .rebuild import build

        return build(
            db, scope, needed, archives, next(iter(people)) if player else None
        )
    identity = {
        k: str(v).casefold()
        for k, v in scope.items()
        if k not in {"fixtures", "first", "last", "ambiguous_player_ids"}
    }
    tag = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:16]
    if hundred:
        from .hundred import build

        return build(db, scope, needed, archives, people, hundred)
    if odi or one_day:
        from .odi import build

        return build(db, scope, selection, values, people, odi or one_day, tag)
    if highlights:
        from .highlights import build

        return build(db, scope, selection, values, people)
    restriction = aggregate_restriction(scope)
    if restriction:
        scope["research_only"] = restriction
    groups = []
    metrics = [metric] if metric else METRICS
    for key in metrics:
        candidates = []
        for pid, records in people.items():
            contributions = [r for r in records if r[key]]
            if not contributions:
                continue
            total = sum(r[key] for r in contributions)
            best = max(contributions, key=lambda r: r[key])
            candidates.append(
                {
                    "topic": key,
                    "player": records[-1]["player"],
                    "player_id": pid,
                    "total": total,
                    "best": best[key],
                    "best_opponent": best["opponent"],
                    "best_date": best["date"],
                    "contributing_matches": len({r["match_id"] for r in contributions}),
                    "evidence": contributions,
                }
            )
        candidates.sort(key=lambda c: (-c["total"], c["player_id"]))
        groups.append(candidates)
    if not player:
        verify_edition(db, scope, selection, values, dict(zip(metrics, groups, strict=True)))
    stories = []
    for i in range(max(map(len, groups), default=0)):
        for group in groups:
            if i < len(group):
                c = group[i]
                c["id"] = f"scope-{tag}-{c['topic']}-{c['player_id']}"
                stories.append(c)
    return {
        "catalog_version": db.execute("SELECT version FROM checkpoint").fetchone()[0],
        "scope": scope,
        "topics": {k: scope for k in METRICS},
        "candidates": stories,
        "source": "Cricsheet https://cricsheet.org/",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    for field in (
        "competition",
        "gender",
        "level",
        "format",
        "team",
        "opponent",
        "player",
        "season",
        "since",
        "as_of",
    ):
        parser.add_argument("--" + field.replace("_", "-"))
    for field in ("year", "last-seasons", "balls-per-over"):
        parser.add_argument("--" + field, type=int)
    parser.add_argument(
        "--test-recovery",
        action="store_true",
        help="Rank the next stand after 3 wickets for 50 or fewer",
    )
    parser.add_argument(
        "--test-bowling",
        choices=("workload", "pressure"),
        help="Rank Test bowling innings of at least 120 legal balls",
    )
    for category in ("domestic", "international"):
        parser.add_argument(
            f"--{category}-multi-day",
            choices=("fourth-runs", "fourth-balls", "recovery", "workload", "pressure"),
            help=f"Choose one {category} MDM competition and profile",
        )
    parser.add_argument("--archive", dest="archives", action="append", type=Path)
    parser.add_argument("--fourth-innings", choices=("runs", "balls"))
    parser.add_argument("--result", choices=("win", "loss", "draw", "tie"))
    parser.add_argument(
        "--domestic-one-day", choices=("control", "acceleration", "chase", "finish")
    )
    parser.add_argument(
        "--international-one-day",
        choices=("control", "acceleration", "chase", "finish"),
    )
    parser.add_argument("--hundred", choices=("finish", "control"))
    parser.add_argument("--odi", choices=("control", "acceleration", "chase"))
    parser.add_argument("--metric", choices=METRICS)
    parser.add_argument(
        "--match-id", help="Show regulation innings highlights for one fixture"
    )
    parser.add_argument(
        "--highlights",
        action="store_true",
        help="Compare individual innings and partnerships",
    )
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--history", type=Path, default=Path("data/story-reviews.sqlite")
    )
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--reviewed")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--channel", default="msedge")
    brand.option(parser)
    args = parser.parse_args()
    filters = {
        k: v
        for k, v in vars(args).items()
        if k
        not in (
            "brand_dir",
            "db",
            "limit",
            "history",
            "json",
            "out",
            "channel",
            "fresh",
            "reviewed",
        )
    }
    try:
        if args.reviewed and args.out:
            raise ValueError("Record reviews separately from draft generation")
        if args.history.resolve() == args.db.resolve():
            raise ValueError("Use a separate history file")
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("BEGIN")
            report = context(db, **filters)
        shortlist(
            report, args.history, args.limit, fresh=args.fresh, reviewed=args.reviewed
        )
        s = report["scope"]
        if args.out:
            from .social import render

            render(
                report,
                s["first"][:4] + "-" + s["last"][:4],
                args.out,
                args.channel,
                brand_dir=args.brand_dir,
            )
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(s)
            if not report["candidates"]:
                print("No eligible stories for this selection")
            for c in report["candidates"]:
                if c["topic"].startswith(("odi-", "odm-")):
                    print(
                        f"{c['player']} | {c['value']} {c['measure']} | {c['detail']} | {c['matches']} matches | leave-one-out {c['leave_one_out']} | {c['review_key']}"
                    )
                    continue
                if "headline" in c:
                    print(
                        f"{c['player']} | {c['headline']} | {c['detail']} | {c['review_key']}"
                    )
                    continue
                print(
                    f"{c['player']} | {c['total']} {LABELS[c['topic']]} | best innings {c['best']} vs {c['best_opponent']} | {c['review_key']}"
                )
    except (ValueError, OSError, sqlite3.Error, BadZipFile, ImportError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
