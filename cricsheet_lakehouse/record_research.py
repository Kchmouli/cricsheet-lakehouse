"""Archive research cards. No posts, approvals or changes to the catalog."""

import argparse
import hashlib
import heapq
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from zipfile import BadZipFile

from .benchmarks import CREDIT
from .descriptive_analytics import reconstruct_batting_order
from .discover import sources
from .eligibility import team_key
from .player_names import load_player_names, resolve_name
from .timing import india_today
from .wickets import NOT_OUT

side_key = lru_cache(maxsize=4096)(team_key)


def rows(db, sql, args=()):
    cur = db.cursor()
    cur.row_factory = sqlite3.Row
    return cur.execute(sql, args)


def rank(value, sample, *, low=False, members=False):
    """Sample contains strictly prior (value, start date, evidence key) triples."""
    if not sample:
        return None
    better_rows = [row for row in sample if (row[0] < value if low else row[0] > value)]
    better = len(better_rows)
    ties = [key for v, _, key in sample if v == value]
    dates = [d for _, d, _ in sample]
    keys = [key for _, _, key in sample]
    higher_ids = (
        sorted(better_rows, key=lambda x: (x[0] if low else -x[0], x[1], x[2]))[:5]
        if 0 < better <= 5
        else []
    )
    return dict(
        value=value,
        order="lowest" if low else "highest",
        rank=1 + better,
        prior=len(sample),
        denominator=len(sample) + 1,
        prior_ties=len(ties),
        first=min(dates),
        last=max(dates),
        tied_ids=ties[:5],
        higher_ids=higher_ids,
        closest=heapq.nsmallest(3, sample, key=lambda x: abs(x[0] - value)),
        coverage="available archive",
        membership=hashlib.sha256("\n".join(keys).encode()).hexdigest(),
        **({"evidence_ids": keys} if members else {}),
    )


def _rank_bucket(value, entries, cutoff_date, *, low=False, members=False):
    """Exact rank() on pre-indexed (end_date, value, start_date, key) entries in original order."""
    sample = [(v, d, k) for ed, v, d, k in entries if ed < cutoff_date]
    return rank(value, sample, low=low, members=members)


def _rank_cached(value, sample, first, last, membership, *, low=False, members=False):
    """Exact rank() reusing pre-sliced sample, date span, and membership digest."""
    if not sample:
        return None
    if low:
        better_rows = [row for row in sample if row[0] < value]
    else:
        better_rows = [row for row in sample if row[0] > value]
    better = len(better_rows)
    ties = [key for v, _, key in sample if v == value]
    higher_ids = (
        sorted(better_rows, key=lambda x: (x[0] if low else -x[0], x[1], x[2]))[:5]
        if 0 < better <= 5
        else []
    )
    out = dict(
        value=value,
        order="lowest" if low else "highest",
        rank=1 + better,
        prior=len(sample),
        denominator=len(sample) + 1,
        prior_ties=len(ties),
        first=first,
        last=last,
        tied_ids=ties[:5],
        higher_ids=higher_ids,
        closest=heapq.nsmallest(3, sample, key=lambda x: abs(x[0] - value)),
        coverage="available archive",
        membership=membership,
    )
    if members:
        out["evidence_ids"] = [key for _, _, key in sample]
    return out


def match_rows(db, before):
    # A catalog start date alone cannot establish that a Test had ended.
    return list(
        rows(
            db,
            """
        SELECT m.*, d.end_date, c.venue_key, c.canonical_format, c.stage,
               t.method, t.target_overs, t.target_runs, t.scheduled,
               a.team first_team, b.team second_team,
               a.runs first_runs, b.runs second_runs, b.legal_balls chase_balls
        FROM matches m JOIN match_dates d USING(match_id) JOIN match_context c USING(match_id)
        LEFT JOIN chase_targets t USING(match_id)
        LEFT JOIN innings a ON a.match_id=m.match_id AND a.number=1 AND a.forfeited=0
        LEFT JOIN innings b ON b.match_id=m.match_id AND b.number=2 AND b.forfeited=0
        WHERE d.end_date<? AND d.end_date>=m.date AND NOT EXISTS
          (SELECT 1 FROM lineup_conflicts x WHERE x.match_id=m.match_id)
        ORDER BY m.date,m.match_id""",
            (before.isoformat(),),
        )
    )


def standard(m):
    quota = {"T20": 20, "IT20": 20, "ODI": 50, "ODM": 50}.get(m["canonical_format"])
    return bool(
        quota
        and m["balls_per_over"] == 6
        and m["result"] == "win"
        and m["winner"]
        and m["method"] is None
        and m["scheduled"] == m["target_overs"] == quota
        and m["first_runs"] is not None
        and m["target_runs"] == m["first_runs"] + 1
        and m["second_runs"] is not None
        and m["first_runs"] != m["second_runs"]
        and m["winner"]
        == (m["first_team"] if m["first_runs"] > m["second_runs"] else m["second_team"])
    )


def complete(cuts, start, end):
    return all(n in cuts and cuts[n][2] == n * 6 for n in range(start, end + 1))


QUALIFICATIONS = {
    "multi_century": "Individual centuries (100+ runs) recorded in a single match across all non-forfeited regulation innings.",
    "centuries and five-wicket haul": "Recorded matches featuring both individual centuries and at least one five-wicket haul.",
    "drought_comeback": "Consecutive recorded innings below 50 immediately preceding a 50+ score in the same format pool (droughts of 10+ innings).",
    "opposing_spells": "Lowest combined bowler-charged runs by opposing bowlers with at least 24 legal balls each in T20/IT20 or 60 each in ODI/ODM.",
    "wicket_haul": "Bowler wickets per innings, including spells with at least one legal ball or wicket.",
    "big_stand": "Runs in a recorded partnership, including extras during the stand.",
    "low_defence": "First-innings runs successfully defended in standard, unadjusted games.",
    "high_chase": "First-innings runs successfully chased in standard, unadjusted games.",
    "early_collapse": "First-innings runs after six complete overs with at least three wickets down in standard T20s.",
    "late_surge": "First-innings runs in overs 16–20 with 90 legal balls at 15 and six in each remaining over in standard T20s.",
}


def spell_minimum(fmt):
    return {"T20": 24, "IT20": 24, "ODI": 60, "ODM": 60}.get(fmt, 0)


def _overs_text(legal_balls):
    full, rem = divmod(int(legal_balls), 6)
    return f"{full}.{rem}" if rem else str(full)


def bowling_detail(inn, name):
    """Exact bowler-charged runs, dots, boundaries conceded and dismissed batters from raw deliveries."""
    legal = charged = dots = fours = sixes = wickets = 0
    dismissed = []
    for over in inn["overs"]:
        for ball in over["deliveries"]:
            if ball["bowler"] != name:
                continue
            ex = ball.get("extras", {})
            bat_runs = ball["runs"]["batter"]
            is_legal = "wides" not in ex and "noballs" not in ex
            legal += is_legal
            charged += bat_runs + ex.get("wides", 0) + ex.get("noballs", 0)
            if is_legal and ball["runs"]["total"] == 0:
                dots += 1
            if not ball["runs"].get("non_boundary"):
                fours += bat_runs == 4
                sixes += bat_runs == 6
            for w in ball.get("wickets", []):
                if w["kind"] in CREDIT:
                    wickets += 1
                    dismissed.append(w["player_out"])
    return {
        "legal_balls": legal,
        "charged_runs": charged,
        "dots": dots,
        "fours": fours,
        "sixes": sixes,
        "boundaries": fours + sixes,
        "wickets": wickets,
        "dismissed": dismissed,
    }


def phase_batters(inn, start, stop):
    """Top batter scoring contributions within overs start..stop (1-based)."""
    runs, balls, outs = Counter(), Counter(), Counter()
    for over in inn["overs"]:
        if not start <= over["over"] + 1 <= stop:
            continue
        for ball in over["deliveries"]:
            bat = ball["batter"]
            runs[bat] += ball["runs"]["batter"]
            if "wides" not in ball.get("extras", {}):
                balls[bat] += 1
            for w in ball.get("wickets", []):
                if w["kind"] not in NOT_OUT and w.get("player_out") == bat:
                    outs[bat] += 1
    return sorted(
        [
            {"player": p, "runs": runs[p], "balls": balls[p], "not_out": outs[p] == 0}
            for p in runs
            if balls[p] > 0
        ],
        key=lambda r: (-r["runs"], r["balls"], r["player"]),
    )


