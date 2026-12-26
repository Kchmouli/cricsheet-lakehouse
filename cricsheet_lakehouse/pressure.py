"""Test workloads and scoreless sequences within a bowler's innings."""

from collections import defaultdict

from .discover import sources

MIN_BALLS = 120


def sequences(innings):
    stats = defaultdict(lambda: {"balls": 0, "dots": 0, "pressure": 0})
    streak = defaultdict(int)
    for over in innings["overs"]:
        for ball in over["deliveries"]:
            name = ball["bowler"]
            row = stats[name]
            legal = not {"wides", "noballs"}.intersection(ball.get("extras", {}))
            row["balls"] += legal
            if legal and ball["runs"]["total"] == 0:
                row["dots"] += 1
                streak[name] += 1
                row["pressure"] = max(row["pressure"], streak[name])
            else:
                streak[name] = 0
    return stats


def build(db, scope, needed, archives, player, mode):
    rows = []
    for mid, doc in sources(needed, archives):
        info = doc["info"]
        for num, inn in enumerate(doc["innings"], 1):
            other = inn["team"]
            side = next(t for t in info["teams"] if t != other)
            if (
                inn.get("forfeited")
                or inn.get("super_over")
                or any(
                    scope[k] and scope[k].casefold() != name.casefold()
                    for k, name in (("team", side), ("opponent", other))
                )
            ):
                continue
            for name, r in sequences(inn).items():
                pid = info["registry"]["people"][name]
                if r["balls"] < MIN_BALLS or (player and player != pid):
                    continue
                r.update(
                    match_id=mid,
                    sha256=needed[mid],
                    date=info["dates"][0],
                    team=side,
                    opponent=other,
                    innings=num,
                    player_id=pid,
                    player=name,
                )
                rows.append(r)
    scope.update(
        bowling_innings=len(rows),
        minimum_legal_balls=MIN_BALLS,
        sample_note="Bowler's own deliveries may span spells. Match start date."
        + (" Small sample." if len(rows) < 10 else ""),
    )
    candidates = []
    key = "balls" if mode == "workload" else "pressure"
    for r in sorted(
        rows,
        key=lambda r: (
            -r[key],
            -r["balls"],
            r["match_id"],
            r["innings"],
            r["player_id"],
        ),
    ):
        value = str(r[key])
        measure = (
            "legal balls in one innings"
            if mode == "workload"
            else "dots in a row in one innings"
        )
        stat = (
            f"{r['dots']} dots" if mode == "workload" else f"{r['balls']} legal balls"
        )
        candidates.append(
            {
                "topic": mode,
                "id": f"{mode}-{r['match_id']}-{r['innings']}-{r['player_id']}",
                "player": r["player"],
                "player_id": r["player_id"],
                "value": value,
                "measure": measure,
                "headline": f"{value} {measure}",
                "detail": f"{r['team']} vs {r['opponent']} | Innings {r['innings']} | {stat} | {r['date']}.",
                "evidence": [r],
            }
        )
    return {
        "catalog_version": db.execute("SELECT version FROM checkpoint").fetchone()[0],
        "source": "Cricsheet https://cricsheet.org/",
        "scope": scope,
        "topics": {mode: scope},
        "candidates": candidates,
    }
