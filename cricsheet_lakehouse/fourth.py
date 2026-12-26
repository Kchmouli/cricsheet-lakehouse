"""Test fourth-innings batting scorecards, including drawn matches."""

from collections import Counter, defaultdict


def target(previous, batting):
    """Use team totals so a follow-on does not reverse the lead."""
    if len(previous) != 3 or any(runs is None for _, runs in previous):
        return None
    goal = 1 + sum(-runs if team == batting else runs for team, runs in previous)
    return goal if goal > 0 else None


def build(
    db,
    scope,
    selection,
    values,
    fixtures,
    player,
    mode,
    result,
    competition,
    team,
    opponent,
):
    matches = {}
    names = defaultdict(set)
    rows = []
    outcomes = Counter()
    query = f"""SELECT m.match_id,m.date,m.sha256,m.competition,m.winner,m.result,
        f.team,f.opponent,f.player_id,f.player,f.runs,f.balls,f.outs,i.runs,i.wickets
        FROM matches m CROSS JOIN innings i USING(match_id)
        CROSS JOIN figures f USING(match_id,number,team)
        WHERE {selection} AND i.number=4 AND i.forfeited=0 AND f.batted=1
        ORDER BY m.date,m.match_id,f.player_id"""
    for (
        mid,
        day,
        digest,
        event,
        winner,
        status,
        side,
        other,
        pid,
        name,
        runs,
        balls,
        outs,
        total,
        fallen,
    ) in db.execute(query, values):
        outcome = (
            ("win" if winner == side else "loss" if winner == other else "unknown")
            if status == "win"
            else status
        )
        if mid not in matches:
            previous = db.execute(
                "SELECT team,runs FROM innings WHERE match_id=? AND number<4", (mid,)
            ).fetchall()
            goal = target(previous, side)
            if (
                goal
                and outcome in ("win", "loss")
                and (total >= goal) != (outcome == "win")
            ):
                goal = None
            matches[mid] = goal
            outcomes[outcome] += 1
        names[pid].add(name)
        if result and result != outcome:
            continue
        if not (runs if mode == "runs" else balls):
            continue
        rows.append(
            {
                "match_id": mid,
                "date": day,
                "sha256": digest,
                "competition": event,
                "team": side,
                "opponent": other,
                "player_id": pid,
                "player": name,
                "innings": 4,
                "runs": runs,
                "balls": balls,
                "outs": outs,
                "team_runs": total,
                "wickets_down": fallen,
                "target": matches[mid],
                "result": outcome,
            }
        )
    if player:
        ids = (
            [player]
            if player in names
            else [
                pid
                for pid, labels in names.items()
                if any(player.casefold() in n.casefold() for n in labels)
            ]
        )
        if len(ids) != 1:
            raise ValueError(
                f"Expected one fourth-innings player. Matching IDs: {ids[:12]}"
            )
        rows = [r for r in rows if r["player_id"] == ids[0]]
    scope.update(
        competition=competition,
        team=team,
        opponent=opponent,
        fixtures=fixtures[0],
        first=fixtures[1],
        last=fixtures[2],
        fourth_innings=len(matches),
        outcomes=dict(outcomes),
        result=result,
        rank_by=mode,
        sample_note="Single fourth innings. The date is the match start.",
    )
    candidates = []
    for r in sorted(
        rows, key=lambda r: (-r[mode], -r["runs"], r["match_id"], r["player_id"])
    ):
        score = str(r["runs"]) + ("*" if not r["outs"] else "")
        run_unit = "run" if r["runs"] == 1 else "runs"
        ball_unit = "ball" if r["balls"] == 1 else "balls"
        value, measure = (
            (score, f"{run_unit} off {r['balls']} {ball_unit}")
            if mode == "runs"
            else (str(r["balls"]), f"{ball_unit} faced for {score} {run_unit}")
        )
        goal = f" | Target {r['target']}" if r["target"] else ""
        detail = f"{r['team']} vs {r['opponent']}{goal} | {r['result'].title()} | {r['date']}."
        candidates.append(
            {
                "topic": "fourth",
                "id": f"fourth-{r['match_id']}-{r['player_id']}",
                "player": r["player"],
                "player_id": r["player_id"],
                "value": value,
                "measure": measure,
                "headline": f"{value} {measure} in the fourth innings",
                "detail": detail,
                "evidence": [r],
            }
        )
    return {
        "catalog_version": db.execute("SELECT version FROM checkpoint").fetchone()[0],
        "source": "Cricsheet https://cricsheet.org/",
        "scope": scope,
        "topics": {"fourth": scope},
        "candidates": candidates,
    }