def describe_higher_batting(db, names, higher_ids):
    """Resolve top strictly-higher batting records for automatic 'Who scored more?' answers."""
    items = []
    for val, dt, key in higher_ids or ():
        parts = str(key).split("/")
        if len(parts) != 3:
            continue
        mid, inn_no, pid = parts[0], int(parts[1]), parts[2]
        row = db.execute(
            """SELECT f.player, f.runs, f.balls, f.outs, i.team, i.opponent, t.target_runs
               FROM figures f
               JOIN innings i USING(match_id, number)
               LEFT JOIN chase_targets t USING(match_id)
               WHERE f.match_id=? AND f.number=? AND f.player_id=?""",
            (mid, inn_no, pid),
        ).fetchone()
        if not row:
            continue
        player, runs, balls, outs, team, opp, target = row
        sr = round(100 * runs / balls, 1) if balls else None
        items.append(
            {
                "match_id": mid,
                "date": dt,
                "player_id": pid,
                "player": resolve_name(player, pid, names),
                "runs": runs,
                "balls": balls,
                "not_out": outs == 0,
                "strike_rate": sr,
                "team": team,
                "opponent": opp,
                "target": target if inn_no == 2 else None,
            }
        )
    return items


def describe_century_matches(db, names, match_keys):
    """Resolve prior multi-century matches for curiosity follow-ups."""
    out = []
    for item in match_keys or ():
        if isinstance(item, (list, tuple)):
            val, dt, mid = item
        else:
            mid = str(item)
            row_m = db.execute("SELECT date FROM matches WHERE match_id=?", (mid,)).fetchone()
            dt = row_m[0] if row_m else ""
            val = None
        m_row = db.execute(
            "SELECT team1, team2, winner, result FROM matches WHERE match_id=?", (mid,)
        ).fetchone()
        if not m_row:
            continue
        cents = db.execute(
            """SELECT player_id, player, team, runs, balls, outs FROM figures
               WHERE match_id=? AND batted=1 AND runs>=100 ORDER BY number, runs DESC""",
            (mid,),
        ).fetchall()
        max_w = db.execute(
            "SELECT MAX(wickets) FROM figures WHERE match_id=?", (mid,)
        ).fetchone()[0] or 0
        out.append(
            {
                "match_id": mid,
                "date": dt,
                "teams": [m_row[0], m_row[1]],
                "centuries_count": val if val is not None else len(cents),
                "had_five_fer": max_w >= 5,
                "centurions": [
                    f"{resolve_name(p, pid, names)} ({r}{'*' if o == 0 else ''} off {b})"
                    for pid, p, _, r, b, o in cents
                ],
            }
        )
    return out


def _possessive(name):
    return f"{name}’" if str(name).endswith(("s", "S")) else f"{name}’s"


def _is_tournament(competition):
    """Exclude bilateral tour labels from multi-edition competition record headlines."""
    if not competition:
        return False
    low = competition.lower()
    return " tour of " not in low and not low.endswith(" tour")


def _format_plain(m):
    gender = "men's" if m["gender"] == "male" else "women's" if m["gender"] == "female" else ""
    fmt = m["canonical_format"]
    if m["level"] == "international":
        label = "T20I" if fmt in ("T20", "IT20") else "ODI" if fmt in ("ODI", "ODM") else fmt
    else:
        label = "T20" if fmt in ("T20", "IT20") else "one-day" if fmt in ("ODI", "ODM") else fmt
    return f"{gender} {label}".strip()


def _join_list(items):
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def scope(m):
    return m["gender"], m["level"], m["canonical_format"], m["balls_per_over"]


def positions(stands):
    # Catalog stand names are unordered. Only infer a number for one new entrant.
    seen = {}
    for a, b in stands:
        fresh = {a, b} - seen.keys()
        slot = "opener" if not seen else len(seen) + 1 if len(fresh) == 1 else None
        seen.update(dict.fromkeys(fresh, slot))
    return seen


