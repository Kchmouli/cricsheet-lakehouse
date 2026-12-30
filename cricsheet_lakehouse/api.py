"""Read-only cricket analytics API for local clients."""

import argparse
import json
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

SCOPE = "level,format,gender,balls_per_over"
FILTERS = {
    "balls_per_over",
    "year",
    "level",
    "format",
    "season",
    "match_id",
    "competition",
    "gender",
    "venue",
}


def query(db, path, params, *, landing=None):
    params = dict(params)
    limit = int(params.pop("limit", "50"))
    offset = int(params.pop("offset", "0"))
    if not 1 <= limit <= 500 or not 0 <= offset <= 1000000:
        raise ValueError("Invalid pagination")
    if path == "/v1/bowling-spells":
        from .bowling_spells import scorecard_spells

        if set(params) != {"match_id"} or not params["match_id"] or landing is None:
            raise ValueError("Supply a match ID and configure a landing directory")
        return scorecard_spells(db, params["match_id"], landing)[offset:offset + limit]
    if path == "/v1/recovery":
        from .recovery import recovery

        return recovery(db, params, limit, offset)
    if path == "/v1/knockout":
        from .descriptive_analytics import knockout_performance
        from .eligibility import canonical_format

        required = {"format", "level", "gender", "balls_per_over"}
        if (not all(params.get(k) for k in required)
                or params.keys() - required - {"competition", "year", "player_id", "team", "opponent"}
                or bool(params.get("team")) == bool(params.get("player_id"))
                or int(params["balls_per_over"]) <= 0):
            raise ValueError("Choose a player or a team and a valid scope")
        report = knockout_performance(
            db, canonical_fmt=canonical_format(params["format"], params["level"]),
            gender=params["gender"], competition=params.get("competition"),
            player_id=params.get("player_id") or None, team=params.get("team") or None,
            opponent=params.get("opponent"), year=int(params["year"]) if "year" in params else None,
            explorer_scope=(params["level"], params["format"], int(params["balls_per_over"])),
        )
        return [] if offset else [report]
    if path == "/v1/toss":
        from .descriptive_analytics import InsufficientTossHistory, LIMITED_FORMATS, toss_advantage
        from .eligibility import canonical_format

        required = {"format", "level", "gender", "balls_per_over"}
        if (not all(params.get(k) for k in required)
                or params.keys() - required - {"competition", "year", "minimum"}
                or params["format"] not in LIMITED_FORMATS
                or str(params["balls_per_over"]) != "6"):
            raise ValueError("Invalid toss scope")
        minimum = int(params.get("minimum", 10))
        if minimum not in (5, 10, 20):
            raise ValueError("Invalid venue minimum")
        try:
            report = toss_advantage(
                db, canonical_format(params["format"], params["level"]), params["gender"],
                competition=params.get("competition"), min_venue_matches=minimum,
                explorer_scope=(params["level"], params["format"], 6),
                year=int(params["year"]) if "year" in params else None,
            )
        except InsufficientTossHistory:
            return []
        rows = [{"venue": None, **report["overall"]}, *report["by_venue"]]
        return rows[offset:offset + limit]
    if path == "/v1/form-cycles":
        from datetime import date
        from .descriptive_analytics import InsufficientFormHistory, form_cycles
        from .eligibility import canonical_format

        required = {"player_id", "format", "level", "gender", "balls_per_over"}
        if (not all(params.get(k) for k in required)
                or params.keys() - required - {"competition", "role", "window", "as_of"}):
            raise ValueError("Invalid form scope")
        window = int(params.get("window", 10))
        balls = int(params["balls_per_over"])
        if window not in (5, 10, 20) or balls <= 0:
            raise ValueError("Invalid form window or over length")
        cutoff = date.fromisoformat(params["as_of"]) if "as_of" in params else None
        try:
            report = form_cycles(
                db, params["player_id"], canonical_format(params["format"], params["level"]),
                gender=params["gender"], competition=params.get("competition"),
                role=params.get("role", "batting"), window=window,
                min_career_innings=2 * window, as_of=cutoff,
                explorer_scope=(params["level"], params["format"], balls),
            )
        except InsufficientFormHistory:
            return []
        return report["series"][::-1][offset:offset + limit]
    if path == "/v1/coverage-profiles":
        from .competition_policy import load_policy as _load_policy
        from .coverage_profile import build_coverage_profiles

        allowed_cov = {"competition", "tier", "status", "season", "as_of"}
        if params.keys() - allowed_cov:
            raise ValueError("Unknown coverage filter")
        pol = _load_policy()
        profiles = build_coverage_profiles(db, policy=pol, as_of=params.get("as_of"))
        if params.get("competition"):
            profiles = [p for p in profiles if p["competition"] == params["competition"]]
        if params.get("tier"):
            profiles = [p for p in profiles if p["competition_tier"] == params["tier"]]
        if params.get("status"):
            profiles = [p for p in profiles if p["coverage_status"] == params["status"]]
        if params.get("season"):
            profiles = [p for p in profiles if p["season"] == params["season"]]
        return profiles[offset:offset + limit]
    if path.startswith("/v1/strategic/"):
        from . import strategic_analytics as sa
        from . import strategic_hypotheses as sh

        mart_file = Path(params.pop("mart", "data/strategic/research_mart.sqlite"))
        if not mart_file.is_file():
            raise ValueError("Strategic research mart not built; run python -m cricsheet_lakehouse.strategic_projects")
        comp = params.get("competition", "Indian Premier League")
        sub = path[len("/v1/strategic/"):]
        with closing(sqlite3.connect(mart_file.resolve().as_uri() + "?mode=ro", uri=True)) as mdb:
            mdb.row_factory = sqlite3.Row
            if sub == "phases":
                res = sa.team_phase_analysis(mdb, comp, stage_filter=params.get("stage", "all"))
                return [] if offset else [res]
            if sub == "differentials":
                return [] if offset else [sa.phase_differential_analysis(mdb, comp)]
            if sub == "evolution":
                pid = params.get("player_id")
                if not pid:
                    raise ValueError("Supply player_id for /v1/strategic/evolution")
                ev = sa.player_evolution(mdb, comp, pid, team_filter=params.get("team"))
                return [] if (offset or not ev) else [ev]
            if sub == "scenarios":
                for req in ("team", "batter_a", "batter_b"):
                    if not params.get(req):
                        raise ValueError("Supply team, batter_a, and batter_b for /v1/strategic/scenarios")
                sc = sa.opening_pair_scenarios(mdb, comp, params["team"], params["batter_a"], params["batter_b"])
                return [] if (offset or not sc) else [sc]
            if sub == "relationships":
                return [] if offset else [sa.relationship_analysis(mdb, comp, populate_table=False)]
            if sub == "championships":
                return [] if offset else [sa.championship_analysis(mdb, comp, populate_table=False)]
            if sub == "identities":
                rows_id = sa.team_identity_analysis(mdb, comp, populate_table=False)
                if params.get("season"):
                    rows_id = [r for r in rows_id if r["season"] == params["season"]]
                if params.get("team"):
                    rows_id = [r for r in rows_id if r["team"] == params["team"]]
                return rows_id[offset:offset + limit]
            if sub == "trends":
                return [] if offset else [sa.historical_evolution(mdb, comp, era_split_season=params.get("era_split"))]
            if sub == "hypotheses":
                return sh.discover_hypotheses(mdb, comp, era_split_season=params.get("era_split"))[offset:offset + limit]
            if sub == "coverage":
                if not mdb.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='coverage_profiles'"
                ).fetchone():
                    return []
                where, vals = [], []
                for col, key in (("competition", "competition"), ("competition_tier", "tier"), ("coverage_status", "status"), ("season", "season")):
                    if params.get(key):
                        where.append(f"{col}=?")
                        vals.append(params[key])
                sql_c = "SELECT * FROM coverage_profiles" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY competition, season"
                return [dict(r) for r in mdb.execute(sql_c, vals).fetchall()][offset:offset + limit]
        raise LookupError("Unknown strategic route")
    allowed = FILTERS
    predicates = []
    values = []
    group = ""
    if path in ("/v1/matches", "/v1/teams", "/v1/chases"):
        side = params.pop("team", None)
        other = params.pop("opponent", None)
        if other and not side:
            raise ValueError("Select a team first")
        if side:
            predicates.append("(? IN (team1, team2))")
            values.append(side)
        if other:
            if side == other:
                raise ValueError("Choose different teams")
            predicates.append("(? IN (team1, team2))")
            values.append(other)

    if path == "/v1/matches":
        sql = "SELECT m.* FROM matches m"
        order = "date DESC,match_id"
    elif path == "/v1/acceleration":
        if not params.get("player_id"):
            raise ValueError("Select a batter")
        minimum = int(params.pop("minimum", 1))
        if minimum not in (1, 10, 20, 30, 31):
            raise ValueError("Invalid innings length")
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='acceleration'"
        ).fetchone():
            return []
        allowed = FILTERS | {"player_id"}
        predicates.append("innings_balls>=?")
        values.append(minimum)
        sql = f"""SELECT first_ball,{SCOPE},count(*) AS innings,
            sum(runs) AS runs,sum(balls) AS balls,
            round(100.0*sum(runs)/sum(balls),2) AS strike_rate
            FROM acceleration JOIN matches USING(match_id)"""
        group = order = "first_ball," + SCOPE
    elif path == "/v1/tempo":
        player = params.pop("player_id", "")
        minimum = int(params.pop("min_peer_balls", "6"))
        if not player or minimum not in (6, 12):
            raise ValueError("Choose a batter and a supported sample size")
        # One row per batter innings and phase. Opposing bowlers have zero balls faced.
        sql = f"""WITH samples AS (
            SELECT a.match_id,a.number,a.phase,a.runs,a.balls,
                coalesce(sum(b.balls),0) AS other_balls,sum(b.runs) AS other_runs
            FROM phases a LEFT JOIN phases b
              ON b.match_id=a.match_id AND b.number=a.number AND b.phase=a.phase
              AND b.player_id<>a.player_id AND b.balls>0
            WHERE a.player_id=? AND a.balls>0
            GROUP BY a.match_id,a.number,a.phase
        ), eligible AS (
            SELECT *,other_balls>=? AS ok,1.0*other_runs*balls/other_balls AS baseline
            FROM samples
        )
        SELECT phase,{SCOPE},count(*) AS total_innings,sum(balls) AS total_balls,
            sum(ok) AS innings,sum(ok*balls) AS balls,sum(ok*runs) AS runs,
            round(100.0*sum(ok*runs)/sum(ok*balls),2) AS player_sr,
            round(100*sum(ok*baseline)/sum(ok*balls),2) AS peer_sr,
            round(100*sum(ok*(runs-baseline))/sum(ok*balls),2) AS difference
            FROM eligible JOIN matches USING(match_id)"""
        values.extend([player, minimum])
        group = order = "phase," + SCOPE
    elif path == "/v1/batter-pressure":
        if db.execute("PRAGMA user_version").fetchone()[0] < 5:
            raise ValueError("Refresh catalog")
        if (
            params.get("format") not in ("IT20", "T20", "ODM", "ODI")
            or str(params.get("balls_per_over", 6)) != "6"
        ):
            raise ValueError("Select a six-ball limited-overs format")
        minimum = int(params.pop("minimum", 0))
        if minimum < 0 or str(params.get("band", 0)) not in ("0", "6", "8", "10", "12"):
            raise ValueError("Invalid minimum or rate band")
        allowed = FILTERS | {"player_id", "band"}
        sql = (
            """SELECT player_id,max(player) AS player,band,"""
            + SCOPE
            + """,
            count(*) AS innings,sum(b.runs) AS runs,sum(b.balls) AS balls,
            sum(dismissals) AS dismissals,
            round(100.0*sum(b.runs)/nullif(sum(b.balls),0),2) AS strike_rate,
            round(100.0*sum(dismissals)/nullif(sum(b.balls),0),2) AS outs_per_100
            FROM batter_pressure b JOIN matches USING(match_id)
            JOIN innings i USING(match_id)
            JOIN figures f USING(match_id,player_id,number,team)"""
        )
        predicates.append("i.number=2")
        group = "player_id,band," + SCOPE + f" HAVING sum(b.balls)>={minimum}"
        order = "band,balls DESC,player_id," + SCOPE
    elif path == "/v1/pressure":
        remaining = int(params.pop("remaining", 5))
        if remaining not in (2, 5, 10) or params.get("format") not in (
            "T20",
            "IT20",
            "ODI",
            "ODM",
        ):
            raise ValueError("Choose a limited-overs format and 2, 5 or 10 overs left")
        if "balls_per_over" in params and str(params["balls_per_over"]) != "6":
            raise ValueError("Six-ball overs required")
        if db.execute("PRAGMA user_version").fetchone()[0] < 4:
            raise ValueError("Refresh catalog")
        overs = 20 if params["format"] in ("T20", "IT20") else 50
        allowed = FILTERS | {"team", "opponent"}
        sql = """SELECT * FROM (
           SELECT m.match_id,date,year,competition,season,level,gender,format,balls_per_over,venue,
              b.team,b.opponent,winner,t.method,t.target_runs,t.target_overs,
              p.score,p.fallen,p.over_number,
              CASE
                WHEN result<>'win' OR winner IS NULL THEN 'Tie or no result'
                WHEN t.method IS NOT NULL THEN 'Special result method'
                WHEN t.target_runs IS NULL OR t.target_overs IS NULL OR t.scheduled IS NULL
                     OR a.runs IS NULL OR b.runs IS NULL THEN 'Missing target or innings'
                WHEN t.scheduled<>? OR t.target_overs<>? THEN 'Nonstandard overs'
                WHEN t.target_runs<>a.runs+1 OR (winner=b.team)<>(b.runs>=t.target_runs)
                     OR winner NOT IN (a.team,b.team) THEN 'Target or result mismatch'
                WHEN p.score IS NULL OR p.score>=t.target_runs OR p.fallen>=10
                     OR (b.legal_balls=p.legal AND b.runs=p.score AND b.wickets=p.fallen)
                     THEN 'Finished or checkpoint missing'
                WHEN p.legal<>6*p.over_number THEN 'Irregular ball count'
              END AS exclusion,
              ? AS overs_left
           FROM matches m LEFT JOIN chase_targets t USING(match_id)
           LEFT JOIN innings a ON a.match_id=m.match_id AND a.number=1
           LEFT JOIN innings b ON b.match_id=m.match_id AND b.number=2
           LEFT JOIN progression p ON p.match_id=m.match_id AND p.number=2 AND p.over_number=?
           WHERE m.balls_per_over=6
        )"""
        values.extend([overs, overs, remaining, overs - remaining])
        order = "date DESC,match_id"
    elif path == "/v1/chases":
        predicates.extend(
            [
                "format IN ('T20','IT20','ODI','ODM')",
                "result='win'",
                "winner IN (a.team,b.team)",
                "a.runs IS NOT NULL",
                "b.runs IS NOT NULL",
            ]
        )
        sql = f"""SELECT venue,b.team AS chasing,{SCOPE},count(*) AS played,
            sum(winner=b.team) AS wins,sum(a.runs) AS first_runs,
            round(avg(a.runs),1) AS first_average,
            round(100.0*avg(winner=b.team),1) AS win_pct
            FROM matches JOIN innings a USING(match_id) JOIN innings b USING(match_id)"""
        predicates.extend(["a.number=1", "b.number=2"])
        group = "venue,b.team," + SCOPE
        order = "played DESC,venue,chasing," + SCOPE
    elif path == "/v1/records":
        kind = params.pop("kind", "batting")
        if kind not in ("batting", "bowling"):
            raise ValueError("Choose batting or bowling")
        allowed = FILTERS | {"player_id"}
        sql = f"""SELECT match_id,date,number,player_id,player,team,opponent,
            runs,balls,outs,wickets,conceded,legal_balls,{SCOPE}
            FROM figures JOIN matches USING(match_id)"""
        if kind == "batting":
            predicates.append("batted=1")
            order = "runs DESC,balls,date,match_id,number,player_id"
        else:
            predicates.append("wickets>0")
            order = "wickets DESC,conceded,legal_balls,date,match_id,number,player_id"
    elif path == "/v1/consistency":
        if not params.get("player_id"):
            raise ValueError("Choose a player")
        allowed = FILTERS | {"player_id"}
        sql = f"""SELECT {SCOPE},sum(batted) AS innings,
            sum(runs>=30) AS thirty,sum(runs>=50) AS fifty,sum(runs>=100) AS hundreds,
            sum(legal_balls>0 OR conceded>0 OR wickets>0) AS bowling,
            sum(wickets>=1) AS one,sum(wickets>=3) AS three,sum(wickets>=5) AS five
            FROM figures JOIN matches USING(match_id)"""
        group = order = SCOPE
    elif path == "/v1/scopes":
        sql = (
            "SELECT "
            + SCOPE
            + ",count(*) as matches,min(year) as first,max(year) as last FROM matches"
        )
        group = SCOPE
        order = "matches DESC," + SCOPE
    elif path == "/v1/teams":
        sql = (
            """WITH sides AS (
            SELECT *,team1 AS team FROM matches UNION ALL
            SELECT *,team2 AS team FROM matches)
            SELECT team,"""
            + SCOPE
            + """,count(*) as played,
            sum(case when winner=team then 1 else 0 end) as wins,
            sum(case when winner is not null and winner<>team then 1 else 0 end) as losses,
            sum(case when winner is null and result='draw' then 1 else 0 end) as draws,
            sum(case when winner is null and result='tie' then 1 else 0 end) as ties,
            sum(case when result='no result' then 1 else 0 end) as no_results FROM sides"""
        )
        group = "team," + SCOPE
        order = "played DESC,team," + SCOPE
    elif path == "/v1/partnerships":
        if not params.get("match_id"):
            raise ValueError("Choose a match")
        sql = "SELECT p.* FROM partnerships p JOIN matches USING(match_id)"
        order = "number,stand"
    elif path in ("/v1/phases", "/v1/venues", "/v1/opponents"):
        if not params.get("player_id"):
            raise ValueError("Choose a player")
        allowed = FILTERS | {"player_id"}
        dimension, source = (
            ("phase", "phases") if path == "/v1/phases" else ("venue", "figures")
        )
        if path == "/v1/opponents":
            dimension = "opponent"
        sql = f"""SELECT {dimension},{SCOPE},count(distinct match_id) as played,
            sum(runs) as runs,sum(balls) as balls,
            round(100.0*sum(runs)/sum(balls),2) as strike_rate,
            sum(legal_balls) as legal_balls,sum(conceded) as conceded,sum(wickets) as wickets,
            round(1.0*balls_per_over*sum(conceded)/sum(legal_balls),2) as economy
            FROM {source} JOIN matches USING(match_id)"""
        group = dimension + "," + SCOPE
        order = (
            "phase," if dimension == "phase" else f"played DESC,{dimension},"
        ) + SCOPE
    elif path == "/v1/matchups":
        if not params.get("batter_id"):
            raise ValueError("Choose a batter")
        allowed = FILTERS | {"batter_id", "bowler_id"}
        sql = (
            "SELECT batter_id,bowler_id,max(bowler) AS bowler,"
            + SCOPE
            + """,sum(runs) AS runs,sum(balls) AS balls,sum(dismissals) AS dismissals,
               round(100.0*sum(runs)/sum(balls),2) AS strike_rate
               FROM duels JOIN matches USING(match_id)"""
        )
        group = "batter_id,bowler_id," + SCOPE
        order = "balls DESC,runs DESC,bowler_id," + SCOPE
    elif path == "/v1/progression":
        if not params.get("match_id"):
            raise ValueError("Choose a match")
        sql = "SELECT p.* FROM progression p JOIN matches USING(match_id)"
        order = "number,over_number"
    elif path == "/v1/figures":
        if not params.get("match_id"):
            raise ValueError("Choose a match")
        sql = "SELECT * FROM figures f JOIN matches m USING(match_id)"
        order = "number, batted DESC,runs DESC,wickets DESC,player_id,team"
    elif path == "/v1/form":
        if not params.get("player_id"):
            raise ValueError("Select a player")
        allowed = FILTERS | {"player_id"}
        sql = (
            """SELECT match_id,date,team,opponent,"""
            + SCOPE
            + """,
            sum(runs) as runs,sum(balls) as balls,sum(batted) as innings,
            sum(wickets) as wickets,sum(conceded) as conceded,sum(legal_balls) as legal_balls
            FROM figures f JOIN matches m USING(match_id)"""
        )
        group = "match_id,team,opponent"
        order = "date DESC,match_id DESC,team"
    elif path == "/v1/innings":
        sql = (
            "SELECT date,competition,"
            + SCOPE
            + ",i.* FROM innings i JOIN matches m USING(match_id)"
        )
        order = "date DESC,match_id,number"
        allowed = FILTERS | {"team", "opponent"}
    elif path == "/v1/competitions":
        sql = "SELECT competition," + SCOPE + ",count(*) as matches FROM matches m"
        order = "matches DESC,competition," + SCOPE
    elif path in ("/v1/players", "/v1/trends"):
        term = params.pop("q", "").strip()
        if term:
            predicates.append(
                "player_id IN (SELECT player_id FROM figures WHERE instr(lower(player),lower(?))>0)"
            )
            values.append(term)
        allowed = FILTERS | {"team", "opponent", "player_id"}
        sql = (
            """SELECT player_id,max(player) as player,"""
            + SCOPE
            + """,
          sum(batted) as innings,sum(runs) as runs,sum(balls) as balls,sum(outs) as outs,
          round(1.0*sum(runs)/sum(outs),2) as average,
          round(100.0*sum(runs)/sum(balls),2) as strike_rate,
          sum(legal_balls) as legal_balls,sum(conceded) as conceded,sum(wickets) as wickets,
          round(1.0*balls_per_over*sum(conceded)/sum(legal_balls),2) as economy,
          sum(catches) as catches,sum(stumpings) as stumpings,sum(run_outs) as run_outs
          FROM figures f JOIN matches m USING(match_id)"""
        )
        sort = params.pop("sort", "runs")
        if sort not in {
            "runs",
            "wickets",
            "catches",
            "stumpings",
            "legal_balls",
            "run_outs",
        }:
            raise ValueError("Unknown player sort")
        order = sort + " DESC,player_id," + SCOPE
        if path == "/v1/trends":
            if not params.get("player_id"):
                raise ValueError("Choose a player")
            sql = sql.replace("SELECT player_id", "SELECT year,player_id", 1)
            group = "year,player_id," + SCOPE
            order = "year DESC," + SCOPE
    else:
        raise LookupError("Unknown route")
    if not params.keys() <= allowed:
        raise ValueError("Unknown filter")
    predicates.extend(f"{key}=?" for key in params)
    if predicates:
        sql += " WHERE " + " AND ".join(predicates)
    if group:
        sql += " GROUP BY " + group
    if path == "/v1/players":
        sql += " GROUP BY player_id," + SCOPE
    if path == "/v1/competitions":
        sql += " GROUP BY competition," + SCOPE
    cursor = db.execute(
        sql + " ORDER BY " + order + " LIMIT ? OFFSET ?",
        (*values, *params.values(), limit, offset),
    )
    rows = [dict(row) for row in cursor]
    if path == "/v1/pressure":
        for row in rows:
            if row["exclusion"] is None:
                needed = row["target_runs"] - row["score"]
                row.update(
                    needed=needed,
                    required_rate=needed / remaining,
                    won=row["winner"] == row["team"],
                )
    return rows


