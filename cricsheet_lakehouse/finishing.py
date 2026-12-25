"""Scoring when the required rate reaches 12 in overs 19 and 20."""

from collections import defaultdict

from .catalog import pressure_rows


def final_overs(chase):
    rows = pressure_rows(chase, chase["target"]["runs"], 20, by_context=True)
    if not rows:
        raise ValueError("Invalid chase in eligible catalog records")
    totals = defaultdict(lambda: [0, 0, 0])
    for (name, band, over, _), stats in rows.items():
        if over >= 19 and band == 12:
            for i, n in enumerate(stats):
                totals[name][i] += n
    return totals


def summary(records, minimum):
    samples = [r for r in records if r["balls"]]
    balls = sum(r["balls"] for r in samples)
    if len(samples) < 10 or balls < minimum:
        return None
    runs = sum(r["runs"] for r in records)
    outs = sum(r["outs"] for r in records)
    rates = [round(100 * (runs - r["runs"]) / (balls - r["balls"]), 2) for r in records]
    return {
        "runs": runs,
        "balls": balls,
        "striker_outs": outs,
        "outs_per_100": round(100 * outs / balls, 2),
        "strike_rate": round(100 * runs / balls, 2),
        "leave_one_out_sr": [min(rates), max(rates)],
        "matches_faced": len(samples),
        "team_wins": sum(r["team_won"] for r in samples),
    }


def finishing(minimum, fixtures, eligible, documents):
    players = defaultdict(list)
    used = 0
    for mid, doc in documents:
        chase = doc["innings"][1]
        info = doc["info"]
        rows = final_overs(chase)
        used += bool(rows)
        for name, (runs, balls, outs) in rows.items():
            pid = info["registry"]["people"][name]
            players[pid].append(
                {
                    "match_id": mid,
                    "sha256": eligible[mid],
                    "player": name,
                    "runs": runs,
                    "balls": balls,
                    "outs": outs,
                    "team_won": info["outcome"]["winner"] == chase["team"],
                }
            )
    candidates = []
    for pid, records in players.items():
        records.sort(key=lambda r: r["match_id"])
        stats = summary(records, minimum)
        if stats:
            candidates.append(
                {
                    "player_id": pid,
                    "id": "ipl-finish-19-20-rr12-" + pid,
                    "player": records[-1]["player"],
                    **stats,
                    "evidence": records,
                }
            )
    candidates.sort(key=lambda c: (-c["leave_one_out_sr"][0], -c["balls"], c["id"]))
    return {
        "topic": "finishing",
        "source": "Cricsheet https://cricsheet.org/",
        "fixtures": fixtures,
        "eligible_chases": len(eligible),
        "pressure_chases": used,
        "minimum_balls": minimum,
        "minimum_matches": 10,
        "qualified": len(candidates),
        "candidates": candidates,
    }


def display_finishing(report):
    print(
        f"{report.get('label', 'IPL')} | {report['pressure_chases']} of {report['eligible_chases']} standard chases reached 12+ required in overs 19-20 | {report['qualified']} candidates | {report['reviewed_count']} reviewed | Cricsheet"
    )
    for c in report["candidates"]:
        print(
            f"{c['player']} {c['runs']} off {c['balls']} | SR {c['strike_rate']} | striker outs {c['striker_outs']} | team wins {c['team_wins']}/{c['matches_faced']} | leave-one-out SR {c['leave_one_out_sr']}"
        )
        print(f"  {'Reviewed' if c['reviewed'] else 'New'} {c['review_key']}")