class History:
    """One format pool at a time, shared across all selected matches in that pool."""

    def __init__(self, db, matches, members):
        self.matches = matches
        self.members = members
        self.batting = []
        self.by_player = defaultdict(list)
        self.totals = []
        self.openings = []
        self.finishes = []
        self.bowling = []
        self.stands = []
        self.match_centuries = []
        self.match_century_fivefer = []
        self.opposing_spells = []
        self.fifty_droughts = []
        # Pre-indexed batting buckets preserving exact original match/innings order.
        self._bat_all = []
        self._bat_comp = defaultdict(list)
        self._bat_season = defaultdict(list)
        self._bat_team = defaultdict(list)
        self._bat_opp = defaultdict(list)
        self._bat_venue = defaultdict(list)
        self._bat_slot = defaultdict(list)
        self._bat_losing = []
        self._bat_comp_losing = defaultdict(list)
        self._bat_chase = []
        self._bat_player = defaultdict(list)
        self._bat_player_opp = defaultdict(list)
        self._bat_format_cache = {}
        self._inn_keys = {}

        if not matches:
            return
        mids_json = json.dumps([m["match_id"] for m in matches])
        inns_by_mid = defaultdict(list)
        for row in rows(
            db,
            "SELECT * FROM innings WHERE match_id IN (SELECT value FROM json_each(?)) "
            "AND forfeited=0 ORDER BY match_id, number",
            (mids_json,),
        ):
            inns_by_mid[row["match_id"]].append(row)
        stands_by_key = defaultdict(list)
        for row in rows(
            db,
            "SELECT match_id,number,first_batter,second_batter,runs,stand FROM partnerships "
            "WHERE match_id IN (SELECT value FROM json_each(?)) ORDER BY match_id, number, stand",
            (mids_json,),
        ):
            stands_by_key[row["match_id"], row["number"]].append(row)
        figs_by_key = defaultdict(list)
        for row in rows(
            db,
            "SELECT * FROM figures WHERE match_id IN (SELECT value FROM json_each(?)) "
            "ORDER BY match_id, number, player_id",
            (mids_json,),
        ):
            figs_by_key[row["match_id"], row["number"]].append(row)
        prog_by_key = defaultdict(dict)
        t20_mids = [m["match_id"] for m in matches if m["scheduled"] == 20 and standard(m)]
        if t20_mids:
            for mid, n, o, s, w, b in rows(
                db,
                "SELECT match_id,number,over_number,score,fallen,legal FROM progression "
                "WHERE match_id IN (SELECT value FROM json_each(?)) "
                "AND number=1 AND (over_number<=6 OR over_number>=15)",
                (json.dumps(t20_mids),),
            ):
                prog_by_key[mid, n][o] = (s, w, b)

        for m in matches:
            mid = m["match_id"]
            ed = m["end_date"]
            dt = m["date"]
            comp = m["competition"]
            season = m["season"]
            is_club = m["level"] == "club"
            scope_comp = comp if is_club else None
            vkey = m["venue_key"]
            is_std = standard(m)
            centuries_in_match = 0
            max_wkts_in_match = 0
            full_min = spell_minimum(m["canonical_format"])
            best_spell_by_inn = {}
            for i in inns_by_mid.get(mid, ()):
                n = i["number"]
                key = f"{mid}/{n}"
                tk = side_key(comp, i["team"])
                ok = side_key(comp, i["opponent"])
                self._inn_keys[mid, n] = (tk, ok)
                stands = stands_by_key.get((mid, n), ())
                slots = positions([(s["first_batter"], s["second_batter"]) for s in stands])
                for s in stands:
                    self.stands.append((m, i, s["runs"], f"{key}/stand{s['stand']}"))
                inn_losing = m["result"] == "win" and m["winner"] == i["opponent"]
                inn_chase_win = n == 2 and is_std and m["winner"] == i["team"]
                for f in figs_by_key.get((mid, n), ()):
                    pid = f["player_id"]
                    if f["batted"]:
                        v = f["runs"]
                        if v >= 100:
                            centuries_in_match += 1
                        pos = slots.get(f["player"])
                        obs_key = f"{key}/{pid}"
                        record = (m, i, f, pos, obs_key)
                        self.batting.append(record)
                        self.by_player[pid].append(record)
                        entry = (ed, v, dt, obs_key)
                        self._bat_all.append(entry)
                        if comp:
                            self._bat_comp[comp].append(entry)
                            if season:
                                self._bat_season[comp, season].append(entry)
                        self._bat_team[scope_comp, tk].append(entry)
                        self._bat_opp[scope_comp, ok].append(entry)
                        if vkey:
                            self._bat_venue[scope_comp, vkey].append(entry)
                        if pos:
                            self._bat_slot[pos].append(entry)
                        if inn_losing:
                            self._bat_losing.append(entry)
                            if comp:
                                self._bat_comp_losing[comp].append(entry)
                        if inn_chase_win:
                            self._bat_chase.append(entry)
                        self._bat_player[pid].append(entry)
                        self._bat_player_opp[pid, i["opponent"]].append(entry)
                    if f["legal_balls"] or f["wickets"]:
                        if f["wickets"] > max_wkts_in_match:
                            max_wkts_in_match = f["wickets"]
                        self.bowling.append((m, i, f, f"{key}/{pid}"))
                        if full_min and f["legal_balls"] >= full_min:
                            cur_best = best_spell_by_inn.get(n)
                            if cur_best is None or f["conceded"] < cur_best:
                                best_spell_by_inn[n] = f["conceded"]
                if n != 1 or not is_std:
                    continue
                self.totals.append((m, i))
                if m["scheduled"] != 20:
                    continue
                cuts = prog_by_key.get((mid, n), {})
                if complete(cuts, 1, 6):
                    self.openings.append((m, i, *cuts[6][:2]))
                if complete(cuts, 15, 20):
                    self.finishes.append((m, i, cuts[20][0] - cuts[15][0]))
            self.match_centuries.append((m, centuries_in_match, mid))
            self.match_century_fivefer.append(
                (m, centuries_in_match if max_wkts_in_match >= 5 else 0, mid)
            )
            if full_min and 1 in best_spell_by_inn and 2 in best_spell_by_inn:
                self.opposing_spells.append(
                    (m, best_spell_by_inn[1] + best_spell_by_inn[2], mid)
                )

        # Build historical 50+ drought distribution across the format pool.
        for pid, seq in self.by_player.items():
            run_dry = 0
            had_fifty = False
            for p_m, p_i, p_f, _, p_key in seq:
                if p_f["runs"] >= 50:
                    if run_dry >= 10:
                        self.fifty_droughts.append(
                            (p_m, p_i, run_dry, p_key, not had_fifty, p_f["runs"], pid, p_f["player"])
                        )
                    run_dry = 0
                    had_fifty = True
                else:
                    run_dry += 1

    def match_compare(self, m, value, observations, *, low=False):
        """Compare a match-level count against strictly earlier completed matches."""
        pools = defaultdict(list)
        m_date = m["date"]
        m_comp = m["competition"]
        m_season = m["season"]
        m_club = m["level"] == "club"
        m_vkey = m["venue_key"]
        for p, v, key in observations:
            if p["end_date"] >= m_date:
                continue
            row = v, p["date"], key
            pools["format"].append(row)
            if m_comp and m_comp == p["competition"]:
                pools["competition"].append(row)
                if m_season and m_season == p["season"]:
                    pools["season"].append(row)
            if m_club and m_comp != p["competition"]:
                continue
            if m_vkey and m_vkey == p["venue_key"]:
                pools["venue"].append(row)
        return {
            k: rank(value, v, low=low, members=self.members) for k, v in pools.items()
        }

    def compare(self, m, i, value, observations, *, low=False, bowling=False):
        pools = defaultdict(list)
        m_date = m["date"]
        m_comp = m["competition"]
        m_season = m["season"]
        m_club = m["level"] == "club"
        m_vkey = m["venue_key"]
        inn_keys = self._inn_keys
        pair_key = inn_keys.get((m["match_id"], i["number"])) if inn_keys else None
        tk, ok = pair_key if pair_key is not None else (side_key(m_comp, i["team"]), side_key(m_comp, i["opponent"]))
        for p, other, v, key in observations:
            if p["end_date"] >= m_date:
                continue
            row = v, p["date"], key
            pools["format"].append(row)
            p_comp = p["competition"]
            if m_comp and m_comp == p_comp:
                pools["competition"].append(row)
                if m_season and m_season == p["season"]:
                    pools["season"].append(row)
            if m_club and m_comp != p_comp:
                continue
            p_pair = inn_keys.get((p["match_id"], other["number"])) if inn_keys else None
            ptk, pok = p_pair if p_pair is not None else (side_key(p_comp, other["team"]), side_key(p_comp, other["opponent"]))
            if tk == ptk:
                pools["opposition" if bowling else "team"].append(row)
            if ok == pok:
                pools["team" if bowling else "opposition"].append(row)
            if m_vkey and m_vkey == p["venue_key"]:
                pools["venue"].append(row)
        return {
            k: rank(value, v, low=low, members=self.members) for k, v in pools.items()
        }

    def _bat_format_slice(self, cutoff_date):
        cached = self._bat_format_cache.get(cutoff_date)
        if cached is not None:
            return cached
        sample = [(v, d, k) for ed, v, d, k in self._bat_all if ed < cutoff_date]
        if sample:
            dates = [d for _, d, _ in sample]
            first, last = min(dates), max(dates)
            membership = hashlib.sha256("\n".join(k for _, _, k in sample).encode()).hexdigest()
        else:
            first = last = membership = ""
        cached = (sample, first, last, membership)
        self._bat_format_cache[cutoff_date] = cached
        return cached

    def batting_ranks(self, m, i, f, slot):
        value, pid = f["runs"], f["player_id"]
        m_date = m["date"]
        m_comp = m["competition"]
        m_season = m["season"]
        is_club = m["level"] == "club"
        scope_comp = m_comp if is_club else None
        m_vkey = m["venue_key"]
        inn_keys = self._inn_keys
        pair_key = inn_keys.get((m["match_id"], i["number"])) if inn_keys else None
        tk, ok = pair_key if pair_key is not None else (side_key(m_comp, i["team"]), side_key(m_comp, i["opponent"]))
        losing = m["result"] == "win" and m["winner"] == i["opponent"]
        successful_chase = i["number"] == 2 and standard(m) and m["winner"] == i["team"]
        members = self.members

        result = {}
        sample, first, last, membership = self._bat_format_slice(m_date)
        if sample:
            result["format"] = _rank_cached(value, sample, first, last, membership, members=members)

        buckets = []
        if m_comp:
            buckets.append(("competition", self._bat_comp.get(m_comp)))
            if m_season:
                buckets.append(("season", self._bat_season.get((m_comp, m_season))))
        buckets.append(("team", self._bat_team.get((scope_comp, tk))))
        buckets.append(("opposition", self._bat_opp.get((scope_comp, ok))))
        if m_vkey:
            buckets.append(("venue", self._bat_venue.get((scope_comp, m_vkey))))
        buckets.append(("career", self._bat_player.get(pid)))
        buckets.append(("player vs opposition", self._bat_player_opp.get((pid, i["opponent"]))))
        if slot:
            buckets.append(("position", self._bat_slot.get(slot)))
        if losing:
            buckets.append(("losing scores", self._bat_losing))
            if m_comp:
                buckets.append(("competition losing scores", self._bat_comp_losing.get(m_comp)))
        if successful_chase:
            buckets.append(("successful chase", self._bat_chase))

        for label, entries in buckets:
            if not entries:
                continue
            r = _rank_bucket(value, entries, m_date, members=members)
            if r is not None:
                result[label] = r
        return result


def passage(inn, start, stop):
    dots = longest = runs = fallen = 0
    spells, wickets = Counter(), Counter()
    wicket_balls = []
    legal_count = 0
    for over in inn["overs"]:
        if not start <= over["over"] + 1 <= stop:
            continue
        for ball in over["deliveries"]:
            total = ball["runs"]["total"]
            runs += total
            extras = ball.get("extras", {})
            legal = "wides" not in extras and "noballs" not in extras
            legal_count += legal
            dots = dots + 1 if legal and not total else 0
            longest = max(longest, dots)
            name = ball["bowler"]
            spells[name] += (
                ball["runs"]["batter"]
                + extras.get("wides", 0)
                + extras.get("noballs", 0)
            )
            for w in ball.get("wickets", []):
                fallen += w["kind"] not in NOT_OUT
                if w["kind"] not in NOT_OUT:
                    wicket_balls.append(legal_count)
                wickets[name] += w["kind"] in CREDIT
    cluster = max(
        (sum(a <= b < a + 12 for b in wicket_balls) for a in wicket_balls), default=0
    )
    return {
        "runs": runs,
        "wickets": fallen,
        "longest_dot_sequence": longest,
        "wicket_legal_counts": wicket_balls,
        "most_wickets_within_12_balls": cluster,
        "bowlers": {b: {"runs": r, "wickets": wickets[b]} for b, r in spells.items()},
    }


def batting_detail(inn, name):
    fours = sixes = balls = runs = 0
    splits = []
    for over in inn["overs"]:
        for ball in over["deliveries"]:
            if ball["batter"] != name:
                continue
            n = ball["runs"]["batter"]
            runs += n
            if not ball["runs"].get("non_boundary"):
                fours += n == 4
                sixes += n == 6
            if "wides" not in ball.get("extras", {}):
                balls += 1
                if balls in (10, 20, 30, 40, 50) or balls % 50 == 0:
                    splits.append((balls, runs))
    return {
        "fours": fours,
        "sixes": sixes,
        "cumulative": splits,
        "balls": balls,
        "runs": runs,
    }


