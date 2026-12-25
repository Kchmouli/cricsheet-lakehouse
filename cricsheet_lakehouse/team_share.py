"""Season scoring concentration in T20 teams, including innings missed by the leader."""

from collections import Counter, defaultdict

from .teams import ALIASES


def leaders(team, season, innings, minimum):
    if len(innings) < minimum:
        return
    total = sum(r["team_runs"] for r in innings)
    totals = Counter()
    names = {}
    for r in innings:
        for pid, (name, runs) in r["batters"].items():
            totals[pid] += runs
            names[pid] = name
    if (
        not totals
        or not max(totals.values())
        or any(r["team_runs"] == total for r in innings)
    ):
        return
    highest = max(totals.values())
    for pid, runs in totals.items():
        if runs != highest:
            continue
        evidence = []
        rates = []
        for row in innings:
            contribution = row["batters"].get(pid, (None, 0))[1]
            rates.append(
                round(100 * (runs - contribution) / (total - row["team_runs"]), 2)
            )
            evidence.append(
                {
                    "match_id": row["match_id"],
                    "sha256": row["sha256"],
                    "team_runs": row["team_runs"],
                    "batted": pid in row["batters"],
                    "runs": contribution,
                }
            )
        yield {
            "id": f"ipl-team-share-{team}-{season}-{pid}".lower()
            .replace(" ", "-")
            .replace("/", "-"),
            "team": team,
            "season": season,
            "player": names[pid],
            "player_id": pid,
            "team_innings": len(innings),
            "batter_innings": sum(r["batted"] for r in evidence),
            "runs": runs,
            "team_runs": total,
            "share_pct": round(100 * runs / total, 2),
            "leave_one_out_pct": [min(rates), max(rates)],
            "evidence": evidence,
        }


def team_share(db, minimum, scope, params=()):
    if minimum < 2:
        raise ValueError("Choose at least two team innings")
    groups = defaultdict(dict)
    rows = db.execute(
        f"""SELECT season,i.team,i.match_id,sha256,i.runs,f.player_id,f.player,f.runs
        FROM matches JOIN innings i USING(match_id)
        LEFT JOIN figures f ON f.match_id=i.match_id AND f.number=i.number AND f.team=i.team AND f.batted=1
        WHERE {scope} AND i.runs IS NOT NULL AND i.number IN (1,2)
        AND (i.legal_balls>0 OR i.runs>0 OR i.wickets>0)
        ORDER BY date,i.match_id,i.number,f.player_id""",
        params,
    )
    for season, name, mid, digest, total, pid, player, runs in rows:
        group = groups[ALIASES.get(name, name), season]
        row = group.setdefault(
            mid, {"match_id": mid, "sha256": digest, "team_runs": total, "batters": {}}
        )
        if pid is not None:
            row["batters"][pid] = (player, runs)
    candidates = [
        candidate
        for (team, season), group in groups.items()
        for candidate in leaders(team, season, list(group.values()), minimum)
    ]
    candidates.sort(
        key=lambda c: (-c["leave_one_out_pct"][0], -c["share_pct"], c["id"])
    )
    return {
        "topic": "team-share",
        "source": "Cricsheet https://cricsheet.org/",
        "team_seasons": len(groups),
        "minimum_team_innings": minimum,
        "qualified": len(candidates),
        "candidates": candidates,
    }


def display(report):
    print(
        f"{report.get('label', 'IPL')} | {report['team_seasons']} team seasons | {report['qualified']} leaders | {report['reviewed_count']} reviewed | Cricsheet"
    )
    for c in report["candidates"]:
        print(
            f"{c['season']} {c['team']} | {c['player']} {c['runs']}/{c['team_runs']} ({c['share_pct']}%) | batted {c['batter_innings']}/{c['team_innings']} | leave-one-out % {c['leave_one_out_pct']}"
        )
        print(f"  {'Reviewed' if c['reviewed'] else 'New'} {c['review_key']}")
