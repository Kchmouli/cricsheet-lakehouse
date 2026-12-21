"""First-innings scoring after wicket overs, matched against wicketless overs."""

from collections import Counter, defaultdict
from itertools import groupby
from statistics import mean


def windows(points, overs):
    """Yield trigger and outcome. A ten-wicket finish counts even if early."""
    for i, start in enumerate(points):
        n = start["over_number"]
        if n > overs - 2 or start["fallen"] in (0, 10):
            continue
        previous = points[i - 1] if i else None
        if n != (previous["over_number"] if previous else 0) + 1:
            continue
        if start["legal"] - (previous["legal"] if previous else 0) != 6:
            continue
        lost = start["fallen"] - (previous["fallen"] if previous else 0)
        end = start
        for following in points[i + 1 : i + 3]:
            if following["over_number"] != end["over_number"] + 1:
                break
            legal = following["legal"] - end["legal"]
            if legal != 6 and not (following["fallen"] == 10 and 0 <= legal < 6):
                break
            end = following
            if end["fallen"] == 10 or end["over_number"] == n + 2:
                yield (
                    start,
                    lost,
                    end["score"] - start["score"],
                    int(end["fallen"] > start["fallen"]),
                )
                break


def recovery(db, params, limit, offset):
    team = params.pop("team", None)
    view = params.pop("view", "summary")
    minimum = int(params.pop("minimum", "3"))
    required = {"level", "gender", "format", "balls_per_over"}
    if (
        view not in ("summary", "evidence")
        or minimum not in (3, 5)
        or not required <= params.keys() <= required | {"year", "competition"}
        or str(params["balls_per_over"]) != "6"
        or params["format"] not in ("T20", "IT20", "ODI", "ODM")
    ):
        raise ValueError("Choose a supported limited-overs scope")
    overs = 20 if params["format"] in ("T20", "IT20") else 50
    where = " AND ".join(f"m.{key}=?" for key in params)
    rows = db.execute(
        f"""SELECT m.match_id,m.date,m.competition,m.year,i.team,i.opponent,
        p.over_number,p.score,p.fallen,p.legal
        FROM matches m JOIN innings i USING(match_id)
        JOIN progression p USING(match_id,number)
        WHERE i.number=1 AND {where} ORDER BY m.match_id,p.over_number""",
        tuple(params.values()),
    )
    controls = defaultdict(list)
    events = []
    for _, group in groupby(rows, lambda row: row["match_id"]):
        for start, lost, runs, again in windows(list(group), overs):
            key = tuple(
                start[k] for k in ("year", "competition", "over_number", "fallen")
            )
            if lost == 0:
                controls[key].append((runs, again))
            elif not team or team == start["team"]:
                events.append((key, start, runs, again))
    benchmarks = {
        key: (len(peers), mean(x[0] for x in peers), mean(x[1] for x in peers))
        for key, peers in controls.items()
        if len(peers) >= minimum
    }
    matched = defaultdict(list)
    for key, start, runs, again in events:
        if key in benchmarks:
            count, baseline, risk = benchmarks[key]
            matched[start["team"]].append(
                dict(
                    start,
                    runs=runs,
                    another=again,
                    controls=count,
                    baseline=baseline,
                    risk=risk,
                )
            )
    if view == "evidence":
        result = sorted(
            (r for group in matched.values() for r in group),
            key=lambda r: (r["date"], r["match_id"], -r["over_number"]),
            reverse=True,
        )
    else:
        result = []
        counts = Counter(e[1]["team"] for e in events)
        for name in sorted(counts):
            sample = matched[name]
            item = {
                "team": name,
                "eligible": counts[name],
                "used": len(sample),
                "matches": len({r["match_id"] for r in sample}),
            }
            if sample:
                for field in ("runs", "baseline", "another", "risk"):
                    item[field] = mean(r[field] for r in sample)
                item["gap"] = item["runs"] - item["baseline"]
            result.append(item)
        result.sort(key=lambda r: -r["used"])
    return result[offset : offset + limit]
