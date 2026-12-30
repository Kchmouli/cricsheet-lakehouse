"""Historical research from catalog-pinned deliveries. No copy or publication logic."""

import json
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import timedelta
from zipfile import BadZipFile

from .benchmarks import CREDIT
from .discover import sources
from .recap_insights import _standard_match
from .responses import boundary
from .scoring import over_counts
from .wickets import NOT_OUT


@dataclass(frozen=True)
class Rules:
    duel_balls: int = 12
    other_balls: int = 12
    one_day_duel: int = 18
    long_duel: int = 24
    rivalry_balls: int = 30
    rivalry_games: int = 3
    peer_innings: int = 20
    drought: int = 12
    rebuild: int = 15
    dot_trials: int = 30
    meetings: int = 20
    profile_balls: int = 120
    profile_group: int = 24

    def __post_init__(self):
        for key, value in asdict(self).items():
            if type(value) is not int or value < 1:
                raise ValueError(f"Expected a positive integer for {key}")
        if self.rivalry_games < 3 or self.peer_innings < 10 or self.dot_trials < 20:
            raise ValueError("Require >=3 rivalry games, >=10 peers and >=20 trials per group")
        if self.meetings > 100 or self.peer_innings > 50:
            raise ValueError("At most 100 meetings and 50 historical peers")

    @classmethod
    def load(cls, root):
        path = root / "insight-rules.json"
        if not path.exists():
            return cls()
        try:
            return cls(**json.loads(path.read_text(encoding="utf-8-sig")))
        except TypeError as exc:
            raise ValueError("Invalid insight-rules.json keys or structure") from exc


# Over numbers in the public evidence start at one.
FORMATS = {"T20": (6, 15, 20), "IT20": (6, 15, 20),
           "ODI": (10, 40, 50), "ODM": (10, 40, 50)}


def windows(doc):
    """Require a full unadjusted quota for phase and chase comparisons."""
    info = doc["info"]
    limits = FORMATS.get(info["match_type"])
    innings = doc["innings"]
    if (not limits or info.get("overs") != limits[2] or len(innings) != 2
            or info["balls_per_over"] != 6 or info["outcome"].get("method")
            or not info["outcome"].get("winner")
            or any(i.get("super_over") or i.get("penalty_runs") or i.get("forfeited")
                   for i in innings)):
        return None
    target = innings[1].get("target", {})
    total = sum(d["runs"]["total"] for o in innings[0]["overs"] for d in o["deliveries"])
    chased = sum(d["runs"]["total"] for o in innings[1]["overs"] for d in o["deliveries"])
    if (chased == total or info["outcome"]["winner"] != innings[int(chased > total)]["team"]):
        return None
    if target.get("overs") == limits[2] and target.get("runs") == total + 1:
        return limits
    return None


def trace(inn, limits):
    """Replay the pre-delivery state. Count wides in the score but not balls faced."""
    score = inn.get("penalty_runs", {}).get("pre", 0)
    fallen = legal = 0
    rows = []
    overs = inn["overs"]
    for no, over in enumerate(overs, 1):
        if over.get("over") != no - 1:
            return []
        start = legal
        for pos, ball in enumerate(over["deliveries"], 1):
            ex = ball.get("extras", {})
            valid = "wides" not in ex and "noballs" not in ex
            runs = ball["runs"]
            wk = ball.get("wickets", [])
            lost = sum(w["kind"] not in NOT_OUT for w in wk)
            striker = ball["batter"]
            rows.append(dict(over=no, event=pos, score=score, fallen=fallen, legal=legal,
                             batter=striker, bowler=ball["bowler"], total=runs["total"],
                             runs=runs["batter"], faced="wides" not in ex, valid=valid,
                             hit=boundary(ball), lost=lost, extras=bool(ex),
                             out=any(w["kind"] in CREDIT and w["player_out"] == striker for w in wk)))
            legal += valid
            score += runs["total"]
            fallen += lost
        if limits and (legal - start > 6 or (no < len(overs) and legal - start != 6)):
            return []
    if limits and len(overs) > limits[-1]:
        return []
    return rows


