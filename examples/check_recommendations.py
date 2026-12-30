"""Verify the factual core of selected stories without calling any generator."""

import hashlib
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from zipfile import ZipFile

from examples.audit_models import impact, repeat
from examples.audit_pools import Pools, source_ids
from examples.benchmark_plan import database, digest


def check_scope(c, day, ends):
    problems = []
    ids = source_ids(c)
    if not ids or not c.get("summary") or not c.get("date"):
        problems.append("missing evidence")
    if any(not ends.get(mid) for mid in ids):
        problems.append("unknown cited game")
    if c.get("date", "") >= day or any(ends.get(mid, "") >= day for mid in ids):
        problems.append("cutoff")
    if any(
        h.get("last") and h["last"] >= c["date"] for h in c.get("history", {}).values()
    ):
        problems.append("historical boundary")
    if c["score"] != sum(c["points"].values()):
        problems.append("editorial arithmetic")
    if "selection_score" in c and c["selection_score"] != c["score"] + sum(
        c["adjustments"].values()
    ):
        problems.append("selection arithmetic")
    return problems


def check_claim(c, checks):
    text = " ".join(
        c.get(key, "") or "" for key in ("headline", "summary", "why_selected")
    )
    if re.search(
        r"\b(all[- ]time|world record|first[- ]ever|best ever|worst ever)\b", text, re.I
    ):
        return "unqualified absolute"
    text = text.replace(
        "longest scoreless sequence in the first six overs", "scoreless sequence"
    )
    if not c.get("is_record") and not re.search(
        r"\b(record|first recorded|highest|lowest|largest|longest|maiden|rank 1 of)\b",
        text,
        re.I,
    ):
        return "no claim detected"
    if (
        c.get("topic") == "drought_comeback"
        and "recorded" in text.lower()
        and c["evidence"][0].get("maiden_fifty")
    ):
        return "archive scope"
    if any(
        h["rank"] == 1 and key in checks and not checks[key]
        for key, h in c.get("history", {}).items()
        if key
        in (
            "competition",
            "format",
            "competition losing scores",
            "centuries and five-wicket haul",
            "successful chase",
        )
    ):
        return "archive scope"
    if (c.get("calculation") or {}).get("record_sample"):
        return "model record sample"
    return "review wording"


