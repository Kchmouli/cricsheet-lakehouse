"""Next-delivery boundary rates in regulation T20 overs."""

from collections import defaultdict


def boundary(ball):
    runs = ball["runs"]
    return runs["batter"] in (4, 6) and not runs.get("non_boundary", False)


def observations(deliveries, topic):
    previous = None
    dots = 0
    for ball in deliveries:
        hit = boundary(ball)
        if previous and previous["bowler"] == ball["bowler"]:
            if topic == "boundaries":
                yield ball["bowler"], boundary(previous), hit
            elif previous["batter"] == ball["batter"] and dots in (1, 3):
                yield ball["batter"], dots == 3, hit
        else:
            dots = 0
        if previous and previous["batter"] != ball["batter"]:
            dots = 0
        if (
            ball["runs"]["total"] == 0
            and not ball.get("wickets")
            and not ball.get("extras")
        ):
            dots += 1
        else:
            dots = 0
        previous = ball


def comparison(records, minimum):
    totals = [sum(r["counts"][i] for r in records) for i in range(4)]
    for i in (0, 2):
        if totals[i] < minimum or sum(r["counts"][i] > 0 for r in records) < 10:
            return None

    def rates(removed):
        n, a, m, b = (x - y for x, y in zip(totals, removed, strict=True))
        return 100 * a / n, 100 * b / m

    base, response = rates([0] * 4)
    gap = round(response - base, 2)
    gaps = []
    for record in records:
        a, b = rates(record["counts"])
        gaps.append(round(b - a, 2))
    if any(g * gap <= 0 for g in gaps):
        return None
    return {
        "baseline_pct": round(base, 2),
        "response_pct": round(response, 2),
        "counts": totals,
        "gap_pp": gap,
        "leave_one_out_pp": [min(gaps), max(gaps)],
        "robust_gap": min(map(abs, gaps)),
    }


def responses(topic, minimum, needed, documents, *, eligible=None):
    players = defaultdict(list)
    used = 0
    for mid, doc in documents:
        counts = defaultdict(lambda: [0] * 4)
        people = doc["info"]["registry"]["people"]
        for inn in doc["innings"]:
            if inn.get("super_over"):
                continue
            for over in inn.get("overs", []):
                for name, trigger, hit in observations(over["deliveries"], topic):
                    values = counts[name]
                    values[2 * trigger] += 1
                    values[2 * trigger + 1] += int(hit)
        by_id = {}
        for name, values in counts.items():
            pid = people[name]
            if eligible is not None and pid not in eligible[mid]:
                continue
            _, combined = by_id.setdefault(pid, (name, [0] * 4))
            for i, value in enumerate(values):
                combined[i] += value
        for pid, (name, values) in by_id.items():
            players[pid].append(
                {
                    "match_id": mid,
                    "sha256": needed[mid],
                    "player": name,
                    "counts": values,
                }
            )
        used += bool(by_id)
    candidates = []
    for pid, records in players.items():
        stats = comparison(records, minimum)
        if stats:
            records.sort(key=lambda r: r["match_id"])
            candidates.append(
                {
                    "player_id": pid,
                    "id": f"ipl-{topic}-{pid}",
                    "player": records[-1]["player"],
                    "evidence": records,
                    **stats,
                }
            )
    candidates.sort(key=lambda c: (-c["robust_gap"], c["id"]))
    return {
        "topic": topic,
        "source": "Cricsheet https://cricsheet.org/",
        "fixtures": len(needed),
        "fixtures_with_observations": used,
        "minimum": minimum,
        "minimum_matches_per_group": 10,
        "counts_order": [
            "baseline_attempts",
            "baseline_boundaries",
            "response_attempts",
            "response_boundaries",
        ],
        "qualified": len(candidates),
        "candidates": candidates,
    }


def display(report):
    print(
        f"{report.get('label', 'IPL')} {report['topic']} | {report['fixtures_with_observations']}/{report['fixtures']} fixtures | {report['qualified']} candidates | {report['reviewed_count']} reviewed | Cricsheet"
    )
    groups = (
        "one dot vs three dots"
        if report["topic"] == "dots"
        else "non-boundary vs boundary conceded"
    )
    print("Next delivery boundary rate in the same over after " + groups)
    for c in report["candidates"]:
        n, a, m, b = c["counts"]
        print(
            f"{c['player']} {a}/{n} ({c['baseline_pct']}%) -> {b}/{m} ({c['response_pct']}%) | gap {c['gap_pp']} pp | leave-one-out {c['leave_one_out_pp']}"
        )
        print(f"  {'Reviewed' if c['reviewed'] else 'New'} {c['review_key']}")


def scoped_responses(db, scope, people, topic, archives):
    """Read only archives for selected player appearances. Keep eligibility per match."""
    import hashlib
    import json

    from .discover import sources

    eligible = defaultdict(set)
    needed = {}
    for pid, rows in people.items():
        for row in rows:
            mid = row["match_id"]
            needed[mid] = row["sha256"]
            eligible[mid].add(pid)
    report = responses(topic, 50, needed, sources(needed, archives), eligible=eligible)
    scope.update(
        t20_profile=topic,
        examined_matches=len(needed),
        observed_matches=report["fixtures_with_observations"],
        minimum_attempts_per_group=report["minimum"],
        minimum_matches_per_group=report["minimum_matches_per_group"],
        counts_order=report["counts_order"],
        baseline="one dot" if topic == "dots" else "non-boundary conceded",
        response="three consecutive dots" if topic == "dots" else "boundary conceded",
        measure="next delivery boundary rate in the same over",
    )
    tag = hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()[:16]
    for item in report["candidates"]:
        item["topic"] = topic
        item["id"] = f"response-{topic}-{tag}-{item['player_id']}"
    return {
        "scope": scope,
        "candidates": report["candidates"],
        "catalog_version": db.execute("SELECT version FROM checkpoint").fetchone()[0],
    }
