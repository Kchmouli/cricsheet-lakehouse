"""Append-only local tournament evidence. Never writes to the historical catalog."""

import argparse
import csv
import hashlib
import json
import os
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timezone
from html import escape
from itertools import combinations
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen


def utc(s):
    t = datetime.fromisoformat(s)
    if not t.tzinfo:
        raise ValueError("offset required")
    return t.astimezone(timezone.utc).isoformat()


def normalize(d):
    """Explicit provider crosswalks only. Unmapped external IDs fail closed."""
    aliases = d.get("aliases", {})

    def resolve(kind, value):
        if kind not in aliases:
            return value
        return aliases[kind][value]

    for kind, entries in aliases.items():
        if len(entries) != len(set(entries.values())):
            raise ValueError("ambiguous aliases")
    out = json.loads(json.dumps(d))
    out["provider"] = resolve("provider", d["provider"])
    for k in ("competition", "season"):
        out[k] = resolve(k, d[k])
    if "final_id" in out:
        out["final_id"] = resolve("match", out["final_id"])
    for row in out.get("table", []):
        row[0] = resolve("team", row[0])
    for m in out["matches"]:
        m["id"] = resolve("match", m["id"])
        m["teams"] = [resolve("team", t) for t in m["teams"]]
        if m.get("winner"):
            m["winner"] = resolve("team", m["winner"])
        if m.get("venue"):
            m["venue"] = resolve("venue", m["venue"])
        for i in m.get("innings", []):
            i["team"] = resolve("team", i["team"])
            for entry in i.get("selected", {}).values():
                if entry.get("id"):
                    entry["id"] = resolve("player", entry["id"])
            if "id" in i:
                i["id"] = resolve("innings", i["id"])
            for k in ("players", "bowling"):
                if k in i:
                    i[k] = {resolve("player", p): v for p, v in i[k].items()}
            if "deliveries" in i:
                i["deliveries"] = {
                    resolve("delivery", p): v for p, v in i["deliveries"].items()
                }
    return out


def validate_lines(m):
    """Check scorecard arithmetic before storing any part of a revision."""
    sides = defaultdict(set)
    for i, inn in enumerate(m["innings"]):
        players = inn.get("players", {})
        sides[i].update(players)
        if "players" in inn and (
            not 2 <= len(players) <= 11
            or type(inn["extras"]) is not int
            or len(players) < inn["wickets"] + 1
        ):
            raise ValueError("incomplete batting card")
        if "bowling" not in inn:
            continue
        attack = inn["bowling"]
        if (
            not isinstance(attack, dict)
            or not attack
            or any(
                not pid
                or not isinstance(v, list)
                or len(v) != 3
                or any(type(x) is not int or x < 0 for x in v)
                for pid, v in attack.items()
            )
        ):
            raise ValueError("invalid bowling figures")
        balls, runs, wickets = map(sum, zip(*attack.values()))
        uncharged = inn.get("uncharged")
        other = inn.get("other_wickets")
        if (
            type(uncharged) is not int
            or type(other) is not int
            or min(uncharged, other) < 0
            or uncharged > inn.get("extras", inn["runs"])
            or balls != inn["balls"]
            or runs + uncharged != inn["runs"]
            or wickets + other != inn["wickets"]
        ):
            raise ValueError("bowling totals")
        sides[1 - i].update(attack)
    if sides[0] & sides[1]:
        raise ValueError("player appears on both sides")


def standard_table(d):
    """Validate points and NRR only for a declared simple, equal-quota league."""
    policy = d["standard_table"]
    quota = policy["legal_balls"]
    if (
        type(quota) is not int
        or quota <= 0
        or policy["win_points"] <= 0
        or type(policy["win_points"]) is not int
    ):
        raise ValueError("invalid table policy")
    totals = defaultdict(Counter)
    max_bonus = policy.get("max_win_bonus", 0)
    if type(max_bonus) is not int or max_bonus < 0:
        raise ValueError("invalid bonus policy")
    for m in d["matches"]:
        if m["status"] == "scheduled":
            continue
        if not m["winner"] or m.get("method") != "standard" or not m.get("innings"):
            raise ValueError("simple points policy requires standard decisions")
        bonus = m.get("winner_bonus", None if max_bonus else 0)
        if (
            type(bonus) is not int
            or not 0 <= bonus <= max_bonus
            or (max_bonus and not m.get("card_source"))
        ):
            raise ValueError("missing or invalid sourced bonus")
        totals[m["winner"]].update(wins=1, points=policy["win_points"] + bonus)
        for n, i in enumerate(m["innings"]):
            balls = quota if i["wickets"] == 10 else i["balls"]
            if i["balls"] > quota or (n == 0 and balls != quota):
                raise ValueError("unexpected quota")
            totals[i["team"]].update(played=1, runs=i["runs"], balls=balls)
            totals[m["innings"][1 - n]["team"]].update(against=i["runs"], bowled=balls)
    table = [
        [
            team,
            s["played"],
            s["wins"],
            s["points"],
            6 * (s["runs"] / s["balls"] - s["against"] / s["bowled"]),
        ]
        for team, s in totals.items()
    ]
    head = Counter()
    if policy.get("head_to_head"):
        groups = defaultdict(set)
        for team, _, wins, points, _ in table:
            groups[points, wins].add(team)
        for group in groups.values():
            if len(group) < 2:
                continue
            games = [
                m
                for m in d["matches"]
                if m["status"] == "final" and set(m["teams"]) <= group
            ]
            played = Counter(t for m in games for t in m["teams"])
            if len({played[t] for t in group}) == 1:
                head.update(m["winner"] for m in games)
    return sorted(table, key=lambda r: (r[3], r[2], head[r[0]], r[4]), reverse=True)


