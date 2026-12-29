"""Generate reproducible research examples from explicitly selected local match IDs."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date
from pathlib import Path

from . import situations, storycraft
from .timing import india_today


def examples(items, size):
    """Showcase breadth without repeating a headline match."""
    used = set()
    topics, scopes = Counter(), Counter()
    result = []
    while len(result) < size:
        options = (c for c in items if c["subject"] not in used)
        best = min(options, key=lambda c: (
            topics[c["topic"]], scopes[c["format"], c["gender"]],
            -c["score"], c["subject"], c["summary"]), default=None)
        if not best:
            break
        if any(prev["headline"] == best["headline"] or
               (prev["topic"] == best["topic"] and prev["variant"] == best["variant"])
               for prev in result):
            best = best.copy()
            best["variant"] = 1 - best["variant"]
            best["headline"], best["summary"], best["angle"], best["before_copy"] = (
                storycraft.tell(best["calculation"], best["variant"]))
            best["why_selected"] = best["angle"]
            audit = storycraft.critique(best, result, {})
            audit["feedback"] = best["editorial"]["feedback"]
            audit["actions"] = list(dict.fromkeys(best["editorial"]["actions"] + audit["actions"]))
            if audit["decision"] == "hold":
                used.add(best["subject"])
                continue
            if audit["actions"]:
                audit["decision"] = "revise"
            best["editorial"] = audit
        topics[best["topic"]] += 1
        scopes[best["format"], best["gender"]] += 1
        used.add(best["subject"])
        result.append(best)
    return result


def markdown(report):
    lines = ["# From scorecards to stories", "",
             f"Historical research through the day before {report['as_of']}. "
             "The short before lines are factual baselines generated from the same evidence. "
             "The after lines are editorial candidates for human review. "
             "Repetition across examples illustrates the rules. No publication approval is implied.",
             "", "Based on [Cricsheet](https://cricsheet.org/) data under "
             "[ODC-By 1.0](https://opendatacommons.org/licenses/by/1-0/).", ""]
    for i, c in enumerate(report["examples"], 1):
        f = c["calculation"]
        r = f["ref"]
        matches = ", ".join(dict.fromkeys(e["match_id"] for e in c["evidence"] if "innings" in e))
        lines.extend([
            f"## {i}. {c['headline']}", "",
            f"{r['competition'] or r['level']} / {r['gender']} {r['format']} / "
            + (f"{f['sample'][0]['ref']['date']} to {r['date']} / multiple matches"
               if "sample" in f else f"{r['date']} / {r['venue']}"),
            "", f"**Before**  {c['before_copy']}", "",
            f"**After**  {c['summary']} {c['why_selected']}", "",
            f"*{c['basis']}.* {c['topic'].replace('_', ' ')}. Match IDs {matches}. "
            f"Evidence key `{c['editorial']['key']}`.", "",
        ])
        if f["topic"] == "era":
            lines.extend(["Comparison IDs " + ", ".join(e["match_id"] for e in f["peers"]) + ".", ""])
    return "\n".join(lines)


def run(root, ids, cutoff, size, player="", venue="", topic=""):
    if not ids or size < 1 or cutoff > india_today():
        raise ValueError("Supply match IDs, positive example count and a nonfuture cutoff")
    archives = sorted((root / "landing").glob("*/source.zip"), key=lambda p: (-p.stat().st_size, str(p)))
    with closing(sqlite3.connect((root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        facts, report = situations.research(db, archives, {}, cutoff, situations.Rules.load(root),
                                            specific=set(ids))
        report["catalog_version"] = db.execute("SELECT version FROM checkpoint").fetchone()[0]
    candidates, report["rejected"] = storycraft.evaluate(facts, {})
    accepted = []
    reviews = storycraft.feedback(root)
    for c in candidates:
        f = c["calculation"]
        if topic and topic != c["topic"]:
            continue
        if player and not any(player.casefold() in str(f.get(k, "")).casefold()
                              for k in ("player", "partner", "bowler", "bowler_id", "batter_id")):
            continue
        if venue and (f.get("sample") or venue.casefold() not in f["ref"]["venue"].casefold()):
            continue
        c["why_selected"] = c["angle"]
        c["editorial"] = storycraft.critique(c, [], reviews)
        if c["editorial"]["decision"] != "hold":
            accepted.append(c)
    report["eligible"] = len(accepted)
    report["input_ids"] = sorted(set(ids))
    report["examples"] = examples(accepted, size)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--match", nargs="+", required=True)
    p.add_argument("--as-of", type=date.fromisoformat, default=india_today())
    p.add_argument("--limit", type=int, default=24)
    p.add_argument("--player", default="")
    p.add_argument("--venue", default="")
    p.add_argument("--topic", choices=sorted(storycraft.WEIGHTS), default="")
    p.add_argument("--markdown", type=Path)
    p.add_argument("--json", type=Path)
    args = p.parse_args()
    try:
        report = run(args.root, args.match, args.as_of, args.limit, args.player, args.venue, args.topic)
        if args.markdown:
            with args.markdown.open("x", encoding="utf8") as out:
                out.write(markdown(report))
        if args.json:
            with args.json.open("x", encoding="utf8") as out:
                json.dump(report, out, indent=2)
        if not (args.json or args.markdown):
            print(json.dumps(report, indent=2))
    except (OSError, ValueError, sqlite3.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
