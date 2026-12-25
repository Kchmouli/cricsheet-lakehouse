"""Batter scoring profiles based on regulation T20 deliveries."""

from collections import Counter, defaultdict

from .responses import boundary


def over_counts(deliveries):
    counts = defaultdict(Counter)
    for i, d in enumerate(deliveries):
        row = counts[d["batter"]]
        runs = d["runs"]["batter"]
        row["runs"] += runs
        row["balls"] += int("wides" not in d.get("extras", {}))
        if boundary(d):
            row["boundary_runs"] += runs
            continue
        if d.get("extras") or d.get("wickets") or i + 1 == len(deliveries):
            continue
        nxt = deliveries[i + 1]
        pair = (d["batter"], d["non_striker"])
        after = (nxt["batter"], nxt["non_striker"])
        if pair[0] == pair[1] or after not in (pair, pair[::-1]):
            continue
        row["opportunities"] += 1
        row["rotations"] += int(after == pair[::-1])
    return counts


def profile(topic, records, minimum):
    numerator, denominator, sample = (
        ("boundary_runs", "runs", "balls")
        if topic == "dependency"
        else ("rotations", "opportunities", "opportunities")
    )
    totals = Counter()
    for r in records:
        totals.update(r["counts"])
    matches = sum(r["counts"].get(sample, 0) > 0 for r in records)
    if matches < 10 or totals[sample] < minimum or not totals[denominator]:
        return None
    rates = []
    for r in records:
        remaining = totals[denominator] - r["counts"].get(denominator, 0)
        if not remaining:
            return None
        rates.append(
            round(
                100 * (totals[numerator] - r["counts"].get(numerator, 0)) / remaining, 2
            )
        )
    return {
        "matches": matches,
        "numerator": totals[numerator],
        "denominator": totals[denominator],
        "rate_pct": round(100 * totals[numerator] / totals[denominator], 2),
        "leave_one_out_pct": [min(rates), max(rates)],
        "counts": dict(totals),
    }


def scoring(topic, minimum, needed, documents):
    players = defaultdict(list)
    used = 0
    for mid, doc in documents:
        people = doc["info"]["registry"]["people"]
        counts = defaultdict(Counter)
        for inn in doc["innings"]:
            if inn.get("super_over"):
                continue
            for over in inn.get("overs", []):
                for name, row in over_counts(over["deliveries"]).items():
                    counts[name].update(row)
        used += bool(counts)
        for name, row in counts.items():
            if topic == "rotation":
                if not row["opportunities"]:
                    continue
                row = {key: row[key] for key in ("opportunities", "rotations")}
            else:
                row = {key: row[key] for key in ("balls", "runs", "boundary_runs")}
            players[people[name]].append(
                {
                    "match_id": mid,
                    "sha256": needed[mid],
                    "player": name,
                    "counts": dict(row),
                }
            )
    candidates = []
    for pid, records in players.items():
        stats = profile(topic, records, minimum)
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
    candidates.sort(key=lambda c: (-c["leave_one_out_pct"][0], -c["rate_pct"], c["id"]))
    return {
        "topic": topic,
        "source": "Cricsheet https://cricsheet.org/",
        "fixtures": len(needed),
        "fixtures_with_batting": used,
        "minimum": minimum,
        "minimum_matches": 10,
        "qualified": len(candidates),
        "candidates": candidates,
    }


def display_scoring(report):
    print(
        f"{report.get('label', 'IPL')} {report['topic']} | {report['fixtures_with_batting']}/{report['fixtures']} fixtures | {report['qualified']} candidates | {report['reviewed_count']} reviewed | Cricsheet"
    )
    print(
        "Boundary runs / batter runs"
        if report["topic"] == "dependency"
        else "Observed swaps / eligible non-boundary deliveries within an over"
    )
    for c in report["candidates"]:
        print(
            f"{c['player']} {c['numerator']}/{c['denominator']} ({c['rate_pct']}%) | {c['matches']} matches | leave-one-out % {c['leave_one_out_pct']}"
        )
        print(f"  {'Reviewed' if c['reviewed'] else 'New'} {c['review_key']}")