def standings(d):
    if d.get("calculated_table"):
        return [[*r[:4], round(r[4], 3)] for r in standard_table(d)]
    return d.get("table", [])


def verify_standard_table(d):
    expected = standard_table(d)
    if not expected or len(expected) != len(d["table"]):
        raise ValueError("table coverage")
    for actual, wanted in zip(d["table"], expected):
        if actual[:4] != wanted[:4] or not abs(actual[4] - wanted[4]) <= 0.00051:
            raise ValueError("points or NRR mismatch")


def check_selected(m, i):
    for role, entry in i.get("selected", {}).items():
        if (
            not m.get("card_source")
            or not entry.get("label")
            or role not in ("bat", "bowl")
        ):
            raise ValueError("missing selected figure provenance")
        values = entry["figures"]
        if any(type(x) is not int or x < 0 for x in values):
            raise ValueError("invalid figures")
        if role == "bat":
            runs, balls = values
            if runs > i["runs"] or not balls:
                raise ValueError("invalid batting highlight")
        else:
            balls, runs, wickets = values
            if (
                not 0 < balls <= i["balls"]
                or runs > i["runs"]
                or wickets > i["wickets"]
            ):
                raise ValueError("invalid bowling highlight")


def check(d):
    stamp = utc(d["retrieved"])
    if utc(d.get("results_observed", d["retrieved"])) > stamp:
        raise ValueError("results observed after retrieval")
    if not d["matches"]:
        raise ValueError("empty snapshot")
    if not all(
        d[k]
        for k in (
            "provider",
            "source",
            "revision",
            "rights",
            "competition",
            "season",
            "gender",
            "format",
        )
    ):
        raise ValueError("missing provenance")
    if d["rights"] != "local-retention-confirmed":
        raise ValueError("local storage permission required")
    seen = set()
    ids = set()
    results = Counter()
    wins = Counter()
    for m in d["matches"]:
        teams = m["teams"]
        key = identity(m)
        if len(teams) != 2 or len(set(teams)) != 2 or key in seen or m["id"] in ids:
            raise ValueError("ambiguous match")
        seen.add(key)
        ids.add(m["id"])
        if m["status"] == "scheduled":
            if m.get("innings") or "winner" in m:
                raise ValueError("scheduled result")
            continue
        if (
            m["status"] != "final"
            or m["winner"] not in teams + [None]
            or key[0] > stamp[:10]
        ):
            raise ValueError("invalid final")
        if m.get("completed") and not key[0] <= utc(m["completed"]) <= stamp:
            raise ValueError("completion time")
        results.update(teams)
        wins[m["winner"]] += 1
        if "innings" in m:
            if len(m["innings"]) != 2 or {i["team"] for i in m["innings"]} != set(
                teams
            ):
                raise ValueError("partial innings")
            for i in m["innings"]:
                if (
                    any(
                        type(i[k]) is not int or i[k] < 0
                        for k in ("runs", "wickets", "balls")
                    )
                    or i["wickets"] > 10
                    or not i["balls"]
                ):
                    raise ValueError("invalid innings")
                if "players" in i:
                    if (
                        not i["players"]
                        or any(
                            not p or type(v) != int or v < 0
                            for p, v in i["players"].items()
                        )
                        or sum(i["players"].values()) + i["extras"] != i["runs"]
                        or i["extras"] < 0
                    ):
                        raise ValueError("player totals")
                check_selected(m, i)
            validate_lines(m)
            if m.get("method") == "standard" and m["winner"]:
                first, second = m["innings"]
                if (
                    first["runs"] != second["runs"]
                    and max(m["innings"], key=lambda i: i["runs"])["team"]
                    != m["winner"]
                ):
                    raise ValueError("winner contradicts standard innings")
    if d.get("finished") and any(m["status"] != "final" for m in d["matches"]):
        raise ValueError("unfinished season")
    if d.get("calculated_table"):
        if "table" in d:
            raise ValueError("do not mix observed and calculated standings")
        if not standard_table(d):
            raise ValueError("no completed matches")
    if "table" in d:
        rows = d["table"]
        if len({r[0] for r in rows}) != len(rows) or set(results) - {
            r[0] for r in rows
        }:
            raise ValueError("team mismatch")
        for team, p, w, pts, nrr in rows:
            if results[team] != p or wins[team] != w:
                raise ValueError("inconsistent standings")
        if d.get("two_point_league"):
            if (
                wins[None]
                or any(r[3] != 2 * r[2] for r in rows)
                or rows != sorted(rows, key=lambda r: (r[3], r[4]), reverse=True)
            ):
                raise ValueError("points or order")
        if d.get("standard_table"):
            verify_standard_table(d)
    return stamp


def identity(m):
    return date.fromisoformat(m["date"]).isoformat(), tuple(sorted(m["teams"]))


def ingest(db, d):
    with db:
        return append_snapshot(db, d)


