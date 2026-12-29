"""Transactional multi-competition read model from Silver-pinned source archives."""

import argparse
import hashlib
import json
import sqlite3
from bisect import bisect_right
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

from .acceptance import manifest
from .benchmarks import CREDIT
from .eligibility import canonical_format, canonical_venue
from .incremental import current
from .wickets import NOT_OUT

BAND_STARTS = (1, 6, 11, 21, 31)

SUB_PHASES = {
    "T20": (("powerplay", 1, 6), ("post_powerplay", 7, 9), ("middle_late", 10, 15), ("death", 16, 20)),
    "IT20": (("powerplay", 1, 6), ("post_powerplay", 7, 9), ("middle_late", 10, 15), ("death", 16, 20)),
    "ODI": (("powerplay", 1, 10), ("post_powerplay", 11, 20), ("middle_late", 21, 40), ("death", 41, 50)),
    "ODM": (("powerplay", 1, 10), ("post_powerplay", 11, 20), ("middle_late", 21, 40), ("death", 41, 50)),
    "Test": (("new_ball_1", 1, 20), ("session_2", 21, 50), ("old_ball", 51, 80), ("new_ball_2", 81, 100)),
    "MDM": (("new_ball_1", 1, 20), ("session_2", 21, 50), ("old_ball", 51, 80), ("new_ball_2", 81, 100)),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS checkpoint(version INTEGER, base TEXT, history TEXT);
CREATE TABLE IF NOT EXISTS matches(
 match_id TEXT PRIMARY KEY, date TEXT, year INTEGER, season TEXT, competition TEXT,
 level TEXT, format TEXT, gender TEXT, balls_per_over INTEGER, venue TEXT,
 team1 TEXT, team2 TEXT, winner TEXT, result TEXT, sha256 TEXT);
CREATE TABLE IF NOT EXISTS match_dates(
 match_id TEXT PRIMARY KEY REFERENCES matches ON DELETE CASCADE, end_date TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chase_targets(
 match_id TEXT PRIMARY KEY REFERENCES matches ON DELETE CASCADE,
 scheduled REAL, target_overs REAL, target_runs INTEGER, method TEXT);
CREATE TABLE IF NOT EXISTS batter_pressure(
 match_id TEXT REFERENCES matches ON DELETE CASCADE, player_id TEXT, band INTEGER,
 runs INTEGER, balls INTEGER, dismissals INTEGER,
 PRIMARY KEY(match_id,player_id,band));
CREATE INDEX IF NOT EXISTS pressure_player ON batter_pressure(player_id);
CREATE TABLE IF NOT EXISTS innings(
 match_id TEXT REFERENCES matches ON DELETE CASCADE, number INTEGER, team TEXT,
 opponent TEXT, runs INTEGER, wickets INTEGER, legal_balls INTEGER, forfeited INTEGER,
 PRIMARY KEY(match_id,number));
CREATE TABLE IF NOT EXISTS lineup_conflicts(
 match_id TEXT REFERENCES matches ON DELETE CASCADE, player_id TEXT,
 PRIMARY KEY(match_id,player_id));
CREATE TABLE IF NOT EXISTS lineups(
 match_id TEXT REFERENCES matches ON DELETE CASCADE, player_id TEXT,
 player TEXT, team TEXT, award INTEGER, PRIMARY KEY(match_id,player_id));
CREATE TABLE IF NOT EXISTS boundaries(
 match_id TEXT REFERENCES matches ON DELETE CASCADE, player_id TEXT,
 fours INTEGER, sixes INTEGER, PRIMARY KEY(match_id,player_id));
CREATE TABLE IF NOT EXISTS figures(
 match_id TEXT REFERENCES matches ON DELETE CASCADE, number INTEGER, team TEXT,
 opponent TEXT, player_id TEXT, player TEXT, batted INTEGER, runs INTEGER, balls INTEGER,
 outs INTEGER, legal_balls INTEGER, conceded INTEGER, wickets INTEGER,
 catches INTEGER, stumpings INTEGER, run_outs INTEGER,
 PRIMARY KEY(match_id,number,team,player_id));
CREATE TABLE IF NOT EXISTS acceleration(
 match_id TEXT REFERENCES matches ON DELETE CASCADE, number INTEGER,
 player_id TEXT, first_ball INTEGER, runs INTEGER, balls INTEGER, innings_balls INTEGER,
 PRIMARY KEY(match_id,number,player_id,first_ball));
CREATE INDEX IF NOT EXISTS acceleration_player ON acceleration(player_id);
CREATE TABLE IF NOT EXISTS phases(
 match_id TEXT REFERENCES matches ON DELETE CASCADE, number INTEGER, phase INTEGER,
 player_id TEXT, runs INTEGER, balls INTEGER, legal_balls INTEGER, conceded INTEGER, wickets INTEGER,
 PRIMARY KEY(match_id,number,phase,player_id));
CREATE INDEX IF NOT EXISTS phase_player ON phases(player_id);
CREATE TABLE IF NOT EXISTS partnerships(
 match_id TEXT REFERENCES matches ON DELETE CASCADE, number INTEGER, stand INTEGER,
 first_batter TEXT, second_batter TEXT, runs INTEGER, legal_balls INTEGER,
 PRIMARY KEY(match_id,number,stand));
CREATE TABLE IF NOT EXISTS duels(
 match_id TEXT REFERENCES matches ON DELETE CASCADE, number INTEGER,
 batter_id TEXT, bowler_id TEXT, bowler TEXT, runs INTEGER, balls INTEGER, dismissals INTEGER,
 PRIMARY KEY(match_id,number,batter_id,bowler_id));
CREATE INDEX IF NOT EXISTS by_batter ON duels(batter_id);
CREATE TABLE IF NOT EXISTS progression(
 match_id TEXT REFERENCES matches ON DELETE CASCADE, number INTEGER,
 over_number INTEGER, score INTEGER, fallen INTEGER, legal INTEGER,
 PRIMARY KEY(match_id,number,over_number));
CREATE TABLE IF NOT EXISTS match_context(
 match_id TEXT PRIMARY KEY REFERENCES matches ON DELETE CASCADE,
 venue_key TEXT, city TEXT, toss_winner TEXT, toss_decision TEXT,
 toss_uncontested INTEGER, stage TEXT, canonical_format TEXT);
CREATE INDEX IF NOT EXISTS by_venue_scope ON match_context(venue_key,canonical_format);
CREATE TABLE IF NOT EXISTS team_phases(
 match_id TEXT REFERENCES matches ON DELETE CASCADE, number INTEGER,
 phase TEXT, start_over INTEGER, end_over INTEGER,
 team TEXT, opponent TEXT,
 start_score INTEGER, start_wickets INTEGER,
 runs INTEGER, wickets INTEGER, legal_balls INTEGER,
 dots INTEGER, fours INTEGER, sixes INTEGER, complete INTEGER,
 PRIMARY KEY(match_id,number,phase));
CREATE INDEX IF NOT EXISTS by_team_phase ON team_phases(team,phase);
CREATE INDEX IF NOT EXISTS by_scope ON matches(level,format,gender,year);
CREATE INDEX IF NOT EXISTS by_event ON matches(competition,season);
CREATE INDEX IF NOT EXISTS by_player ON figures(player_id);
"""


def save_target(db, mid, doc):
    info = doc["info"]
    if (
        info["match_type"] not in ("T20", "IT20", "ODI", "ODM")
        or info["balls_per_over"] != 6
    ):
        return
    innings = doc["innings"]
    target = (
        innings[1].get("target", {})
        if len(innings) > 1 and not innings[1].get("super_over")
        else {}
    )
    db.execute(
        "INSERT OR REPLACE INTO chase_targets VALUES (?,?,?,?,?)",
        (
            mid,
            info.get("overs"),
            target.get("overs"),
            target.get("runs"),
            info["outcome"].get("method"),
        ),
    )

    overs = 20 if info["match_type"] in ("T20", "IT20") else 50
    outcome = info["outcome"]
    if (
        info.get("overs") != overs
        or target.get("overs") != overs
        or not target.get("runs")
        or outcome.get("method")
        or outcome.get("result")
        or not outcome.get("winner")
    ):
        return
    first, chase = innings[:2]

    def total(inn):
        return sum(inn.get("penalty_runs", {}).values()) + sum(
            d["runs"]["total"] for o in inn.get("overs", []) for d in o["deliveries"]
        )

    goal = target["runs"]
    if (
        goal != total(first) + 1
        or outcome["winner"] not in (first["team"], chase["team"])
        or (outcome["winner"] == chase["team"]) != (total(chase) >= goal)
    ):
        return
    rows = pressure_rows(chase, goal, overs)
    db.executemany(
        "INSERT OR REPLACE INTO batter_pressure VALUES (?,?,?,?,?,?)",
        [
            (mid, info["registry"]["people"][name], band, *stats)
            for (name, band), stats in rows.items()
        ],
    )


def pressure_rows(chase, goal, overs, *, by_context=False):
    """Band by runs required per six legal balls immediately before delivery."""
    rows = defaultdict(lambda: [0, 0, 0])
    needed = goal - chase.get("penalty_runs", {}).get("pre", 0)
    wickets_left = 10
    left = overs * 6
    for i, over in enumerate(chase.get("overs", [])):
        if over["over"] != i or left != (overs - i) * 6:
            return {}
        for d in over["deliveries"]:
            if left <= 0 or needed <= 0:
                return {}
            extras = d.get("extras", {})
            name = d["batter"]
            band = max(rate for rate in (0, 6, 8, 10, 12) if needed * 6 >= rate * left)
            key = (name, band, i + 1, wickets_left) if by_context else (name, band)
            stats = rows[key]
            stats[0] += d["runs"]["batter"]
            stats[1] += int("wides" not in extras)
            stats[2] += sum(
                w["player_out"] == name and w["kind"] not in NOT_OUT
                for w in d.get("wickets", [])
            )
            if by_context:
                wickets_left -= sum(
                    w["kind"] not in NOT_OUT for w in d.get("wickets", [])
                )
            left -= int("wides" not in extras and "noballs" not in extras)
            needed -= d["runs"]["total"]
    return rows


def save_lineups(db, mid, doc):
    """Count listed participants, including those without individual figures."""
    info = doc["info"]
    people = info["registry"]["people"]
    winners = {people.get(name) for name in info.get("player_of_match", [])}
    players = {}
    conflicts = set()
    for team, names in info.get("players", {}).items():
        for name in names:
            pid = people.get(name)
            if not pid:
                continue
            if pid in players and players[pid][1] != team:
                conflicts.add(pid)
            players[pid] = (name, team)
    db.execute("DELETE FROM lineup_conflicts WHERE match_id=?", (mid,))
    for pid in sorted(conflicts):
        del players[pid]
        db.execute("INSERT INTO lineup_conflicts VALUES (?,?)", (mid, pid))
        db.execute("DELETE FROM boundaries WHERE match_id=? AND player_id=?", (mid, pid))
    known = bool(winners) and winners.issubset(players)
    db.execute("DELETE FROM lineups WHERE match_id=?", (mid,))
    db.executemany(
        "INSERT INTO lineups VALUES (?,?,?,?,?)",
        ((mid, pid, name, team, int(pid in winners) if known else None)
         for pid, (name, team) in players.items()),
    )


def save_boundaries(db, mid, doc):
    """Match the Gold layer's batter boundary definition in regulation play."""
    people = doc["info"]["registry"]["people"]
    counts = defaultdict(lambda: [0, 0])
    for innings in doc["innings"]:
        if innings.get("super_over"):
            continue
        for over in innings.get("overs", []):
            for ball in over["deliveries"]:
                runs = ball["runs"]
                if runs["batter"] in (4, 6) and not runs.get("non_boundary"):
                    counts[people[ball["batter"]]][int(runs["batter"] == 6)] += 1
    db.execute("DELETE FROM boundaries WHERE match_id=?", (mid,))
    db.executemany(
        "INSERT INTO boundaries VALUES (?,?,?,?)",
        ((mid, pid, fours, sixes) for pid, (fours, sixes) in counts.items()),
    )


def save_context(db, mid, doc):
    """Store toss, stage, canonical venue, and canonical format for modeling."""
    info = doc["info"]
    toss = info.get("toss") or {}
    event = info.get("event") or {}
    level = info.get("team_type", "unknown")
    db.execute(
        "INSERT OR REPLACE INTO match_context VALUES (?,?,?,?,?,?,?,?)",
        (
            mid,
            canonical_venue(info.get("venue")),
            info.get("city"),
            toss.get("winner"),
            toss.get("decision"),
            int(bool(toss.get("uncontested"))),
            event.get("stage"),
            canonical_format(info["match_type"], level),
        ),
    )


def save_team_phases(db, mid, doc):
    """Aggregate team-level sub-phase totals (including post-powerplay overs 7-9)."""
    db.execute("DELETE FROM team_phases WHERE match_id=?", (mid,))
    info = doc["info"]
    if info.get("balls_per_over") != 6:
        return
    windows = SUB_PHASES.get(info["match_type"])
    if not windows:
        return
    teams = info["teams"]
    rows = []
    for num, inn in enumerate(doc["innings"], 1):
        if inn.get("super_over") or inn.get("forfeited"):
            continue
        team = inn["team"]
        opponent = next((t for t in teams if t != team), None)
        if not opponent:
            continue
        score = (inn.get("penalty_runs") or {}).get("pre", 0)
        fallen = 0
        # Record per-over stats keyed by 1-indexed over number.
        over_stats = {}
        for idx, over in enumerate(inn.get("overs", [])):
            over_no = over.get("over", idx) + 1
            start_score, start_wickets = score, fallen
            runs = wickets = legal = dots = fours = sixes = 0
            for ball in over.get("deliveries", []):
                r = ball["runs"]
                extras = ball.get("extras", {})
                valid = "wides" not in extras and "noballs" not in extras
                total = r["total"]
                runs += total
                score += total
                legal += int(valid)
                if valid and total == 0:
                    dots += 1
                if not r.get("non_boundary"):
                    if r["batter"] == 4:
                        fours += 1
                    elif r["batter"] == 6:
                        sixes += 1
                lost = sum(w["kind"] not in NOT_OUT for w in ball.get("wickets", []))
                wickets += lost
                fallen += lost
            over_stats[over_no] = (
                start_score, start_wickets, runs, wickets, legal, dots, fours, sixes
            )
        for name, lo, hi in windows:
            present = [over_stats[o] for o in range(lo, hi + 1) if o in over_stats]
            if not present:
                continue
            start_score, start_wickets = present[0][0], present[0][1]
            runs = sum(x[2] for x in present)
            wickets = sum(x[3] for x in present)
            legal = sum(x[4] for x in present)
            dots = sum(x[5] for x in present)
            fours = sum(x[6] for x in present)
            sixes = sum(x[7] for x in present)
            expected_overs = hi - lo + 1
            complete = int(
                len(present) == expected_overs
                and all(x[4] == 6 for x in present)
            )
            rows.append(
                (
                    mid, num, name, lo, hi, team, opponent,
                    start_score, start_wickets, runs, wickets, legal,
                    dots, fours, sixes, complete,
                )
            )
    if rows:
        db.executemany(
            "INSERT INTO team_phases VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )


def save_dates(db, mid, doc):
    dates = doc["info"]["dates"]
    if dates[-1] < dates[0]:
        raise ValueError(f"Match ends before it starts: {mid}")
    db.execute("INSERT OR REPLACE INTO match_dates VALUES (?,?)", (mid, dates[-1]))


def insert(db, mid, raw, digest, *, targets_only=False, dates_only=False):
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Source no longer matches Silver: {mid}")
    if targets_only or dates_only:
        if mid != "1473495":
            doc = json.loads(raw)
            save_dates(db, mid, doc)
            if dates_only:
                return
            save_target(db, mid, doc)
            save_boundaries(db, mid, doc)
            save_lineups(db, mid, doc)
            save_context(db, mid, doc)
            save_team_phases(db, mid, doc)
        return
    db.execute("DELETE FROM matches WHERE match_id=?", (mid,))
    if mid == "1473495":
        return
    doc = json.loads(raw)
    info = doc["info"]
    teams = info["teams"]
    outcome = info["outcome"]
    people = info["registry"]["people"]
    day = info["dates"][0]
    db.execute(
        "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            mid,
            day,
            int(day[:4]),
            str(info["season"]),
            info.get("event", {}).get("name"),
            info.get("team_type", "unknown"),
            info["match_type"],
            info["gender"],
            info["balls_per_over"],
            info["venue"],
            *teams,
            outcome.get("eliminator")
            or outcome.get("bowl_out")
            or outcome.get("winner"),
            outcome.get("result", "win"),
            digest,
        ),
    )
    save_dates(db, mid, doc)
    save_target(db, mid, doc)
    save_boundaries(db, mid, doc)
    save_lineups(db, mid, doc)
    save_context(db, mid, doc)
    save_team_phases(db, mid, doc)
    for num, inn in enumerate(doc["innings"], 1):
        if inn.get("super_over"):
            continue
        team = inn["team"]
        opponent = next(t for t in teams if t != team)
        penalty = inn.get("penalty_runs", {})
        score = penalty.get("pre", 0)
        duels = defaultdict(lambda: [0, 0, 0])
        points = []
        bands = defaultdict(lambda: [0, 0])
        phases = defaultdict(lambda: [0] * 5)
        stands = []
        limits = (
            {"T20": (6, 15), "IT20": (6, 15), "ODI": (10, 40), "ODM": (10, 40)}.get(
                info["match_type"]
            )
            if info["balls_per_over"] == 6
            else None
        )
        outs = legal = 0
        players = defaultdict(lambda: [0] * 10)
        labels = {}

        def line(side, name, labels=labels, players=players):
            key = (side, people[name])
            labels[key] = name
            return players[key]

        for idx, over in enumerate(inn.get("overs", [])):
            index = over.get("over", idx)
            if limits:
                phase = 1 + (index >= limits[0]) + (index >= limits[1])
            for ball in over["deliveries"]:
                r = ball["runs"]
                extras = ball.get("extras", {})
                score += r["total"]
                valid = "wides" not in extras and "noballs" not in extras
                legal += valid
                pair = sorted([ball["batter"], ball["non_striker"]])
                if not stands or stands[-1][:2] != pair:
                    stands.append([*pair, 0, 0])
                stands[-1][2] += r["total"]
                stands[-1][3] += valid
                bat = line(team, ball["batter"])
                bat[0] = line(team, ball["non_striker"])[0] = 1
                bat[1] += r["batter"]
                bat[2] += "wides" not in extras
                if "wides" not in extras:
                    faced = bat[2]
                    start = BAND_STARTS[bisect_right(BAND_STARTS, faced) - 1]
                    band = bands[people[ball["batter"]], start]
                    band[0] += r["batter"]
                    band[1] += 1
                duel = duels[people[ball["batter"]], ball["bowler"]]
                duel[0] += r["batter"]
                duel[1] += "wides" not in extras
                bowl = line(opponent, ball["bowler"])
                bowl[4] += valid
                charged = (
                    r["batter"] + extras.get("wides", 0) + extras.get("noballs", 0)
                )
                bowl[5] += charged
                if limits:
                    batting = phases[phase, people[ball["batter"]]]
                    bowling = phases[phase, people[ball["bowler"]]]
                    batting[0] += r["batter"]
                    batting[1] += "wides" not in extras
                    bowling[2] += valid
                    bowling[3] += charged
                for wicket in ball.get("wickets", []):
                    kind = wicket["kind"]
                    if kind not in NOT_OUT:
                        outs += 1
                        dismissed = line(team, wicket["player_out"])
                        dismissed[0] = dismissed[3] = 1
                    bowl[6] += kind in CREDIT
                    if limits:
                        bowling[4] += kind in CREDIT
                    duel[2] += kind in CREDIT and wicket["player_out"] == ball["batter"]
                    if kind == "caught and bowled":
                        bowl[7] += 1
                    elif kind in ("caught", "stumped", "run out"):
                        index = {"caught": 7, "stumped": 8, "run out": 9}[kind]
                        for f in wicket.get("fielders", []):
                            if f.get("name"):
                                line(opponent, f["name"])[index] += 1
            points.append((mid, num, over.get("over", idx) + 1, score, outs, legal))
        db.executemany(
            "INSERT INTO acceleration VALUES (?,?,?,?,?,?,?)",
            (
                (mid, num, pid, start, *stats, players[team, pid][2])
                for (pid, start), stats in bands.items()
            ),
        )
        db.executemany(
            "INSERT INTO phases VALUES (?,?,?,?,?,?,?,?,?)",
            ((mid, num, phase, pid, *stats) for (phase, pid), stats in phases.items()),
        )
        db.executemany(
            "INSERT INTO partnerships VALUES (?,?,?,?,?,?,?)",
            ((mid, num, n, *stand) for n, stand in enumerate(stands, 1)),
        )
        score += penalty.get("post", 0)
        db.executemany("INSERT INTO progression VALUES (?,?,?,?,?,?)", points)
        db.executemany(
            "INSERT INTO duels VALUES (?,?,?,?,?,?,?,?)",
            (
                (mid, num, bid, people[name], name, *stats)
                for (bid, name), stats in duels.items()
            ),
        )
        if sum(p[4] for p in players.values()) != legal:
            raise ValueError(f"Legal ball mismatch: {mid}")
        forfeited = bool(inn.get("forfeited"))
        db.execute(
            "INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)",
            (
                mid,
                num,
                team,
                opponent,
                None if forfeited else score,
                outs,
                legal,
                forfeited,
            ),
        )
        db.executemany(
            "INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                (
                    mid,
                    num,
                    side,
                    opponent if side == team else team,
                    pid,
                    labels[side, pid],
                    *values,
                )
                for (side, pid), values in players.items()
            ),
        )


