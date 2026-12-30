"""Independent checks of comparison membership and numbers against reconciled tables."""

import hashlib
import re
from collections import defaultdict
from functools import lru_cache

from cricsheet_lakehouse.eligibility import team_key as canonical_team

team_key = lru_cache(maxsize=4096)(canonical_team)

BATTING = {
    "individual_score",
    "losing_score",
    "impact_above_expected",
    "drought_comeback",
}
MATCH_LEVEL = {"multi_century", "opposing_spells"}
LOW = {"early_collapse", "opposing_spells", "low_defence"}


def source_ids(c):
    """Collect source identifiers, including compound innings/stand keys."""
    found = set()

    def add(value):
        if isinstance(value, str) and value:
            found.add(value.partition("/")[0])

    def walk(obj):
        if isinstance(obj, list):
            for entry in obj:
                walk(entry)
        elif isinstance(obj, dict):
            for k, v in obj.items():
                if k == "match_id":
                    add(v)
                elif k in {
                    "matches",
                    "evidence_ids",
                    "match_ids",
                    "streak_ids",
                    "matches_in_scope",
                    "peer_match_ids",
                    "peer_ids",
                    "meeting_ids",
                    "recent_ids",
                    "tied_ids",
                    "source_revisions",
                } and isinstance(v, (list, dict)):
                    for key in v:
                        add(key)
                elif k in {"higher_ids", "closest"} and isinstance(v, list):
                    for row in v:
                        if isinstance(row, (list, tuple)) and len(row) == 3:
                            add(row[2])
                if isinstance(v, (dict, list)):
                    walk(v)

    walk(c)
    return found


def verify_rank(record, rows, low):
    # Rows contain a value, a start date and an independent observation key.
    value = record["value"]
    better = sum(v < value if low else v > value for v, _, _ in rows)
    ties = sum(v == value for v, _, _ in rows)
    membership = hashlib.sha256(
        "\n".join(key for _, _, key in rows).encode()
    ).hexdigest()
    dates = [dt for _, dt, _ in rows]
    expected = {
        "prior": len(rows),
        "denominator": len(rows) + 1,
        "rank": better + 1,
        "prior_ties": ties,
        "order": "lowest" if low else "highest",
        "membership": membership,
        "first": min(dates, default=None),
        "last": max(dates, default=None),
    }
    return [k for k, v in expected.items() if record.get(k) != v]


