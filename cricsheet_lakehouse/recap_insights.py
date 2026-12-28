"""Descriptive review leads from regulation innings. No publication decisions."""

from collections import defaultdict
from itertools import pairwise


def wicket_window(points):
    """Strongest two consecutive complete overs, preferring fewer runs."""
    windows = []
    for end in range(2, len(points)):
        start, middle, finish = points[end - 2 : end + 1]
        if middle[0] != start[0] + 1 or finish[0] != middle[0] + 1:
            continue
        if middle[3] - start[3] != 6 or finish[3] - middle[3] != 6:
            continue
        windows.append((finish[2] - start[2], finish[1] - start[1], middle[0]))
    return min(windows, key=lambda w: (-w[0], w[1], w[2]), default=None)


def recovery(points, start, runs):
    """Inspect only the five overs immediately after the selected cluster."""
    after = [p for p in points if start + 1 <= p[0] <= start + 6]
    if len(after) != 6 or any(
        b[0] - a[0] != 1 or b[3] - a[3] != 6 or b[2] != a[2] for a, b in pairwise(after)
    ):
        return None
    gained = after[-1][1] - after[0][1]
    if gained < 30 or gained * 2 <= runs * 5:
        return None
    return {
        "first_over": start + 2,
        "last_over": start + 6,
        "runs": gained,
        "wickets": 0,
    }


def _standard_match(alias):
    # Compare scheduled opportunities, not overs actually used. A successful
    # early chase or an all-out innings may finish well before the quota.
    return f"""({alias}.format IN ('T20','ODI','ODM') AND {alias}.balls_per_over=6
        AND {alias}.result IN ('win','tie')
        AND EXISTS (
            SELECT 1 FROM chase_targets t
            JOIN innings first ON first.match_id=t.match_id AND first.number=1
            WHERE t.match_id={alias}.match_id AND t.method IS NULL
              AND t.scheduled=CASE WHEN {alias}.format='T20' THEN 20 ELSE 50 END
              AND t.target_overs=t.scheduled AND t.target_runs=first.runs+1
              AND first.forfeited=0
        ))"""


_COMPARABLE = _standard_match("current") + " AND " + _standard_match("m")


def share_history(db, mid, lead):
    """Compare like innings in up to 50 preceding limited-overs matches."""
    if lead["topic"] not in ("batting_share", "partnership"):
        return None
    rows = db.execute(
        f"""
        SELECT m.match_id,m.date,m.sha256,i.runs,
            CASE WHEN ? THEN (SELECT max(p.runs) FROM partnerships p
                WHERE p.match_id=i.match_id AND p.number=i.number)
            ELSE (SELECT max(f.runs) FROM figures f WHERE f.match_id=i.match_id
             AND f.number=i.number AND f.team=i.team AND f.batted=1) END
        FROM matches current JOIN matches m ON
            m.competition=current.competition AND m.level=current.level
            AND m.gender=current.gender AND m.format=current.format
            AND m.balls_per_over=current.balls_per_over AND m.date<current.date
        JOIN innings i ON i.match_id=m.match_id AND i.number=?
        WHERE current.match_id=? AND current.competition!=''
            AND {_COMPARABLE}
            AND i.forfeited=0 AND i.runs>=100 AND i.legal_balls>0
        ORDER BY m.date DESC,m.match_id DESC LIMIT 50
    """,
        (lead["topic"] == "partnership", lead["innings"], mid),
    ).fetchall()
    if len(rows) < 20 or any(r[4] is None for r in rows):
        return None
    sample = [
        {"id": uid, "date": day, "sha256": digest, "total": total, "top": top}
        for uid, day, digest, total, top in rows
    ]
    if lead["topic"] == "partnership":
        return {"sample": sample, "hits": sum(r["top"] >= lead["runs"] for r in sample)}
    hits = sum(
        r["top"] * lead["team_runs"] >= lead["runs"] * r["total"] for r in sample
    )
    return {"sample": sample, "hits": hits}


def bowling_history(db, mid, lead):
    """One observation per bowler per innings, with identical workload."""
    rows = db.execute(
        f"""
        SELECT m.match_id,m.date,m.sha256,f.player_id,f.conceded
        FROM matches current JOIN matches m ON
            m.competition=current.competition AND m.level=current.level
            AND m.gender=current.gender AND m.format=current.format
            AND m.balls_per_over=current.balls_per_over AND m.date<current.date
        JOIN innings i ON i.match_id=m.match_id AND i.number=?
        JOIN figures f ON f.match_id=i.match_id AND f.number=i.number AND f.team=i.opponent
        WHERE current.match_id=? AND current.competition!=''
            AND {_COMPARABLE} AND i.forfeited=0
            AND f.wickets=0 AND f.legal_balls=? AND i.legal_balls-f.legal_balls>=36
        ORDER BY m.date DESC,m.match_id DESC,f.player_id LIMIT 50
    """,
        (lead["innings"], mid, lead["legal_balls"]),
    ).fetchall()
    if len(rows) < 20:
        return None
    sample = [
        {"id": uid, "date": day, "sha256": digest, "player_id": pid, "conceded": runs}
        for uid, day, digest, pid, runs in rows
    ]
    return {
        "sample": sample,
        "hits": sum(r["conceded"] <= lead["conceded"] for r in sample),
    }