def batter_angles(rows, rules):
    batters = defaultdict(list)
    for row in rows:
        if row["faced"]:
            batters[row["batter"]].append(row)
    for player, balls in batters.items():
        first_event = next(b for b in rows if b["batter"] == player)
        n = rules.rebuild
        if len(balls) >= 2 * n and first_event["fallen"] >= 2:
            early = sum(b["runs"] for b in balls[:n])
            late = sum(b["runs"] for b in balls[n:2*n])
            if early <= n and late >= early + n:
                yield dict(topic="rebuild", player=player, start=first_event["score"],
                           down=first_event["fallen"], n=n, early=early, late=late,
                           start_over=first_event["over"], end_over=balls[2*n-1]["over"])
        # Only a boundary can end a stretch without a boundary.
        gap = []
        for ball in balls:
            if not ball["hit"]:
                gap.append(ball)
                continue
            if len(gap) >= rules.drought and sum(b["runs"] for b in gap) <= len(gap):
                yield dict(topic="release", player=player, n=len(gap),
                           runs=sum(b["runs"] for b in gap), hit=ball["runs"],
                           dots=sum(b["total"] == 0 for b in gap),
                           bowler=ball["bowler"], over=ball["over"], event=ball["event"])
            gap = []


def chase_angles(rows, target, limits):
    """Compare team runs with the rate at the start of the over, including extras."""
    quota = 6 * limits[2]
    by_over = defaultdict(list)
    for row in rows:
        by_over[row["over"]].append(row)
    for no, over in by_over.items():
        start = over[0]
        left = quota - start["legal"]
        need = target - start["score"]
        made = sum(b["total"] for b in over)
        if (no <= limits[1] or left <= 6 or need <= made
                or sum(b["valid"] for b in over) != 6
                or len({b["bowler"] for b in over}) != 1 or start["fallen"] >= 10
                or start["fallen"] + sum(b["lost"] for b in over) >= 10):
            continue
        before = need * 6 / left
        after = (need - made) * 6 / (left - 6)
        if before < (8 if limits[2] == 20 else 6) or before > 18 or abs(before - after) < 2:
            continue
        yield dict(topic="squeeze" if after > before else "counterattack",
                   target=target, start=start["score"], need=need, left=left, made=made,
                   over=no, bowler=start["bowler"], down=start["fallen"],
                   wickets=sum(b["lost"] for b in over), before=before, after=after)
    if not rows:
        return
    last = rows[-1]
    if last["legal"] == quota - 1 and target > last["score"] and last["valid"]:
        need = target - last["score"]
        if need <= 6:
            yield dict(topic="last_ball", need=need, made=last["total"], off_bat=last["runs"],
                       boundary=last["hit"], bowler=last["bowler"],
                       player=last["batter"], start=last["score"], target=target, left=1,
                       over=last["over"], event=last["event"])


def duel_rows(db, mid, number, rows, people, limits):
    """Require agreement with catalog.duels before using split figures."""
    actual = {(a, b): (r, n, w) for a, b, r, n, w in db.execute(
        "SELECT batter_id,bowler_id,runs,balls,dismissals FROM duels WHERE match_id=? AND number=?",
        (mid, number))}
    groups = defaultdict(list)
    for row in rows:
        groups[row["batter"], row["bowler"]].append(row)
    for (player, bowler), balls in groups.items():
        a, b = people.get(player), people.get(bowler)
        if not a or not b or a == b:
            continue
        runs, n, w = (sum(x[k] for x in balls) for k in ("runs", "faced", "out"))
        if not n or actual.get((a, b)) != (runs, n, w):
            continue
        rest = [x for x in rows if x["batter"] == player and x["bowler"] != bowler]
        splits = []
        if limits:
            for lo, hi in zip((0, *limits[:2]), limits):
                phase = [x for x in balls if lo < x["over"] <= hi]
                if phase:
                    splits.append(dict(start=lo+1, end=hi, runs=sum(x["runs"] for x in phase),
                                       balls=sum(x["faced"] for x in phase)))
        yield dict(player=player, bowler=bowler, batter_id=a, bowler_id=b, runs=runs, n=n,
                   dismissed=w, dots=sum(x["valid"] and x["total"] == 0 for x in balls),
                   boundaries=sum(x["hit"] for x in balls), splits=splits,
                   other_runs=sum(x["runs"] for x in rest), other_n=sum(x["faced"] for x in rest))


