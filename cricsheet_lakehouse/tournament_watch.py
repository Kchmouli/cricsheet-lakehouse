"""Catalog-backed tournament monitoring. Only verified finals identify champions."""

import itertools
from datetime import date
from statistics import median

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


def recovery_sample(db, entry, matches):
    """One strongest two-over cluster per regulation T20 innings."""
    if entry["state"] != "ready":
        return None
    cases = []
    for fixture in entry["fixtures"]:
        mid = fixture["match_id"]
        match = matches[mid]
        if match["format"] != "T20":
            continue
        for lead in match["insights"]:
            if lead["topic"] != "wicket_cluster" or lead["innings"] not in (1, 2):
                continue
            end = lead["last_over"]
            points = db.execute(
                """
              SELECT over_number,score,fallen,legal FROM progression
              WHERE match_id=? AND number=? AND over_number BETWEEN ? AND ?
              ORDER BY over_number""",
                (mid, lead["innings"], end, end + 5),
            ).fetchall()
            case = {
                k: lead[k] for k in ("team", "innings", "first_over", "runs", "wickets")
            }
            case.update(match_id=mid, following=None)
            if len(points) == 6 and all(
                b[3] - a[3] == 6 for a, b in itertools.pairwise(points)
            ):
                runs = points[-1][1] - points[0][1]
                lost = points[-1][2] - points[0][2]
                case["following"] = {"runs": runs, "wickets": lost}
            cases.append(case)
    if not cases:
        return None
    eligible = [c for c in cases if c["following"] is not None]
    clean = [c for c in eligible if c["following"]["wickets"] == 0]
    return {"cases": cases, "eligible": len(eligible), "clean": len(clean)}


def recovery_lead(sample):
    best = max(
        (
            c
            for c in sample["cases"]
            if c["following"] and not c["following"]["wickets"]
        ),
        key=lambda c: c["following"]["runs"],
    )
    team = best["team"]
    return {
        "topic": "five_over_response",
        "team": team,
        "sample": sample,
        "summary": (
            f"After losing 3+ wickets in two overs, teams lost none in the next five full overs in "
            f"{sample['clean']}/{sample['eligible']} eligible innings. {team} added {best['following']['runs']}/0."
        ),
    }


def finishing_sample(db, entry):
    """Match full first innings on wickets left at 15 overs."""
    if entry["state"] != "ready":
        return None
    games = {}
    for fixture in entry["fixtures"]:
        mid = fixture["match_id"]
        rows = db.execute(
            """
            SELECT i.team,p.over_number,p.legal,p.score,p.fallen,i.opponent
            FROM progression p JOIN matches m USING(match_id)
            JOIN innings i USING(match_id,number)
            JOIN chase_targets t USING(match_id)
            WHERE p.match_id=? AND m.format='T20' AND m.balls_per_over=6
              AND i.number=1 AND i.forfeited=0 AND i.legal_balls=120
              AND t.scheduled=20 AND t.target_overs=20 AND t.method IS NULL
            ORDER BY p.over_number""",
            (mid,),
        ).fetchall()
        if len(rows) != 20 or any(
            r[1] != n or r[2] != 6 * n for n, r in enumerate(rows, 1)
        ):
            continue
        team, _, _, score, down, opp = rows[14]
        if 0 <= down < 10 and rows[-1][3] >= score:
            games[mid] = {
                "team": team,
                "left": 10 - down,
                "runs": rows[-1][3] - score,
                "opponent": opp,
                "players": finish_figures(db, mid, team, opp, 30, 1),
            }
    ranked = []
    for mid, g in games.items():
        peers = [
            other
            for other, p in games.items()
            if other != mid and p["left"] == g["left"]
        ]
        if len(peers) < 4:
            continue
        typical = median(games[k]["runs"] for k in peers)
        ranked.append(
            {"id": mid, "median": typical, "peers": peers, "gap": g["runs"] - typical}
        )
    ranked.sort(key=lambda x: (-x["gap"], x["id"]))
    return (
        {"games": games, "ranked": ranked, "repeated": repeated_finishes(games)}
        if games
        else None
    )