def match_leads(db, mid):
    leads = []
    eligible = set()
    for n, team, total, balls, bpo in db.execute(
        """
        SELECT number,team,runs,legal_balls,balls_per_over FROM innings
        JOIN matches USING(match_id) WHERE match_id=? AND forfeited=0 ORDER BY number""",
        (mid,),
    ):
        if bpo == 6:
            points = [
                (0, 0, 0, 0),
                *db.execute(
                    """SELECT over_number,score,fallen,legal FROM progression
                WHERE match_id=? AND number=? ORDER BY over_number""",
                    (mid, n),
                ),
            ]
            window = wicket_window(points)
            if window:
                eligible.add(team)
                lost, runs, start = window
                if lost >= 3:
                    leads.append(
                        {
                            "topic": "wicket_cluster",
                            "innings": n,
                            "team": team,
                            "first_over": start,
                            "last_over": start + 1,
                            "runs": runs,
                            "wickets": lost,
                            "summary": f"{team} lost {lost} wickets for {runs} runs in overs {start}–{start + 1}.",
                        }
                    )
                    rebound = recovery(points, start, runs)
                    if rebound:
                        leads[-1]["recovery"] = rebound
                        leads[-1]["summary"] = (
                            f"{team} lost {lost} wickets for {runs} in overs {start}–{start + 1}, then added {rebound['runs']} without loss in the next five overs."
                        )
        if total >= 100 and balls > 0:
            stand = db.execute(
                """SELECT stand,first_batter,second_batter,runs,legal_balls
                FROM partnerships WHERE match_id=? AND number=?
                ORDER BY runs DESC, stand LIMIT 1""",
                (mid, n),
            ).fetchone()
            if stand:
                position, a, b, added, legal = stand
                if added >= 100 or (added >= 50 and added * 5 >= total * 2):
                    leads.append(
                        {
                            "topic": "partnership",
                            "innings": n,
                            "team": team,
                            "stand": position,
                            "batters": [a, b],
                            "runs": added,
                            "legal_balls": legal,
                            "team_runs": total,
                            "summary": f"{a} and {b} added {added} in {legal} legal balls for {team}.",
                        }
                    )
        figures = db.execute(
            """SELECT player_id,player,team,runs,balls,legal_balls,conceded,wickets
            FROM figures WHERE match_id=? AND number=? ORDER BY player_id""",
            (mid, n),
        ).fetchall()
        charged = sum(f[6] for f in figures)
        for pid, name, side, runs, faced, legal, given, wickets in figures:
            if side == team and total >= 100 and 5 * runs >= 2 * total:
                leads.append(
                    {
                        "topic": "batting_share",
                        "innings": n,
                        "team": team,
                        "player_id": pid,
                        "runs": runs,
                        "balls_faced": faced,
                        "team_runs": total,
                        "summary": f"{name} scored {runs} off {faced}, {100 * runs / total:.1f}% of the {total} runs scored by {team}.",
                    }
                )
            rest = balls - legal
            others = charged - given
            if (
                side != team
                and legal >= 18
                and rest >= 36
                and wickets == 0
                and others > 0
                and 2 * given * rest <= others * legal
            ):
                leads.append(
                    {
                        "topic": "wicketless_control",
                        "innings": n,
                        "team": side,
                        "player_id": pid,
                        "conceded": given,
                        "legal_balls": legal,
                        "other_conceded": others,
                        "other_balls": rest,
                        "summary": f"{name} took no wickets but conceded {given} off {legal} legal balls. The other {side} bowlers conceded {others} off {rest} legal balls.",
                    }
                )
    priority = {
        "wicket_cluster": 0,
        "wicketless_control": 1,
        "batting_share": 2,
        "partnership": 3,
    }
    leads.sort(
        key=lambda x: (
            priority[x["topic"]],
            "recovery" not in x,
            -x.get("wickets", 0),
            -x.get("runs", 0) / x.get("team_runs", 1)
            if x["topic"] == "batting_share"
            else 0,
            x["innings"],
        )
    )
    for lead in leads:
        history = (
            bowling_history(db, mid, lead)
            if lead["topic"] == "wicketless_control"
            else share_history(db, mid, lead)
        )
        if history:
            lead["comparison"] = history
    return leads, sorted(eligible)


def series_leads(fixtures, matches):
    samples = defaultdict(list)
    hits = defaultdict(list)
    for fixture in fixtures:
        if fixture["state"] != "ready":
            continue
        mid = fixture["match_id"]
        match = matches[mid]
        for team in match["window_teams"]:
            samples[team].append(mid)
        for team in {
            lead["team"]
            for lead in match["insights"]
            if lead["topic"] == "wicket_cluster"
        }:
            hits[team].append(mid)
    return [
        {
            "topic": "repeated_clusters",
            "team": team,
            "matches": sorted(hits[team]),
            "eligible_matches": sorted(samples[team]),
            "summary": f"{team} lost at least three wickets in two consecutive full overs in {len(hits[team])} of {len(samples[team])} eligible matches.",
        }
        for team in sorted(samples, key=lambda t: (-len(hits[t]), t))
        if len(samples[team]) >= 3 and len(hits[team]) >= 2
    ]