def append_snapshot(db, d):
    stamp = check(normalize(d))
    body = json.dumps(d, sort_keys=True, ensure_ascii=False)
    sha = hashlib.sha256(body.encode()).hexdigest()
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    db.execute(
        "CREATE TABLE IF NOT EXISTS snapshots(provider,source,revision,stamp,sha,body,PRIMARY KEY(provider,source,revision))"
    )
    key = (d["provider"], d["source"], d["revision"])
    prev = db.execute(
        "SELECT sha FROM snapshots WHERE provider=? AND source=? AND revision=?",
        key,
    ).fetchone()
    if prev and prev[0] != sha:
        raise ValueError("revision collision")
    db.execute(
        "INSERT OR IGNORE INTO snapshots VALUES(?,?,?,?,?,?)",
        (*key, stamp, sha, body),
    )
    return sha


def import_inbox(db, folder):
    """Only complete JSON files are considered. Roll back the entire delivery on error."""
    files = sorted(folder.glob("*.json"))
    if not files:
        raise ValueError("no JSON files in inbox")
    with db:
        for path in files:
            try:
                append_snapshot(db, json.loads(path.read_text(encoding="utf-8-sig")))
            except (ValueError, TypeError, KeyError) as exc:
                raise ValueError(f"{path.name}: {exc}") from exc
    return len(files)


def snapshots(db, asof, provider_aliases=None):
    latest = {}
    observed = defaultdict(set)
    for p, s, b, digest in db.execute(
        "SELECT provider,source,body,sha FROM snapshots WHERE stamp<=? ORDER BY stamp,rowid",
        (utc(asof),),
    ):
        if hashlib.sha256(b.encode()).hexdigest() != digest:
            raise ValueError("snapshot digest mismatch")
        d = normalize(json.loads(b))
        p = (provider_aliases or {}).get(p, d["provider"])
        d["provider"] = p
        finals = {identity(m) for m in d["matches"] if m["status"] == "final"}
        if observed[p, s] - finals:
            d["missing_previous"] = len(observed[p, s] - finals)
        observed[p, s].update(finals)
        latest[p, s] = d
    return list(latest.values())


def compare(a, b):
    diff = []
    if a.get("venue") and b.get("venue") and a["venue"] != b["venue"]:
        diff.append("venue")
    if a["winner"] != b["winner"]:
        diff.append("winner")

    # Compare the adjustment class only. Cricsheet uses D/L for modern
    # rain-adjusted games too. Never infer or recompute a target from this.
    def adjustment(m):
        label = m.get("method")
        return "rain-adjusted" if label in ("D/L", "DLS", "D/L/S") else label

    if adjustment(a) and adjustment(b) and adjustment(a) != adjustment(b):
        diff.append("method")
    if not b.get("innings"):
        return diff
    for n, i in enumerate(a.get("innings", [])):
        if n < len(b["innings"]):
            for left, right in ((i, b["innings"][n]), (b["innings"][n], i)):
                for role, entry in left.get("selected", {}).items():
                    field = "players" if role == "bat" else "bowling"
                    pid = entry.get("id")
                    value = entry["figures"][0] if role == "bat" else entry["figures"]
                    if pid and field in right and right[field].get(pid) != value:
                        diff.append(f"{n + 1}.selected.{role}")
        for k in (
            "team",
            "runs",
            "wickets",
            "balls",
            "extras",
            "players",
            "bowling",
            "deliveries",
        ):
            if k in i and (
                len(b["innings"]) <= n
                or (k in b["innings"][n] and i[k] != b["innings"][n][k])
            ):
                diff.append(f"{n + 1}.{k}")
    return diff


def catalog(db, d, until):
    rows = db.execute(
        """SELECT m.match_id,m.date,m.team1,m.team2,m.winner,m.sha256 FROM matches m
    JOIN match_dates md USING(match_id) WHERE competition=? AND season=? AND gender=? AND format=? AND md.end_date<=?""",
        (*[d[k] for k in ("competition", "season", "gender", "format")], until),
    )
    out = defaultdict(list)
    for mid, day, a, b, w, sha in rows:
        m = dict(
            id=mid,
            date=day,
            teams=[a, b],
            winner=w,
            revision=sha,
            status="final",
            innings=[],
        )
        for num, team, runs, wk, balls in db.execute(
            "SELECT number,team,runs,wickets,legal_balls FROM innings WHERE match_id=? ORDER BY number",
            (mid,),
        ):
            figures = list(
                db.execute(
                    "SELECT player_id,team,runs,legal_balls,conceded,wickets,batted FROM figures WHERE match_id=? AND number=?",
                    (mid, num),
                )
            )
            players = {p: r for p, t, r, _, _, _, bat in figures if bat and t == team}
            bowling = {
                p: [lb, c, x]
                for p, t, _, lb, c, x, _ in figures
                if t != team and (lb or c or x)
            }
            m["innings"].append(
                dict(
                    team=team,
                    runs=runs,
                    wickets=wk,
                    balls=balls,
                    players=players,
                    extras=runs - sum(players.values()),
                    bowling=bowling,
                )
            )
        m["venue"] = db.execute(
            "SELECT venue FROM matches WHERE match_id=?", (mid,)
        ).fetchone()[0]
        out[identity(m)].append(m)
    return out


