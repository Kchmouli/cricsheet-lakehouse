"""Catalog-backed tournament monitoring. Only verified finals identify champions."""

from datetime import date

from .freshness import coverage


def _fixture_checks(watch, rows, today, include, exclude):
    observed = {(r["date"], frozenset((r["team"], r["opponent"]))) for r in rows}
    seen = set()
    checks = []
    for item in watch.get("fixture_checks", []):
        teams = frozenset((item["team"], item["opponent"]))
        day = date.fromisoformat(item["date"])
        key = (day.isoformat(), teams)
        if (
            len(teams) != 2
            or key in seen
            or day > today
            or (include and not teams <= include)
            or exclude.intersection(teams)
            or item["status"] not in ("abandoned_without_play", "played")
            or not item["result_url"].startswith("https://")
        ):
            raise ValueError("Invalid tournament fixture evidence")
        seen.add(key)
        if item["status"] == "played":
            state = "recorded" if key in observed else "missing"
        else:
            state = "conflict" if key in observed else "unplayed"
        checks.append({**item, "state": state})
    return checks


def monitor(db, edition, today):
    watch = edition["watch"]
    expected = watch["scheduled"]
    if (
        type(expected) is not int
        or expected < 1
        or "tour" in edition
        or "fixtures" in edition
    ):
        raise ValueError("Use a standalone tournament with a positive schedule size")
    include = set(watch.get("include", []))
    exclude = set(watch.get("exclude", []))
    if include and exclude:
        raise ValueError("Choose one division filter")
    rows = []
    hashes = {}
    for mid, day, a, b, digest in db.execute(
        """SELECT match_id,date,team1,team2,sha256 FROM matches
        WHERE competition=? AND season=? AND gender=? AND level='club' AND format=?
        AND date<=? ORDER BY date,match_id""",
        (
            watch["competition"],
            watch["season"],
            watch["gender"],
            watch["format"],
            today.isoformat(),
        ),
    ):
        if (include and not {a, b} <= include) or exclude.intersection((a, b)):
            continue
        hashes[mid] = digest
        rows.append({"match_id": mid, "date": day, "team": a, "opponent": b})
    final = watch.get("final")
    status = "unconfirmed"
    champion = None
    final_id = None
    if final:
        if not final.get("scorecard") or not final.get("expected_winner"):
            raise ValueError("Supply a sourced final winner and scorecard")
        fixture = {
            **final,
            "gender": watch["gender"],
            "level": "club",
            "format": watch["format"],
            "competition": watch["competition"],
        }
        check = coverage(db, today, [fixture])["result_checks"][0]
        status = check["comparison"]
        found = [
            r["match_id"]
            for r in rows
            if r["date"] == final["date"]
            and {r["team"], r["opponent"]} == {final["team"], final["opponent"]}
        ]
        if len(found) == 1:
            final_id = found[0]
        elif status == "matched":
            status = "conflict"
        if status == "matched":
            champion = final["expected_winner"]
    checks = _fixture_checks(watch, rows, today, include, exclude)
    verified = watch.get("verified_ids", [])
    revised = "verified_hashes" in watch and watch["verified_hashes"] != hashes
    complete = bool(
        not revised
        and edition["complete"]
        and all(c["state"] == "recorded" for c in checks)
        and champion
        and len(rows) == expected
        and len(verified) == expected
        and set(verified) == {r["match_id"] for r in rows}
    )
    return {
        "fixtures": rows,
        "complete": complete,
        "tournament": {
            "revised": revised,
            "fixture_checks": checks,
            "scheduled": expected,
            "observed": len(rows),
            "champion": champion,
            "final_state": status,
            "final_id": final_id,
            "source": final["result_url"] if final else None,
            "schedule": watch["schedule_url"],
        },
    }


def champion_windows(db, entry, matches):
    """Compare the same two six-over windows for both teams in each T20."""
    team = entry["tournament"]["champion"]
    if entry["state"] != "ready" or not team:
        return None
    games = {}
    total = 0
    for fixture in entry["fixtures"]:
        mid = fixture["match_id"]
        match = matches[mid]
        if team not in match["teams"] or match["format"] != "T20":
            continue
        total += 1
        if match["result"] != "win":
            continue
        windows = {}
        for batting, over, score, balls in db.execute(
            """
            SELECT i.team,p.over_number,p.score,p.legal
            FROM progression p JOIN innings i USING(match_id,number)
            JOIN matches m USING(match_id)
            JOIN chase_targets t USING(match_id)
            WHERE t.scheduled=20 AND t.target_overs=20 AND t.method IS NULL
              AND p.match_id=? AND p.number IN (1,2) AND m.balls_per_over=6
              AND p.over_number BETWEEN 1 AND 12 AND i.forfeited=0
            ORDER BY p.number, p.over_number""",
            (mid,),
        ):
            windows.setdefault(batting, []).append((over, score, balls))
        if len(windows) != 2 or set(windows) != set(match["teams"]):
            continue
        if any(
            len(rows) != 12
            or any(n != i or balls != 6 * i for i, (n, _, balls) in enumerate(rows, 1))
            for rows in windows.values()
        ):
            continue

        def split(rows):
            return [rows[5][1], rows[11][1] - rows[5][1]]

        own = split(windows.pop(team))
        other = split(next(iter(windows.values())))
        games[mid] = {
            "for": own,
            "against": other,
            "won": match["winner"] == team,
            "opponent": next(t for t in match["teams"] if t != team),
            "date": match["date"],
        }
    if len(games) < 3:
        return None
    periods = []
    for i in range(2):
        margins = [game["for"][i] - game["against"][i] for game in games.values()]
        periods.append(
            {
                "runs": sum(g["for"][i] for g in games.values()),
                "conceded": sum(g["against"][i] for g in games.values()),
                "margin": sum(margins),
                "ahead": sum(x > 0 for x in margins),
            }
        )
    return {"team": team, "games": games, "total": total, "periods": periods}


def champion_lead(sample):
    first, second = sample["periods"]
    n = len(sample["games"])
    team = sample["team"]

    def comparison(margin):
        if margin == 0:
            return "level"
        return f"{abs(margin)} {'ahead' if margin > 0 else 'behind'}"

    return {
        "team": team,
        "topic": "champion_windows",
        "sample": sample,
        "summary": (
            f"{team} were {comparison(first['margin'])} on runs in overs 1-6 and "
            f"{comparison(second['margin'])} in overs 7-12 across {n}/{sample['total']} games "
            "(20-over targets, both faced 12+ overs)."
        ),
    }