def streak(values):
    n = 0
    for value in values:
        if not value:
            break
        n += 1
    return n


def recovery_stand(inn):
    """Credit only runs actually scored after six, including by an incumbent pair."""
    stands = []
    for over in inn["overs"]:
        if over["over"] < 6:
            continue
        for ball in over["deliveries"]:
            pair = sorted((ball["batter"], ball["non_striker"]))
            if not stands or stands[-1]["pair"] != pair:
                stands.append({"pair": pair, "runs_after_six": 0, "legal_balls": 0})
            stands[-1]["runs_after_six"] += ball["runs"]["total"]
            stands[-1]["legal_balls"] += not {"wides", "noballs"}.intersection(
                ball.get("extras", {})
            )
    return max(stands, key=lambda r: r["runs_after_six"], default=None)


def investigate(
    db, history, m, doc, names, today, pair=None, linked=False, posting=None
):
    mid = m["match_id"]
    played = [
        i
        for i in rows(
            db,
            "SELECT * FROM innings WHERE match_id=? AND forfeited=0 ORDER BY number",
            (mid,),
        )
    ]
    replay = {i["innings"]: i for i in reconstruct_batting_order(doc)}
    if not played or set(replay) != {i["number"] for i in played}:
        return []
    if any(
        (i["runs"], i["wickets"], i["legal_balls"])
        != tuple(
            replay[i["number"]][k]
            for k in ("total_runs", "total_wickets", "total_legal_balls")
        )
        for i in played
    ):
        return []
    anniversary = m["date"][5:] == (posting or today).isoformat()[5:] and m["date"][
        :4
    ] < str((posting or today).year)
    findings = []
    outcome = (
        f"{m['winner']} won" if m["result"] == "win" and m["winner"] else m["result"]
    )
    results = [f"{i['team']} {i['runs']}/{i['wickets']}" for i in played]
    sides = {m["team1"], m["team2"]}
    previous = [
        p
        for p in reversed(history.matches)
        if p["end_date"] < m["date"]
        and (m["level"] != "club" or p["competition"] == m["competition"])
    ]
    meetings = [p for p in previous if {p["team1"], p["team2"]} == sides]
    match_centuries = []
    match_fivefers = []
    full_spells_by_inn = {}
    full_min = spell_minimum(m["canonical_format"])
    for i in played:
        n, side, other = i["number"], i["team"], i["opponent"]
        raw = doc["innings"][n - 1]
        args = mid, n
        figures = list(
            rows(
                db,
                "SELECT * FROM figures WHERE match_id=? AND number=? ORDER BY runs DESC,player_id",
                args,
            )
        )
        bat = [f for f in figures if f["batted"]]
        bowl = sorted((f for f in figures if f["wickets"]), key=lambda f: -f["wickets"])
        extras = i["runs"] - sum(f["runs"] for f in bat)
        if extras < 0:
            return []

        def display(f):
            return resolve_name(f["player"], f["player_id"], names)

        def add(
            topic,
            title,
            text,
            why,
            visual,
            ranks=None,
            *,
            pid=None,
            subject=side,
            detail=None,
            strength=1,
            innings=i,
            extras=extras,
            is_record=False,
        ):
            qualification = QUALIFICATIONS.get(
                topic,
                "Individual batting innings, including not-outs and adjusted games. Losing scores require a defeat.",
            )
            for pool_key, record in (ranks or {}).items():
                record["qualification"] = QUALIFICATIONS.get(pool_key, qualification)
            evidence = dict(
                match_id=mid,
                sha256=m["sha256"],
                innings=innings["number"] if innings is not None else None,
                date=m["date"],
                end=m["end_date"],
                scorecard=results,
                outcome=outcome,
                extras=extras,
                method=m["method"],
                scheduled=m["scheduled"],
                target=m["target_runs"],
                super_over=any(x.get("super_over") for x in doc["innings"]),
                previous_meetings=len(meetings),
                meeting_wins=dict(
                    Counter(p["winner"] for p in meetings if p["result"] == "win")
                ),
                meeting_ids=[p["match_id"] for p in meetings],
                location=m["venue_key"],
                season=m["season"],
                level=m["level"],
                format=m["canonical_format"],
                balls_per_over=m["balls_per_over"],
                opponent=(
                    innings["opponent"]
                    if innings is not None and subject == innings["team"]
                    else innings["team"]
                    if innings is not None
                    else (m["team2"] if subject == m["team1"] else m["team1"])
                ),
                **(detail or {}),
            )
            findings.append(
                {
                    "kind": "archive",
                    "topic": topic,
                    "category": "Archive research",
                    "rank": 1,
                    "subject": mid,
                    "gender": m["gender"],
                    "format": m["format"],
                    "competition": m["competition"] or "",
                    "date": m["date"],
                    "team": subject,
                    "player_id": pid,
                    "headline": title,
                    "summary": text,
                    "angle": why,
                    "visual": visual,
                    "history": ranks or {},
                    "evidence": [evidence],
                    "matches": [mid],
                    "research_only": True,
                    "fixture_link": bool(linked or pair),
                    "competition_link": False,
                    "matchup": pair,
                    "stage": m["stage"],
                    "is_record": bool(is_record),
                    "anniversary": anniversary,
                    "strength": strength,
                }
            )

        # One performance can answer several questions. Preserve separate denominators.
        for f in bat:
            runs = f["runs"]
            if runs < 50 or (runs < 100 and f != bat[0]):
                continue
            label = display(f)
            slot = next(
                (
                    x["position"]
                    for x in replay[n]["batters"]
                    if x["player"] == f["player"]
                ),
                None,
            )
            position = "opener" if slot in (1, 2) else slot
            ranks = history.batting_ranks(m, i, f, position)
            detail = batting_detail(raw, f["player"])
            if (runs, f["balls"]) != (detail["runs"], detail["balls"]):
                continue
            if runs >= 100:
                match_centuries.append(
                    {
                        "innings": n,
                        "team": side,
                        "player_id": f["player_id"],
                        "player": f["player"],
                        "display_name": label,
                        "runs": runs,
                        "balls": f["balls"],
                        "not_out": not f["outs"],
                        "fours": detail["fours"],
                        "sixes": detail["sixes"],
                        "won": bool(m["result"] == "win" and m["winner"] == side),
                    }
                )
            pid = f["player_id"]
            prior = [
                (p, b, key)
                for p, _, b, _, key in reversed(history.by_player[pid])
                if p["end_date"] < m["date"]
            ]
            past = [b["runs"] for _, b, _ in prior]
            dry = streak(v < 50 for v in past)
            fifty = streak(v >= 50 for v in past) + 1
            career = sum(past)
            crossings = [v for v in range(1000, career + runs + 1, 1000) if career < v]
            share = round(100 * runs / i["runs"], 1)
            rest = i["runs"] - runs - extras
            duels = [
                dict(r)
                for r in rows(
                    db,
                    "SELECT bowler,runs,balls,dismissals FROM duels "
                    "WHERE match_id=? AND number=? AND batter_id=? ORDER BY balls DESC",
                    (*args, pid),
                )
            ]
            detail.update(
                position=position,
                share=share,
                other_batters=rest,
                duels=duels,
                prior_runs=career,
                prior_innings=len(past),
                recent_scores=past[:5],
                recent_ids=[key for _, _, key in prior[:5]],
                previous_below_50=dry,
                consecutive_50s=fifty,
                crossings=crossings,
            )
            mark = str(runs) + ("" if f["outs"] else "*")
            lost = m["result"] == "win" and m["winner"] == other
            topic = "losing_score" if lost else "individual_score"
            peer = ranks.get("competition losing scores" if lost else "competition")
            chase_rank = ranks.get("successful chase")
            comp_record = bool(
                peer
                and peer["prior"] >= 200
                and peer["rank"] == 1
                and _is_tournament(m["competition"])
            )
            important = bool(
                peer
                and peer["prior"] >= 20
                and peer["rank"] <= 3
                and _is_tournament(m["competition"])
            )
            chase_top3 = bool(
                chase_rank and chase_rank["prior"] >= 50 and chase_rank["rank"] <= 3
            )
            dominant_share = share >= 60.0 and not comp_record and runs < 100
            if comp_record and lost:
                title = (
                    f"{label} made {mark} off {f['balls']}, the "
                    f"{'joint ' if peer['prior_ties'] else ''}highest recorded "
                    f"{m['competition']} score in defeat"
                )
            elif comp_record:
                title = (
                    f"{label} hit {mark} off {f['balls']}, the "
                    f"{'joint ' if peer['prior_ties'] else ''}highest recorded "
                    f"{m['competition']} score"
                )
            elif dominant_share:
                noun = "chase" if (m["winner"] == side and n == 2 and standard(m)) else "total"
                title = f"{label} scored {share:g}% of {_possessive(side)} {noun} ({mark} of {i['runs']})"
            elif m["winner"] == side and n == 2 and standard(m):
                title = f"{label} hit {mark} off {f['balls']} as {side} chased {m['target_runs']}"
            else:
                title = f"{label} made {mark} off {f['balls']}" + (
                    f" but {other} won" if lost else f" against {other}"
                )
            if dominant_share:
                text = (
                    f"{label} made {mark} off {f['balls']} against {other}. "
                    f"Everyone else, including {extras} {'extra' if extras == 1 else 'extras'}, added just {i['runs'] - runs}."
                )
            else:
                text = (
                    f"{label} supplied {share:g}% of {_possessive(side)} {i['runs']}. "
                    f"The other batters made {rest} between them, with {extras} {'extra' if extras == 1 else 'extras'}."
                )
            if n == 1 and standard(m) and lost:
                reply = list(
                    rows(
                        db,
                        "SELECT player,player_id,runs,balls FROM figures WHERE match_id=? "
                        "AND number=2 AND batted=1 ORDER BY runs DESC,player_id",
                        (mid,),
                    )
                )
                detail["reply"] = [dict(b) for b in reply]
                if reply:
                    text += f" {display(reply[0])} led the reply with {reply[0]['runs']} off {reply[0]['balls']}."
            reasons = []
            if runs >= 100 and detail["sixes"] == 0:
                detail["century_without_six"] = True
                reasons.append(f"Century without a six ({detail['fours']} fours, 0 sixes).")
            if crossings:
                reasons.append(
                    f"Passed {crossings[-1]:,} runs in recorded {m['canonical_format']} innings."
                )
            if fifty >= 3:
                reasons.append(f"{fifty} successive recorded innings of 50 or more.")
            elif dry >= 10:
                reasons.append(
                    f"The previous {dry} recorded innings were all below 50."
                )
            if len(past) >= 5:
                reasons.append(
                    f"Previous five scores, latest first: {', '.join(map(str, past[:5]))}."
                )
            # Automatic curiosity follow-ups: "Who ranked higher?" + chase dominance bundle.
            higher_pool = chase_rank if chase_top3 else peer if important else None
            if higher_pool and higher_pool.get("higher_ids"):
                higher_items = describe_higher_batting(db, names, higher_pool["higher_ids"])
                if higher_items:
                    detail["higher_ranked"] = higher_items
                    own_sr = round(100 * runs / f["balls"], 1) if f["balls"] else None
                    if own_sr and all(
                        h.get("strike_rate") and own_sr > h["strike_rate"]
                        for h in higher_items
                    ):
                        detail["highest_sr_among_top"] = True
                        reasons.insert(
                            0,
                            f"{label} struck at {own_sr:.1f}, faster than every higher-ranked innings in this group.",
                        )
            if m["winner"] == side and n == 2 and standard(m) and runs >= 80:
                balls_left = m["scheduled"] * 6 - m["chase_balls"]
                top_stand_row = db.execute(
                    "SELECT first_batter, second_batter, runs, legal_balls FROM partnerships "
                    "WHERE match_id=? AND number=2 ORDER BY runs DESC LIMIT 1",
                    (mid,),
                ).fetchone()
                if balls_left >= 15 and top_stand_row and top_stand_row[2] >= 100:
                    detail["chase_bundle"] = {
                        "target": m["target_runs"],
                        "balls_left": int(balls_left),
                        "overs_used": _overs_text(m["chase_balls"]),
                        "boundary_runs": 4 * detail["fours"] + 6 * detail["sixes"],
                        "best_stand_runs": top_stand_row[2],
                        "best_stand_balls": top_stand_row[3],
                    }
                    reasons.insert(
                        0,
                        f"{side} chased {m['target_runs']} in {_overs_text(m['chase_balls'])} overs "
                        f"({int(balls_left)} balls left) with a {top_stand_row[2]}-run stand off {top_stand_row[3]} balls.",
                    )
            detail["follow_ups"] = reasons
            if (
                runs >= 100
                or share >= 45
                or important
                or chase_top3
                or reasons[:-1]
                or crossings
                or fifty >= 3
                or dry >= 10
            ):
                b_runs = 4 * detail["fours"] + 6 * detail["sixes"]
                f4, s6 = detail["fours"], detail["sixes"]
                why = (
                    f"{f4} four{'s' if f4 != 1 else ''} and {s6} six{'es' if s6 != 1 else ''} "
                    f"accounted for {b_runs} runs."
                )
                if comp_record:
                    pool = "scores in defeat" if lost else "scores"
                    why = (
                        f"Rank 1 of {peer['denominator']:,} recorded {m['competition']} {pool} "
                        f"through this match ({peer['prior_ties']:,} earlier equal). " + why
                    )
                elif important and peer["rank"] == 1:
                    pool = "scores in defeat" if lost else "scores"
                    why = (
                        f"None of {peer['prior']:,} earlier recorded {m['competition']} {pool} were higher. "
                        f"{peer['prior_ties']:,} were level. " + why
                    )
                elif chase_top3:
                    place = ("Highest", "Second-highest", "Third-highest")[chase_rank["rank"] - 1]
                    prefix = "Joint " + place.lower() if chase_rank["prior_ties"] else place
                    why = (
                        f"{prefix} score among {chase_rank['denominator']:,} recorded "
                        f"{_format_plain(m)} innings in successful chases through this match. "
                        + why
                    )
                if reasons and (crossings or fifty >= 3 or dry >= 10):
                    why += " " + reasons[0]
                add(
                    topic,
                    title,
                    text,
                    why,
                    "Split the team total into this innings, other batters and extras.",
                    ranks,
                    pid=pid,
                    detail=detail,
                    strength=3 if (lost and runs >= 100) or important or chase_top3 else 2,
                    is_record=comp_record,
                )
            if dry >= 25:
                maiden = not any(v >= 50 for v in past)
                drought_start = prior[dry - 1][0]["date"]
                prev_fifty_date = (
                    prior[dry][0]["date"] if (not maiden and len(prior) > dry) else None
                )
                drought_obs = [
                    (p_m, p_i, d_len, d_key)
                    for p_m, p_i, d_len, d_key, *_ in history.fifty_droughts
                ]
                drought_ranks = history.compare(m, i, dry, drought_obs)
                fmt_d = drought_ranks.get("format")
                fmt_plain = _format_plain(m)
                longer = sorted(
                    (
                        (d_len, p_m, p_i, is_m, d_runs, d_pid, d_player)
                        for p_m, p_i, d_len, _, is_m, d_runs, d_pid, d_player in history.fifty_droughts
                        if p_m["end_date"] < m["date"] and d_len > dry
                    ),
                    key=lambda x: (-x[0], x[1]["date"]),
                )[:3]
                higher_droughts = [
                    {
                        "player": resolve_name(d_player, d_pid, names),
                        "player_id": d_pid,
                        "drought": d_len,
                        "maiden": is_m,
                        "runs": d_runs,
                        "team": p_i["team"],
                        "opponent": p_i["opponent"],
                        "date": p_m["date"],
                        "match_id": p_m["match_id"],
                    }
                    for d_len, p_m, p_i, is_m, d_runs, d_pid, d_player in longer
                ]
                pos_note = (
                    " as an opener"
                    if position == "opener"
                    else f" from number {position}"
                    if position
                    else ""
                )
                if maiden:
                    d_title = (
                        f"{label} hit a maiden recorded {fmt_plain} fifty "
                        f"({mark} off {f['balls']}) in innings {dry + 1}"
                    )
                    d_summary = (
                        f"{label} made {mark} off {f['balls']}{pos_note} against {other} after "
                        f"{dry} consecutive recorded {fmt_plain} innings below 50 since {drought_start}."
                    )
                else:
                    since_dt = prev_fifty_date or drought_start
                    d_title = (
                        f"{label} ended a {dry}-innings wait for a {fmt_plain} fifty "
                        f"with {mark} off {f['balls']}"
                    )
                    d_summary = (
                        f"{label} made {mark} off {f['balls']}{pos_note} against {other}, ending a run "
                        f"of {dry} recorded {fmt_plain} innings without a fifty since {since_dt}."
                    )
                longer_count = (fmt_d["rank"] - 1) if fmt_d else len(longer)
                if fmt_d and fmt_d["prior"] >= 10:
                    if longer_count == 0:
                        d_why = (
                            f"Longest drought among {fmt_d['denominator']:,} recorded {fmt_plain} "
                            f"fifties ending a 10+ innings wait through this match."
                        )
                    else:
                        d_why = (
                            f"Only {longer_count} of {fmt_d['prior']:,} earlier recorded {fmt_plain} "
                            f"fifties ending a 10+ innings wait followed a longer drought."
                        )
                else:
                    d_why = (
                        f"{dry} consecutive recorded {fmt_plain} innings below 50 "
                        f"before this {mark} off {f['balls']}."
                    )
                d_detail = {
                    **detail,
                    "drought_length": dry,
                    "maiden_fifty": maiden,
                    "drought_start": drought_start,
                    "previous_fifty_date": prev_fifty_date,
                    "higher_droughts": higher_droughts,
                }
                d_is_record = bool(fmt_d and fmt_d["prior"] >= 50 and fmt_d["rank"] == 1)
                d_strength = (
                    3
                    if (d_is_record or (fmt_d and fmt_d["prior"] >= 25 and fmt_d["rank"] <= 5) or dry >= 50)
                    else 2
                )
                add(
                    "drought_comeback",
                    d_title,
                    d_summary,
                    d_why,
                    "Plot innings scores across the drought up to this breakthrough fifty.",
                    drought_ranks,
                    pid=pid,
                    detail=d_detail,
                    strength=d_strength,
                    is_record=d_is_record,
                )
        for bf in figures:
            if bf["wickets"] >= 5:
                match_fivefers.append(
                    {
                        "innings": n,
                        "team": other,
                        "player_id": bf["player_id"],
                        "player": bf["player"],
                        "display_name": display(bf),
                        "wickets": bf["wickets"],
                        "conceded": bf["conceded"],
                        "legal_balls": bf["legal_balls"],
                    }
                )
            if full_min and bf["legal_balls"] >= full_min:
                full_spells_by_inn.setdefault(n, []).append((bf, other, raw))
        if len(bowl) >= 2 and bowl[0]["wickets"] + bowl[1]["wickets"] >= 6:
            a, b = bowl[:2]
            count = a["wickets"] + b["wickets"]
            pair_balls = a["legal_balls"] + b["legal_balls"]
            pair_runs = a["conceded"] + b["conceded"]
            other_bowlers = [
                f for f in figures if f["legal_balls"] and f["player_id"] not in (a["player_id"], b["player_id"])
            ]
            other_balls = sum(f["legal_balls"] for f in other_bowlers)
            other_runs = sum(f["conceded"] for f in other_bowlers)
            other_wkts = sum(f["wickets"] for f in other_bowlers)
            ball_share = round(100 * pair_balls / i["legal_balls"]) if i["legal_balls"] else 0
            wkt_share = round(100 * count / i["wickets"]) if i["wickets"] else 0
            da = bowling_detail(raw, a["player"])
            db_det = bowling_detail(raw, b["player"])
            if wkt_share >= 65 and i["legal_balls"] and pair_balls <= i["legal_balls"] * 0.55:
                bp_title = (
                    f"{ball_share}% of the balls, {wkt_share}% of the wickets: "
                    f"{display(a)} and {display(b)} took {count}/{pair_runs}"
                )
                bp_text = (
                    f"{display(a)} ({a['wickets']}/{a['conceded']}) and {display(b)} ({b['wickets']}/{b['conceded']}) "
                    f"combined for {count}/{pair_runs} in {_overs_text(pair_balls)} overs against {side}. "
                    f"The other bowlers conceded {other_runs} for {other_wkts} in {_overs_text(other_balls)} overs."
                )
                bp_strength = 3
            else:
                bp_title = f"{display(a)} and {display(b)} took {count} of {_possessive(side)} {i['wickets']} wickets"
                bp_text = f"{display(a)} took {a['wickets']} for {a['conceded']}. {display(b)} took {b['wickets']} for {b['conceded']}."
                bp_strength = 2
            add(
                "bowling_pair",
                bp_title,
                bp_text,
                f"Together they bowled {pair_balls} of {i['legal_balls']} legal balls ({ball_share}%), taking {count} of {i['wickets']} wickets. {outcome}.",
                "Compare the pair's overs and wickets against the rest of the attack.",
                subject=other,
                detail={
                    "bowler_ids": [a["player_id"], b["player_id"]],
                    "pair_balls": pair_balls,
                    "pair_conceded": pair_runs,
                    "pair_wickets": count,
                    "other_bowlers_balls": other_balls,
                    "other_bowlers_conceded": other_runs,
                    "other_bowlers_wickets": other_wkts,
                    "ball_share_pct": ball_share,
                    "wicket_share_pct": wkt_share,
                    "dismissed": {display(a): da["dismissed"], display(b): db_det["dismissed"]},
                },
                strength=bp_strength,
            )
        if bowl and bowl[0]["wickets"] >= 4:
            b = bowl[0]
            ranks = history.compare(
                m,
                i,
                b["wickets"],
                ((p, j, y["wickets"], key) for p, j, y, key in history.bowling),
                bowling=True,
            )
            ranks["career"] = rank(
                b["wickets"],
                [
                    (y["wickets"], p["date"], key)
                    for p, j, y, key in history.bowling
                    if p["end_date"] < m["date"] and y["player_id"] == b["player_id"]
                ],
                members=history.members,
            )
            add(
                "wicket_haul",
                f"{display(b)} took {b['wickets']} for {b['conceded']} against {side}",
                f"{side} made {i['runs']}/{i['wickets']}. {outcome}.",
                f"{b['wickets']} wickets in {b['legal_balls']} legal balls.",
                "Show the wicket balls on a strip.",
                {k: v for k, v in ranks.items() if v},
                subject=other,
                pid=b["player_id"],
                strength=2,
            )
        stands = list(
            rows(
                db,
                "SELECT * FROM partnerships WHERE match_id=? AND number=? ORDER BY stand",
                args,
            )
        )
        if stands:
            best = max(stands, key=lambda r: r["runs"])
            if best["runs"] >= 100:
                pid_by_raw = {f["player"]: f["player_id"] for f in figures}
                b1 = resolve_name(best["first_batter"], pid_by_raw.get(best["first_batter"]), names)
                b2 = resolve_name(best["second_batter"], pid_by_raw.get(best["second_batter"]), names)
                add(
                    "big_stand",
                    f"{b1} and {b2} put on {best['runs']}",
                    f"They faced {best['legal_balls']} legal balls together against {other}. {outcome}.",
                    f"The stand supplied {100 * best['runs'] / i['runs']:.0f}% of {_possessive(side)} runs.",
                    "Highlight the stand on the score progression.",
                    history.compare(m, i, best["runs"], history.stands),
                    strength=2,
                )
        if m["result"] == "win" and len(played) == 2:
            seq = [p for p in previous if side in (p["team1"], p["team2"])]
            wins = side == m["winner"]
            length = 1 + streak(
                p["result"] == "win" and (p["winner"] == side) == wins for p in seq
            )
            if length >= 4 and all(
                p["date"] > q["end_date"] for p, q in pairwise(seq[:length])
            ):
                add(
                    "team_streak",
                    f"{side} {'won' if wins else 'lost'} {length} recorded matches in a row",
                    f"{outcome}. The sequence starts on {seq[length - 2]['date']}.",
                    "Ties, draws and abandoned matches break the sequence.",
                    "Show the results in date order.",
                    subject=side,
                    detail={"streak_ids": [p["match_id"] for p in seq[: length - 1]]},
                )
        if n != 1 or not standard(m):
            continue
        defended = m["winner"] == side
        same = [
            (p, j, j["runs"], p["match_id"] + "/1")
            for p, j in history.totals
            if (p["winner"] == j["team"]) == defended
        ]
        ranks = history.compare(
            m, i, i["runs"], same, low=defended, bowling=not defended
        )
        primary = ranks.get("competition" if m["level"] == "club" else "format")
        if (
            primary
            and primary["prior"] >= 20
            and primary["rank"] <= max(3, primary["prior"] // 20)
        ):
            add(
                "low_defence" if defended else "high_chase",
                f"{side} defended {i['runs']}"
                if defended
                else f"{other} chased {i['runs'] + 1}",
                f"{side} made {i['runs']}/{i['wickets']}. {other} replied with {m['second_runs']}.",
                f"Only {primary['rank'] - 1} earlier qualifying totals were {'lower and defended' if defended else 'higher and chased'} in this sample.",
                "Compare first-innings totals with the closest successful results.",
                ranks,
                subject=m["winner"],
                strength=3,
            )
        left = m["scheduled"] * 6 - m["chase_balls"]
        margin = i["runs"] - m["second_runs"]
        if (defended and 0 < margin <= 5) or (not defended and 0 <= left < 6):
            end = passage(doc["innings"][1], m["scheduled"], m["scheduled"])
            title = (
                f"{side} held on by {margin} run{'s' if margin != 1 else ''}"
                if defended
                else (
                    f"{other} won off the last ball"
                    if not left
                    else f"{other} won with {left:g} ball{'s' if left != 1 else ''} left"
                )
            )
            add(
                "close_finish",
                title,
                f"{other} needed {i['runs'] + 1} and finished on {m['second_runs']}.",
                f"The chase lasted {m['chase_balls']} legal balls.",
                "Trace runs needed after each ball.",
                subject=m["winner"],
                detail={"scheduled_final_over": end},
                strength=2,
            )
        if m["scheduled"] != 20:
            continue
        first = next(
            ((s, w) for p, j, s, w in history.openings if p["match_id"] == mid), None
        )
        if first and first[1] >= 3:
            s, w = first
            start = passage(raw, 1, 6)
            if (s, w) != (
                start["runs"] + raw.get("penalty_runs", {}).get("pre", 0),
                start["wickets"],
            ):
                continue
            earlier = [
                (p, j, v, p["match_id"] + "/1")
                for p, j, v, k in history.openings
                if k >= 3
            ]
            ranks = history.compare(m, i, s, earlier, low=True)
            recovery = recovery_stand(raw)
            detail = {
                "opening": start,
                "powerplays": raw.get("powerplays", []),
                "recovery": recovery,
                "next_runs": i["runs"] - s,
                "similar_recoveries": [
                    (p["match_id"], v, k, j["runs"], p["winner"])
                    for p, j, v, k in history.openings
                    if p["end_date"] < m["date"]
                    and p["competition"] == m["competition"]
                    and k >= 3
                    and abs(v - s) <= 5
                ][-5:],
            }
            add(
                "early_collapse",
                f"{side} went from {s}/{w} after six overs to {i['runs']}/{i['wickets']}",
                f"{side} added {i['runs'] - s} after the sixth over against {other}. {outcome}.",
                f"The longest scoreless sequence in the first six overs lasted {start['longest_dot_sequence']} balls.",
                "Plot the wickets and the largest recovery stand.",
                ranks,
                detail=detail,
                strength=3 if s <= 25 else 1,
            )
        last = next((v for p, j, v in history.finishes if p["match_id"] == mid), None)
        if last is not None and last >= 60:
            finish = passage(raw, 16, 20)
            if finish["runs"] == last:
                pre15 = i["runs"] - last - raw.get("penalty_runs", {}).get("post", 0)
                rr_first = round(pre15 / 15.0, 2)
                rr_last = round(last / 5.0, 2)
                pct_jump = round(100 * (rr_last - rr_first) / rr_first) if rr_first > 0 else 0
                pid_by_raw = {f["player"]: f["player_id"] for f in figures}
                top_finishers = phase_batters(raw, 16, 20)[:2]
                finisher_str = ""
                if top_finishers:
                    tf = top_finishers[0]
                    tf_name = resolve_name(tf["player"], pid_by_raw.get(tf["player"]), names)
                    star = "*" if tf["not_out"] else ""
                    finisher_str = f" {tf_name} led the surge with {tf['runs']}{star} off {tf['balls']}."
                ls_title = (
                    f"{side} raised their scoring rate by {pct_jump}% in the last five overs ({last} runs)"
                    if pct_jump >= 70
                    else f"{side} scored {last} in the last five overs"
                )
                add(
                    "late_surge",
                    ls_title,
                    f"After 15 overs they had {pre15} ({rr_first:.2f}/over) against {other}, then added {last} ({rr_last:.2f}/over) to reach {i['runs']}/{i['wickets']}.{finisher_str}",
                    f"{last} runs from the final 30 legal balls (scoring rate up {pct_jump}% from {rr_first:.2f} to {rr_last:.2f}). {outcome}.",
                    "Compare first-15 and final-5 scoring rates with over-by-over runs.",
                    history.compare(
                        m,
                        i,
                        last,
                        (
                            (p, j, v, p["match_id"] + "/1")
                            for p, j, v in history.finishes
                        ),
                    ),
                    detail={
                        "finish": finish,
                        "powerplays": raw.get("powerplays", []),
                        "first_15_runs": pre15,
                        "first_15_rpo": rr_first,
                        "last_5_rpo": rr_last,
                        "rate_jump_pct": pct_jump,
                        "top_finishers": top_finishers,
                    },
                    strength=2,
                )
    # Match-level combined story 1: rare multi-century matches (and centuries + 5-wicket haul).
    fmt = m["canonical_format"]
    mc_threshold = 2 if fmt in ("T20", "IT20") else 3 if fmt in ("ODI", "ODM") else 5
    if len(match_centuries) >= mc_threshold:
        n_c = len(match_centuries)
        count_word = {2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six"}.get(n_c, str(n_c))
        teams_with_100 = {c["team"] for c in match_centuries}
        both_sides = len(teams_with_100) >= 2
        has_fivefer = bool(match_fivefers)
        top_ff = max(match_fivefers, key=lambda x: (x["wickets"], -x["conceded"])) if has_fivefer else None
        if has_fivefer:
            title = (
                f"{count_word} centuries and a five-wicket haul as {m['winner']} beat {m['team2'] if m['winner'] == m['team1'] else m['team1']}"
                if m["result"] == "win" and m["winner"]
                else f"{count_word} centuries and a five-wicket haul in {m['team1']} vs {m['team2']}"
            )
        elif both_sides and m["result"] == "win" and m["winner"]:
            loser = m["team2"] if m["winner"] == m["team1"] else m["team1"]
            title = f"{count_word} centuries in one match as {m['winner']} beat {loser}"
        elif both_sides:
            title = f"{count_word} centuries in one match between {m['team1']} and {m['team2']}"
        else:
            only_team = next(iter(teams_with_100))
            opp_team = m["team2"] if only_team == m["team1"] else m["team1"]
            title = f"{count_word} {only_team} centuries in one match against {opp_team}"
        cent_list = _join_list(
            [
                f"{c['display_name']} ({c['runs']}{'*' if c['not_out'] else ''} off {c['balls']})"
                for c in match_centuries
            ]
        )
        score_txt = "; ".join(results)
        if has_fivefer:
            text = (
                f"{cent_list} all hit centuries while {top_ff['display_name']} took "
                f"{top_ff['wickets']}/{top_ff['conceded']}. {score_txt}."
            )
        else:
            text = f"{cent_list} all hit centuries. {score_txt}."
        ranks = history.match_compare(m, n_c, history.match_centuries)
        fmt_rank = ranks.get("format")
        fmt_plain = _format_plain(m)
        combo_prior_ge = None
        if has_fivefer:
            combo_ranks = history.match_compare(m, n_c, history.match_century_fivefer)
            if combo_ranks.get("format"):
                cr = combo_ranks["format"]
                ranks["centuries and five-wicket haul"] = cr
                combo_prior_ge = (cr["rank"] - 1) + cr["prior_ties"]
        if fmt_rank:
            prior_ge = (fmt_rank["rank"] - 1) + fmt_rank["prior_ties"]
            if has_fivefer and combo_prior_ge == 0:
                why = (
                    f"First recorded {fmt_plain} in this archive with {n_c}+ centuries and a five-wicket haul "
                    f"({fmt_rank['denominator']:,} matches; only {prior_ge:,} earlier had {n_c}+ centuries)."
                )
            elif prior_ge == 0:
                why = (
                    f"First recorded {fmt_plain} in this archive with {n_c} or more centuries "
                    f"({fmt_rank['denominator']:,} matches through this game)."
                )
            else:
                why = (
                    f"Only {prior_ge:,} of {fmt_rank['prior']:,} earlier recorded "
                    f"{fmt_plain} matches had {n_c} or more centuries."
                )
        else:
            prior_ge = None
            why = f"{n_c} individual centuries recorded in one {fmt_plain} match."
        higher_matches = (
            describe_century_matches(db, names, fmt_rank.get("higher_ids"))
            if fmt_rank
            else []
        )
        tied_matches = (
            describe_century_matches(db, names, fmt_rank.get("tied_ids"))
            if fmt_rank
            else []
        )
        is_mc_record = bool(
            (fmt_rank and fmt_rank["prior"] >= 20 and fmt_rank["rank"] == 1)
            or (has_fivefer and combo_prior_ge == 0 and fmt_rank and fmt_rank["prior"] >= 50)
        )
        add(
            "multi_century",
            title,
            text,
            why,
            "Compare each centurion's score and bowling haul alongside both innings totals.",
            ranks,
            subject=m["winner"] or m["team1"],
            innings=None,
            extras=sum(
                inn["runs"]
                - sum(
                    r[0]
                    for r in rows(
                        db,
                        "SELECT runs FROM figures WHERE match_id=? AND number=? AND batted=1",
                        (mid, inn["number"]),
                    )
                )
                for inn in played
            ),
            detail={
                "centuries": match_centuries,
                "centuries_count": n_c,
                "five_wicket_hauls": match_fivefers,
                "both_sides": both_sides,
                "prior_matches_with_as_many": prior_ge,
                "prior_matches_with_combo": combo_prior_ge,
                "higher_century_matches": higher_matches,
                "tied_century_matches": tied_matches,
            },
            strength=3,
            is_record=is_mc_record,
        )

    # Match-level combined story 2: opposing economical full spells (cross-team comparative bowling).
    opp_cap = 24 if fmt in ("T20", "IT20") else 45 if fmt in ("ODI", "ODM") else 0
    if opp_cap and 1 in full_spells_by_inn and 2 in full_spells_by_inn:
        b1_row, t1, raw1 = min(full_spells_by_inn[1], key=lambda x: (x[0]["conceded"], -x[0]["wickets"]))
        b2_row, t2, raw2 = min(full_spells_by_inn[2], key=lambda x: (x[0]["conceded"], -x[0]["wickets"]))
        combined_runs = b1_row["conceded"] + b2_row["conceded"]
        if combined_runs <= opp_cap:
            d1 = bowling_detail(raw1, b1_row["player"])
            d2 = bowling_detail(raw2, b2_row["player"])
            if (d1["legal_balls"], d1["charged_runs"]) == (b1_row["legal_balls"], b1_row["conceded"]) and (
                d2["legal_balls"], d2["charged_runs"]
            ) == (b2_row["legal_balls"], b2_row["conceded"]):
                n1 = resolve_name(b1_row["player"], b1_row["player_id"], names)
                n2 = resolve_name(b2_row["player"], b2_row["player_id"], names)
                comb_balls = b1_row["legal_balls"] + b2_row["legal_balls"]
                comb_wkts = b1_row["wickets"] + b2_row["wickets"]
                comb_dots = d1["dots"] + d2["dots"]
                comb_bnds = d1["boundaries"] + d2["boundaries"]
                other_rows = list(
                    rows(
                        db,
                        "SELECT legal_balls, conceded, wickets FROM figures "
                        "WHERE match_id=? AND legal_balls>0 AND player_id NOT IN (?,?)",
                        (mid, b1_row["player_id"], b2_row["player_id"]),
                    )
                )
                oth_balls = sum(r["legal_balls"] for r in other_rows)
                oth_runs = sum(r["conceded"] for r in other_rows)
                pair_econ = round(6 * combined_runs / comb_balls, 2) if comb_balls else 0.0
                oth_econ = round(6 * oth_runs / oth_balls, 2) if oth_balls else 0.0
                ranks = history.match_compare(m, combined_runs, history.opposing_spells, low=True)
                fmt_r = ranks.get("competition" if m["level"] == "club" else "format") or ranks.get("format")
                fmt_plain = _format_plain(m)
                if fmt_r:
                    prior_le = (fmt_r["rank"] - 1) + fmt_r["prior_ties"]
                    pool_name = m["competition"] if (m["level"] == "club" and m["competition"] and fmt_r is ranks.get("competition")) else fmt_plain
                    opp_why = (
                        f"Only {prior_le:,} of {fmt_r['prior']:,} earlier recorded {pool_name} matches "
                        f"saw two opposing bowlers deliver at least {full_min} legal balls each and concede {combined_runs} combined runs or fewer "
                        f"({pair_econ:.2f} economy vs {oth_econ:.2f} by other bowlers)."
                    )
                else:
                    opp_why = f"{pair_econ:.2f} combined economy versus {oth_econ:.2f} by the other bowlers."
                ov_txt = _overs_text(comb_balls)
                add(
                    "opposing_spells",
                    f"{ov_txt} overs, {combined_runs} runs: {n1} and {n2} on opposite sides",
                    f"{n1} took {b1_row['wickets']}/{b1_row['conceded']} ({_overs_text(b1_row['legal_balls'])} ov) for {t1}; "
                    f"{n2} returned {b2_row['wickets']}/{b2_row['conceded']} ({_overs_text(b2_row['legal_balls'])} ov) for {t2}. "
                    f"Together they bowled {comb_dots} dots and conceded {comb_bnds} boundaries.",
                    opp_why,
                    "Compare both opposing spells side-by-side against the rest of the match's bowling.",
                    ranks,
                    subject=m["winner"] or m["team1"],
                    innings=None,
                    extras=0,
                    detail={
                        "spells": [
                            {"team": t1, "player_id": b1_row["player_id"], "player": n1, **d1},
                            {"team": t2, "player_id": b2_row["player_id"], "player": n2, **d2},
                        ],
                        "combined_legal_balls": comb_balls,
                        "combined_conceded": combined_runs,
                        "combined_wickets": comb_wkts,
                        "combined_dots": comb_dots,
                        "combined_boundaries": comb_bnds,
                        "combined_economy": pair_econ,
                        "other_bowlers_economy": oth_econ,
                    },
                    strength=3 if combined_runs <= (20 if fmt in ("T20", "IT20") else 38) else 2,
                    is_record=bool(fmt_r and fmt_r["prior"] >= 100 and fmt_r["rank"] == 1),
                )
    return findings


def select_matches(matches, pairs, teams, posting, losing_centuries=()):
    """Bound archive I/O, including candidates outside the fixture bubble."""
    chosen = []
    counts = Counter()
    for m in reversed(matches):
        mid = m["match_id"]
        routes = [("latest", 10)]
        if mid in pairs:
            routes.append((pairs[mid], 6))
        if m["date"][5:] == posting.isoformat()[5:]:
            routes.append(("anniversary", 4))
        if any(
            (m["gender"], m["format"], team_key(m["competition"], side)) in teams
            for side in (m["team1"], m["team2"])
        ):
            routes.append(("scheduled", 6))
            if mid in losing_centuries:
                routes.append((("century in defeat", scope(m), m["competition"]), 2))
        if any(counts[k] < cap for k, cap in routes):
            counts.update(k for k, _ in routes)
            chosen.append(m)
        if len(chosen) >= 40:
            break
    return chosen


def research(
    db,
    archives,
    today,
    *,
    ids=None,
    pairs=None,
    teams=(),
    posting=None,
    names=None,
    members=False,
):
    pairs = pairs or {}
    matches = match_rows(db, today)
    if ids is not None:
        chosen = [m for m in matches if m["match_id"] in ids]
    else:
        centuries = (
            {
                mid
                for (mid,) in rows(
                    db,
                    """
            SELECT f.match_id FROM figures f JOIN innings i USING(match_id,number)
            JOIN matches m USING(match_id) WHERE f.batted AND f.runs>=100
            AND m.result='win' AND i.opponent=m.winner AND i.forfeited=0""",
                )
            }
            if teams
            else set()
        )
        chosen = select_matches(matches, pairs, teams, posting or today, centuries)
    hashes = {m["match_id"]: m["sha256"] for m in chosen}
    docs = {}
    try:
        for mid, doc in sources(hashes, archives):
            docs[mid] = doc
            if len(docs) == len(hashes):
                break
    except (ValueError, OSError, BadZipFile):
        # Missing/changed evidence is never substituted with another revision.
        pass
    issues = {
        mid: "missing or mismatched archive" for mid in hashes.keys() - docs.keys()
    }
    if ids is not None:
        issues.update(
            {mid: "unknown, incomplete or excluded" for mid in set(ids) - hashes.keys()}
        )
    cards = []
    for group in sorted({scope(m) for m in chosen if m["match_id"] in docs}):
        history = History(db, [p for p in matches if scope(p) == group], members)
        batch = []
        for m in chosen:
            mid = m["match_id"]
            if scope(m) != group or mid not in docs:
                continue
            linked = any(
                (m["gender"], m["format"], team_key(m["competition"], s)) in teams
                for s in (m["team1"], m["team2"])
            )
            findings = investigate(
                db,
                history,
                m,
                docs[mid],
                names or {},
                today,
                pairs.get(mid),
                linked,
                posting,
            )
            if not findings:
                issues[mid] = "no qualifying angle or unreconciled innings"
            batch.extend(findings)
        if ids is None and batch:
            from .story_links import connect
            batch.extend(connect(db, history, batch, docs, names or {}, archives))
        cards.extend(batch)
        del history
    return cards, issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="+")
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--before", type=date.fromisoformat, default=india_today())
    parser.add_argument("--members", action="store_true")
    args = parser.parse_args()
    archives = sorted(
        (args.root / "landing").glob("*/source.zip"), key=lambda p: -p.stat().st_size
    )
    with closing(
        sqlite3.connect(
            (args.root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        cards, issues = research(
            db,
            archives,
            args.before,
            ids=args.ids,
            members=args.members,
            names=load_player_names(args.root / "player-names.json"),
        )
    print(json.dumps({"stories": cards, "issues": issues}, indent=2))


if __name__ == "__main__":
    main()
