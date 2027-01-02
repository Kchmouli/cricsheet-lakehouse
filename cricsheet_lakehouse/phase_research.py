"""Evidence-gated league comparisons. Only completed league inputs enter these views."""

import sqlite3
from collections import defaultdict
from contextlib import closing
from itertools import combinations, pairwise
from statistics import mean

from .league_strategy import ratio
from .player_names import load_player_names, resolve_name


def players(dbfile, root, rows, comp):
    games = {(r["mid"], r["phase"], r["team"]): r for r in rows if r["league"]}
    names = load_player_names(root / "player-names.json")
    by = defaultdict(list)
    with closing(
        sqlite3.connect(dbfile.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        for p in db.execute(
            "SELECT * FROM gold_player_match_phase WHERE competition=? AND stage_group='group' ORDER BY date,match_id,innings,player_id",
            (comp,),
        ):
            for role in ("bat", "bowl"):
                key = (
                    p["match_id"],
                    p["phase"],
                    p["team" if role == "bat" else "opponent"],
                )
                if key not in games or not p["batted" if role == "bat" else "bowled"]:
                    continue
                g = games[key]
                by[key, role].append(
                    {
                        "id": p["player_id"],
                        "name": resolve_name(p["player"], p["player_id"], names),
                        "mid": g["mid"],
                        "position": p["batting_position"] if role == "bat" else None,
                        "balls": p[
                            "bat_balls" if role == "bat" else "bowl_legal_balls"
                        ],
                        "runs": p[role + "_runs"],
                        "wickets": p["bat_outs" if role == "bat" else "bowl_wickets"],
                        "dots": p[role + "_dots"],
                        "boundaries": p[role + "_fours"] + p[role + "_sixes"],
                    }
                )
    result = defaultdict(list)
    appearances = defaultdict(set)
    season_games = defaultdict(set)
    for g in games.values():
        season_games[g["team"], g["season"]].add(g["mid"])
        for pid in g.get("participants", []):
            appearances[g["team"], g["season"], pid].add(g["mid"])
    for key, g in games.items():
        for role in ("bat", "bowl"):
            records = by[key, role]
            for field, expected in (
                ("balls", g["batter_balls" if role == "bat" else "legal_balls"]),
                ("runs", g["batter_runs" if role == "bat" else "bowler_charged_runs"]),
                ("boundaries", g.get("boundaries", 0)),
                ("wickets", g.get("wickets" if role == "bat" else "bowler_wickets", 0)),
            ):
                if sum(p[field] for p in records) != expected:
                    raise ValueError(
                        (
                            "Player reconciliation",
                            key,
                            role,
                            field,
                            expected,
                            sum(p[field] for p in records),
                        )
                    )
            team = g["team" if role == "bat" else "opp"]
            for phase in (g["phase"], "overall"):
                result[team, phase, role, g["season"]].extend(records)
            for record in records:
                record["season_games"] = sorted(season_games[team, g["season"]])
                record["appearances"] = sorted(
                    appearances[team, g["season"], record["id"]]
                )
    return result


def excluded(items, pid, role, matched=False):
    """Batting uses non-wide balls. Bowling uses charged runs per legal over."""
    own = [p for p in items if p["id"] == pid]
    if not pid or not own:
        return None
    observed = {p["mid"] for p in own}
    roster = set(own[0].get("appearances", []))
    games = (
        (observed | roster)
        if matched
        else set(own[0].get("season_games", [])) or {p["mid"] for p in items}
    )
    chosen = [p for p in items if p["mid"] in games]
    warning = matched and not observed.issubset(roster)

    def stats(g):
        out = {
            k: sum(p[k] for p in g)
            for k in ("runs", "balls", "boundaries", "dots", "wickets")
        }
        n = out["balls"]
        out.update(
            rate=ratio(out["runs"], n, 100 if role == "bat" else 6),
            boundary_pct=ratio(out["boundaries"], n, 100),
            dot_pct=ratio(out["dots"], n, 100),
        )
        return out

    player = stats(own)
    rest = stats([p for p in chosen if p["id"] != pid])
    shares = {
        k: ratio(player[k], player[k] + rest[k]) for k in ("runs", "balls", "wickets")
    }
    valid = bool(player["balls"] and rest["balls"])
    return {
        "metric": "strike rate" if role == "bat" else "economy",
        "matches": sorted(games),
        "player": player,
        "rest": rest,
        "share": shares,
        "differences": {
            k: player[k] - rest[k] if valid else None
            for k in ("rate", "boundary_pct", "dot_pct")
        },
        "eligible": min(player["balls"], rest["balls"]) >= 30
        and len(observed) >= 3
        and not warning,
        "warning": "Incomplete lineup evidence"
        if warning
        else "No comparable exposure"
        if not valid
        else None,
    }


def summarize(items, role="bat"):
    groups = defaultdict(list)
    for p in items:
        groups[p["id"]].append(p)
    balls = sum(p["balls"] for p in items)
    runs = sum(p["runs"] for p in items)
    out = {}
    for pid, g in groups.items():
        r = {
            k: sum(p[k] for p in g)
            for k in ("runs", "balls", "dots", "boundaries", "wickets")
        }
        n = r["balls"]
        pos = {p["mid"]: p["position"] for p in g if p["position"]}
        matches = sorted({p["mid"] for p in g})
        r.update(
            name=g[-1]["name"],
            position=mean(pos.values()) if pos else None,
            matches=matches,
            rate=ratio(r["runs"], n, 6),
            team_rate=ratio(runs, balls, 6),
            share=ratio(n, balls),
            dot_pct=ratio(r["dots"], n, 100),
            boundary_pct=ratio(r["boundaries"], n, 100),
            eligible=bool(pid and n >= 30 and len(matches) >= 3),
        )
        r["comparisons"] = {
            scope: excluded(items, pid, role, scope == "matched")
            for scope in ("season", "matched")
        }
        out[pid] = r
    return out


def compare(before, after, role="bat"):
    a, b = summarize(before, role), summarize(after, role)
    out = []
    for pid in sorted(a.keys() | b.keys()):
        x, y = a.get(pid), b.get(pid)
        item = {
            "id": pid,
            "first": x,
            "last": y,
            "status": "returning" if x and y else "first only" if x else "last only",
        }
        if x and y and x["eligible"] and y["eligible"]:
            item.update(
                opportunity=(y["share"] - x["share"]) * (x["rate"] + y["rate"]) / 2,
                effectiveness=(y["rate"] - x["rate"]) * (x["share"] + y["share"]) / 2,
            )
        out.append(item)
    return out


def research(table, rows, index, comp, phases, through):
    """Rank only rows available through the requested edition. Preserve all alternatives."""
    seasons = list(dict.fromkeys(r["season"] for r in table))
    seasons = seasons[: seasons.index(through) + 1]
    current = [r for r in table if r["season"] == through]
    output = {}
    for team in sorted({r["team"] for r in current}):
        choices = []
        evidence = {}
        latest = {}

        def offer(
            kind, keys, strength, history=False, evidence=evidence, choices=choices
        ):
            if strength <= 0:
                return
            selected = [evidence[k] for k in keys]
            sample = min(
                s["sample"] if history else s["recent_sample"] for s in selected
            )
            if sample < 60:
                return
            reliability = min(1, sample / 150)
            score = round(strength * reliability, 4)
            choices.append(
                {
                    "kind": kind,
                    "phases": keys,
                    "score": score,
                    "sample": sample,
                    "historical": history,
                }
            )

        for phase in (*phases, "overall"):
            h = [
                x
                for x in table
                if x["team"] == team
                and x["phase"] == phase
                and x["season"] in seasons
                and x["Net"] is not None
            ]
            if not h or h[-1]["season"] != through:
                continue
            a, b = h[0], h[-1]
            peers = [x for x in current if x["phase"] == phase and x["Net"] is not None]
            if len(peers) < 3 or len(peers) != len({p["team"] for p in current}):
                continue
            latest[phase] = b
            bat = b["Bat"] - a["Bat"]
            defence = a["against"] - b["against"]
            diff = bat + defence

            def sample(r):
                return min(r["faced"], r["bowled"])

            def ids(s, team=team, phase=phase):
                return sorted(
                    {
                        r["mid"]
                        for r in rows
                        if r["league"]
                        and r["season"] == s
                        and team in (r["team"], r["opp"])
                        and (phase == "overall" or r["phase"] == phase)
                    }
                )

            matches = {s["season"]: ids(s["season"]) for s in h}
            evidence[phase] = {
                "history": h,
                "bat": bat,
                "defence": defence,
                "change": diff,
                "teams": len(peers),
                "matches": matches,
                "recent_sample": sample(b) if len(matches[through]) >= 4 else 0,
                "sample": min(
                    sample(x) if len(matches[x["season"]]) >= 4 else 0 for x in h
                ),
                "ties": {
                    k: sum(x["rank"][k] == b["rank"][k] for x in peers)
                    for k in ("Bat", "Net")
                },
                "players": {
                    role: compare(
                        index.get((team, phase, role, a["season"]), []),
                        index.get((team, phase, role, through), []),
                        role,
                    )
                    for role in ("bat", "bowl")
                },
            }
            if (
                b["rank"]["Bat"] == 1
                and b["Net"] <= -0.25
                and b["Bat"] - mean(p["Bat"] for p in peers) >= 0.35
            ):
                offer("offset", [phase], 4 + abs(b["Net"]))
            if len(h) < 2 or abs(diff) < 0.6:
                continue
            magnitude = min(4, abs(diff))
            offer("change", [phase], magnitude, True)
            if a["Net"] * b["Net"] < 0 and min(abs(a["Net"]), abs(b["Net"])) >= 0.25:
                offer("reversal", [phase], 1.6 + magnitude, True)
            if min(abs(bat), abs(defence)) <= 0.15 * abs(diff) and abs(diff) >= 1:
                offer("concentration", [phase], 2.6 + magnitude, True)
            if min(bat, defence) > 0.5 and a["Net"] < 0 < b["Net"]:
                offer("joint", [phase], 2 + magnitude, True)
            if (b["Win %"] - a["Win %"]) * diff < 0 and abs(
                b["Win %"] - a["Win %"]
            ) >= 12:
                offer("conflict", [phase], 2 + magnitude, True)
            if len(h) == len(seasons) >= 3 and all(
                (y["Net"] - x["Net"]) * diff > 0 for x, y in pairwise(h)
            ):
                offer("sustained", [phase], 1.8 + magnitude, True)
        if all(k in latest for k in phases):
            for left, right in combinations(phases, 2):
                hi, lo = sorted((left, right), key=lambda k: -latest[k]["Net"])
                u, v = latest[hi], latest[lo]
                high, low = u["rank"]["Net"], v["rank"]["Net"]
                size = evidence[lo]["teams"]
                spread = u["Net"] - v["Net"]
                if spread < 0.75 or low - high < (size - 1) * 0.5:
                    continue
                offer("spread", [hi, lo], spread + 0.75)
                if (
                    high == 1
                    and low + evidence[lo]["ties"]["Net"] - 1 == size
                    and u["Net"] > 0.25
                    and v["Net"] < -0.25
                ):
                    offer("extremes", [hi, lo], 3.5 + spread)
                if (
                    (left, right) == (phases[0], phases[-1])
                    and u["Net"] > 0.25
                    and v["Net"] < -0.25
                ):
                    offer("start_finish", [left, right], 2 + spread)
            ranks = [latest[k]["rank"]["Net"] for k in phases]
            if (
                max(latest[k]["Net"] for k in phases) < -0.25
                and max(ranks) - min(ranks) <= 1
            ):
                offer(
                    "consistent",
                    list(phases),
                    3 - mean(latest[k]["Net"] for k in phases),
                )
            if min(latest[k]["Net"] for k in phases) > 0.25:
                if max(ranks) - min(ranks) <= 1:
                    offer(
                        "consistent",
                        list(phases),
                        3 + mean(latest[k]["Net"] for k in phases),
                    )
                if (
                    "overall" in latest
                    and latest["overall"]["rank"]["Net"] == 1
                    and min(ranks) > 1
                ):
                    offer("overall", [*phases, "overall"], 5 + latest["overall"]["Net"])
        output[team] = {
            "warnings": [
                "Phase records describe participation only. Missing appearances may reflect incomplete phases."
            ]
            + (["Player data unavailable"] if not index else []),
            "competition": comp,
            "stage": "league",
            "season": through,
            "evidence": evidence,
            "choices": sorted(choices, key=lambda x: -x["score"]),
        }
    return output
