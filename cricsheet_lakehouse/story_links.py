"""Evidence joins for daily research, separate from published-draft replay."""

import json
from collections import Counter, defaultdict
from datetime import date
from itertools import pairwise
from zipfile import BadZipFile

from .discover import sources
from .player_names import resolve_name
from .record_research import (
    batting_detail,
    bowling_detail,
    phase_batters,
    rows,
    spell_minimum,
    standard,
)
from .storycraft import fingerprint


def days(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def earlier_spells(db, card, names):
    ev = card["evidence"][0]
    scope = card["history"].get("competition" if ev["level"] == "club" else "format")
    if not scope:
        return
    limit = spell_minimum(ev["format"])
    if not limit:
        return
    better = []
    for total, dt, mid in scope["higher_ids"]:
        pair = []
        for n in (1, 2):
            f = next(
                rows(
                    db,
                    """SELECT player,player_id,team,conceded,legal_balls,wickets
                    FROM figures WHERE match_id=? AND number=? AND legal_balls>=?
                    ORDER BY conceded,wickets DESC,player_id LIMIT 1""",
                    (mid, n, limit),
                ),
                None,
            )
            if f:
                pair.append(
                    {
                        **dict(f),
                        "player": resolve_name(f["player"], f["player_id"], names),
                    }
                )
        if len(pair) == 2 and sum(p["conceded"] for p in pair) == total:
            better.append({"match_id": mid, "date": dt, "spells": pair, "runs": total})
    ev["lower_pairs"] = better
    if ev["combined_boundaries"] == 0:
        card["headline"] = (
            f"{ev['combined_legal_balls']} legal balls. {ev['combined_dots']} dots. No boundaries."
        )
        a, b = ev["spells"]
        card["summary"] = (
            f"{a['player']} and {b['player']} bowled for opposite teams. Together they conceded {ev['combined_conceded']} runs at {ev['combined_economy']:.2f} an over. The other bowlers went at {ev['other_bowlers_economy']:.2f}."
        )


def peer_patterns(db, history, c, names):
    ev = c["evidence"][0]
    n = ev["centuries_count"]
    # Enumerate the entire qualifying set. Never infer frequencies from the top-five display.
    peers = [
        p for p, v, _ in history.match_centuries if p["end_date"] < c["date"] and v >= n
    ]
    if len(peers) < 3:
        return
    groups = defaultdict(lambda: defaultdict(set))
    appearances = defaultdict(list)
    for m in peers:
        mid = m["match_id"]
        for k in ("team1", "team2"):
            groups["teams"][m[k]].add(mid)
        for k in ("competition", "venue_key", "result", "winner"):
            if m[k]:
                groups[k][m[k]].add(mid)
        for f in rows(
            db,
            """SELECT f.player_id,f.player,f.runs,f.outs,f.team,f.opponent FROM figures f
            JOIN innings i USING(match_id,number) WHERE f.match_id=? AND f.batted AND NOT i.forfeited AND f.runs>=100""",
            (mid,),
        ):
            groups["players"][f["player_id"]].add(mid)
            groups["opponents"][f["opponent"]].add(mid)
            appearances[f["player_id"]].append(
                {**dict(f), "match_id": mid, "date": m["date"]}
            )
    for mid, a, b in rows(
        db,
        """SELECT p.match_id,a.player_id,b.player_id FROM partnerships p
        JOIN figures a ON a.match_id=p.match_id AND a.number=p.number AND a.player=p.first_batter
        JOIN figures b ON b.match_id=p.match_id AND b.number=p.number AND b.player=p.second_batter
        WHERE p.match_id IN (SELECT value FROM json_each(?)) AND p.runs>=100""",
        (json.dumps([m["match_id"] for m in peers]),),
    ):
        groups["century_stands"]["+".join(sorted((a, b)))].add(mid)
    highlights = {}
    for k, values in groups.items():
        highlights[k] = {
            v: sorted(ids)
            for v, ids in values.items()
            if len(ids) >= 3 and len(ids) * 2 >= len(peers)
        }
    ev["peer_scan"] = {
        "criteria": f"All earlier matches with at least {n} centuries. Three appearances and at least half the matches.",
        "exploratory": True,
        "matches": [p["match_id"] for p in peers],
        "tested": sum(map(len, groups.values())),
        "recurrences": highlights,
        "adjacent_within_week": [
            [a["match_id"], b["match_id"]]
            for a, b in pairwise(peers)
            if 0 <= days(a["date"], b["date"]) <= 7
        ],
    }
    ev["recurring_centurions"] = [
        {
            "player": resolve_name(appearances[pid][0]["player"], pid, names),
            "games": len(mids),
            "sample": len(peers),
            "scores": appearances[pid],
        }
        for pid, mids in highlights["players"].items()
    ]


def scoring_contrasts(m, doc):
    """Check both complete innings on a level target. These are leads, not causal claims."""
    if not standard(m) or len(doc["innings"]) != 2:
        return []
    summaries = []
    for inn, total in zip(doc["innings"], (m["first_runs"], m["second_runs"])):
        if inn.get("super_over") or not total:
            return []
        fours = sixes = at_six = legal = outs = 0
        runs = sum(inn.get("penalty_runs", {}).values())
        for o in inn["overs"]:
            for ball in o["deliveries"]:
                r = ball["runs"]
                runs += r["total"]
                if not r.get("non_boundary"):
                    fours += r["batter"] == 4
                    sixes += r["batter"] == 6
                if o["over"] < 6:
                    at_six += r["total"]
                    ex = ball.get("extras", {})
                    legal += not ("wides" in ex or "noballs" in ex)
                    outs += sum(
                        w["kind"]
                        not in {"retired hurt", "retired not out", "absent hurt"}
                        for w in ball.get("wickets", [])
                    )
        if runs != total:
            return []
        summaries.append(
            (
                inn["team"],
                total,
                fours + sixes,
                sixes,
                100 * (fours * 4 + sixes * 6) / total,
                at_six,
                legal,
                outs,
            )
        )
    win, loss = sorted(summaries, key=lambda v: -v[1])
    if win[0] != m["winner"]:
        return []
    leads = []
    for i, metric in ((2, "boundaries"), (3, "sixes")):
        if loss[i] > win[i]:
            leads.append(
                f"{loss[0]} hit more {metric} ({loss[i]} to {win[i]}) but finished with fewer runs ({loss[1]} to {win[1]})."
            )
    if round(loss[4], 1) > round(win[4], 1):
        leads.append(
            f"{win[0]} won with a lower share of runs from boundaries ({win[4]:.1f}% against {loss[4]:.1f}%)."
        )
    if win[6] == loss[6] == 36 and not any(
        i.get("penalty_runs") for i in doc["innings"]
    ):
        if win[5] < loss[5]:
            leads.append(
                f"{loss[0]} outscored {win[0]} {loss[5]} to {win[5]} in the first six overs but lost."
            )
        if win[7] >= 3:
            leads.append(
                f"{win[0]} recovered from {win[5]}/{win[7]} after six overs to win."
            )
    return leads


def contrasts(db, m, doc, base, names):
    """Use total charged runs for the share, individual bat runs for the duel."""
    for f in rows(
        db,
        """SELECT d.*,b.conceded,b.wickets,b.team,a.player,a.team batting_team
        FROM duels d JOIN figures b ON b.match_id=d.match_id AND b.number=d.number AND b.player_id=d.bowler_id
        JOIN figures a ON a.match_id=d.match_id AND a.number=d.number AND a.player_id=d.batter_id
        WHERE d.match_id=? AND b.wickets>=4 AND d.balls>=10 AND d.runs>=30
        AND d.runs*2>=b.conceded AND d.runs<=b.conceded ORDER BY d.runs DESC,d.batter_id""",
        (m["match_id"],),
    ):
        inn = doc["innings"][f["number"] - 1]
        spell = bowling_detail(inn, f["bowler"])
        duel = [
            b
            for o in inn["overs"]
            for b in o["deliveries"]
            if b["bowler"] == f["bowler"] and b["batter"] == f["player"]
        ]
        if (
            inn.get("super_over")
            or (spell["wickets"], spell["charged_runs"])
            != (f["wickets"], f["conceded"])
            or sum(b["runs"]["batter"] for b in duel) != f["runs"]
            or sum("wides" not in b.get("extras", {}) for b in duel) != f["balls"]
        ):
            continue
        bowler = resolve_name(f["bowler"], f["bowler_id"], names)
        bat = resolve_name(f["player"], f["batter_id"], names)
        share = round(100 * f["runs"] / f["conceded"], 1)
        yield linked(
            base,
            [m],
            "haul_contrast",
            f["batter_id"],
            f["batting_team"],
            f"{bowler} took {f['wickets']} wickets. {bat} scored {f['runs']} off {f['balls']} against {bowler}.",
            f"One batter scored {share:g}% of the {f['conceded']} runs charged to {bowler}.",
            f"All other charges, including wides and no-ball extras, totalled {f['conceded'] - f['runs']} runs.",
            {"duel": dict(f), "spell": spell, "share": share},
            "Split the bowler’s runs into this batter and all other charges.",
        )


def linked(base, games, topic, pid, team, title, text, why, detail, visual):
    games = sorted(games, key=lambda m: (m["date"], m["match_id"]))
    ids = [m["match_id"] for m in games]
    return {
        "kind": "linked",
        "category": "Connected research",
        "topic": topic,
        "subject": f"{topic}:{pid}:{ids[0]}:{ids[-1]}",
        "rank": 1,
        "team": team,
        "player_id": pid,
        "matches": ids,
        "source_revisions": {m["match_id"]: m["sha256"] for m in games},
        "gender": base["gender"],
        "format": base["format"],
        "competition": base["competition"],
        "first": games[0]["date"],
        "date": games[-1]["date"],
        "fixture_link": base["fixture_link"],
        "competition_link": False,
        "matchup": base.get("matchup"),
        "headline": title,
        "summary": text,
        "angle": why,
        "research_only": True,
        "strength": 3,
        "visual": visual,
        "evidence": [detail],
    }


def losing_centuries(history, bases, names):
    competitions = {
        c["competition"] for c in bases.values() if c["topic"] == "losing_score"
    }
    if not competitions:
        return
    totals = Counter()
    grouped = defaultdict(list)
    players = {}
    matches = defaultdict(set)
    for m, i, f, _, _ in history.batting:
        comp = m["competition"]
        if (
            comp not in competitions
            or m["result"] != "win"
            or m["winner"] != i["opponent"]
            or not m["season"]
        ):
            continue
        pid = f["player_id"]
        players[pid] = f["player"]
        matches[comp].add(m["match_id"])
        key = (comp, m["season"], pid)
        totals[key] += f["runs"]
        if f["runs"] >= 100:
            grouped[key].append((m, i, f))
    for (comp, season, pid), seq in grouped.items():
        if len(seq) < 2 or len({x[0]["match_id"] for x in seq}) != len(seq):
            continue
        base = next(
            (
                bases[(m["match_id"], pid)]
                for m, _, _ in reversed(seq)
                if (m["match_id"], pid) in bases
            ),
            None,
        )
        if not base:
            continue
        name = resolve_name(players[pid], pid, names)
        seasons = {k: v for k, v in grouped.items() if k[0] == comp and len(v) >= 2}
        intervals = [
            (days(a[0]["date"], b[0]["date"]), a[0]["match_id"], b[0]["match_id"])
            for v in seasons.values()
            for a, b in pairwise(v)
        ]
        scores = [
            {
                "match_id": m["match_id"],
                "date": m["date"],
                "team": i["team"],
                "opponent": i["opponent"],
                "player": f["player"],
                "number": i["number"],
                "runs": f["runs"],
                "balls": f["balls"],
                "not_out": not f["outs"],
            }
            for m, i, f in seq
        ]
        runs = sum(s["runs"] for s in scores)
        balls = sum(s["balls"] for s in scores)
        span = days(scores[0]["date"], scores[-1]["date"])
        unbeaten = all(s["not_out"] for s in scores)
        leaders = sorted(
            ((v, p, s) for (co, s, p), v in totals.items() if co == comp), reverse=True
        )
        evidence = {
            "season": season,
            "scores": scores,
            "runs": runs,
            "balls": balls,
            "strike_rate": round(100 * runs / balls, 2) if balls else None,
            "days": span,
            "unbeaten": unbeaten,
            "coverage": "Recorded matches in this competition and format through the research cutoff",
            "matches_in_scope": sorted(matches[comp]),
            "player_seasons": len(leaders),
            "multiple_players": len({k[2] for k in seasons}),
            "multiple_unbeaten": len(
                {
                    k[2]
                    for k, v in seasons.items()
                    if sum(not f["outs"] for _, _, f in v) >= 2
                }
            ),
            "shortest": min(intervals),
            "season_runs": totals[comp, season, pid],
            "leaders": [
                {"player": resolve_name(players[p], p, names), "season": s, "runs": v}
                for v, p, s in leaders[:5]
            ],
        }
        title = (
            f"{runs} runs. Twice unbeaten. Two defeats."
            if unbeaten and len(scores) == 2
            else f"{name} made {len(scores)} centuries in defeat in one season"
        )
        yield linked(
            base,
            [m for m, _, _ in seq],
            "losing_centuries",
            pid,
            base["team"],
            title,
            f"{name} scored {runs} from {balls} balls in {len(scores)} losing centuries across {span} days in the {season} {comp}.",
            f"Across {len(leaders):,} recorded player-seasons with a batting innings in defeat, {evidence['multiple_players']} {'player' if evidence['multiple_players'] == 1 else 'players'} made multiple centuries in losses in a season.",
            evidence,
            "Compare the scorecards side by side and show the interval.",
        )


def series_stories(db, history, bases, names):
    target = {
        (c["competition"], c["evidence"][0]["season"])
        for c in bases.values()
        if " tour of " in c["competition"].lower() and c.get("matchup")
    }
    if not target:
        return
    series = defaultdict(list)
    for m in history.matches:
        if m["season"] and " tour of " in (m["competition"] or "").lower():
            series[m["competition"], m["season"]].append(m)
    series = {
        k: v
        for k, v in series.items()
        if len({s for m in v for s in (m["team1"], m["team2"])}) == 2
    }
    targets = target & series.keys()
    if not targets:
        return
    pairs = defaultdict(list)
    by_id = {m["match_id"]: k for k, ms in series.items() for m in ms}
    for r in rows(
        db,
        """SELECT p.match_id,p.number,p.runs,p.legal_balls,i.team,
        a.player_id,a.player,b.player_id,b.player FROM partnerships p
        JOIN innings i USING(match_id,number)
        JOIN figures a ON a.match_id=p.match_id AND a.number=p.number AND a.player=p.first_batter AND a.batted
        JOIN figures b ON b.match_id=p.match_id AND b.number=p.number AND b.player=p.second_batter AND b.batted
        WHERE NOT i.forfeited AND p.match_id IN (SELECT value FROM json_each(?)) ORDER BY p.match_id,p.number,p.stand""",
        (json.dumps(list(by_id)),),
    ):
        mid, _n, value, balls, team, aid, a, bid, b = r
        pair = tuple(sorted((aid, bid)))
        pairs[by_id[mid], pair].append(
            {
                "match_id": mid,
                "runs": value,
                "balls": balls,
                "team": team,
                "names": [resolve_name(a, aid, names), resolve_name(b, bid, names)],
            }
        )
    totals = [sum(p["runs"] for p in stands) for stands in pairs.values()]
    for key in sorted(targets):
        ms = series[key]
        ids = {m["match_id"] for m in ms}
        base = next(
            c for (mid, _), c in bases.items() if mid in ids and c.get("matchup")
        )
        for (k, pair), stands in pairs.items():
            if k != key:
                continue
            big = [p for p in stands if p["runs"] >= 100]
            if len({p["match_id"] for p in big}) < 2:
                continue
            total = sum(p["runs"] for p in stands)
            who = " and ".join(big[0]["names"])
            yield linked(
                base,
                ms,
                "repeat_stands",
                "+".join(pair),
                big[0]["team"],
                f"{who} shared {len(big)} century stands in one series",
                f"Those stands brought {sum(p['runs'] for p in big)} runs from {sum(p['balls'] for p in big)} legal balls.",
                f"All their stands totalled {total} across {len(ms)} recorded series matches.",
                {
                    "stands": stands,
                    "series_total": total,
                    "series_rank": 1 + sum(v > total for v in totals),
                    "ties": totals.count(total) - 1,
                    "denominator": len(totals),
                    "scope": "All recorded bilateral tour pair totals in this format through the research cutoff, including this series. Series lengths vary.",
                },
                "Compare the century stands with their total across the recorded series.",
            )
        for pid in sorted({p for mid, p in bases if mid in ids}):
            seq = [
                (m, i, f)
                for m, i, f, _, _ in history.by_player[pid]
                if m["match_id"] in ids
            ]
            hits = [
                (m, i, f)
                for m, i, f in seq
                if f["runs"] >= 50 and f["runs"] * 2 >= i["runs"]
            ]
            if len(hits) < 2:
                continue
            name = resolve_name(seq[-1][2]["player"], pid, names)
            side = seq[-1][1]["team"]
            team_total = sum(
                (m["first_runs"] if m["first_team"] == side else m["second_runs"]) or 0
                for m in ms
            )
            scores = [
                {
                    "match_id": m["match_id"],
                    "date": m["date"],
                    "runs": f["runs"],
                    "balls": f["balls"],
                    "total": i["runs"],
                    "share": round(100 * f["runs"] / i["runs"], 1)
                    if i["runs"]
                    else None,
                }
                for m, i, f in seq
            ]
            runs = sum(f["runs"] for _, _, f in hits)
            balls = sum(f["balls"] for _, _, f in hits)
            total = sum(i["runs"] for _, i, _ in hits)
            span = days(hits[0][0]["date"], hits[-1][0]["date"])
            yield linked(
                base,
                ms,
                "repeat_share",
                pid,
                side,
                f"{name} supplied at least half of {side}’s runs {len(hits)} times in {span} days",
                f"Those innings yielded {runs} off {balls}, or {100 * runs / total:.1f}% of {total} team runs.",
                f"Across all {len(ms)} recorded games in the series, {name} made {sum(x['runs'] for x in scores)} of {team_total} team runs.",
                {
                    "scores": scores,
                    "total": team_total,
                    "combined_sr": round(100 * runs / balls, 2) if balls else None,
                    "qualification": "Score at least 50 and supply half the team total. All recorded series games included in context.",
                },
                "Highlight qualifying innings in a chart of the whole series.",
            )


def connect(db, history, batch, docs, names, archives):
    matches = {m["match_id"]: m for m in history.matches}
    bases = {}
    games = {}
    linked_cards = []
    checks = {}
    for c in batch:
        mid = c["subject"]
        c["previous_key"] = fingerprint(c)
        games[mid] = c
        ev = c["evidence"][0]
        if mid not in checks:
            checks[mid] = scoring_contrasts(matches[mid], docs[mid])
        if checks[mid]:
            ev["scoring_contrasts"] = checks[mid]
        if c["topic"] == "multi_century":
            peer_patterns(db, history, c, names)
        elif c["topic"] == "opposing_spells":
            earlier_spells(db, c, names)
        elif c["topic"] in ("individual_score", "losing_score"):
            bases[mid, c["player_id"]] = c
            m = matches[mid]
            if (
                c["is_record"]
                and standard(m)
                and m["scheduled"] == 20
                and ev["innings"] == 1
            ):
                inn = docs[mid]["innings"][0]
                bat = next(
                    (
                        x
                        for x in phase_batters(inn, 16, 20)
                        if docs[mid]["info"]["registry"]["people"].get(x["player"])
                        == c["player_id"]
                    ),
                    None,
                )
                last = next(
                    (v for p, _, v in history.finishes if p["match_id"] == mid), None
                )
                if bat and last:
                    ev["closing_burst"] = {**bat, "total": last}
                    c["summary"] = (
                        f"{ev['sixes']} sixes and {ev['fours']} fours. {bat['runs']} off {bat['balls']} came in the final five overs as {c['team']} added {last}."
                    )
    for mid, base in games.items():
        linked_cards.extend(contrasts(db, matches[mid], docs[mid], base, names))
    if history.matches[0]["canonical_format"] in ("T20", "IT20", "ODI", "ODM"):
        if history.matches[0]["level"] == "club":
            linked_cards.extend(losing_centuries(history, bases, names))
        else:
            linked_cards.extend(series_stories(db, history, bases, names))
    missing = {
        mid: sha
        for c in linked_cards
        for mid, sha in c["source_revisions"].items()
        if mid not in docs
    }
    if missing:
        try:
            for mid, doc in sources(missing, archives):
                docs[mid] = doc
        except (ValueError, BadZipFile, OSError):
            pass
    for c in linked_cards:
        if not set(c["matches"]) <= docs.keys():
            continue
        if c["topic"] == "losing_centuries":

            def verified(s):
                doc = docs[s["match_id"]]
                inn = doc["innings"][s["number"] - 1]
                detail = batting_detail(inn, s["player"])
                out = any(
                    w["player_out"] == s["player"]
                    and w["kind"]
                    not in {"retired hurt", "retired not out", "absent hurt"}
                    for o in inn["overs"]
                    for ball in o["deliveries"]
                    for w in ball.get("wickets", [])
                )
                return (
                    not inn.get("super_over")
                    and out != s["not_out"]
                    and (s["runs"], s["balls"]) == (detail["runs"], detail["balls"])
                    and doc["info"]["outcome"].get("winner") == s["opponent"]
                )

            if not all(verified(s) for s in c["evidence"][0]["scores"]):
                continue
        yield c
