"""Bilateral tours keep a separate result and player table for each format."""

from collections import Counter, defaultdict

LABELS = {"T20": "T20I", "ODI": "ODI", "Test": "Test"}


def performance(db, ids, metric):
    totals = Counter()
    names = {}
    games = defaultdict(set)
    for mid in ids:
        for team, pid, name, runs, wickets in db.execute(
            "SELECT team,player_id,player,runs,wickets FROM figures WHERE match_id=? ORDER BY number",
            (mid,),
        ):
            if not pid:
                continue
            key = (team, pid)
            totals[key] += runs if metric == "runs" else wickets
            games[key].add(mid)
            names[key] = name
    return {
        key: {
            "value": v,
            "rank": 1 + sum(other > v for other in totals.values()),
            "name": names[key],
            "matches": sorted(games[key]),
        }
        for key, v in totals.items()
        if v > 0
    }


def review(db, entry, matches):
    a, b = entry["teams"]
    leads = []
    groups = {}
    for fmt, key in entry["formats"].items():
        ids = [
            f["match_id"]
            for f in entry["fixtures"]
            if f["series"] == key and f["state"] == "ready"
        ]
        groups[fmt] = ids
        wins = Counter(matches[mid]["winner"] for mid in ids)
        other = Counter(
            matches[mid]["result"] for mid in ids if not matches[mid]["winner"]
        )
        leader, other_team = (a, b) if wins[a] >= wins[b] else (b, a)
        score = f"{wins[leader]}–{wins[other_team]}"
        detail = ", ".join(f"{n} {result}" for result, n in sorted(other.items()))
        summary = (
            f"{leader} beat {other_team} {score} in the {fmt} series."
            if wins[a] != wins[b]
            else f"{a} and {b} finished level on match wins in the {fmt} series ({score})."
        )
        unplayed = sum(
            f["series"] == key and f["state"] == "cancelled" for f in entry["fixtures"]
        )
        if unplayed:
            summary += f" Unplayed fixtures: {unplayed}."
        if detail:
            summary += f" Other results included {detail}."
        if any(
            matches[mid]["result"] == "tie" and matches[mid]["winner"] for mid in ids
        ):
            summary += " Includes a tie decided by a tiebreaker."
        leads.append(
            {
                "topic": "tour_result",
                "team": leader,
                "format": fmt,
                "series": key,
                "matches": ids,
                "wins": {a: wins[a], b: wins[b]},
                "other": dict(other),
                "value": score,
                "summary": summary,
            }
        )
    for metric in ("runs", "wickets"):
        tables = {fmt: performance(db, ids, metric) for fmt, ids in groups.items()}
        common = set.intersection(*(set(table) for table in tables.values()))
        for team, pid in sorted(common):
            stats = {fmt: t[team, pid] for fmt, t in tables.items()}
            if max(s["rank"] for s in stats.values()) > 3:
                continue
            name = next(iter(stats.values()))["name"]
            values = " and ".join(f"{s['value']} in {fmt}s" for fmt, s in stats.items())
            leads.append(
                {
                    "topic": "tour_player",
                    "team": team,
                    "player_id": pid,
                    "metric": metric,
                    "stats": stats,
                    "summary": f"{name} ranked in the top three for {metric} across all formats on this tour with {values}.",
                }
            )
    return leads


def tours(db, editions, series, matches):
    result = {}
    for edition in editions:
        if "tour" not in edition:
            continue
        name = edition["tour"]
        if (
            not isinstance(name, str)
            or not name.strip()
            or type(edition.get("tour_complete")) is not bool
        ):
            raise ValueError(
                "Supply a tour name and boolean tour_complete for each linked series"
            )
        key = edition["id"]
        row = edition["fixtures"][0]
        teams = [row["team"], row["opponent"]]
        fmt = LABELS.get(row["format"])
        t = result.setdefault(
            name,
            {
                "teams": teams,
                "gender": row["gender"],
                "complete": True,
                "formats": {},
                "fixtures": [],
                "waiting": [],
            },
        )
        if (
            not fmt
            or fmt in t["formats"]
            or row["level"] != "international"
            or row["gender"] != t["gender"]
            or any(
                {f["team"], f["opponent"]} != set(t["teams"])
                for f in edition["fixtures"]
            )
        ):
            raise ValueError(
                "Link distinct international formats for the same teams and gender"
            )
        t["formats"][fmt] = key
        t["complete"] &= edition["tour_complete"]
        if series[key]["state"] != "ready":
            t["waiting"].append(key)
        t["fixtures"].extend({**f, "series": key} for f in series[key]["fixtures"])
    for t in result.values():
        # Same named event and season, same teams, additional catalog fixtures.
        linked = {f["match_id"] for f in t["fixtures"] if "match_id" in f}
        extra = {}
        for mid in sorted(linked):
            for uid, day, fmt in db.execute(
                """
                SELECT m.match_id,m.date,m.format FROM matches a JOIN matches m
                ON a.competition=m.competition AND a.season=m.season AND a.gender=m.gender
                AND a.level=m.level WHERE a.match_id=? AND a.competition!=''
                AND ((a.team1=m.team1 AND a.team2=m.team2) OR (a.team1=m.team2 AND a.team2=m.team1))
            """,
                (mid,),
            ):
                if uid not in linked:
                    extra[uid] = {"date": day, "format": fmt}
        t["unlinked"] = extra
        if len(t["formats"]) < 2:
            raise ValueError("Link at least two formats per tour")
        t["state"] = (
            "ready" if t["complete"] and not t["waiting"] and not extra else "hold"
        )
        t["insights"] = review(db, t, matches) if t["state"] == "ready" else []
    return result
