"""Read-only standard T20 league comparisons and evidence discovery."""

import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from itertools import pairwise

from .discover import sources
from .story_findings import group

PHASES = ("powerplay", "middle", "death")
METRICS = ("Bat", "Econ", "Net", "Lost", "Taken", "Boundary %", "Dot %", "Win %")
LOW = {"Econ", "Lost", "Dot %"}


def ratio(a, b, k=1):
    return k * a / b if b else None


def phase_counts(overs):
    z = Counter()
    for o in overs:
        for d in o["deliveries"]:
            e = d.get("extras", {})
            r = d["runs"]
            legal = not ("wides" in e or "noballs" in e)
            z["legal_balls"] += legal
            z["dots"] += legal and not r["total"]
            z["runs"] += r["total"]
            z["bowler_charged_runs"] += (
                r["batter"] + e.get("wides", 0) + e.get("noballs", 0)
            )
            z["batter_balls"] += "wides" not in e
            if r["batter"] in (4, 6) and not r.get("non_boundary"):
                z["boundary_runs"] += r["batter"]
                z["boundaries"] += 1
            for w in d.get("wickets", []):
                z["wickets"] += w["kind"] not in ("retired hurt", "retired not out")
    return z


def load(dbfile, root, comp, count=4, *, intervals=None):
    intervals = intervals or dict(zip(PHASES, ((1, 6), (7, 15), (16, 20))))
    if [i for lo, hi in intervals.values() for i in range(lo, hi + 1)] != list(
        range(1, 21)
    ):
        raise ValueError("Phase intervals must cover regulation overs in order")
    pp_end = next(iter(intervals.values()))[1]
    with closing(
        sqlite3.connect(dbfile.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        matches = [
            dict(r)
            for r in db.execute(
                "select * from mart_matches where competition=? order by date,match_id",
                (comp,),
            )
        ]
        seasons = list(group(matches, "season"))[-count:]
        matches = [r for r in matches if r["season"] in seasons]
        lookup = {r["match_id"]: r for r in matches}
        phases = defaultdict(list)
        for row in db.execute(
            "select * from gold_team_match_phase where competition=?", (comp,)
        ):
            if row["match_id"] in lookup:
                phases[row["match_id"]].append(dict(row))
    excluded = {}
    for mid, m in lookup.items():
        if (
            not m["is_standard"]
            or m["method"]
            or m["balls_per_over"] != 6
            or m["scheduled_overs"] != 20
            or m["target_overs"] not in (None, 20)
            or not m["winner"]
        ):
            excluded[mid] = "nonstandard, revised or undecided"
        elif any(
            p["official_pp_overs"] not in (None, pp_end)
            or (p["start_over"], p["end_over"]) != intervals.get(p["phase"])
            for p in phases[mid]
        ):
            excluded[mid] = "incompatible phase definition"
    needed = {mid: m["sha256"] for mid, m in lookup.items() if mid not in excluded}
    archives = sorted(
        (root / "landing").glob("*/source.zip"), key=lambda p: -p.stat().st_size
    )
    rows = []
    for mid, doc in sources(needed, archives):
        m = lookup[mid]
        inns = [a for a in doc["innings"] if not a.get("super_over")]
        if len(inns) != 2 or any(a.get("penalty_runs") for a in inns):
            raise ValueError(("Check innings", mid))
        winner = doc["info"]["outcome"]
        raw = winner.get("winner") or winner.get("eliminator")
        names = {m["raw_team1"]: m["team1"], m["raw_team2"]: m["team2"]}
        if names[raw] != m["winner"] or m["date"] != doc["info"]["dates"][0]:
            raise ValueError(("Result mismatch", mid))
        for i, inn in enumerate(inns, 1):
            batters = Counter()
            for over in inn["overs"]:
                for ball in over["deliveries"]:
                    batters[ball["batter"]] += ball["runs"]["batter"]
            team = names[inn["team"]]
            people = doc["info"]["registry"]["people"]
            lineup = doc["info"].get("players", {}).get(inn["team"], [])
            participants = [people[name] for name in lineup]
            opp = names[inns[2 - i]["team"]]
            for phase, (start, hi) in intervals.items():
                lo = start - 1
                overs = [o for o in inn["overs"] if lo <= o["over"] < hi]
                if not overs:
                    continue
                z = phase_counts(overs)
                (p,) = [
                    p for p in phases[mid] if p["innings"] == i and p["phase"] == phase
                ]
                for key in (
                    "runs",
                    "legal_balls",
                    "dots",
                    "batter_balls",
                    "bowler_charged_runs",
                    "boundary_runs",
                    "wickets",
                ):
                    if z[key] != p[key]:
                        raise ValueError((mid, phase, key, z[key], p[key]))
                if (
                    z["boundaries"] != p["fours"] + p["sixes"]
                    or team != p["batting_team"]
                ):
                    raise ValueError(("Team or boundary mismatch", mid))
                players = doc["info"]["registry"]["people"]
                bowlers = sorted(
                    {players[d["bowler"]] for o in overs for d in o["deliveries"]}
                )
                rows.append(
                    dict(
                        z,
                        bowlers=bowlers,
                        participants=participants,
                        batter_runs=p["batter_runs"],
                        bowler_wickets=p["bowler_wickets"],
                        scores=sorted(batters.values(), reverse=True)[:2],
                        season=m["season"],
                        team=team,
                        opp=opp,
                        phase=phase,
                        mid=mid,
                        first=i == 1,
                        won=m["winner"] == team,
                        stage=m["stage"],
                        league=m["stage_group"] == "group",
                        venue=m["venue"],
                    )
                )
    season_groups = group(rows, "season")
    labels = {}
    for season, g in season_groups.items():
        calendar = {lookup[x["mid"]]["date"][:4] for x in g}
        labels[season] = min(calendar) if len(calendar) == 1 else season
    if len(set(labels.values())) == len(labels):
        for row in rows:
            row["season"] = labels[row["season"]]
    return sorted(rows, key=lambda r: lookup[r["mid"]]["date"]), {
        "seasons": seasons,
        "excluded": excluded,
        "revisions": needed,
        "through": max(lookup[k]["date"] for k in needed),
    }


def totals(rows):
    return Counter(
        {
            k: sum(r.get(k, 0) for r in rows)
            for k in (
                "legal_balls",
                "runs",
                "bowler_charged_runs",
                "dots",
                "batter_balls",
                "boundaries",
                "boundary_runs",
                "wickets",
            )
        }
    )


def metrics(a, b):
    x, y = totals(a), totals(b)
    n, m = x["legal_balls"], y["legal_balls"]
    bat = ratio(x["runs"], n, 6)
    against = ratio(y["runs"], m, 6)
    return {
        "Bat": bat,
        "Econ": ratio(y["bowler_charged_runs"], m, 6),
        "Net": bat - against if n and m else None,
        "Lost": x["wickets"] if n else None,
        "Taken": y["wickets"] if m else None,
        "Boundary %": ratio(x["boundaries"], x["batter_balls"], 100),
        "Dot %": ratio(x["dots"], n, 100),
        "Win %": ratio(
            sum(r["won"] for r in a if r["phase"] == "powerplay"),
            sum(r["phase"] == "powerplay" for r in a),
            100,
        ),
        "against": against,
        "faced": n,
        "bowled": m,
        "batting": x,
        "fielding": y,
    }


def matrix(rows, phases=PHASES):
    out = []
    for season, g in group([r for r in rows if r["league"]], "season").items():
        for phase in (*phases, "overall"):
            h = [r for r in g if phase == "overall" or r["phase"] == phase]
            block = []
            for team in sorted({r["team"] for r in g}):
                a = [r for r in h if r["team"] == team]
                b = [r for r in h if r["opp"] == team]
                d = metrics(a, b)
                games = [r for r in g if r["team"] == team and r["phase"] == phases[0]]
                d["Win %"] = ratio(sum(r["won"] for r in games), len(games), 100)
                block.append(
                    dict(
                        d,
                        title=any(
                            r["team"] == team
                            and r["stage"] == "Final"
                            and r["season"] == season
                            and r["won"]
                            for r in rows
                        ),
                        season=season,
                        phase=phase,
                        team=team,
                        rank={},
                    )
                )
            for d in block:
                for k in METRICS:
                    d["rank"][k] = (
                        None
                        if d[k] is None
                        else 1
                        + sum(
                            (x[k] < d[k] if k in LOW else x[k] > d[k])
                            for x in block
                            if x[k] is not None
                        )
                    )
            out.extend(block)
    return out


def discover(table, rows):
    pool = []
    seasons = list(group(table, "season"))
    for team, g in group(table, "team").items():
        for phase, h in group(g, "phase").items():
            h = [x for x in h if x["Net"] is not None]
            if len(h) < 2 or h[-1]["season"] != seasons[-1]:
                continue
            a, b = h[0], h[-1]
            v = [x["Net"] for x in h]
            change = v[-1] - v[0]
            bat = b["Bat"] - a["Bat"]
            defence = a["against"] - b["against"]
            signs = [y - x for x, y in pairwise(v)]
            steady = (
                len(v) >= 3
                and len(h) == len(seasons)
                and (min(signs) > 0 or max(signs) < 0)
            )
            cross = v[0] * v[-1] < 0
            opposite = bat * defence < 0
            conflict = change * (b["Win %"] - a["Win %"]) < 0
            peers = [
                x for x in table if x["season"] == b["season"] and x["phase"] == phase
            ]
            rank = b["rank"]["Net"]
            gap = b["Net"] - sum(x["Net"] for x in peers if x["Net"] is not None) / sum(
                x["Net"] is not None for x in peers
            )
            reliability = min(1, min(min(x["faced"], x["bowled"]) for x in h) / 150)
            score = reliability * (
                abs(change)
                + abs(gap) * 0.5
                + steady
                + cross
                + opposite * 0.3
                + conflict * 0.5
            )
            matches = [
                r
                for r in rows
                if r["team"] == team
                and r["league"]
                and r["phase"] == "powerplay"
                and r["season"] == b["season"]
            ]
            split = [
                (
                    sum(r["won"] for r in matches if r["first"] == first),
                    sum(r["first"] == first for r in matches),
                )
                for first in (True, False)
            ]
            usage = []
            for season in (a["season"], b["season"]):
                games = [
                    r
                    for r in rows
                    if r["league"]
                    and r["opp"] == team
                    and r["season"] == season
                    and r["phase"] == phase
                ]
                usage.append(
                    (len(games), Counter(p for r in games for p in r["bowlers"]))
                )
            roles = []
            if min(x[0] for x in usage) >= 4:
                for player in sorted(usage[0][1].keys() & usage[1][1].keys()):
                    share = [c[player] / n for n, c in usage]
                    if abs(share[1] - share[0]) >= 0.4:
                        roles.append([player, share])
            pool.append(
                {
                    "roles": roles,
                    "team": team,
                    "phase": phase,
                    "score": score,
                    "change": change,
                    "bat": bat,
                    "defence": defence,
                    "rank": rank,
                    "gap": gap,
                    "steady": steady,
                    "cross": cross,
                    "opposite": opposite,
                    "conflict": conflict,
                    "split": split,
                    "history": h,
                }
            )
    return sorted(pool, key=lambda x: -x["score"])
