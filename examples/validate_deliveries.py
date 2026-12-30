"""Delivery reconciliation independent of the production parsers and ranker."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

from examples.benchmark_plan import DEFAULT, database, digest

CREDIT = {"bowled", "caught", "caught and bowled", "stumped", "lbw", "hit wicket"}
EXEMPT = {"retired hurt", "retired not out", "absent hurt"}


def score(innings):
    bat = defaultdict(Counter)
    bowl = defaultdict(Counter)
    duels = defaultdict(Counter)
    pairs = []
    phases = []
    score = innings.get("penalty_runs", {}).get("pre", 0)
    outs = legal = 0
    for over in innings.get("overs", []):
        for event in over["deliveries"]:
            striker, partner, pacer = (
                event["batter"],
                event["non_striker"],
                event["bowler"],
            )
            hit = event["runs"]["batter"]
            extras = event.get("extras", {})
            valid = not ({"wides", "noballs"} & extras.keys())
            total = hit + sum(extras.values())
            if total != event["runs"]["total"]:
                raise ValueError("Inconsistent delivery total")
            score += total
            legal += valid
            pair = tuple(sorted([striker, partner]))
            if not pairs or pair != pairs[-1][0]:
                pairs.append([pair, 0, 0])
            pairs[-1][1] += total
            pairs[-1][2] += valid
            bat[partner]["appeared"] = 1
            bat[striker]["runs"] += hit
            bat[striker]["balls"] += int("wides" not in extras)
            if not event["runs"].get("non_boundary"):
                bat[striker]["fours"] += hit == 4
                bat[striker]["sixes"] += hit == 6
            bowl[pacer]["legal"] += valid
            bowl[pacer]["charge"] += (
                hit + extras.get("wides", 0) + extras.get("noballs", 0)
            )
            duel = duels[striker, pacer]
            duel["runs"] += hit
            duel["balls"] += "wides" not in extras
            for w in event.get("wickets", []):
                if w["kind"] not in EXEMPT:
                    outs += 1
                    bat[w["player_out"]]["out"] = 1
                if w["kind"] in CREDIT:
                    bowl[pacer]["wickets"] += 1
                    duel["wickets"] += w["player_out"] == striker
        phases.append((over["over"] + 1, score, outs, legal))
    score += innings.get("penalty_runs", {}).get("post", 0)
    return (score, outs, legal), bat, bowl, duels, pairs, phases


def verify(db, mid, doc, reference, totals):
    failures = []
    start, end, t1, t2, winner, result = db.execute(
        """SELECT date,end_date,team1,team2,winner,result
        FROM matches JOIN match_dates USING(match_id) WHERE match_id=?""",
        (mid,),
    ).fetchone()
    info = doc["info"]
    if (start, end) != (min(info["dates"]), max(info["dates"])) or {t1, t2} != set(
        info["teams"]
    ):
        failures.append("dates or teams")
    outcome = info["outcome"]
    decided = outcome.get("eliminator") or outcome.get("bowl_out")
    if decided:
        totals["tie_breaks"] += 1
    if (outcome.get("winner") or decided) != winner or outcome.get(
        "result", "win"
    ) != result:
        failures.append("outcome")
    people = info["registry"]["people"]
    for number, inn in enumerate(doc.get("innings", []), 1):
        if inn.get("super_over") or inn.get("forfeited"):
            totals["non_regulation"] += 1
            continue
        key = (mid, number)
        results, bat, bowl, duels, pairs, phases = score(inn)
        team = inn["team"]
        other = t2 if team == t1 else t1
        if (team, other, *results) != db.execute(
            "SELECT team,opponent,runs,wickets,legal_balls FROM innings WHERE match_id=? AND number=?",
            key,
        ).fetchone():
            failures.append(f"scorecard {number}")
        expected = {}
        for name, x in bat.items():
            expected[team, people[name]] = (1, x["runs"], x["balls"], x["out"], 0, 0, 0)
        for name, x in bowl.items():
            expected[other, people[name]] = (
                0,
                0,
                0,
                0,
                x["legal"],
                x["charge"],
                x["wickets"],
            )
        actual = {
            (s, p): tuple(line)
            for s, p, *line in db.execute(
                """SELECT team,player_id,batted,runs,balls,outs,legal_balls,conceded,wickets
            FROM figures WHERE match_id=? AND number=?""",
                key,
            )
            if any(line)
        }
        if {k: v for k, v in expected.items() if any(v)} != actual:
            failures.append(f"figures {number}")
        duels_raw = {
            (people[a], people[b]): (x["runs"], x["balls"], x["wickets"])
            for (a, b), x in duels.items()
        }
        duels_catalog = {
            (a, b): (r, n, w)
            for a, b, r, n, w in db.execute(
                """SELECT batter_id,bowler_id,runs,balls,dismissals FROM duels
                  WHERE match_id=? AND number=?""",
                key,
            )
        }
        if duels_raw != duels_catalog:
            failures.append(f"duels {number}")
        if [(*p, r, n) for p, r, n in pairs] != list(
            db.execute(
                """SELECT first_batter,second_batter,runs,legal_balls FROM partnerships
               WHERE match_id=? AND number=? ORDER BY stand""",
                key,
            )
        ):
            failures.append(f"stands {number}")
        if phases != list(
            db.execute(
                """SELECT over_number,score,fallen,legal FROM progression
               WHERE match_id=? AND number=? ORDER BY over_number""",
                key,
            )
        ):
            failures.append(f"progression {number}")
        totals.update(
            innings=1,
            player_lines=len(actual),
            duels=len(duels_raw),
            stands=len(pairs),
            overs=len(phases),
        )
        if mid in reference and number <= len(reference[mid]):
            sheet = reference[mid][number - 1]
            totals["reference_innings"] += 1
            if results != tuple(sheet["score"]) or team != sheet["team"]:
                failures.append(f"reference total {number}")
            for name, line in sheet.get("bat", {}).items():
                x = bat[name]
                if line != [x["runs"], x["balls"], x["fours"], x["sixes"]]:
                    failures.append(f"reference batting {number}")
            for name, line in sheet.get("bowl", {}).items():
                x = bowl[name]
                if line != [x["legal"], x["charge"], x["wickets"]]:
                    failures.append(f"reference bowling {number}")
    return sorted(set(failures))


def audit(root, out):
    plan = json.loads((out / "plan.json").read_text())
    if (
        digest(out / "inputs" / "analytics.sqlite")
        != plan["inputs"]["analytics.sqlite"]
    ):
        raise ValueError("Changed catalog")
    sheets = json.loads(Path("tests/scorecards.json").read_text(encoding="utf8"))
    totals = Counter()
    revisions = defaultdict(set)
    checked = set()
    failures = {}
    with closing(database(out / "inputs" / "analytics.sqlite")) as db:
        catalog = dict(db.execute("SELECT match_id,sha256 FROM matches"))
        for name, sha in plan["archives"].items():
            path = root / "landing" / name / "source.zip"
            if digest(path) != sha:
                raise ValueError("Archive changed")
            with ZipFile(path) as z:
                for fn in z.namelist():
                    if not fn.endswith(".json"):
                        continue
                    mid = fn[:-5]
                    raw = z.read(fn)
                    h = hashlib.sha256(raw).hexdigest()
                    revisions[mid].add(h)
                    if mid in checked or catalog.get(mid) != h:
                        continue
                    checked.add(mid)
                    issues = verify(db, mid, json.loads(raw), sheets, totals)
                    if issues:
                        failures[mid] = issues
                    if len(checked) % 5000 == 0:
                        print(len(checked), flush=True)
        report = {
            "plan": digest(out / "plan.json"),
            "archives": len(plan["archives"]),
            "catalog": len(catalog),
            "checked": len(checked),
            "unavailable": sorted(catalog.keys() - checked),
            "outside_catalog": sorted(revisions.keys() - catalog.keys()),
            "multiple_hashes": {k: len(v) for k, v in revisions.items() if len(v) > 1},
            "missing_reference": sorted(sheets.keys() - checked),
            "totals": totals,
            "failures": failures,
        }
    (out / "sources.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print(len(checked), totals, len(failures), list(failures.items())[:5], flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path, default=DEFAULT)
    args = parser.parse_args()
    result = audit(args.root, args.out)
    if result["unavailable"] or result["missing_reference"] or result["failures"]:
        raise SystemExit(1)
