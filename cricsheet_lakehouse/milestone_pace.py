"""Replay the exact delivery for comparable competition milestones."""

from collections import defaultdict
from zipfile import BadZipFile

from .benchmarks import CREDIT
from .discover import sources


def crossing_ball(doc, pid, metric, needed):
    """Count batting balls faced or legal balls bowled through the crossing."""
    people = doc["info"]["registry"]["people"]
    innings = balls = 0
    for inn in doc["innings"]:
        if inn.get("super_over"):
            continue
        entered = False
        for over in inn.get("overs", []):
            for ball in over["deliveries"]:
                if metric == "wickets":
                    if people[ball["bowler"]] != pid:
                        continue
                    if not entered:
                        innings += 1
                        entered = True
                    extras = ball.get("extras", {})
                    balls += "wides" not in extras and "noballs" not in extras
                    needed -= sum(w["kind"] in CREDIT for w in ball.get("wickets", []))
                    if needed <= 0:
                        return innings, balls
                    continue
                striker = people[ball["batter"]]
                if not entered and pid in (striker, people[ball["non_striker"]]):
                    innings += 1
                    entered = True
                if striker != pid:
                    continue
                balls += "wides" not in ball.get("extras", {})
                runs = ball["runs"]
                if metric == "runs":
                    needed -= runs["batter"]
                elif not runs.get("non_boundary") and runs["batter"] == {"sixes": 6, "fours": 4}[metric]:
                    needed -= 1
                if needed <= 0:
                    return innings, balls
    return None


def rank(value, sample):
    return {
        "count": value, "rank": 1 + sum(v < value for v in sample),
        "tied": sample.count(value) > 1, "players": len(sample), "fastest": min(sample),
        "slower": sum(v > value for v in sample),
    }


def add_delivery_pace(db, archives, requests, records, offsets):
    jobs = defaultdict(list)
    comparisons = []
    for key, entries in requests.items():
        if len(key) != 1 or key[0][0] not in ("runs", "fours", "sixes", "wickets"):
            continue
        eligible = [(h, c) for h, c in entries if "speed" in c]
        if not eligible:
            continue
        latest = max(h["date"] for h, _ in eligible)
        for pid, (day, mid, _) in records[key].items():
            if day <= latest:
                jobs[mid].append((key, pid))
        comparisons.extend((key, h, c) for h, c in eligible)
    if not jobs:
        return
    needed = {mid: db.execute("SELECT sha256 FROM matches WHERE match_id=?", (mid,)).fetchone()[0]
              for mid in jobs}
    values = {}
    try:
        for mid, doc in sources(needed, archives):
            for key, pid in jobs[mid]:
                innings, balls, gap = offsets[key, pid]
                point = crossing_ball(doc, pid, key[0][0], gap)
                if point:
                    values[key, pid] = (innings + point[0], balls + point[1])
    except (OSError, BadZipFile, ValueError, KeyError, TypeError):
        # Only fully replayed comparison groups qualify below.
        pass
    for key, hit, crossing in comparisons:
        sample = [values.get((key, pid)) for pid, (day, _, _) in records[key].items()
                  if day <= hit["date"]]
        if None in sample:
            crossing["pace_warning"] = "Incomplete delivery replay. Check the matching source archives."
            continue
        own = values[key, hit["player_id"]]
        field = "bowling_pace" if crossing["metric"] == "wickets" else "batting_pace"
        crossing[field] = {
            label: rank(own[i], [v[i] for v in sample])
            for i, label in enumerate(("innings", "balls"))
        }