def duel_angle(row, rules, fmt):
    n, other = row["n"], row["other_n"]
    minimum = (rules.duel_balls if fmt in ("T20", "IT20") else
               rules.one_day_duel if fmt in ("ODI", "ODM") else rules.long_duel)
    if n < minimum or other < rules.other_balls:
        return
    gap = row["runs"] / n - row["other_runs"] / other
    if abs(gap) >= 0.6 and (gap > 0 or row["dots"] * 2 >= n or row["dismissed"]):
        yield dict(topic="duel", **row)


def stand_angles(inn, rows):
    """A credited wicket by a changed bowler, or a stand after early losses."""
    stand = []
    by_over = defaultdict(set)
    for b in rows:
        by_over[b["over"]].add(b["bowler"])
    for b, d in zip(rows, (d for o in inn["overs"] for d in o["deliveries"]), strict=True):
        pair = sorted([b["batter"], d["non_striker"]])
        if stand and stand[-1][0] != pair:
            stand = []
        stand.append((pair, b))
        if not b["lost"] and b is not rows[-1]:
            continue
        first = stand[0][1]
        runs = sum(row["total"] for _, row in stand)
        balls = sum(row["valid"] for _, row in stand)
        if runs >= 50 and balls:
            common = dict(player=pair[0], partner=pair[1], runs=runs, balls=balls,
                          start=first["score"], down=first["fallen"], over=b["over"],
                          start_over=first["over"], event=b["event"])
            if first["fallen"] >= 3 and first["score"] <= 50:
                yield dict(topic="rescue", **common)
            if (b["out"] and b["event"] <= 3 and b["over"] > 2
                    and len(by_over[b["over"]]) == len(by_over[b["over"] - 2]) == 1
                    and b["bowler"] not in by_over[b["over"] - 2]):
                yield dict(topic="breaker", bowler=b["bowler"], dismissed=b["batter"],
                           previous=next(iter(by_over[b["over"]-2])), **common)
        stand = []


def parallel_starts(rows, n):
    """Contrast boundary contributions over equal starts by the first two batters."""
    faced = defaultdict(list)
    for row in rows:
        if row["faced"]:
            faced[row["batter"]].append(row)
    starts = []
    for player, balls in list(faced.items())[:2]:
        if len(balls) < n or balls[0]["fallen"] != 0:
            return
        runs = sum(b["runs"] for b in balls[:n])
        edges = sum(b["runs"] for b in balls[:n] if b["hit"])
        starts.append((edges, runs, player))
    if len(starts) == 2:
        (low, a, one), (high, b, two) = sorted(starts)
        if abs(a-b) <= 3 and high-low >= 8:
            yield dict(topic="contrast", n=n, player=one, partner=two, runs=a, other_runs=b,
                       boundary_runs=low, other_boundaries=high)


def phase_angles(inn, rows, limits):
    """Use observed strike changes inside overs, excluding extras and wickets."""
    lo, hi, _ = limits
    middle = [b for b in rows if lo < b["over"] <= hi]
    if sum(b["valid"] for b in middle) != 6 * (hi - lo):
        return
    counts = Counter()
    for o in inn["overs"][lo:hi]:
        for player in over_counts(o["deliveries"]).values():
            counts.update(player)
    if counts["opportunities"] and counts["rotations"] * 2 >= counts["opportunities"]:
        if counts["runs"] and 3 * counts["boundary_runs"] <= counts["runs"]:
            # Reading a missing Counter key returns zero without inserting it.
            counts.setdefault("boundary_runs", 0)
            yield dict(topic="rotation", start=lo+1, end=hi, **counts)
    for start, end in ((0, lo), (lo, hi), (hi, limits[-1])):
        part = [b for b in rows if start < b["over"] <= end]
        if sum(b["valid"] for b in part) != (end-start)*6:
            continue
        yield dict(topic="era", start=start+1, end=end, runs=sum(b["total"] for b in part),
                   wickets=sum(b["lost"] for b in part), initial=part[0]["fallen"],
                   initial_score=part[0]["score"])


