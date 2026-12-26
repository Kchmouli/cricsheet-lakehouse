"""First uninterrupted Test stand after three early dismissals."""

from .discover import sources
from .wickets import NOT_OUT


def recovery(innings):
    score = innings.get("penalty_runs", {}).get("pre", 0)
    wickets = balls = 0
    pair = None
    for over in innings["overs"]:
        for ball in over["deliveries"]:
            events = ball.get("wickets", [])
            if wickets < 3:
                score += ball["runs"]["total"]
                wickets += sum(w["kind"] not in NOT_OUT for w in events)
                if score > 50 or wickets > 3:
                    return None
                start = score
                continue
            current = sorted((ball["batter"], ball["non_striker"]))
            if pair and current != pair:
                return {
                    "start": start,
                    "pair": pair,
                    "runs": score - start,
                    "balls": balls,
                }
            pair = current
            score += ball["runs"]["total"]
            balls += not {"wides", "noballs"}.intersection(ball.get("extras", {}))
            if events:
                return {
                    "start": start,
                    "pair": pair,
                    "runs": score - start,
                    "balls": balls,
                }
    if wickets == 3:
        return {"start": start, "pair": pair, "runs": score - start, "balls": balls}


def build(db, scope, needed, archives, player):
    rows = []
    missing = 0
    for mid, doc in sources(needed, archives):
        info = doc["info"]
        for num, inn in enumerate(doc["innings"], 1):
            side = inn["team"]
            other = next(t for t in info["teams"] if t != side)
            if (
                inn.get("forfeited")
                or inn.get("super_over")
                or any(
                    scope[k] and scope[k].casefold() != name.casefold()
                    for k, name in (("team", side), ("opponent", other))
                )
            ):
                continue
            r = recovery(inn)
            if not r:
                continue
            if not r["pair"]:
                missing += 1
                continue
            ids = [info["registry"]["people"][name] for name in r["pair"]]
            if player and player not in ids:
                continue
            r.update(
                match_id=mid,
                sha256=needed[mid],
                date=info["dates"][0],
                team=side,
                opponent=other,
                innings=num,
                player_ids=ids,
            )
            rows.append(r)
    scope.update(
        stands=len(rows),
        fifties=sum(r["runs"] >= 50 for r in rows),
        unobserved_before_player_filter=missing,
        sample_note="Third wicket at 50 or fewer. Match start date."
        + (" Small sample." if len(rows) < 10 else ""),
    )
    candidates = []
    for r in sorted(
        rows, key=lambda r: (-r["runs"], -r["balls"], r["match_id"], r["innings"])
    ):
        measure = f"runs added from {r['start']}/3"
        candidates.append(
            {
                "topic": "rebuild",
                "id": f"rebuild-{r['match_id']}-{r['innings']}",
                "player": " & ".join(r["pair"]),
                "value": str(r["runs"]),
                "measure": measure,
                "headline": f"{r['runs']} {measure}",
                "detail": f"{r['team']} vs {r['opponent']} | Innings {r['innings']} | {r['balls']} legal balls | {r['date']}.",
                "evidence": [r],
            }
        )
    return {
        "catalog_version": db.execute("SELECT version FROM checkpoint").fetchone()[0],
        "source": "Cricsheet https://cricsheet.org/",
        "scope": scope,
        "topics": {"rebuild": scope},
        "candidates": candidates,
    }