def reconcile(d, local, others=()):
    result = []
    for m in d["matches"]:
        k = identity(m)
        peers = [x for x in others if identity(x) == k and x["status"] == "final"]
        found = local.get(k, [])
        state = "scheduled" if m["status"] == "scheduled" else "provisional"
        issues = []
        if len(found) > 1 or (state == "scheduled" and (found or peers)):
            issues = ["ambiguous or outdated fixture"]
        elif state != "scheduled":
            for a, b in combinations([m, *peers, *found], 2):
                issues.extend(compare(a, b))
            issues = sorted(set(issues))
            if found:
                state = "Cricsheet"
        selected = found[0] if len(found) == 1 else m
        result.append(
            dict(
                match=selected,
                state="disputed" if issues else state,
                issues=issues,
                source_id=m["id"],
            )
        )
    return result


def eligible(rows, fresh):
    if not rows or not fresh or any(r["issues"] for r in rows):
        return []
    finals = [r for r in rows if r["state"] != "scheduled"]
    if not finals:
        return ["preview"]
    modes = ["results"]
    if all(r["match"].get("innings") for r in finals):
        modes.append("innings totals")
        if all(all(i.get("players") for i in r["match"]["innings"]) for r in finals):
            modes.append("batting shares")
        if all(all(i.get("bowling") for i in r["match"]["innings"]) for r in finals):
            modes.append("bowling figures")
    if all(r["state"] == "Cricsheet" and r["match"].get("raw_ok") for r in finals):
        modes.append("delivery research subject to existing checks")
    return modes


def cricketdata(mapping):
    if mapping.get("rights") != "local-retention-confirmed" or any(
        m.get("innings") for m in mapping["matches"]
    ):
        raise ValueError("requires licensed result-only mapping")
    # Only manually linked fixture IDs. Do not infer a winner from prose.
    query = urlencode(dict(apikey=os.environ["CRICKETDATA_KEY"], offset=0))
    try:
        with urlopen(
            "https://api.cricapi.com/v1/currentMatches?" + query, timeout=15
        ) as f:
            response = json.load(f)
    except Exception:
        raise ValueError("CricketData request failed") from None
    if response.get("status") != "success":
        raise ValueError("API unavailable")
    feed = {x["id"]: x for x in response["data"]}
    for m in mapping["matches"]:
        x = feed[m["id"]]
        if (
            set(x["teams"]) != set(m["teams"])
            or x.get("matchEnded") is not True
            or not x.get("matchWinner")
            or x["date"] != m["date"]
        ):
            raise ValueError("unverified result")
        m.update(status="final", winner=x["matchWinner"])
    mapping.update(
        provider="CricketData", retrieved=datetime.now(timezone.utc).isoformat()
    )
    return mapping


def holds(d, stamp, local, others):
    reasons = []
    age = datetime.fromisoformat(utc(stamp)) - datetime.fromisoformat(
        utc(d.get("results_observed", d["retrieved"]))
    )
    if not 0 <= age.total_seconds() <= 86400:
        reasons.append("source outside 24-hour window")
    if d.get("missing_previous"):
        reasons.append(f"{d['missing_previous']} previously reported finals absent")
    if any(
        m["status"] == "scheduled" and m["date"] < utc(stamp)[:10] for m in d["matches"]
    ):
        reasons.append("past fixture awaiting result")
    finals = {identity(m) for m in d["matches"] if m["status"] == "final"}
    missing = set(local) - finals
    for other in others:
        external = {identity(m) for m in other["matches"] if m["status"] == "final"}
        missing.update(external - finals)
        if (
            external == finals
            and standings(d)
            and standings(other)
            and standings(d) != standings(other)
        ):
            reasons.append(f"standings differ from {other['provider']}")
    if missing:
        reasons.append(f"{len(missing)} external finals absent from this snapshot")
    return reasons


def card_status(db, rows, names):
    from .player_names import resolve_name

    needed = {
        p
        for r in rows
        for i in r["match"].get("innings", [])
        for k in ("players", "bowling")
        for p in i.get(k, {})
    }
    needed.update(
        e["id"]
        for r in rows
        for i in r["match"].get("innings", [])
        for e in i.get("selected", {}).values()
        if e.get("id")
    )
    labels = {
        pid: resolve_name(raw, pid, names)
        for pid, raw in db.execute(
            "SELECT player_id,min(player) FROM lineups WHERE player_id IN (SELECT value FROM json_each(?)) GROUP BY player_id",
            (json.dumps(sorted(needed)),),
        )
    }
    for r in rows:
        innings = r["match"].get("innings", [])
        if r["state"] == "disputed" or len(innings) != 2:
            continue
        ids = {p for i in innings for k in ("players", "bowling") for p in i.get(k, {})}
        if not ids:
            continue
        if ids - labels.keys():
            r["issues"].append("unresolved player ID")
            r["state"] = "disputed"
            continue
        r["full_card"] = all(i.get("players") and i.get("bowling") for i in innings)
    return labels


def player_lines(inn, labels):
    for role, entry in inn.get("selected", {}).items():
        label = labels.get(entry.get("id"), entry["label"] + " (source name)")
        if role == "bat":
            runs, balls = entry["figures"]
            yield f"Selected batting · {label} {runs} off {balls}"
        else:
            balls, runs, wickets = entry["figures"]
            yield f"Selected bowling · {label} {wickets}/{runs} in {balls} legal balls"
    if inn.get("players"):
        yield (
            "Batting · "
            + ", ".join(
                f"{labels[p]} {runs}"
                for p, runs in sorted(inn["players"].items(), key=lambda x: -x[1])
            )
            + f" · extras {inn['extras']}"
        )
    if inn.get("bowling"):
        yield "Bowling · " + ", ".join(
            f"{labels[p]} {w}/{runs} ({balls} legal balls)"
            for p, (balls, runs, w) in sorted(
                inn["bowling"].items(), key=lambda x: (-x[1][2], x[1][1])
            )
        )


