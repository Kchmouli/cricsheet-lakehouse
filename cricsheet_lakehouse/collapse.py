"""First-innings T20 wicket clusters and the following twelve legal balls."""

from collections import Counter, defaultdict, deque

from .teams import ALIASES
from .wickets import NOT_OUT


def assess(innings):
    recent = deque(maxlen=3)
    legal = fallen = 0
    event = None
    for over in innings.get("overs", []):
        for ball in over["deliveries"]:
            extras = ball.get("extras", {})
            before = legal
            legal += int("wides" not in extras and "noballs" not in extras)
            outs = sum(w["kind"] not in NOT_OUT for w in ball.get("wickets", []))
            fallen += outs
            if event is None:
                recent.extend([before] * outs)
                if len(recent) < 3 or before - recent[0] >= 12:
                    continue
                event = {
                    "first_position": recent[0] + 1,
                    "trigger_position": before + 1,
                    "legal_at_trigger": legal,
                    "wickets_down": fallen,
                    "runs": 0,
                    "further_wickets": 0,
                    "balls": 0,
                }
                if legal > 108:
                    return {"status": "late", **event}
            else:
                event["runs"] += ball["runs"]["total"]
                event["further_wickets"] += outs
                event["balls"] = legal - event["legal_at_trigger"]
            if event["balls"] == 12 or fallen >= 10:
                recovered = (
                    event["balls"] == 12
                    and event["runs"] >= 12
                    and not event["further_wickets"]
                )
                return {"status": "recovered" if recovered else "failed", **event}
    if event is not None:
        return {"status": "incomplete", **event}
    return {"status": "none"}


def collapses(minimum, needed, documents):
    by_team = defaultdict(list)
    coverage = Counter(
        dict.fromkeys(
            ("excluded_format", "none", "late", "incomplete", "recovered", "failed"), 0
        )
    )
    for mid, doc in documents:
        info = doc["info"]
        inns = doc["innings"]
        if (
            info.get("overs") != 20
            or len(inns) < 2
            or info["outcome"].get("method")
            or inns[1].get("target", {}).get("overs") != 20
            or inns[1].get("super_over")
        ):
            coverage["excluded_format"] += 1
            continue
        result = assess(inns[0])
        coverage[result["status"]] += 1
        if result["status"] != "none":
            name = inns[0]["team"]
            by_team[ALIASES.get(name, name)].append(
                {"match_id": mid, "sha256": needed[mid], **result}
            )
    candidates = []
    for team, records in by_team.items():
        counts = Counter(r["status"] for r in records)
        wins = counts["recovered"]
        n = wins + counts["failed"]
        if n < max(2, minimum):
            continue
        rates = [
            round(100 * (wins - (r["status"] == "recovered")) / (n - 1), 2)
            for r in records
            if r["status"] in ("recovered", "failed")
        ]
        candidates.append(
            {
                "id": "ipl-collapse-" + team.lower().replace(" ", "-"),
                "team": team,
                "assessed": n,
                "recovered": wins,
                "late": counts["late"],
                "incomplete": counts["incomplete"],
                "rate_pct": round(100 * wins / n, 2),
                "leave_one_out_pct": [min(rates), max(rates)],
                "evidence": sorted(records, key=lambda r: r["match_id"]),
            }
        )
    candidates.sort(key=lambda c: (-c["leave_one_out_pct"][0], -c["assessed"], c["id"]))
    return {
        "topic": "collapse",
        "source": "Cricsheet https://cricsheet.org/",
        "fixtures": len(needed),
        "coverage": dict(coverage),
        "minimum": max(2, minimum),
        "qualified": len(candidates),
        "candidates": candidates,
    }


def display_collapses(report):
    cov = Counter(report["coverage"])
    print(
        f"{report.get('label', 'IPL')} first innings | {report['fixtures']} fixtures | {cov['recovered'] + cov['failed']} assessed | {cov['recovered']} recovered | {cov['late']} late | {cov['incomplete']} incomplete | {report['reviewed_count']} reviewed | Cricsheet"
    )
    print(
        "First cluster of 3 wickets within 12 legal-ball positions. Recovery requires 12+ runs and no wickets in the next 12 legal balls."
    )
    for c in report["candidates"]:
        print(
            f"{c['team']} {c['recovered']}/{c['assessed']} ({c['rate_pct']}%) | leave-one-out % {c['leave_one_out_pct']}"
        )
        print(f"  {'Reviewed' if c['reviewed'] else 'New'} {c['review_key']}")