class Pools:
    def __init__(self, db, baseline=False):
        self.db = db
        self.baseline = baseline
        db.execute("""CREATE TEMP TABLE IF NOT EXISTS audit_games AS
            SELECT m.*,d.end_date,c.venue_key,c.canonical_format,a.team batting,
              (m.balls_per_over=6 AND m.result='win' AND t.method IS NULL AND t.target_runs=a.runs+1
               AND t.scheduled=t.target_overs AND a.runs<>b.runs
               AND m.winner=CASE WHEN a.runs>b.runs THEN a.team ELSE b.team END
               AND t.scheduled=CASE c.canonical_format WHEN 'T20' THEN 20 WHEN 'IT20' THEN 20
                   WHEN 'ODI' THEN 50 WHEN 'ODM' THEN 50 END) regular
            FROM matches m JOIN match_dates d USING(match_id) JOIN match_context c USING(match_id)
            LEFT JOIN chase_targets t USING(match_id)
            LEFT JOIN innings a ON a.match_id=m.match_id AND a.number=1 AND NOT a.forfeited
            LEFT JOIN innings b ON b.match_id=m.match_id AND b.number=2 AND NOT b.forfeited
            WHERE d.end_date>=m.date AND NOT EXISTS
              (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)""")
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS temp.audit_mid ON audit_games(match_id)"
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS temp.audit_scope ON audit_games(gender,level,canonical_format,balls_per_over)"
        )
        self.games = {
            r["match_id"]: dict(r) for r in db.execute("SELECT * FROM audit_games")
        }

    @lru_cache(maxsize=12)
    def observations(self, scope, metric):
        where = (
            "g.gender=? AND g.level=? AND g.canonical_format=? AND g.balls_per_over=?"
        )
        joins = " FROM audit_games g JOIN innings i USING(match_id) "
        query = "SELECT g.match_id,i.number,i.team,i.opponent,"
        params = list(scope)
        if metric in MATCH_LEVEL:
            if metric == "multi_century":
                body = """count(CASE WHEN f.batted AND f.runs>=100 THEN 1 END),max(f.wickets)"""
            else:
                minimum = (
                    24 if scope[2] in ("T20", "IT20") else 48 if self.baseline else 60
                )
                body = f"""min(CASE WHEN f.number=1 AND f.legal_balls>={minimum} THEN f.conceded END)+
                       min(CASE WHEN f.number=2 AND f.legal_balls>={minimum} THEN f.conceded END), NULL"""
            query = f"""SELECT g.match_id,NULL,NULL,NULL,{body} FROM audit_games g
                LEFT JOIN innings i ON i.match_id=g.match_id AND NOT i.forfeited
                LEFT JOIN figures f ON f.match_id=i.match_id AND f.number=i.number
                WHERE {where} GROUP BY g.match_id ORDER BY g.date,g.match_id"""
        else:
            extra = ""
            if metric in ("bat", "wicket_haul", "drought_comeback"):
                body = "f.wickets" if metric == "wicket_haul" else "f.runs"
                query += body + ",f.player_id,f.player"
                joins += " JOIN figures f USING(match_id,number)"
                extra = (
                    " AND (f.wickets OR f.legal_balls)"
                    if metric == "wicket_haul"
                    else " AND f.batted"
                )
                order = "f.player_id"
            elif metric == "big_stand":
                query += "p.runs,'stand'||p.stand,NULL"
                joins += " JOIN partnerships p USING(match_id,number)"
                order = "p.stand"
            elif metric in ("early_collapse", "late_surge"):
                a, b = (1, 6) if metric == "early_collapse" else (15, 20)
                query += ("x.score" if a == 1 else "x.score-y.score") + ",NULL,NULL"
                joins += f" JOIN progression x ON x.match_id=i.match_id AND x.number=1 AND x.over_number={b}"
                if a == 15:
                    joins += " JOIN progression y ON y.match_id=i.match_id AND y.number=1 AND y.over_number=15"
                extra = f""" AND g.regular AND i.number=1 AND (SELECT count(*) FROM progression z
                   WHERE z.match_id=g.match_id AND z.number=1 AND z.over_number BETWEEN {a} AND {b}
                   AND z.legal=6*z.over_number)=6"""
                if a == 1:
                    extra += " AND x.fallen>=3"
                order = "i.number"
            else:
                query += "i.runs,NULL,NULL"
                extra = (
                    " AND i.number=1 AND g.regular AND g.winner"
                    + ("=" if metric == "low_defence" else "<>")
                    + "i.team"
                )
                order = "i.number"
            query += (
                joins
                + " WHERE "
                + where
                + " AND NOT i.forfeited"
                + extra
                + " ORDER BY g.date,g.match_id,i.number,"
                + order
            )
        values = []
        by_player = defaultdict(list)
        for row in self.db.execute(query, params):
            mid, n, team, opp, v, pid = row[:6]
            if v is None:
                continue
            key = mid if n is None else f"{mid}/{n}" + ("/" + str(pid) if pid else "")
            entry = (self.games[mid], key, team, opp, v, pid, row[-1])
            if metric == "drought_comeback":
                by_player[pid].append(entry)
            else:
                values.append(entry)
        for seq in by_player.values():
            last = -1
            for idx, e in enumerate(seq):
                if e[4] >= 50:
                    if idx - last > 10:
                        values.append((*e[:4], idx - last - 1, *e[5:]))
                    last = idx
        return values

    @lru_cache(maxsize=4)
    def positions(self, scope):
        # Identify entry order by the first recorded stand of each batter.
        where = (
            "g.gender=? AND g.level=? AND g.canonical_format=? AND g.balls_per_over=?"
        )
        slots = {}
        last = None
        for mid, n, a, b in self.db.execute(
            """SELECT p.match_id,p.number,p.first_batter,p.second_batter
                FROM partnerships p JOIN audit_games g USING(match_id) WHERE """
            + where
            + " ORDER BY p.match_id,p.number,p.stand",
            scope,
        ):
            if last != (mid, n):
                seen = set()
            last = mid, n
            fresh = {a, b} - seen
            for name in fresh:
                slots[mid, n, name] = (
                    "opener" if not seen else len(seen) + 1 if len(fresh) == 1 else None
                )
            seen.update(fresh)
        return slots

    def ranks(self, c):
        ev = c["evidence"][0]
        mid = c["subject"]
        g = self.games[mid]
        scope = (g["gender"], g["level"], g["canonical_format"], g["balls_per_over"])
        topic = c["topic"]
        metric = "bat" if topic in BATTING - {"drought_comeback"} else topic
        ranks = c["history"]
        pid = c.get("player_id")
        n = ev["innings"]
        team = opp = None
        if n:
            team, opp = self.db.execute(
                "SELECT team,opponent FROM innings WHERE match_id=? AND number=?",
                (mid, n),
            ).fetchone()
        slots = self.positions(scope) if "position" in ranks else None
        if slots is not None:
            player = self.db.execute(
                "SELECT player FROM figures WHERE match_id=? AND number=? AND player_id=?",
                (mid, n, pid),
            ).fetchone()[0]
            position = slots.get((mid, n, player))
        sample = defaultdict(list)
        reverse = topic in ("wicket_haul", "high_chase")
        for p, key, side, rival, value, who, name in self.observations(scope, metric):
            if p["end_date"] >= g["date"]:
                continue
            row = (value, p["date"], key)
            same = p["competition"] == g["competition"]
            sample["format"].append(row)
            if same:
                sample["competition"].append(row)
                if p["season"] == g["season"]:
                    sample["season"].append(row)
            in_group = same or g["level"] == "international"
            if in_group and g["venue_key"] == p["venue_key"]:
                sample["venue"].append(row)
            if metric == "multi_century":
                sample["centuries and five-wicket haul"].append(
                    row if (who or 0) >= 5 else (0, *row[1:])
                )
            if metric in MATCH_LEVEL:
                continue
            if in_group:
                for label, s1, s2 in (
                    ("opposition" if reverse else "team", side, team),
                    ("team" if reverse else "opposition", rival, opp),
                ):
                    if team_key(p["competition"], s1) == team_key(g["competition"], s2):
                        sample[label].append(row)
            if who == pid:
                sample["career"].append(row)
                if rival == opp:
                    sample["player vs opposition"].append(row)
            if metric == "bat":
                number = int(key.split("/")[1])
                if (
                    slots is not None
                    and slots.get((p["match_id"], number, name)) == position
                ):
                    sample["position"].append(row)
                if p["winner"] == rival and p["result"] == "win":
                    sample["losing scores"].append(row)
                    if same:
                        sample["competition losing scores"].append(row)
                if number == 2 and p["regular"] and p["winner"] == side:
                    sample["successful chase"].append(row)
        # Retain only small verification results, never hundreds of entire pools.
        return {k: verify_rank(v, sample[k], topic in LOW) for k, v in ranks.items()}

    def comparison(self, c):
        comp = c["comparison"]
        mid = c["subject"]
        n = comp["innings"]
        topic = c["topic"]
        line = self.db.execute(
            """SELECT runs,balls,conceded,legal_balls FROM figures
         WHERE match_id=? AND number=? AND player_id=?""",
            (mid, n, c.get("player_id")),
        ).fetchone()
        kind = topic == "wicketless_control"
        if kind:
            if not line:
                return False
            val = "f.conceded"
            join = "JOIN figures f USING(match_id,number)"
            end = f"f.legal_balls={line[3]} AND f.wickets=0 AND i.legal_balls-f.legal_balls>=36 AND f.team=i.opponent"
            order = ",f.player_id"
        else:
            col = "partnerships" if topic == "partnership" else "figures"
            val = f"(SELECT max(x.runs) FROM {col} x WHERE x.match_id=m.match_id AND x.number=i.number)"
            join = ""
            end = "i.runs>=100 AND i.legal_balls>0"
            order = ""
        sql = f"""SELECT m.match_id,{val},i.runs FROM matches m JOIN matches target
            ON target.match_id=? AND m.competition=target.competition AND m.gender=target.gender
            AND m.level=target.level AND m.format=target.format AND m.balls_per_over=target.balls_per_over
            JOIN match_dates d ON d.match_id=m.match_id JOIN innings i ON i.match_id=m.match_id
            JOIN chase_targets t ON t.match_id=m.match_id JOIN innings a ON a.match_id=m.match_id AND a.number=1
            {join} WHERE d.end_date<target.date AND m.result IN ('win','tie') AND t.method IS NULL
            AND t.scheduled=CASE WHEN m.format='T20' THEN 20 ELSE 50 END
            AND t.scheduled=t.target_overs AND t.target_runs=a.runs+1 AND NOT a.forfeited
            AND i.number=? AND NOT i.forfeited AND {end}
            ORDER BY m.date DESC,m.match_id DESC{order} LIMIT 50"""
        records = self.db.execute(sql, (mid, n)).fetchall()
        if [r[0] for r in records] != comp["evidence_ids"]:
            return False
        if kind:
            hits = sum(v <= line[2] for _, v, _ in records)
        elif topic == "partnership":
            amount = re.search(r"(?:added|put on) (\d+)", c["summary"])
            if not amount:
                return False
            runs = int(amount[1])
            hits = sum(v >= runs for _, v, _ in records)
        else:
            if not line:
                return False
            total = self.db.execute(
                "SELECT runs FROM innings WHERE match_id=? AND number=?", (mid, n)
            ).fetchone()[0]
            hits = sum(v * total >= line[0] * t for _, v, t in records)
        return hits == comp["hits"] and len(records) == comp["sample"]
