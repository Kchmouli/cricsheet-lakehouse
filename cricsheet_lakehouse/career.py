"""On-demand comparison of sourced career landmarks, separate from partial match archives."""

import argparse
import json
import re
import sqlite3
from contextlib import closing
from datetime import date

from .timing import india_today
from pathlib import Path
from urllib.parse import urlsplit


def record_gap(data, catalog):
    """Cross-check an externally sourced benchmark at an exclusive cutoff."""
    row = data["snapshot"]
    cutoff = date.fromisoformat(row["before"])
    if cutoff > india_today() or cutoff.isoformat() != row["before"]:
        raise ValueError("Use a historical cutoff")
    players = data["players"]
    if row["players"] != players or row["format"] != data["format"]:
        raise ValueError("Snapshot must match the player order and format")
    total, record = row["totals"]
    if (any(type(n) is not int or n < data["landmarks"][-1]["runs"] for n in (total, record))
            or total > record):
        raise ValueError("Invalid chase totals")
    refs = [urlsplit(row[k]) for k in ("source", "record_source")]
    if any(u.scheme != "https" or not u.hostname for u in refs) or refs[0].hostname == refs[1].hostname:
        raise ValueError("Supply distinct dated total and benchmark sources")
    fmt = {"Test": "Test", "ODI": "ODI", "T20I": "T20"}[row["format"]]
    with closing(sqlite3.connect(catalog.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        games = db.execute("""
            SELECT m.match_id,m.date,m.sha256,sum(f.runs) FROM figures f
            JOIN matches m USING(match_id)
            WHERE f.player_id=? AND m.format=? AND m.level='international' AND m.date<?
            GROUP BY m.match_id ORDER BY m.date,m.match_id
        """, (row["player_id"], fmt, row["before"])).fetchall()
    if not games or sum(g[3] for g in games) != total:
        raise ValueError("Catalog and dated source disagree. Hold the record gap.")
    gap = record - total
    return dict(**row, to_tie=gap, to_pass=gap+1, games=games)


def pace_story(segments, players, unit, metric):
    """Compare checkpoint spacing, never a batting or bowling average."""
    if len(segments) < 2:
        raise ValueError("Milestone pace needs at least three checkpoints")
    scale = 1000 if metric == "runs" else 50
    rates = []
    for segment in segments:
        width = segment["end"] - segment["start"]
        if not all(segment["innings"]):
            raise ValueError("Milestone pace needs separate crossing innings")
        rates.append([round(n * scale / width, 2) for n in segment["innings"]])
    posts = []
    a, b = players
    for i, (left, right) in enumerate(zip(segments, segments[1:])):
        p, q = rates[i]
        r, s = rates[i + 1]
        gains = [round(p - r, 2), round(q - s, 2)]
        if min(gains) > 0:
            hook = ("Both picked up the pace." if gains[0] == gains[1] else
                    f"Both sped up, but {players[gains.index(max(gains))]} improved more.")
        elif max(gains) > 0:
            hook = f"Only {players[gains.index(max(gains))]} picked up the pace."
        elif max(gains) < 0:
            hook = "Both slowed down."
        else:
            hook = "Neither picked up the pace."
        posts.append(
            f"{hook}\n\n{unit} innings per {scale:,} {metric}\n"
            f"{left['start']:,} to {left['end']:,}   {a} {p:g} vs {b} {q:g}\n"
            f"{right['start']:,} to {right['end']:,}   {a} {r:g} vs {b} {s:g}"
        )
    return posts, dict(per=scale, innings_by_segment=rates)


def compose(request, data, catalog=Path("data/analytics.sqlite")):
    match = re.fullmatch(r"(?:generate |write )?(?:an? )?(?:X )?(thread|post) (?:about |on )?"
                         r"(.+?) (?:vs\.?|versus|and) (.+?) (Test|ODI|T20I) (?:(run|wicket|bowling) )?(milestones|milestone pace)[.?]?",
                         " ".join(request.split()), re.I)
    if not match:
        raise ValueError("Try 'X thread on Player A vs Player B Test run milestones'")
    mode, one, two, fmt, kind, angle = match.groups()
    bowling = (kind or "run").lower() in ("wicket", "bowling")
    metric = "wickets" if bowling else "runs"
    discipline = "bowling" if bowling else "batting"
    count_key = "bowling_innings" if bowling else "innings"
    if bowling and "snapshot" in data:
        raise ValueError("Dated record gaps currently support runs only")
    names = data["players"]
    if (not isinstance(names, list) or len(names) != 2 or not all(isinstance(x, str) and x.strip() for x in names)
            or one.casefold() == two.casefold() or data["format"].lower() != fmt.lower()
            or data["format"] not in ("Test", "ODI", "T20I")):
        raise ValueError("Need two distinct players in the requested format")
    order = [list(map(str.casefold, names)).index(x.casefold()) for x in (one, two)]
    a, b = (names[i] for i in order)
    rows = data["landmarks"]
    if not isinstance(rows, list) or len(rows) < 2:
        raise ValueError("At least two sourced milestones required")
    previous = [0, 0, 0]
    evidence = []
    for row in rows:
        if (metric not in row or count_key not in row
                or any(k in row for k in {"runs", "wickets", "matches", "innings", "bowling_innings"}
                       - {metric, count_key})):
            raise ValueError(f"Use {metric} and {count_key} for every milestone")
        values = row[count_key]
        if not isinstance(values, list) or len(values) != 2:
            raise ValueError(f"Two {discipline} innings counts required")
        current = [row[metric], *values]
        if (any(type(x) is not int or x <= 0 for x in current)
                or current[0] <= previous[0] or any(x < y for x, y in zip(current, previous))):
            raise ValueError("Check milestone order and cumulative innings")
        url = urlsplit(row["source"])
        if url.scheme != "https" or not url.hostname:
            raise ValueError("Supply a reference URL for each milestone")
        previous = current
        x, y = (values[i] for i in order)
        evidence.append({metric: current[0], "innings": [x, y], "difference": x-y, "source": row["source"]})
    first, last = evidence[0], evidence[-1]
    start, finish = first[metric], last[metric]
    x, y = (last["innings"][i] - first["innings"][i] for i in range(2))
    unit = data["format"]
    span = f"{start:,} to {finish:,} {unit} {metric}"
    if x == y:
        comparison = f"{a} and {b} each took another {x} {discipline} innings to go from {span}."
    else:
        fast, slow = (a, b) if x < y else (b, a)
        comparison = (f"From {span}, {fast} needed {abs(y-x)} fewer innings than {slow}. "
                      f"That stretch took {min(x,y)} innings for {fast} and {max(x,y)} for {slow}.")
    def checkpoint(row):
        n, m = row["innings"]
        return (f"{a} reached {row[metric]:,} {unit} {metric} in {n} {discipline} innings. {b} got there in {m}."
                + (f" A gap of {abs(n-m)} innings." if n != m else " Level on innings."))
    posts = [f"Who moved faster from {span}? {a} or {b}?"]
    posts.extend(checkpoint(row) for row in evidence)
    if first["difference"] * last["difference"] > 0:
        ahead = b if last["difference"] > 0 else a
        behind = a if ahead == b else b
        posts[-1] = (f"At {finish:,}, the gap was {abs(last['difference'])} innings. "
                     f"{ahead} reached the mark in innings No. {min(last['innings'])}, "
                     f"{behind} in No. {max(last['innings'])}.")
        if abs(first["difference"]) > abs(last["difference"]):
            comparison = (f"{behind} needed {abs(x-y)} fewer innings "
                          f"than {ahead} from {span}. {min(x,y)} innings compared with {max(x,y)}.")
    segments = []
    for left, right in zip(evidence, evidence[1:]):
        counts = [end - begin for begin, end in zip(left["innings"], right["innings"])]
        segments.append(dict(start=left[metric], end=right[metric], innings=counts,
                             difference=counts[0] - counts[1]))
    if len(segments) > 1:
        for i, segment in enumerate(segments[:-1], 2):
            p, q = segment["innings"]
            posts[i] = (f"From {segment['start']:,} to {segment['end']:,}, "
                        f"{a} took {p} innings and {b} took {q}.")
        gaps = [abs(row["difference"]) for row in evidence]
        if (all(row["difference"] * first["difference"] > 0 for row in evidence)
                and all(u > v for u, v in zip(gaps, gaps[1:]))):
            gains = [u - v for u, v in zip(gaps, gaps[1:])]
            best = max(gains)
            if best * 2 > sum(gains):
                peak = segments[gains.index(best)]
                comparison = (f"{behind} made up {sum(gains)} innings on {ahead} from {span}. "
                              f"{best} of those came between {peak['start']:,} and {peak['end']:,}.")
    posts.append(comparison)
    snapshot = record_gap(data, catalog) if "snapshot" in data else None
    if snapshot:
        total, record = snapshot["totals"]
        when = date.fromisoformat(snapshot["before"]).strftime("%d %B %Y")
        target = (f"{names[0]} had {total:,} {unit} runs before {when}. "
                  f"To pass {names[1]}'s {record:,} would take another {snapshot['to_pass']:,}.")
        posts.append(target)
    pace = None
    if angle.lower() == "milestone pace":
        posts, pace = pace_story(segments, (a, b), unit, metric)
    if mode.lower() == "post":
        posts = [posts[-1]]
    else:
        posts = [f"{i}/{len(posts)} {t}" for i, t in enumerate(posts, 1)]
    if any(sum(1 if c.isascii() else 2 for c in text) > 280 for text in posts):
        raise ValueError("Copy exceeds the X text budget")
    return dict(request=request, players=[a,b], format=unit, metric=metric, innings_type=discipline, posts=posts, evidence=evidence,
                interval_innings=[x,y], segments=segments, pace=pace, snapshot=snapshot, status="research only",
                limits="Historical evidence only. Verify references manually. No live gap or publication approval.")


def main(argv):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("request")
    p.add_argument("--evidence", required=True, type=Path)
    p.add_argument("--catalog", type=Path, default=Path("data/analytics.sqlite"))
    p.add_argument("--out", type=Path)
    args = p.parse_args(argv)
    try:
        result = compose(args.request, json.loads(args.evidence.read_text(encoding="utf-8-sig")), args.catalog)
        text = json.dumps(result, indent=2)
        if args.out:
            with args.out.open("x", encoding="utf8") as out:
                out.write(text)
        print(text)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        p.error(str(exc))
