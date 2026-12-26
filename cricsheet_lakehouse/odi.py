"""One-day scoring and bowling profiles from catalog phase and chase records."""

from collections import Counter, defaultdict


def summarize(mode, rows):
    total = Counter()
    for r in rows:
        total.update(r["stats"])
    sample = {"control": "legal", "acceleration": "late_balls", "chase": "balls"}[mode]
    matches = sum(r["stats"][sample] > 0 for r in rows)
    if matches < 10 or total[sample] < (300 if mode == "control" else 100):
        return None
    if mode == "acceleration" and total["middle_balls"] < 100:
        return None

    def rate(t):
        if mode == "control":
            return 6 * t["conceded"] / t["legal"]
        if mode == "chase":
            return 100 * t["runs"] / t["balls"]
        return 100 * (
            t["late_runs"] / t["late_balls"] - t["middle_runs"] / t["middle_balls"]
        )

    value = round(rate(total), 2)
    checks = [round(rate(total - Counter(r["stats"])), 2) for r in rows]
    if mode == "control":
        measure = "runs per over in overs 11-40"
        detail = f"{total['wickets']} wickets and {total['conceded']} runs conceded in {total['legal']} legal balls."
    elif mode == "chase":
        measure = "strike rate at 8+ required"
        detail = f"{total['runs']} off {total['balls']} balls in chases, with {total['outs']} striker dismissals."
    else:
        if min(checks + [value]) <= 0:
            return None
        measure = "strike rate gain in overs 41-50"
        middle = 100 * total["middle_runs"] / total["middle_balls"]
        late = 100 * total["late_runs"] / total["late_balls"]
        detail = f"From {middle:.2f} in overs 11-40 to {late:.2f} in overs 41-50 across {matches} paired innings."
    return {
        "value": f"{value:.2f}",
        "measure": measure,
        "detail": detail,
        "matches": matches,
        "totals": dict(total),
        "leave_one_out": [min(checks), max(checks)],
    }


def build(db, scope, selection, values, people, mode, tag):
    # Select the same validated 50-over games for all three measures.
    games = set()
    grouped = defaultdict(list)
    sql = f"""SELECT m.match_id,m.date,m.sha256,i.number,f.team,f.opponent,f.player_id,f.player,
        i.team,p.legal_balls,p.conceded,p.wickets,p.runs,p.balls,l.runs,l.balls,
        b.runs,b.balls,b.outs
        FROM matches m CROSS JOIN figures f USING(match_id) CROSS JOIN innings i USING(match_id,number)
        LEFT JOIN phases p ON p.match_id=i.match_id AND p.number=i.number AND p.player_id=f.player_id AND p.phase=2
        LEFT JOIN phases l ON l.match_id=i.match_id AND l.number=i.number AND l.player_id=f.player_id AND l.phase=3
        LEFT JOIN (SELECT match_id,player_id,sum(runs) runs,sum(balls) balls,sum(dismissals) outs
                   FROM batter_pressure WHERE ? AND band>=8 GROUP BY match_id,player_id) b
          ON b.match_id=m.match_id AND b.player_id=f.player_id AND i.number=2
        WHERE {selection} AND EXISTS (SELECT 1 FROM batter_pressure bp WHERE bp.match_id=m.match_id)
        ORDER BY m.date,m.match_id,i.number"""
    for (
        mid,
        day,
        digest,
        num,
        team,
        opp,
        pid,
        name,
        bat,
        legal,
        conceded,
        wickets,
        mr,
        mb,
        lr,
        lb,
        runs,
        balls,
        outs,
    ) in db.execute(sql, [mode == "chase", *values]):
        games.add(mid)
        if pid not in people:
            continue
        if mode == "control" and team != bat and (legal or conceded or wickets):
            stats = {"legal": legal, "conceded": conceded, "wickets": wickets}
        elif mode == "finish" and team == bat and lr and lb and lb >= 10:
            stats = {"runs": lr, "balls": lb}
        elif mode == "acceleration" and team == bat and mb and lb:
            stats = {
                "middle_runs": mr,
                "middle_balls": mb,
                "late_runs": lr,
                "late_balls": lb,
            }
        elif mode == "chase" and team == bat and (balls or outs):
            stats = {"runs": runs, "balls": balls, "outs": outs}
        else:
            continue
        grouped[pid].append(
            {
                "match_id": mid,
                "sha256": digest,
                "date": day,
                "innings": num,
                "player": name,
                "team": team,
                "opponent": opp,
                "stats": stats,
            }
        )
    scope["eligible_matches"] = len(games)
    topic = scope["format"].lower() + "-" + mode
    scope["sample_note"] = (
        "Standard 50-over ODIs only."
        if scope["format"] == "ODI"
        else "Domestic 50-over matches with validated chases only."
        if scope["level"] == "club"
        else "International ODM only. Validated 50-over chases."
    )
    if mode == "finish":
        return late_runs(db, scope, grouped)
    candidates = []
    for pid, records in grouped.items():
        summary = summarize(mode, records)
        if summary:
            candidates.append(
                {
                    "topic": topic,
                    "player_id": pid,
                    "player": records[-1]["player"],
                    "id": f"{topic}-{tag}-{pid}",
                    "evidence": records,
                    **summary,
                }
            )
    candidates.sort(
        key=lambda c: (
            c["leave_one_out"][1] if mode == "control" else -c["leave_one_out"][0],
            -c["matches"],
            c["player_id"],
        )
    )
    return {
        "catalog_version": db.execute("SELECT version FROM checkpoint").fetchone()[0],
        "scope": scope,
        "topics": {topic: scope},
        "candidates": candidates,
        "source": "Cricsheet https://cricsheet.org/",
    }


def late_runs(db, scope, grouped):
    """Keep individual innings separate from repeat-performance rankings."""
    candidates = []
    scope["sample_note"] += " Single innings. Match start date."
    for pid, records in grouped.items():
        for row in records:
            runs = row["stats"]["runs"]
            balls = row["stats"]["balls"]
            measure = f"runs off {balls} balls"
            candidates.append(
                {
                    "topic": "late-runs",
                    "player_id": pid,
                    "player": row["player"],
                    "id": f"late-runs-{row['match_id']}-{row['innings']}-{pid}",
                    "evidence": [row],
                    "value": str(runs),
                    "measure": measure,
                    "headline": f"{runs} {measure}",
                    "detail": f"{row['team']} vs {row['opponent']} | Innings {row['innings']} | {row['date']}.",
                }
            )
    candidates.sort(key=lambda c: (-int(c["value"]), c["id"]))
    return {
        "catalog_version": db.execute("SELECT version FROM checkpoint").fetchone()[0],
        "scope": scope,
        "topics": {"late-runs": scope},
        "candidates": candidates,
        "source": "Cricsheet https://cricsheet.org/",
    }
