"""Scorecard facts for short competitions and individual matches."""

from collections import Counter
from itertools import groupby, zip_longest


def build(db, scope, selection, values, people):
    count = scope["fixtures"]
    scope["sample_note"] = (
        "Single match only."
        if count == 1
        else f"Small sample of {count} matches. These are individual performances."
        if count < 10
        else f"Individual performances from {count} recorded matches."
    )
    groups = {"allround": [], "batting": [], "bowling": [], "partnership": []}
    players = {}

    def add(topic, who, key, value, measure, order, r, evidence=None):
        mid = r["match_id"]
        stage = "Match" if topic == "allround" else f"Innings {r['innings']}"
        detail = f"{r['team']} vs {r['opponent']} | {stage} | {r['date']}."
        groups[topic].append(
            (
                order,
                {
                    "id": f"highlight-{mid}-{r['innings']}-{topic}-{key}",
                    "player": who,
                    "topic": topic,
                    "headline": f"{value} {measure}",
                    "value": str(value),
                    "measure": measure,
                    "detail": detail,
                    "evidence": evidence or [r],
                },
            )
        )

    for pid, records in people.items():
        # Context orders each player's records by date, match and innings.
        for _, rows in groupby(records, key=lambda r: r["match_id"]):
            match = list(rows)
            runs = sum(r["runs"] for r in match)
            wickets = sum(r["wickets"] for r in match)
            if runs >= 20 and wickets >= 2:
                conceded = sum(r["conceded"] for r in match)
                add(
                    "allround",
                    match[0]["player"],
                    pid,
                    runs,
                    f"runs and {wickets}/{conceded} with the ball",
                    (-wickets, -runs, conceded),
                    dict(match[0], innings="match"),
                    [dict(r, player_id=pid) for r in match],
                )
        for r in records:
            mid, num, name = r["match_id"], r["innings"], r["player"]
            players[mid, num, r["team"], name] = pid
            if r["runs"]:
                add(
                    "batting",
                    name,
                    pid,
                    r["runs"],
                    f"runs off {r['balls']} balls",
                    (-r["runs"], r["balls"]),
                    dict(r, player_id=pid),
                )
            if r["wickets"]:
                add(
                    "bowling",
                    name,
                    pid,
                    f"{r['wickets']}/{r['conceded']}",
                    f"bowling figures in {r['legal_balls']} legal balls",
                    (-r["wickets"], r["conceded"]),
                    dict(r, player_id=pid),
                )

    # Start with selected matches instead of scanning every partnership.
    rows = db.execute(
        f"""SELECT m.match_id,m.date,m.sha256,f.team,f.opponent,f.number,p.stand,
        p.first_batter,p.second_batter,p.runs,p.legal_balls
        FROM matches m CROSS JOIN innings f USING(match_id)
        CROSS JOIN partnerships p USING(match_id,number) WHERE {selection} AND p.runs>0""",
        values,
    )
    for mid, day, digest, side, opp, num, stand, a, b, runs, balls in rows:
        if not any((mid, num, side, n) in players for n in (a, b)):
            continue
        record = {
            "match_id": mid,
            "date": day,
            "sha256": digest,
            "team": side,
            "opponent": opp,
            "innings": num,
            "stand": stand,
            "pair": [a, b],
            "runs": runs,
            "legal_balls": balls,
        }
        add(
            "partnership",
            f"{a} & {b}",
            stand,
            runs,
            f"partnership runs in {balls} legal balls",
            (-runs, balls),
            record,
        )

    ordered = [
        sorted(group, key=lambda x: (x[0], x[1]["id"])) for group in groups.values()
    ]
    stories = [item[1] for row in zip_longest(*ordered) for item in row if item]
    seen = Counter()
    for c in stories:
        r = c["evidence"][0]
        subject = r.get("player_id") or tuple(r["pair"])
        c["repeat_index"] = seen[subject]
        seen[subject] += 1
    stories.sort(key=lambda c: c["repeat_index"])
    return {
        "catalog_version": db.execute("SELECT version FROM checkpoint").fetchone()[0],
        "scope": scope,
        "topics": {k: scope for k in groups},
        "candidates": stories,
        "source": "Cricsheet https://cricsheet.org/",
    }
