"""Individual performances in the last 20 scheduled balls of the Hundred."""

from collections import Counter, defaultdict

from .discover import sources


def closing(innings):
    legal = 0
    batting = defaultdict(Counter)
    bowling = defaultdict(Counter)
    for group in innings["overs"]:
        for d in group["deliveries"]:
            if legal >= 100:
                return None
            extras = d.get("extras", {})
            valid = not {"wides", "noballs"}.intersection(extras)
            if legal >= 80:
                runs = d["runs"]["batter"]
                batting[d["batter"]].update(runs=runs, balls=int("wides" not in extras))
                bowling[d["bowler"]].update(
                    runs=runs + extras.get("wides", 0) + extras.get("noballs", 0),
                    balls=int(valid),
                )
            legal += valid
    return batting, bowling


def build(db, scope, needed, archives, people, mode):
    candidates = []
    eligible = 0
    finish = mode == "finish"
    topic = "hundred-" + mode
    for mid, doc in sources(needed, archives):
        info = doc["info"]
        innings = doc["innings"]
        outcome = info["outcome"]
        if (
            len(innings) < 2
            or info.get("overs") != 20
            or innings[1].get("target", {}).get("overs") != 20
            or outcome.get("method")
            or outcome.get("result") == "no result"
            or any(i.get("super_over") for i in innings[:2])
        ):
            continue
        windows = [closing(i) for i in innings[:2]]
        if None in windows:
            continue
        eligible += 1
        for num, (bat, bowl) in enumerate(windows, 1):
            side = innings[num - 1 if finish else 2 - num]["team"]
            other = next(t for t in info["teams"] if t != side)
            if any(
                scope[k] and scope[k].casefold() != name.casefold()
                for k, name in (("team", side), ("opponent", other))
            ):
                continue
            for name, stats in (bat if finish else bowl).items():
                pid = info["registry"]["people"][name]
                if pid not in people or stats["balls"] < (5 if finish else 10):
                    continue
                runs, balls = stats["runs"], stats["balls"]
                row = {
                    "match_id": mid,
                    "sha256": needed[mid],
                    "innings": num,
                    "date": info["dates"][0],
                    "team": side,
                    "opponent": other,
                    "player_id": pid,
                    "player": name,
                    "runs": runs,
                    "balls": balls,
                }
                measure = (
                    f"runs off {balls} balls"
                    if finish
                    else f"runs conceded in {balls} balls"
                )
                candidates.append(
                    {
                        "topic": topic,
                        "id": f"{topic}-{mid}-{num}-{pid}",
                        "player": name,
                        "player_id": pid,
                        "value": str(runs),
                        "measure": measure,
                        "headline": f"{runs} {measure}",
                        "detail": f"{side} vs {other} | Innings {num} | {row['date']}.",
                        "evidence": [row],
                    }
                )
    candidates.sort(
        key=lambda c: (-int(c["value"]) if finish else int(c["value"]), c["id"])
    )
    scope.update(
        eligible_matches=eligible, sample_note="Single innings. Match start date."
    )
    return {
        "catalog_version": db.execute("SELECT version FROM checkpoint").fetchone()[0],
        "scope": scope,
        "topics": {topic: scope},
        "candidates": candidates,
        "source": "Cricsheet https://cricsheet.org/",
    }