def peer_angle(db, ref, phase, rules):
    """Only earlier same-competition phases with comparable starting resources."""
    if ref["format"] not in ("T20", "ODI", "ODM") or not ref["competition"]:
        return
    start, end = phase["start"] - 1, phase["end"]
    # Chases also need a similar asking rate at the start of the window.
    need = None
    if ref["innings"] == 2:
        target = db.execute("SELECT target_runs FROM chase_targets WHERE match_id=?",
                            (ref["match_id"],)).fetchone()[0]
        need = target - phase["initial_score"]
    params = (start, end, ref["innings"], ref["competition"], ref["format"], ref["gender"],
              ref["level"], ref["date"], ref["date"], phase["initial"])
    peers = db.execute(f"""
        SELECT m.match_id,m.date,m.sha256,b.score-COALESCE(a.score,0),COALESCE(a.fallen,0)
        FROM matches m JOIN progression b USING(match_id)
        JOIN chase_targets t USING(match_id)
        LEFT JOIN progression a ON a.match_id=b.match_id AND a.number=b.number AND a.over_number=?
        WHERE b.over_number=? AND b.number=? AND m.competition=? AND m.format=?
          AND m.gender=? AND m.level=? AND m.date<? AND m.date>=date(?,'-3 years')
          AND abs(COALESCE(a.fallen,0)-?)<=1 AND {_standard_match('m')}
          AND NOT EXISTS(SELECT 1 FROM lineup_conflicts WHERE match_id=m.match_id)
          AND b.legal=b.over_number*6 AND COALESCE(a.legal,0)=? AND b.score>=COALESCE(a.score,0)
          AND (? IS NULL OR abs(t.target_runs-COALESCE(a.score,0)-?) <= t.scheduled-?)
        ORDER BY m.date DESC,m.match_id DESC LIMIT 50
    """, (*params, start*6, need, need, start)).fetchall()
    if len(peers) < rules.peer_innings:
        return
    values = [p[3] for p in peers]
    avg = sum(values) / len(values)
    tail = sum(v >= phase["runs"] if phase["runs"] > avg else v <= phase["runs"] for v in values)
    if tail * 10 <= len(values) and abs(phase["runs"] - avg) >= (end-start)*2:
        yield dict(**phase, mean=avg, hits=tail, need=need, peers=[
            dict(match_id=m, date=d, sha256=h, runs=r, initial=w) for m, d, h, r, w in peers])


def dot_trials(rows):
    """Next legal attempt after exactly one or three consecutive clean dots within an over."""
    trials = Counter()
    streak = 0
    last = None
    for b in rows:
        key = b["over"], b["bowler"], b["batter"]
        if key != last:
            streak = 0
        if streak in (1, 3) and b["valid"]:
            trials[streak, "n"] += 1
            trials[streak, "out"] += int(b["out"])
        streak = streak + 1 if (not b["total"] and not b["lost"] and not b["extras"]) else 0
        last = key
    return dict(one=trials[1, "n"], one_out=trials[1, "out"],
                three=trials[3, "n"], three_out=trials[3, "out"])


def pooled(samples, rules):
    """Club-only descriptive contrasts, resistant to dropping any one meeting."""
    for key, group in samples.items():
        # Do not count a meeting with no opportunities as supporting a pooled contrast.
        if key[0] == "dot_risk":
            group = [s for s in group if s["one"] and s["three"]]
        ids = {s["ref"]["match_id"] for s in group}
        if len(ids) < rules.rivalry_games:
            continue
        is_duel = key[0] == "rivalry"
        keys = ("n", "runs", "other_n", "other_runs") if is_duel else ("one", "one_out", "three", "three_out")
        a, b, c, d = keys
        totals = {k: sum(s[k] for s in group) for k in keys}
        threshold = rules.rivalry_balls if is_duel else rules.dot_trials
        if min(totals[a], totals[c]) < threshold:
            continue
        gaps = []
        for mid in sorted(ids):
            kept = [s for s in group if s["ref"]["match_id"] != mid]
            x, y, z, w = (sum(s[k] for s in kept) for k in keys)
            if not x or not z:
                break
            gaps.append(y / x - w / z)
        else:
            margin = 0.35 if is_duel else 0.03
            if not (min(gaps) >= margin or max(gaps) <= -margin):
                continue
            latest = group[-1]
            extra = (dict(player=latest["player"], bowler=latest["bowler"],
                          batter_id=latest["batter_id"], bowler_id=latest["bowler_id"],
                          dismissals=sum(s["dismissed"] for s in group)) if is_duel else {})
            yield dict(topic=key[0], ref=latest["ref"], sample=group, games=len(ids),
                       stability=[min(gaps), max(gaps)], **totals, **extra)