def finishing_lead(sample):
    if not sample or not sample["ranked"] or sample["ranked"][0]["gap"] <= 0:
        return None
    top = sample["ranked"][0]
    game = sample["games"][top["id"]]
    team = game["team"]
    return {
        "topic": "finishing",
        "team": team,
        "sample": sample,
        "summary": (
            f"{team} scored {game['runs']} in overs 16-20 batting first with {game['left']} wickets left after 15. "
            f"Median for {len(top['peers'])} similar full first innings: {top['median']:g}."
        ),
    }


def chase_sample(db, entry):
    """Regulation chases still live at the end of 15 full overs."""
    if entry["state"] != "ready":
        return None
    games = {}
    for fixture in entry["fixtures"]:
        mid = fixture["match_id"]
        rows = db.execute(
            """
            SELECT i.team,i.opponent,m.result,m.winner,t.target_runs,i.runs,
                   i.legal_balls,p.over_number,p.score,p.fallen,p.legal
            FROM progression p JOIN matches m USING(match_id)
            JOIN innings i USING(match_id,number)
            JOIN innings first ON first.match_id=m.match_id AND first.number=1
            JOIN chase_targets t ON t.match_id=m.match_id
            WHERE p.match_id=? AND m.format='T20' AND m.balls_per_over=6
              AND i.number=2 AND i.forfeited=0 AND first.forfeited=0
              AND t.target_runs=first.runs+1 AND t.scheduled=20
              AND t.target_overs=20 AND t.method IS NULL
              AND p.over_number<=15 AND i.legal_balls BETWEEN 90 AND 120
            ORDER BY p.over_number""",
            (mid,),
        ).fetchall()
        if len(rows) != 15 or any(
            r[7] != n or r[10] != 6 * n for n, r in enumerate(rows, 1)
        ):
            continue
        team, opp, result, winner, target, final, balls, _, score, down, _ = rows[-1]
        if score >= target or down >= 10 or down < 0 or score > final:
            continue
        if result == "tie" and final == target - 1:
            state = "tie"
        elif result == "win" and winner == team and final >= target:
            state = "won"
        elif result == "win" and winner == opp and final < target - 1:
            state = "lost"
        else:
            continue
        games[mid] = {
            "team": team,
            "opponent": opp,
            "need": target - score,
            "left": 10 - down,
            "state": state,
            "unused": 120 - balls,
            "players": chase_figures(db, mid, team, opp, balls - 90),
            "target": target,
        }
    return games or None


def chase_lead(games):
    pool = {mid: g for mid, g in (games or {}).items() if g["need"] >= 50}
    wins = [mid for mid, g in pool.items() if g["state"] == "won"]
    if len(pool) < 4 or not wins:
        return None
    mid = min(wins, key=lambda k: (-pool[k]["need"], k))
    g = pool[mid]
    finish = f"with {g['unused']} balls spare" if g["unused"] else "on the last ball"
    if g["unused"] == 1:
        finish = "with one ball spare"
    return {
        "topic": "chase_pressure",
        "team": g["team"],
        "sample": pool,
        "match_id": mid,
        "summary": (
            f"Chasing sides won {len(wins)}/{len(pool)} in regulation when needing 50+ off 30. "
            f"{g['team']} needed {g['need']} with {g['left']} wickets left and won {finish}."
        ),
    }


def chase_figures(db, mid, team, opp, legal):
    return finish_figures(db, mid, team, opp, legal, 2)


def finish_figures(db, mid, team, opp, legal, number):
    """Keep first innings and chases separate, keyed by registry ID."""
    batting = []
    bowling = []
    seen = set()
    for pid, name, side, runs, faced, balls, conceded, wickets in db.execute(
        """
        SELECT p.player_id,f.player,f.team,p.runs,p.balls,p.legal_balls,p.conceded,p.wickets
        FROM phases p LEFT JOIN figures f USING(match_id,number,player_id)
        WHERE p.match_id=? AND p.number=? AND p.phase=3 ORDER BY p.player_id""",
        (mid, number),
    ):
        if not pid or not name or pid in seen:
            return None
        seen.add(pid)
        if side == team:
            batting.append({"id": pid, "name": name, "runs": runs, "balls": faced})
        elif side == opp:
            bowling.append(
                {
                    "id": pid,
                    "name": name,
                    "wickets": wickets,
                    "conceded": conceded,
                    "balls": balls,
                }
            )
        else:
            return None
    if (
        not batting
        or not bowling
        or sum(b["balls"] for b in bowling) != legal
        or sum(b["balls"] for b in batting) < legal
    ):
        return None
    batting.sort(key=lambda b: (-b["runs"], b["balls"]))
    bowling.sort(key=lambda b: (-b["wickets"], b["conceded"], -b["balls"]))
    return {"batting": batting, "bowling": bowling}