def refresh(source, path):
    state = current(source)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(SCHEMA)
        with db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM checkpoint").fetchone()
            existing = {}
            schema_version = db.execute("PRAGMA user_version").fetchone()[0]
            if old:
                version, base, history = old
                if (
                    version > state["version"]
                    or json.loads(base) != state["base"]
                    or json.loads(history) != state["batches"][:version]
                ):
                    raise ValueError("Source history changed. Use a new database.")
                if schema_version < 9:
                    if schema_version in (3, 4, 5, 6, 7, 8):
                        existing = dict(
                            db.execute("SELECT match_id,sha256 FROM matches")
                        )
                    old = None
                    version = 0
                elif version == state["version"]:
                    return 0
            else:
                version = 0
            sources = {}
            if not old:
                phase = Path(state["base"]["ball_phase"]).parent
                landing = Path(manifest(phase)["landing"])
                sources = dict.fromkeys(state["matches"], landing)
            for batch in state["batches"][version:]:
                if batch["ids"]:
                    run = Path(manifest(Path(batch["path"]))["source"])
                    sources.update(dict.fromkeys(batch["ids"], run))
            grouped = defaultdict(list)
            for mid, run in sources.items():
                grouped[run].append(mid)
            for run, ids in grouped.items():
                with ZipFile(run / "source.zip") as z:
                    for mid in ids:
                        unchanged = existing.get(mid) == state["matches"][mid]["sha256"]
                        insert(
                            db,
                            mid,
                            z.read(mid + ".json"),
                            state["matches"][mid]["sha256"],
                            targets_only=unchanged and schema_version < 8,
                            dates_only=unchanged and schema_version == 8,
                        )
            count = db.execute("SELECT count(*) FROM matches").fetchone()[0]
            if count != len(state["matches"]) - int("1473495" in state["matches"]):
                raise ValueError("Incomplete competition catalog")
            db.execute("DELETE FROM checkpoint")
            db.execute(
                "INSERT INTO checkpoint VALUES (?,?,?)",
                (
                    state["version"],
                    json.dumps(state["base"]),
                    json.dumps(state["batches"]),
                ),
            )
            if db.execute("SELECT count(*) FROM match_dates").fetchone()[0] != count:
                raise ValueError("Incomplete match end dates")
            db.execute("PRAGMA user_version=9")
            return len(sources)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data"))
    root = parser.parse_args().root
    print(
        "Matches processed:", refresh(root / "incremental", root / "analytics.sqlite")
    )