class Audit:
    def __init__(self, out, root, stack):
        self.db = stack.enter_context(
            closing(database(out / "inputs" / "analytics.sqlite"))
        )
        self.db.row_factory = sqlite3.Row
        self.store = stack.enter_context(
            closing(database(out / "inputs" / "insights.sqlite"))
        )
        self.pools = Pools(self.db)
        self.ends = dict(self.db.execute("SELECT match_id,end_date FROM match_dates"))
        plan = json.loads((out / "plan.json").read_text())
        self.archives = [
            stack.enter_context(ZipFile(root / "landing" / name / "source.zip"))
            for name in plan["archives"]
        ]
        raw = json.loads((out / "sources.json").read_text())
        if (
            raw["plan"] != digest(out / "plan.json")
            or raw["failures"]
            or raw["missing_reference"]
            or raw["unavailable"]
        ):
            raise ValueError("Reconcile raw inputs first")

    def document(self, mid):
        for z in self.archives:
            if mid + ".json" in z.NameToInfo:
                raw = z.read(mid + ".json")
                if hashlib.sha256(raw).hexdigest() == self.pools.games[mid]["sha256"]:
                    return json.loads(raw)
        raise ValueError("Missing source " + mid)

    def player(self, mid, n, pid):
        return self.db.execute(
            "SELECT * FROM figures WHERE match_id=? AND number=? AND player_id=?",
            (mid, n, pid),
        ).fetchone()

    def core(self, c, day):
        """True or False for a tested core, None for uncovered types."""
        mid = c["subject"]
        topic = c["topic"]
        ev = (c.get("evidence") or [{}])[0]
        calc = c.get("calculation") or {}
        text = c.get("headline") or c["summary"]
        n = ev.get("innings")
        if topic == "repeat_pattern":
            return repeat(self.db, c, day)
        if topic == "player_matchup":
            sums = Counter()
            for game in c["matches"]:
                seen = False
                for bowler, r, b, w in self.db.execute(
                    "SELECT bowler_id,runs,balls,dismissals FROM duels WHERE match_id=? AND batter_id=?",
                    (game, ev["batter_id"]),
                ):
                    key = "" if bowler == ev["bowler_id"] else "other_"
                    if not key:
                        seen = True
                    for field, v in zip(
                        ("runs", "balls", "dismissals"), (r, b, w), strict=True
                    ):
                        sums[key + field] += v
                if not seen:
                    return False
            return (
                len(set(c["matches"])) == len(c["matches"]) == ev["games"]
                and all(ev[k] == v for k, v in sums.items())
                and all(
                    round(100 * sums[p + "runs"] / sums[p + "balls"], 1) == ev[p + "sr"]
                    for p in ("", "other_")
                )
            )
        if topic == "form_cycle":
            rows = self.db.execute(
                """SELECT f.runs,f.balls,f.outs FROM figures f JOIN matches m USING(match_id)
               WHERE f.batted AND f.player_id=? AND f.match_id IN (SELECT value FROM json_each(?))
               ORDER BY m.date DESC,m.match_id DESC,f.number DESC""",
                (calc["player_id"], json.dumps(c["matches"])),
            ).fetchall()
            recent = calc["latest_window"]
            return len(rows) == calc["career_innings"] and all(
                sum(row[i] for row in rows[: recent["innings"]]) == recent[key]
                for i, key in enumerate(("runs", "balls", "outs"))
            )
        if topic == "impact_above_expected":
            inn = self.document(mid)["innings"][calc["innings"] - 1]
            if not impact(self.db, self.pools.games[mid], calc, inn):
                return False
            p = self.player(mid, calc["innings"], calc["player_id"])
            if calc.get("record_sample"):
                g = self.pools.games[mid]
                records = list(
                    self.db.execute(
                        """SELECT f.match_id,f.runs FROM figures f JOIN audit_games a USING(match_id)
                   WHERE f.batted AND a.competition=? AND a.level=? AND a.format=? AND a.gender=? AND a.balls_per_over=6
                   AND (a.end_date<? OR a.match_id=?)""",
                        (
                            g["competition"],
                            g["level"],
                            g["format"],
                            g["gender"],
                            g["date"],
                            mid,
                        ),
                    )
                )
                if {r[0] for r in records} != set(
                    calc["record_sample"]["matches"]
                ) or max(r[1] for r in records) != calc["runs"]:
                    return False
            if calc["role"] == "batting":
                return (p["runs"], p["balls"], not p["outs"]) == (
                    calc["runs"],
                    calc["balls"],
                    calc["not_out"],
                ) and abs(calc["runs"] - calc["expected_runs"] - calc["rae"]) <= 0.101
            team_runs = sum(
                d["runs"]["total"]
                for over in inn["overs"]
                for d in over["deliveries"]
                if d["bowler"] == calc["player"]
            )
            return (team_runs, p["legal_balls"], p["wickets"]) == (
                calc["runs_allowed"],
                calc["legal_balls"],
                calc["wickets"],
            ) and abs(
                calc["expected_runs"]
                - team_runs
                + calc["wicket_value"]
                - calc["impact"]
            ) <= 0.151
        if topic == "turning_point_wpa":
            turn = calc["turning_point"]
            prog = self.progression(mid, turn["innings"])
            after = prog[turn["over"]]
            before = prog[turn["over"] - 1]
            return (
                after == (turn["score"], turn["fallen"])
                and (after[0] - before[0], after[1] - before[1])
                == (turn["runs"], turn["wickets"])
                and abs(
                    turn["wp_bat1_after"] - turn["wp_bat1_before"] - turn["wpa_bat1"]
                )
                < 0.00016
            )
        if c["kind"] == "match":
            data = json.loads(
                self.store.execute(
                    "SELECT payload FROM latest WHERE subject=? AND kind='match'",
                    (mid,),
                ).fetchone()[0]
            )
            lead = data["insights"][c["rank"] - 1]
            if (
                lead["topic"] != topic
                or data["sha256"] != self.pools.games[mid]["sha256"]
            ):
                return False
            n = lead["innings"]
            if topic == "partnership":
                row = self.db.execute(
                    "SELECT runs,legal_balls FROM partnerships WHERE match_id=? AND number=? AND stand=?",
                    (mid, n, lead["stand"]),
                ).fetchone()
                return (
                    tuple(row) == (lead["runs"], lead["legal_balls"])
                    and str(lead["runs"]) in c["summary"]
                )
            if topic in {"batting_share", "wicketless_control"}:
                p = self.player(mid, n, lead["player_id"])
                if topic == "batting_share":
                    total = self.db.execute(
                        "SELECT runs FROM innings WHERE match_id=? AND number=?",
                        (mid, n),
                    ).fetchone()[0]
                    return (p["runs"], p["balls"], total) == (
                        lead["runs"],
                        lead["balls_faced"],
                        lead["team_runs"],
                    )
                return (p["conceded"], p["legal_balls"], p["wickets"]) == (
                    lead["conceded"],
                    lead["legal_balls"],
                    0,
                )
            if topic == "wicket_cluster":
                m = re.search(
                    r"(\d+) wickets for (\d+) runs in overs (\d+) and (\d+)", text
                )
                if not m:
                    return None
                w, r, lo, hi = map(int, m.groups())
                prog = self.progression(mid, n)
                return (
                    prog[hi][1] - prog[lo - 1][1],
                    prog[hi][0] - prog[lo - 1][0],
                ) == (w, r)
        if topic == "rebuild":
            inns = self.document(mid)["innings"]
            for inn in inns:
                vals = [
                    d["runs"]["batter"]
                    for o in inn["overs"]
                    for d in o["deliveries"]
                    if d["batter"] == calc["player"]
                    and "wides" not in d.get("extras", {})
                ]
                k = calc["n"]
                if len(vals) >= 2 * k and (sum(vals[:k]), sum(vals[k : k * 2])) == (
                    calc["early"],
                    calc["late"],
                ):
                    return True
            return False
        if c["kind"] != "archive":
            return None
        if ev.get("sha256") != self.pools.games[mid]["sha256"]:
            return False
        values = {
            r["value"]
            for k, r in c.get("history", {}).items()
            if k != "centuries and five-wicket haul"
        }
        if topic in {"individual_score", "losing_score", "drought_comeback"}:
            p = self.player(mid, n, c["player_id"])
            g = self.pools.games[mid]
            past = self.db.execute(
                """SELECT f.runs FROM audit_games x JOIN figures f USING(match_id)
                JOIN innings i USING(match_id,number) WHERE x.end_date<? AND f.player_id=? AND f.batted
                AND NOT i.forfeited AND x.level=? AND x.gender=? AND x.canonical_format=? AND x.balls_per_over=?
                ORDER BY x.date DESC,x.match_id DESC,f.number DESC""",
                (
                    g["date"],
                    c["player_id"],
                    g["level"],
                    g["gender"],
                    g["canonical_format"],
                    g["balls_per_over"],
                ),
            ).fetchall()
            dry = next((i for i, row in enumerate(past) if row[0] >= 50), len(past))
            target = dry if topic == "drought_comeback" else p["runs"]
            return (
                (p["runs"], p["balls"]) == (ev["runs"], ev["balls"])
                and (not values or values == {target})
                and (sum(v[0] for v in past), len(past), dry)
                == (ev["prior_runs"], ev["prior_innings"], ev["previous_below_50"])
                and (topic != "losing_score" or g["winner"] == p["opponent"])
                and (
                    topic != "drought_comeback"
                    or (
                        ev["drought_length"] == dry
                        and ev["maiden_fifty"] == (dry == len(past))
                    )
                )
            )
        if topic == "big_stand":
            best = self.db.execute(
                "SELECT max(runs) FROM partnerships WHERE match_id=? AND number=?",
                (mid, n),
            ).fetchone()[0]
            return values == {best} and str(best) in text
        if topic == "wicket_haul":
            p = self.player(mid, n, c["player_id"])
            return (
                values == {p["wickets"]}
                and f"{p['wickets']} for {p['conceded']}" in text
            )
        if topic == "bowling_pair":
            pair = [self.player(mid, n, pid) for pid in ev["bowler_ids"]]
            return all(
                sum(p[field] for p in pair) == ev["pair_" + key]
                for field, key in [
                    ("legal_balls", "balls"),
                    ("wickets", "wickets"),
                    ("conceded", "conceded"),
                ]
            )
        if topic == "multi_century":
            cnt, haul = self.db.execute(
                "SELECT sum(runs>=100),max(wickets) FROM figures WHERE match_id=?",
                (mid,),
            ).fetchone()
            return (cnt, haul >= 5) == (
                ev["centuries_count"],
                bool(ev["five_wicket_hauls"]),
            ) and values == {cnt}
        if topic == "opposing_spells":
            spells = [
                self.player(mid, i, s["player_id"])
                for i, s in enumerate(ev["spells"], 1)
            ]
            if any(x is None for x in spells):
                return False
            dots = boundaries = 0
            for p, inn in zip(spells, self.document(mid)["innings"][:2], strict=True):
                for o in inn["overs"]:
                    for d in o["deliveries"]:
                        if d["bowler"] == p["player"]:
                            dots += d["runs"]["total"] == 0 and not (
                                {"wides", "noballs"} & d.get("extras", {}).keys()
                            )
                            boundaries += d["runs"]["batter"] in (4, 6) and not d[
                                "runs"
                            ].get("non_boundary", False)
            return (
                (dots, boundaries) == (ev["combined_dots"], ev["combined_boundaries"])
                and values == {sum(p["conceded"] for p in spells)}
                and all(
                    sum(p[field] for p in spells) == ev["combined_" + field]
                    for field in ("legal_balls", "wickets", "conceded")
                )
            )
        if topic in ("early_collapse", "late_surge"):
            prog = self.progression(mid, 1)
            return values == {
                prog[6][0] if topic == "early_collapse" else prog[20][0] - prog[15][0]
            }
        if topic in ("low_defence", "high_chase"):
            return values == {
                self.db.execute(
                    "SELECT runs FROM innings WHERE match_id=? AND number=1", (mid,)
                ).fetchone()[0]
            }
        return None

    def progression(self, mid, n):
        return {
            0: (0, 0),
            **{
                o: (r, w)
                for o, r, w in self.db.execute(
                    "SELECT over_number,score,fallen FROM progression WHERE match_id=? AND number=?",
                    (mid, n),
                )
            },
        }

    def check(self, c, day):
        issues = check_scope(c, day, self.ends)
        ranks = self.pools.ranks(c) if c.get("history") else {}
        errors = {k: v for k, v in ranks.items() if v}
        if errors:
            issues.append("rank")
        if c.get("comparison") and not self.pools.comparison(c):
            issues.append("comparison")
        result = self.core(c, day)
        if result is False:
            issues.append("core")
        claim = check_claim(c, ranks)
        if claim == "unqualified absolute" or (
            c.get("is_record") and claim == "review wording"
        ):
            issues.append("unsupported record")
        return dict(
            day=day,
            topic=c["topic"],
            subject=c["subject"],
            headline=c.get("headline") or c["summary"],
            issues=issues,
            core=result,
            rank_errors=errors,
            ranks=len(ranks),
            limited_comparison=bool(c.get("comparison")),
            sources=len(source_ids(c)),
            claim=claim,
            record_flag=bool(c.get("is_record")),
        )