def chase_player_leads(games):
    """Select descriptive highlights from regulation wins needing 50+ off 30."""
    batters = []
    bowlers = []
    for mid, g in (games or {}).items():
        if g["need"] < 50 or not g.get("players"):
            continue
        if g["state"] == "won":
            batters.extend(
                (mid, p) for p in g["players"]["batting"] if p["runs"] and p["balls"]
            )
        elif g["state"] == "lost":
            bowlers.extend(
                (mid, p)
                for p in g["players"]["bowling"]
                if p["wickets"] and p["balls"] >= 6
            )
    leads = []
    for role, options in (("batting", batters), ("bowling", bowlers)):
        if not options:
            continue
        if role == "batting":
            mid, p = min(
                options, key=lambda x: (-x[1]["runs"], x[1]["balls"], x[0], x[1]["id"])
            )
            action = f"{p['name']} scored {p['runs']} off {p['balls']} from over 16 as {games[mid]['team']} won."
        else:
            mid, p = min(
                options,
                key=lambda x: (
                    -x[1]["wickets"],
                    x[1]["conceded"],
                    -x[1]["balls"],
                    x[0],
                    x[1]["id"],
                ),
            )
            action = f"{p['name']} took {p['wickets']} for {p['conceded']} in {p['balls']} legal balls from over 16 to help {games[mid]['opponent']} win."
        g = games[mid]
        leads.append(
            {
                "topic": "chase_player",
                "role": role,
                "player": p,
                "match_id": mid,
                "team": g["team"] if role == "batting" else g["opponent"],
                "summary": f"{g['team']} needed {g['need']} off 30 with {g['left']} wickets left. {action}",
            }
        )
    return leads


def repeated_finishes(games):
    """Compare each player's run rate with teammates in the same phase."""
    groups = {}
    for mid, g in games.items():
        if not g.get("players"):
            continue
        for role, metric, side in (
            ("batting", "runs", "team"),
            ("bowling", "conceded", "opponent"),
        ):
            lines = g["players"][role]
            runs = sum(p[metric] for p in lines)
            balls = sum(p["balls"] for p in lines)
            for p in lines:
                n = p["balls"]
                if min(n, balls - n) < 6:
                    continue
                key = (role, g[side], p["id"])
                row = groups.setdefault(
                    key,
                    {
                        "team": g[side],
                        "role": role,
                        "id": p["id"],
                        "name": p["name"],
                        "matches": {},
                    },
                )
                difference = p[metric] * (balls - n) - (runs - p[metric]) * n
                row["matches"][mid] = {
                    "runs": p[metric],
                    "balls": n,
                    "other_runs": runs - p[metric],
                    "other_balls": balls - n,
                    "better": difference > 0 if role == "batting" else difference < 0,
                }
    result = []
    for row in groups.values():
        played = row["matches"].values()
        balls = sum(m["balls"] for m in played)
        if len(played) >= 3 and balls >= 24:
            result.append(
                {**row, "balls": balls, "better": sum(m["better"] for m in played)}
            )
    return sorted(
        result,
        key=lambda r: (
            r["role"],
            -r["better"],
            -r["better"] / len(r["matches"]),
            -r["balls"],
            r["id"],
        ),
    )


def repeated_leads(sample):
    for role in ("batting", "bowling"):
        row = next(
            (
                r
                for r in (sample or {}).get("repeated", [])
                if r["role"] == role
                and r["better"] >= 3
                and 2 * r["better"] > len(r["matches"])
            ),
            None,
        )
        if not row:
            continue
        action = (
            "scored faster than teammates"
            if role == "batting"
            else "conceded fewer runs per ball than fellow bowlers"
        )
        yield {
            "topic": "repeat_finish",
            "team": row["team"],
            "record": row,
            "summary": f"First innings, overs 16-20: {row['name']} {action} in {row['better']}/{len(row['matches'])} qualifying games ({row['balls']} balls total).",
        }