def profile(db, ref, batter_id, rules):
    """Freeze the boundary share before this fixture. Ignore middle-band batters."""
    prior = db.execute("""
        SELECT m.match_id,m.date,m.sha256,f.runs,f.balls,COALESCE(4*b.fours+6*b.sixes,0)
        FROM figures f JOIN matches m USING(match_id)
        LEFT JOIN boundaries b USING(match_id,player_id)
        WHERE f.player_id=? AND f.team IN (m.team1,m.team2) AND f.batted=1
          AND f.number<=2 AND m.format=? AND m.gender=? AND m.competition=?
          AND m.level='club' AND m.balls_per_over=6 AND m.result IN ('win','tie')
          AND m.date<? AND m.date>=date(?,'-3 years')
          AND NOT EXISTS(SELECT 1 FROM lineup_conflicts WHERE match_id=m.match_id)
        ORDER BY m.date,m.match_id
    """, (batter_id, ref["format"], ref["gender"], ref["competition"],
          ref["date"], ref["date"])).fetchall()
    runs, n, edges = (sum(row[i] for row in prior) for i in (3, 4, 5))
    if n < rules.profile_balls or not runs or len(prior) < 3 or edges > runs:
        return None
    band = "high" if 5*edges >= 3*runs else "low" if 5*edges <= 2*runs else None
    if band:
        return dict(band=band, prior=[dict(match_id=m, date=d, sha256=h, runs=r, balls=b, boundary_runs=e)
                                     for m,d,h,r,b,e in prior])
    return None


def profiles(db, ref, rows, people, limits, groups, rules):
    labels = {}
    for row in rows:
        if not row["faced"]:
            continue
        batter, bowler = (people.get(row[k]) for k in ("batter", "bowler"))
        if not batter or not bowler or batter == bowler:
            continue
        if batter not in labels:
            labels[batter] = profile(db, ref, batter, rules)
        if not labels[batter]:
            continue
        lo, hi = next((lo+1, hi) for lo, hi in zip((0, *limits[:2]), limits) if lo < row["over"] <= hi)
        key = (ref["competition"], ref["gender"], ref["format"], ref["opponent"], bowler, lo, hi)
        sample = groups[key]
        record = sample.setdefault((ref["match_id"], batter), dict(
            ref=ref, bowler=row["bowler"], player=row["batter"], batter_id=batter,
            n=0, runs=0, **labels[batter]))
        record["n"] += 1
        record["runs"] += row["runs"]


def profile_angles(groups, rules):
    for key, records in groups.items():
        sample = list(records.values())
        ids = {s["ref"]["match_id"] for s in sample}
        sides = [[s for s in sample if s["band"] == group] for group in ("high", "low")]
        if any(sum(s["n"] for s in side) < rules.profile_group
               or len({s["ref"]["match_id"] for s in side}) < rules.rivalry_games
               or len({s["batter_id"] for s in side}) < 3 for side in sides):
            continue
        def rate(side, exclude):
            rows = [s for s in side if s["ref"]["match_id"] != exclude]
            return sum(s["runs"] for s in rows) / sum(s["n"] for s in rows)
        gaps = [rate(sides[0], mid) - rate(sides[1], mid) for mid in sorted(ids)]
        if not (min(gaps) >= 0.35 or max(gaps) <= -0.35):
            continue
        yield dict(topic="bowler_profiles", ref=sample[-1]["ref"], sample=sample,
                   bowler=sample[-1]["bowler"], bowler_id=key[4], start=key[5], end=key[6],
                   stability=[min(gaps), max(gaps)], games=len(ids),
                   high_runs=sum(s["runs"] for s in sides[0]), high=sum(s["n"] for s in sides[0]),
                   low_runs=sum(s["runs"] for s in sides[1]), low=sum(s["n"] for s in sides[1]))