def player_summary(rows, labels):
    if not rows or not all(r.get("full_card") and not r["issues"] for r in rows):
        return
    runs = Counter()
    wickets = Counter()
    for r in rows:
        for i in r["match"]["innings"]:
            runs.update(i["players"])
            wickets.update({p: values[2] for p, values in i["bowling"].items()})
    for label, counts in (("Runs", runs), ("Bowler wickets", wickets)):
        cutoff = counts.most_common(5)[-1][1]
        yield (
            label
            + " across supplied games, including provisional figures · "
            + ", ".join(
                f"{labels[p]} {v}"
                for p, v in sorted(counts.items(), key=lambda x: (-x[1], x[0]))
                if v >= cutoff and v
            )
        )


def render(root, docs, asof):
    from .player_names import load_player_names

    names = load_player_names(root / "player-names.json")
    stamp = utc(asof)
    path = root / "strategic" / "datasets"

    def read(name):
        with (path / (name + ".csv")).open(encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    profiles = read("coverage_profiles")
    games = read("gold_team_match_outcome")
    html = [
        "<meta charset=utf-8><title>Tournament desk</title><style>body{font:16px system-ui;margin:4% auto;max-width:1050px;background:#f4f7f6;color:#123747}details{background:white;padding:14px;margin:8px}summary{cursor:pointer;font-weight:bold}meter{width:35%}small{color:#965120}</style><h1>Tournament desk</h1>",
        escape(stamp),
        " · Internal research only. Publication held. Historical catalog reflects current revisions.",
    ]

    def line(s):
        html.append("<p>" + escape(str(s)) + "</p>")

    db = sqlite3.connect(
        (root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True
    )
    for d in docs:
        comp = d["competition"]
        local = catalog(db, d, stamp[:10])
        derived = {}
        if local and d["format"] == "T20":
            derived = verify_balls(root, local, db)
        others = [
            other
            for other in docs
            if other is not d
            and all(
                d[k] == other[k] for k in ("competition", "season", "gender", "format")
            )
        ]
        peers = [x for other in others for x in other["matches"]]
        rows = reconcile(d, local, peers)
        labels = card_status(db, rows, names)
        finals = [r for r in rows if r["state"] != "scheduled"]
        missing = sum(identity(r["match"]) not in local for r in finals)
        reasons = holds(d, stamp, local, others)
        modes = eligible(rows, not reasons)
        table = standings(d)
        if any(r["match"].get("archive_issue") for r in finals):
            modes = [m for m in modes if not m.startswith("delivery")]
        mode = (
            "preview"
            if not finals
            else "review"
            if d.get("finished") and len(finals) == len(rows)
            else "active"
        )
        html.append("<h2>" + escape(f"{comp} · {d['season']} · {mode}") + "</h2>")
        line(
            f"{d['provider']} · {d['source']} · results observed {d.get('results_observed', d['retrieved'])} · standings "
            + (
                "calculated from match awards and innings totals"
                if d.get("calculated_table")
                else "snapshot"
                if table
                else "unknown"
            )
        )
        line(
            f"Latest reported final {max((r['match']['date'] for r in finals), default='unknown')} · latest local {max((k[0] for k in local), default='none')} · {missing} missing from Cricsheet"
        )
        line(
            f"{len(finals)} finals · {sum(bool(r['match'].get('innings')) for r in finals)} innings summaries · {sum(r['state'] == 'Cricsheet' for r in finals)} canonical cards and delivery sources · {sum(bool(r['issues']) for r in rows)} disputed"
        )
        line("Research · " + (", ".join(modes) or "HOLD stale or disputed"))
        line(
            f"Both batting and bowling cards · {sum(bool(r.get('full_card')) for r in finals)}/{len(finals)} completed games. Individual figures apply only to the listed innings."
        )
        partial = sum(
            bool(i.get("selected"))
            for r in finals
            if not r["issues"]
            for i in r["match"].get("innings", [])
        )
        if partial:
            line(
                f"Selected figures in {partial} innings. Expand matches below for individual performances. No player rankings from partial cards."
            )
        for reason in reasons:
            line(reason)
        line(
            f"Verified raw sources {sum(bool(r['match'].get('raw_ok')) for r in finals)} · revision {d['revision']} · {d['rights']}"
        )
        if d.get("standings_note"):
            line(d["standings_note"])
        if modes:
            for detail in player_summary(finals, labels):
                line(detail)
            if (
                mode == "active"
                and table
                and (d.get("two_point_league") or d.get("standard_table"))
            ):
                first, last = table[0], table[-1]
                line(
                    f"Research lead · {first[0]} lead on {first[3]} points, {last[0]} last on {last[3]}. Compare opponent scoring rates before inferring a batting advantage."
                )
            if mode == "review":
                decisive = [
                    r["match"] for r in finals if r["source_id"] == d.get("final_id")
                ]
                if decisive and decisive[0].get("winner"):
                    line(
                        f"Final winner · {decisive[0]['winner']} · compare group form against the final separately."
                    )
                if "innings totals" in modes:
                    best = max(
                        (i for r in finals for i in r["match"]["innings"]),
                        key=lambda i: i["runs"],
                    )
                    line(
                        f"Highest observed innings in supplied games · {best['team']} {best['runs']}/{best['wickets']}"
                    )
            for r in rows:
                if r["state"] != "scheduled":
                    continue
                a, b = r["match"]["teams"]
                games_h2h = db.execute(
                    """SELECT count(*),sum(winner=?),sum(winner=?) FROM matches JOIN match_dates USING(match_id) WHERE competition=? AND gender=? AND format=? AND end_date<? AND team1 IN (?,?) AND team2 IN (?,?)""",
                    (a, b, comp, d["gender"], d["format"], stamp[:10], a, b, a, b),
                ).fetchone()
                line(
                    f"Upcoming · {r['match']['date']} · {a} v {b} · {games_h2h[0]} archived meetings, wins {games_h2h[1] or 0}–{games_h2h[2] or 0}. Verify squads before naming players."
                )
            if "innings totals" in modes:
                html.append(comparison(d, finals, derived))
            if mode == "preview":
                for team in sorted({t for m in d["matches"] for t in m["teams"]}):
                    prior = [
                        p
                        for p in profiles
                        if p["competition"] == comp
                        and p["gender"] == d["gender"]
                        and p["format"] == d["format"]
                        and p["season"] != "__ALL__"
                        and p["last_match_date"] < stamp[:10]
                    ]
                    if prior:
                        last = max(prior, key=lambda p: p["last_match_date"])
                        record = db.execute(
                            "SELECT count(*),sum(winner=?) FROM matches WHERE competition=? AND season=? AND gender=? AND format=? AND ? IN (team1,team2) AND date<?",
                            (
                                team,
                                comp,
                                last["season"],
                                d["gender"],
                                d["format"],
                                team,
                                stamp[:10],
                            ),
                        ).fetchone()
                        line(
                            f"{team} · last recorded edition {last['season']} · {record[1] or 0} wins from {record[0]} · {last['coverage_status']}"
                        )
            for team, p, w, pts, nrr in table:
                html.append(
                    f"<div>{escape(team)} · {w}/{p} wins <meter value='{int(w)}' max='{max(1, int(p))}'></meter> {int(pts)} pts · NRR {float(nrr):+.3f}</div>"
                )
            for team in sorted({t for m in d["matches"] for t in m["teams"]}):
                recent = sorted(
                    (r["match"] for r in finals if team in r["match"]["teams"]),
                    key=lambda m: m["date"],
                )
                form = "".join(
                    "W" if m["winner"] == team else "L" if m["winner"] else "-"
                    for m in recent[-5:]
                )
                hist = [
                    g
                    for g in games
                    if g["competition"] == comp
                    and g["gender"] == d["gender"]
                    and g["canonical_format"] == d["format"]
                    and g["season"] == d.get("previous")
                    and g["team"] == team
                    and g["date"] < stamp[:10]
                ]
                line(
                    f"{team} · last five {form or '—'}"
                    + (
                        f" · previous season recorded wins {sum(g['won'] == '1' for g in hist)}/{len(hist)}"
                        if hist
                        else ""
                    )
                )
        for r in rows:
            m = r["match"]
            html.append(
                "<details><summary>"
                + escape(f"{m['date']} · {' v '.join(m['teams'])} · {r['state']}")
                + "</summary>"
            )
            line(
                f"Source {r['source_id']} · selected {m['id']} · winner {m.get('winner') or '—'} · discrepancies {r['issues'] or 'none detected'}"
            )
            if m.get("revision"):
                line(
                    f"Selected revision {m['revision']} · raw checked {bool(m.get('raw_ok'))}"
                )
            if m.get("card_source"):
                line("Scorecard · " + m["card_source"])
                if "winner_bonus" in m:
                    line(f"Winner bonus · {m['winner_bonus']}")
                if m.get("card_note"):
                    line(m["card_note"])
            for i in m.get("innings", []):
                line(
                    f"{i['team']} {i['runs']}/{i['wickets']} in {i['balls']} legal balls"
                )
                if not r["issues"]:
                    for detail in player_lines(i, labels):
                        line(detail)
            html.append("</details>")
    db.close()
    html.append(
        "<h2>Club archive · external fixture gaps unknown unless listed above</h2>"
    )
    for p in profiles:
        if (
            p["level"] == "club"
            and p["season"] == "__ALL__"
            and p["as_of_date"] <= stamp[:10]
        ):
            html.append(
                "<details><summary>"
                + escape(
                    f"{p['competition']} · {p['last_match_date']} · {p['coverage_status']}"
                )
                + "</summary>"
            )
            for x in profiles:
                if x["season"] != "__ALL__" and all(
                    x[k] == p[k]
                    for k in (
                        "competition",
                        "gender",
                        "format",
                        "level",
                        "balls_per_over",
                    )
                ):
                    line(
                        f"{x['season']} · {x['match_count']} matches · {x['last_match_date']} · {x['coverage_status']}"
                    )
            html.append("</details>")
    return "\n".join(html)


def derive(db, mid, doc, columns):
    """Reuse the strategic engine without mutating the persistent mart."""
    from .strategic_mart import _extract_match_rows

    cursor = db.execute(
        """SELECT m.*, md.end_date, mc.stage, mc.canonical_format,
        mc.toss_winner, mc.toss_decision, ct.method, ct.scheduled, ct.target_overs,
        ct.target_runs FROM matches m JOIN match_dates md USING(match_id)
        JOIN match_context mc USING(match_id) LEFT JOIN chase_targets ct USING(match_id)
        WHERE m.match_id=?""",
        (mid,),
    )
    row = cursor.fetchone()
    if not row:
        return {}
    meta = dict(zip((c[0] for c in cursor.description), row, strict=True))
    _, phases, _, _, _, stands, outcomes = _extract_match_rows(meta, doc)
    return {
        table: [dict(zip(columns[table], r, strict=True)) for r in values]
        for table, values in (
            ("gold_team_match_phase", phases),
            ("gold_batting_partnerships", stands),
            ("gold_team_match_outcome", outcomes),
        )
    }


def verify_balls(root, local, db):
    from zipfile import BadZipFile

    from .discover import sources
    from .strategic_mart import MART_SCHEMA

    with closing(sqlite3.connect(":memory:")) as empty:
        empty.executescript(MART_SCHEMA)
        columns = {
            table: [r[1] for r in empty.execute(f"PRAGMA table_info({table})")]
            for table in (
                "gold_team_match_phase",
                "gold_batting_partnerships",
                "gold_team_match_outcome",
            )
        }
    derived = defaultdict(list)

    index = {m["id"]: m for ms in local.values() for m in ms}
    for m in index.values():
        m["archive_issue"] = True
    try:
        archives = sorted(
            (root / "landing").glob("*/source.zip"), key=lambda p: -p.stat().st_size
        )
        for mid, doc in sources(
            {mid: m["revision"] for mid, m in index.items()}, archives
        ):
            m = index[mid]
            if len(doc["innings"]) != 2 or len(m["innings"]) != 2:
                continue
            for i, raw in zip(m["innings"], doc["innings"]):
                balls = {
                    f"{o['over']}.{j}": b
                    for o in raw["overs"]
                    for j, b in enumerate(o["deliveries"], 1)
                }
                if (
                    not balls
                    or raw["team"] != i["team"]
                    or sum(b["runs"]["total"] for b in balls.values()) != i["runs"]
                    or sum(
                        not ({"wides", "noballs"} & b.get("extras", {}).keys())
                        for b in balls.values()
                    )
                    != i["balls"]
                ):
                    break
                i["deliveries"] = {
                    k: [
                        doc["info"]["registry"]["people"][b["batter"]],
                        doc["info"]["registry"]["people"][b["bowler"]],
                        b["runs"]["total"],
                    ]
                    for k, b in balls.items()
                }
                if any(
                    p["from"] in (0, 0.1) and 3.6 <= p["to"] < 4
                    for p in raw.get("powerplays", [])
                ):
                    i["first_four"] = sum(
                        b["runs"]["total"]
                        for o in raw["overs"]
                        if o["over"] < 4
                        for b in o["deliveries"]
                    )
            else:
                data = derive(db, mid, doc, columns)
                outcomes = data.get("gold_team_match_outcome", [])
                if len(outcomes) != 2:
                    continue
                if all(x["is_standard"] for x in outcomes):
                    m["method"] = "standard"
                elif doc["info"]["outcome"].get("method"):
                    m["method"] = doc["info"]["outcome"]["method"]
                else:
                    m["method"] = "nonstandard"
                for table, values in data.items():
                    derived[table].extend(values)
                m["archive_issue"] = False
                m["raw_ok"] = True
    except (KeyError, ValueError, OSError, BadZipFile):
        pass
    return derived


def comparison(d, finals, derived):
    """Keep the all-results, standard totals and historical phase samples separate."""
    teams = sorted({t for r in finals for t in r["match"]["teams"]})
    stats = defaultdict(Counter)
    canonical = set()
    for r in finals:
        m = r["match"]
        if (
            m.get(
                "method",
                next(x for x in d["matches"] if x["id"] == r["source_id"]).get(
                    "method"
                ),
            )
            != "standard"
        ):
            continue
        if r["state"] == "Cricsheet" and m.get("raw_ok"):
            canonical.add(m["id"])
        for n, i in enumerate(m["innings"]):
            other = m["innings"][1 - n]
            for t in (i["team"], "League"):
                stats[t].update(
                    games=1,
                    r=i["runs"],
                    b=i["balls"],
                    w=i["wickets"],
                    against=other["runs"],
                    bowled=other["balls"],
                    chases=n,
                    chase_wins=int(n == 1 and m["winner"] == i["team"]),
                    defends=int(n == 0 and m["winner"] == i["team"]),
                )

    def table(title, headers, rows):
        return (
            "<h3>"
            + title
            + "</h3><div style='overflow:auto'><table cellpadding=6>"
            + "".join(
                "<tr>"
                + "".join("<td>" + escape(str(x)) + "</td>" for x in row)
                + "</tr>"
                for row in [headers] + rows
            )
            + "</table></div>"
        )

    def rate(a, b):
        return round(6 * a / b, 2) if b else "—"

    out = []
    for t in teams + ["League"]:
        s = stats[t]
        if s["games"]:
            out.append(
                [
                    t,
                    s["games"],
                    rate(s["r"], s["b"]),
                    rate(s["against"], s["bowled"]),
                    round(s["w"] / s["games"], 2),
                    f"{s['chase_wins']}/{s['chases']}",
                    f"{s['defends']}/{s['games'] - s['chases']}",
                ]
            )
    result = table(
        "Standard matches only · actual legal balls, not official NRR",
        [
            "Team",
            "Innings",
            "Scored/over",
            "Allowed/over",
            "Wickets lost/game",
            "Chases won",
            "Defences won",
        ],
        out,
    )
    if not canonical:
        return result
    games = derived["gold_team_match_outcome"]
    phases = [x for x in derived["gold_team_match_phase"] if x["match_id"] in canonical]
    stands = [
        x
        for x in derived["gold_batting_partnerships"]
        if x["match_id"] in canonical and x["stand"] == 1
    ]
    rows = []
    for t in teams + ["League"]:
        ts = [
            x
            for x in games
            if x["match_id"] in canonical and t in ("League", x["team"])
        ]
        if not ts:
            continue

        def total(k):
            return sum(int(x[k] or 0) for x in ts)

        def avg(values):
            return round(sum(values) / len(values), 1) if values else "—"

        bat = [x for x in phases if t in ("League", x["batting_team"])]
        balls = sum(int(x["legal_balls"]) for x in bat)
        boundaries = sum(int(x["fours"]) + int(x["sixes"]) for x in bat)
        pp = [
            (i, ms["innings"][1 - j])
            for r in finals
            for ms in [r["match"]]
            if ms["id"] in canonical
            for j, i in enumerate(ms["innings"])
            if t in ("League", i["team"])
        ]
        four = (
            " / ".join(str(avg([p[k]["first_four"] for p in pp])) for k in (0, 1))
            if pp and all("first_four" in x for p in pp for x in p)
            else "—"
        )
        row = [
            t,
            len(ts),
            avg([int(x["runs"]) for x in stands if t in ("League", x["team"])]),
            avg(
                [
                    float(x["top1_bat_share"])
                    for x in ts
                    if x["top1_bat_share"] is not None
                ]
            ),
            round(100 * boundaries / balls, 1) if balls else "—",
            four,
        ]
        for part in ("pp", "mid", "death"):
            row.append(
                " / ".join(
                    str(
                        rate(
                            total(f"{part}_{side}_runs"), total(f"{part}_{side}_balls")
                        )
                    )
                    for side in ("bat", "bowl")
                )
            )
        rows.append(row)
    return result + table(
        "Strategic subset · standard archived matches only · batting / bowling",
        [
            "Team",
            "Games",
            "Opening stand",
            "Top scorer %",
            "4s + 6s per 100 legal balls",
            "Initial PP runs (4 overs)",
            "1–6 RPO",
            "7–15 RPO",
            "16–20 RPO",
        ],
        rows,
    )


def expected_results(docs):
    """Send only unambiguous public results to the read-only source checker."""
    by_key = {}
    for d in docs:
        for m in d["matches"]:
            if (
                m["status"] != "final"
                or not m.get("winner")
                or not d["source"].startswith("https://")
            ):
                continue
            scope = {k: d[k] for k in ("competition", "gender", "format")}
            key = (*scope.values(), identity(m))
            if key in by_key and by_key[key]["expected_winner"] != m["winner"]:
                raise ValueError("conflicting winners for the same fixture")
            by_key[key] = dict(
                scope,
                level="club",
                date=m["date"],
                team=m["teams"][0],
                opponent=m["teams"][1],
                expected_winner=m["winner"],
                result_url=d["source"],
            )
    return list(by_key.values())


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=Path("data"))
    source = p.add_mutually_exclusive_group()
    source.add_argument("--import-file", type=Path)
    source.add_argument("--inbox", type=Path)
    p.add_argument("--cricketdata", action="store_true")
    p.add_argument("--as-of")
    p.add_argument("--probe", choices=("added-2", "added-30"))
    args = p.parse_args()
    if args.cricketdata and not args.import_file:
        p.error("--cricketdata needs --import-file")
    if args.as_of and (
        args.probe or args.cricketdata or args.inbox or args.import_file
    ):
        p.error("historical rendering cannot refresh or import evidence")
    folder = args.root / "tournaments"
    folder.mkdir(exist_ok=True)
    db = sqlite3.connect(folder / "evidence.sqlite")
    if args.inbox:
        import_inbox(db, args.inbox)
    if args.import_file:
        d = json.loads(args.import_file.read_text(encoding="utf-8-sig"))
        ingest(db, cricketdata(d) if args.cricketdata else d)
    stamp = args.as_of or datetime.now(timezone.utc).isoformat()
    aliases = folder / "provider-aliases.json"
    docs = snapshots(
        db,
        stamp,
        json.loads(aliases.read_text(encoding="utf8")) if aliases.exists() else {},
    )
    db.close()
    page = render(args.root, docs, stamp)
    name = "index" if not args.as_of else "replay-" + utc(stamp).replace(":", "-")
    temp = folder / (name + ".tmp")
    temp.write_text(page, encoding="utf8")
    temp.replace(folder / (name + ".html"))
    if args.probe:
        from . import freshness, operations

        fixtures = expected_results(docs)
        if not fixtures:
            p.error("no sourced results to check")
        report = freshness.assess(args.root, operations.now(), fixtures, args.probe)
        tmp = folder / "probe.tmp"
        tmp.write_text(json.dumps(report, indent=2), encoding="utf8")
        tmp.replace(folder / "probe.json")
        print(
            report["status"],
            report["fixtures_checked"],
            "checked,",
            len(report["unmatched"]),
            "missing,",
            report["probe_matches"],
            "feed records,",
            sum(map(len, report["changes"].values())),
            "changes",
        )
        if report["status"] == "HOLD":
            raise SystemExit(1)


if __name__ == "__main__":
    main()
