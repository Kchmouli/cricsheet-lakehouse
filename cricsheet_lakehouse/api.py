"""Read-only cricket analytics API for local clients."""

import argparse
import json
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

SCOPE = "level,format,gender,balls_per_over"
FILTERS = {
    "year",
    "level",
    "format",
    "season",
    "match_id",
    "competition",
    "gender",
    "venue",
}


def query(db, path, params):
    params = dict(params)
    limit = int(params.pop("limit", "50"))
    offset = int(params.pop("offset", "0"))
    if not 1 <= limit <= 500 or not 0 <= offset <= 1000000:
        raise ValueError("Invalid pagination")
    allowed = FILTERS
    if path == "/v1/matches":
        sql = "SELECT m.* FROM matches m"
        order = "date DESC,match_id"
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
    elif path == "/v1/players":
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
    else:
        raise LookupError("Unknown route")
    if not params.keys() <= allowed:
        raise ValueError("Unknown filter")
    if params:
        sql += " WHERE " + " AND ".join(f"{key}=?" for key in params)
    if path == "/v1/players":
        sql += " GROUP BY player_id," + SCOPE
    if path == "/v1/competitions":
        sql += " GROUP BY competition," + SCOPE
    cursor = db.execute(
        sql + " ORDER BY " + order + " LIMIT ? OFFSET ?",
        (*params.values(), limit, offset),
    )
    return [dict(row) for row in cursor]


def fetch(file, path, params):
    with closing(
        sqlite3.connect(file.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    ) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        row = db.execute("SELECT version FROM checkpoint").fetchone()
        if not row:
            raise sqlite3.DatabaseError("Missing snapshot")
        return {"version": row[0], "rows": query(db, path, params)}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            url = urlsplit(self.path)
            items = parse_qsl(url.query, keep_blank_values=True, max_num_fields=16)
            if len(items) != len(dict(items)):
                raise ValueError("Duplicate filter")
            response = fetch(self.server.database, url.path, dict(items))
            status = 200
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


def server(database, port=8765):
    http = HTTPServer(("127.0.0.1", port), Handler)
    http.database = database
    return http


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with server(args.database, args.port) as http:
        print(f"http://127.0.0.1:{http.server_port}/v1/competitions", flush=True)
        http.serve_forever()