def fetch(file, path, params, *, landing=None):
    with closing(
        sqlite3.connect(file.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    ) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        row = db.execute("SELECT version FROM checkpoint").fetchone()
        if not row:
            raise sqlite3.DatabaseError("Missing snapshot")
        return {"version": row[0], "rows": query(db, path, params, landing=landing or file.parent / "landing")}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        from .bowling_spells import SpellSourceUnavailable

        try:
            url = urlsplit(self.path)
            if url.path == "/":
                page = Path(__file__).with_name("explorer.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'none'; connect-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
                )
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
                return
            items = parse_qsl(url.query, keep_blank_values=True, max_num_fields=16)
            if len(items) != len(dict(items)):
                raise ValueError("Duplicate filter")
            response = fetch(self.server.database, url.path, dict(items), landing=self.server.landing)
            status = 200
        except SpellSourceUnavailable:
            status, response = 503, {"error": "Verified bowling spell data unavailable"}
        except LookupError:
            status, response = 404, {"error": "Unknown route"}
        except ValueError:
            status, response = 400, {"error": "Invalid filters or pagination"}
        except sqlite3.Error:
            status, response = 503, {"error": "Catalog unavailable"}
        payload = json.dumps(response, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def server(database, port=8765, *, landing=None):
    http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    http.database = database
    http.landing = landing
    return http


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--landing", type=Path, help="Local archive directory for bowling spells (default beside database)")
    parser.add_argument(
        "--open", action="store_true", help="Open Explorer in the default browser"
    )
    args = parser.parse_args()
    with server(args.database, args.port, landing=args.landing) as http:
        print(f"http://127.0.0.1:{http.server_port}/", flush=True)
        if args.open:
            import webbrowser

            webbrowser.open(f"http://127.0.0.1:{http.server_port}/")
        http.serve_forever()