def examine(db, mid, doc, meta, rules, groups, bands):
    info = doc["info"]
    limits = windows(doc)
    if info["match_type"] in FORMATS and not limits:
        return
    if any(i.get("super_over") for i in doc["innings"]):
        return
    people = info["registry"]["people"]
    for number, inn in enumerate(doc["innings"], 1):
        rows = trace(inn, limits)
        if not rows or inn.get("forfeited") or inn.get("penalty_runs"):
            continue
        team = inn["team"]
        opponent = next(t for t in info["teams"] if t != team)
        ref = dict(**meta, innings=number, team=team, opponent=opponent)
        expected = db.execute(
            "SELECT runs,wickets,legal_balls FROM innings WHERE match_id=? AND number=? AND team=?",
            (mid, number, team)).fetchone()
        if tuple(sum(r[k] for r in rows) for k in ("total", "lost", "valid")) != expected:
            continue
        for angles in (batter_angles(rows, rules), stand_angles(inn, rows),
                       parallel_starts(rows, rules.rebuild)):
            for fact in angles:
                yield dict(ref=ref, **fact)
        scope = (ref["competition"], ref["gender"], ref["format"], ref["level"], team, opponent)
        club = ref["level"] == "club" and ref["competition"]
        for duel in duel_rows(db, mid, number, rows, people, limits):
            for fact in duel_angle(duel, rules, ref["format"]):
                yield dict(ref=ref, **fact)
            if club and duel["other_n"]:
                groups["rivalry", *scope, duel["batter_id"], duel["bowler_id"]].append(dict(ref=ref, **duel))
        if limits:
            if club:
                profiles(db, ref, rows, people, limits, bands, rules)
                groups["dot_risk", *scope, number].append(dict(ref=ref, **dot_trials(rows)))
            if number == 2:
                for fact in chase_angles(rows, inn["target"]["runs"], limits):
                    yield dict(ref=ref, **fact)
            for fact in phase_angles(inn, rows, limits):
                if fact["topic"] == "era":
                    for comparison in peer_angle(db, ref, fact, rules):
                        yield dict(ref=ref, **comparison)
                else:
                    yield dict(ref=ref, **fact)


def research(db, archives, pairs, day, rules, *, specific=None):
    """Bound the daily replay by fixture. With no schedule use recent completed games."""
    if not archives:
        if specific is not None:
            raise ValueError("No local delivery archive")
        return [], {"status": "No local delivery archive"}
    pool = {}
    counts = Counter()
    since = (day - timedelta(days=5*365 if pairs else 14)).isoformat()
    for mid, dt, comp, fmt, gender, level, venue, digest in db.execute(
        """SELECT match_id,date,competition,format,gender,level,venue,sha256 FROM matches m
           WHERE m.date<? AND result IN ('win','tie','draw') AND
           NOT EXISTS(SELECT 1 FROM lineup_conflicts WHERE match_id=m.match_id)
           ORDER BY date DESC,match_id DESC""", (day.isoformat(),)
    ):
        if specific is not None:
            if mid not in specific:
                continue
        elif dt < since or (pairs and mid not in pairs):
            continue
        pair = pairs.get(mid)
        if specific is None and counts[pair] >= (rules.meetings if pairs else 8):
            continue
        counts[pair] += 1
        pool[mid] = dict(match_id=mid, date=dt, competition=comp, format=fmt, gender=gender,
                         level=level, venue=venue, sha256=digest)
    if specific is not None and set(pool) != set(specific):
        raise ValueError("Match missing, conflicted, incomplete or outside the cutoff")
    if not pool:
        return [], {"status": "No eligible matches"}
    try:
        docs = dict(sources({m: r["sha256"] for m, r in pool.items()}, archives))
    except (ValueError, BadZipFile, OSError) as exc:
        if specific is not None:
            raise
        return [], {"status": f"Delivery research withheld. {exc}"}
    groups = defaultdict(list)
    facts = []
    bands = defaultdict(dict)
    excluded = []
    for mid in reversed(pool):
        doc = docs[mid]
        # Multi-day games may start before the cutoff and finish after it.
        if max(doc["info"]["dates"]) >= day.isoformat():
            if specific is not None:
                raise ValueError("Match finishes on or after the cutoff")
            excluded.append(mid)
            continue
        if doc["info"]["match_type"] in FORMATS and not windows(doc):
            excluded.append(mid)
            continue
        facts.extend(examine(db, mid, doc, pool[mid], rules, groups, bands))
    facts.extend(pooled(groups, rules))
    facts.extend(profile_angles(bands, rules))
    return facts, {"status": "Replayed", "matches": len(docs), "excluded": excluded, "facts": len(facts),
                   "as_of": day.isoformat(), "rules": asdict(rules)}
