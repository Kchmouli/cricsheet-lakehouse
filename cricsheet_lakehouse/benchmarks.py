"""Score IPL fixtures for a panel of registered players."""
import csv
from collections import Counter, defaultdict
from pathlib import Path

from .stats import batting

CREDIT = {"bowled", "caught", "caught and bowled", "lbw", "stumped", "hit wicket"}


def figures(doc, player):
    stats = batting(doc, player)
    if stats is None:
        return None
    ids = doc["info"]["registry"]["people"]
    for inn in doc["innings"]:
        if inn.get("super_over"):
            continue
        appeared = dismissed = False
        for over in inn.get("overs", []):
            for ball in over["deliveries"]:
                if player in (ids[ball["batter"]], ids[ball["non_striker"]]):
                    appeared = True
                bowling = ids[ball["bowler"]] == player
                if bowling:
                    extra = ball.get("extras", {})
                    stats["legal_balls"] += "wides" not in extra and "noballs" not in extra
                    stats["conceded"] += (ball["runs"]["batter"] + extra.get("wides", 0)
                                          + extra.get("noballs", 0))
                for wicket in ball.get("wickets", []):
                    if ids[wicket["player_out"]] == player and wicket["kind"] != "retired hurt":
                        dismissed = True
                    if bowling and wicket["kind"] in CREDIT:
                        stats["wickets"] += 1
        stats["not_outs"] += appeared and not dismissed
    return stats


def benchmark(records, reference=Path("tests/ipl_panel.csv")):
    with reference.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    players = {r["person_id"]: r["player"] for r in rows}
    totals = defaultdict(Counter)
    for match_id, doc in records:
        info = doc["info"]
        if info.get("event", {}).get("name") != "Indian Premier League":
            continue
        year = info["dates"][0][:4]
        if match_id == "1473495" or not "2008" <= year <= "2026":
            continue
        for player in players.keys() & set(info["registry"]["people"].values()):
            stats = figures(doc, player)
            if stats:
                totals[player, year].update(stats)
                totals[player, "Career"].update(stats)

    differences = []
    checks = 0
    for row in rows:
        key = row.pop("person_id"), row.pop("year")
        name = row.pop("player")
        actual = totals.pop(key, None)
        if actual is None:
            raise ValueError(f"Missing row {name} {key}")
        for field, value in row.items():
            checks += 1
            if actual[field] != int(value):
                differences.append((name, key[1], field, actual[field], int(value)))
    if totals or not checks:
        raise ValueError(f"Invalid reference coverage: {list(totals)}")
    return checks, differences

if __name__ == "__main__":
    import argparse
    import json
    from .stats import documents

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    count, errors = benchmark(documents(args.run))
    print(json.dumps({"checks": count, "exact": count - len(errors),
                      "fields": ["player", "season", "metric", "archive", "official"],
                      "differences": errors}, indent=2))
    raise SystemExit(bool(errors))
