"""Read-only editorial selection for one posting day. Optional offline HTML."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from html import escape
from itertools import groupby
from pathlib import Path
from zipfile import BadZipFile

from .calendar import plan
from .eligibility import team_key
from .insight_rank import preview_angle, preview_score, recent_facts, shortlist
from .milestone_pace import add_delivery_pace
from .player_names import apply_to_daily_picks, load_player_names, resolve_name
from .story_display import prepare_display
from .timing import away_option, eligible, india_today


def discover(db, today, series):
    """Flag recent catalog groups for verification, without inferring schedules."""
    known = {
        f["match_id"]
        for entry in series.values()
        for f in entry["fixtures"]
        if "match_id" in f
    }
    groups = {}
    cutoff = (today - timedelta(days=30)).isoformat()
    for mid, event, season, gender, level, fmt, day in db.execute(
        """
        WITH active AS (
            SELECT DISTINCT competition,season,gender,level FROM matches
            WHERE date>=? AND date<? AND competition IS NOT NULL AND competition!=''
        )
        SELECT m.match_id,m.competition,m.season,m.gender,m.level,m.format,m.date
        FROM matches m JOIN active a ON m.competition=a.competition
            AND m.season IS a.season AND m.gender=a.gender AND m.level=a.level
        WHERE m.date<? AND (m.date>=? OR coalesce(m.season,'') NOT IN ('','unknown','None'))
        ORDER BY m.date DESC,m.match_id
    """,
        (cutoff, today.isoformat(), today.isoformat(), cutoff),
    ):
        if mid in known:
            continue
        group = groups.setdefault(
            (event, season, gender, level, fmt),
            {
                "event": event,
                "season": season,
                "gender": gender,
                "level": level,
                "format": fmt,
                "latest": day,
                "earlier": 0,
                "matches": [],
            },
        )
        group["matches"].append(mid)
        group["earlier"] += int(day < cutoff)
    return list(groups.values())


def category(item):
    if not item["in_recap_queue"]:
        return "Historical research"
    if item["kind"] == "tour":
        return "Tour review"
    return "Series review" if item["kind"] == "series" else "Match review"


# Metric -> (recurring interval, inclusive warning distance).
MILESTONES = {
    "matches played": (50, 1),
    "Player of the Match awards": (5, 1),
    "runs": (1000, 50),
    "sixes": (50, 3),
    "fours": (100, 5),
    "wickets": (50, 3),
    "fifties": (10, 1),
    "centuries": (5, 1),
    "five-wicket hauls": (5, 1),
    "catches": (50, 2),
    "stumpings": (25, 1),
}


def boundary_ready(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    return (version == 0 or version >= 6) and bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='boundaries'").fetchone()
    )


def lineup_ready(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    return (version == 0 or version >= 7) and bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='lineups'").fetchone()
    )


def lineup_totals(db, scope, today, since):
    return db.execute(
        """WITH totals AS (
            SELECT l.player_id, l.player, l.team, m.date,
                   count(*) OVER w AS games, min(m.date) OVER w AS first_seen,
                   sum(l.award) OVER w AS "Player of the Match awards",
                   count(*) OVER w - count(l.award) OVER w AS missing_awards,
                   row_number() OVER (
                       PARTITION BY l.player_id ORDER BY m.date DESC, m.match_id DESC
                   ) AS position
            FROM matches m JOIN lineups l USING(match_id)
            WHERE m.competition=? AND m.gender=? AND m.level=? AND m.format=?
              AND m.balls_per_over=? AND m.date<?
            WINDOW w AS (PARTITION BY l.player_id)
        )
        SELECT *, games AS "matches played" FROM totals WHERE position=1 AND date>=?""",
        (*scope, today.isoformat(), since),
    )


DOUBLES = ((1000, 50), (1000, 100), (2000, 100), (3000, 200))


def nearby_doubles(runs, wickets):
    """Both totals must be within reach and at least one must be short."""
    for run_target, wicket_target in DOUBLES:
        runs_needed = max(0, run_target - runs)
        wickets_needed = max(0, wicket_target - wickets)
        if not (runs_needed or wickets_needed):
            continue
        if runs_needed <= MILESTONES["runs"][1] and wickets_needed <= MILESTONES["wickets"][1]:
            yield {
                "run_target": run_target, "wicket_target": wicket_target,
                "runs_needed": runs_needed, "wickets_needed": wickets_needed,
            }


def figure_appearances(db):
    # A pre-upgrade catalog still supports non-boundary milestones.
    boundary_join = (
        "LEFT JOIN boundaries b ON b.match_id=f.match_id AND b.player_id=f.player_id"
        if boundary_ready(db) else
        "LEFT JOIN (SELECT NULL AS fours, NULL AS sixes) b ON 0"
    )
    exclusions = ""
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='lineup_conflicts'").fetchone():
        exclusions = """AND NOT EXISTS (
            SELECT 1 FROM lineup_conflicts x
            WHERE x.match_id=f.match_id AND x.player_id=f.player_id
        )"""
    return f"""
                SELECT f.player_id, f.player, f.team, m.date, m.match_id,
                       sum(f.runs) AS runs, sum(f.wickets) AS wickets,
                       sum(f.batted) AS batting_innings, sum(f.balls) AS balls,
                       sum(f.legal_balls OR f.conceded OR f.wickets) AS bowling_innings,
                       sum(f.legal_balls) AS legal_balls,
                       max(f.batted OR f.legal_balls OR f.conceded OR f.wickets OR f.runs) AS active,
                       max(b.fours) AS fours, max(b.sixes) AS sixes,
                       sum(f.runs BETWEEN 50 AND 99) AS fifties,
                       sum(f.runs >= 100) AS centuries,
                       sum(f.wickets >= 5) AS hauls,
                       sum(f.catches) AS catches, sum(f.stumpings) AS stumpings
                FROM matches m JOIN figures f USING(match_id)
                {boundary_join}
                WHERE m.competition=? AND m.gender=? AND m.level=? AND m.format=?
                  AND m.balls_per_over=? AND m.date<? AND f.player_id<>''
                {exclusions}
                GROUP BY f.player_id, m.match_id, f.team, f.player
    """


def milestone_watch(db, requests, today):
    """Return individual milestones for callers using the original list format."""
    return milestone_report(db, requests, today)["milestones"]


def record_leaders(rows):
    """Include historical players even when their teams are not scheduled."""
    leaders = {}
    for metric in ("runs", "wickets", "sixes", "fours"):
        best = max((r[metric] or 0 for r in rows), default=0)
        if best:
            holders = sorted(
                ((r["player_id"], r["player"]) for r in rows if r[metric] == best)
            )
            leaders[metric] = (best, holders)
    return leaders


def milestone_priority(metric, target):
    """Tier upcoming milestones so major career landmarks rank above minor awards."""
    if metric in ("runs", "wickets", "centuries", "five-wicket hauls"):
        return "high"
    if metric == "matches played" and target >= 100:
        return "high"
    if metric == "Player of the Match awards" and target < 10:
        return "low"
    return "medium"


def _double_club_summary(rows_all, run_target, wicket_target):
    """Count and list players in the same competition scope who already reached both marks."""
    members = sorted(
        [
            {
                "player_id": r["player_id"],
                "player": r["player"],
                "runs": r["runs"],
                "wickets": r["wickets"],
                "matches": r["games"],
            }
            for r in rows_all
            if (r["runs"] or 0) >= run_target and (r["wickets"] or 0) >= wicket_target
        ],
        key=lambda x: (x["matches"], -x["runs"], x["player_id"]),
    )
    return len(members), members[:5]


def milestone_report(db, requests, today):
    """Calculate individual and combined targets from the same catalog snapshot."""
    doubles = []
    records = []
    scopes = {}
    for row in requests:
        if row.get("kind") == "evergreen" or row["competition"] == "International head-to-head":
            continue
        scope = tuple(row[k] for k in (
            "competition", "gender", "level", "format", "balls_per_over"
        ))
        for side in ("team", "opponent"):
            if row.get(side):
                scopes.setdefault(scope, set()).add(team_key(scope[0], row[side]))

    results = []
    since = (today - timedelta(days=180)).isoformat()
    appearances = figure_appearances(db)
    for scope, sides in scopes.items():
        rows = db.execute(
            f"""WITH appearances AS (
                {appearances}
            ), totals AS (
                SELECT player_id, player, team, date,
                       sum(runs) OVER w AS runs, sum(wickets) OVER w AS wickets,
                       sum(fours) OVER w AS fours, sum(sixes) OVER w AS sixes,
                       sum(fifties) OVER w AS fifties, sum(centuries) OVER w AS centuries,
                       sum(hauls) OVER w AS "five-wicket hauls",
                       sum(catches) OVER w AS catches, sum(stumpings) OVER w AS stumpings,
                       min(date) OVER w AS first_seen, count(*) OVER w AS games,
                       row_number() OVER (
                           PARTITION BY player_id ORDER BY date DESC, match_id DESC
                       ) AS position
                FROM appearances WINDOW w AS (PARTITION BY player_id)
            )
            SELECT *
            FROM totals WHERE position=1""",
            (*scope, today.isoformat()),
        )
        sources = [("figures", rows)]
        if lineup_ready(db):
            sources.append(("lineups", lineup_totals(db, scope, today, since)))
        for source, rows in sources:
            rows.row_factory = sqlite3.Row
            columns = {col[0] for col in rows.description}
            if source == "figures":
                rows = rows.fetchall()
                leaders = record_leaders(rows)
            for row in rows:
                if row["date"] < since or team_key(scope[0], row["team"]) not in sides:
                    continue
                identity = {
                    "competition": scope[0], "gender": scope[1], "level": scope[2],
                    "format": scope[3], "balls_per_over": scope[4],
                    "player_id": row["player_id"], "player": row["player"], "team": row["team"],
                    "first": row["first_seen"], "last": row["date"], "matches": row["games"],
                }
                if source == "figures":
                    for metric, (best, holders) in leaders.items():
                        total = row[metric] or 0
                        gap = best - total
                        if not total or gap > MILESTONES[metric][1]:
                            continue
                        if not gap and len(holders) == 1:
                            continue
                        records.append({
                            **identity, "metric": metric, "total": total, "record": best,
                            "to_equal": gap, "to_lead": gap + 1,
                            "holders": [{"player_id": pid, "player": name} for pid, name in holders],
                        })
                    targets = list(nearby_doubles(row["runs"], row["wickets"]))
                    enriched_targets = []
                    for t in targets:
                        club_n, club_list = _double_club_summary(
                            rows, t["run_target"], t["wicket_target"]
                        )
                        enriched_targets.append(
                            {**t, "existing_club_count": club_n, "existing_club": club_list}
                        )
                    if enriched_targets:
                        doubles.append({
                            **identity, "runs": row["runs"], "wickets": row["wickets"],
                            "targets": enriched_targets,
                        })
                for metric, (step, margin) in MILESTONES.items():
                    if metric not in columns:
                        continue
                    total = row[metric] or 0
                    gap = step - total % step
                    if gap <= margin:
                        target_val = total + gap
                        prio = milestone_priority(metric, target_val)
                        double_note = None
                        if source == "figures" and metric in ("runs", "wickets") and enriched_targets:
                            for dt in sorted(
                                enriched_targets,
                                key=lambda x: (-x["run_target"], -x["wicket_target"]),
                            ):
                                if (metric == "runs" and dt["run_target"] == target_val) or (
                                    metric == "wickets" and dt["wicket_target"] == target_val
                                ):
                                    if dt["existing_club_count"] == 0:
                                        double_note = (
                                            f"Would become the first player in recorded {scope[0]} matches "
                                            f"to reach {dt['run_target']:,} runs and {dt['wicket_target']} wickets "
                                            f"(currently {row['runs']:,} runs, {row['wickets']} wickets)."
                                        )
                                    else:
                                        double_note = (
                                            f"Would join {dt['existing_club_count']} recorded {scope[0]} "
                                            f"player{'s' if dt['existing_club_count'] != 1 else ''} with "
                                            f"{dt['run_target']:,}+ runs and {dt['wicket_target']}+ wickets."
                                        )
                                    break
                        results.append({
                            **identity,
                            "source": source,
                            "priority": prio,
                            "missing_awards": row["missing_awards"] if source == "lineups" else None,
                            "metric": metric, "total": total, "target": target_val,
                            "gap": gap,
                            **({"double_context": double_note} if double_note else {}),
                        })
    prio_rank = {"high": 0, "medium": 1, "low": 2}
    results.sort(key=lambda r: (
        prio_rank.get(r.get("priority", "medium"), 1),
        r["gap"] / MILESTONES[r["metric"]][1],
        r["competition"], r["player_id"], r["metric"], r["gender"], r["level"],
        r["format"], r["balls_per_over"],
    ))
    doubles.sort(key=lambda r: (
        r["competition"], r["gender"], r["level"], r["format"], r["balls_per_over"],
        r["player_id"],
    ))
    records.sort(key=lambda r: (
        r["to_equal"] / MILESTONES[r["metric"]][1], r["competition"], r["gender"],
        r["level"], r["format"], r["balls_per_over"], r["metric"], r["player_id"],
    ))
    return {"milestones": results, "all_rounder_milestones": doubles, "record_watch": records}


def compare_speeds(db, scope, hits, archives=()):
    """Rank first crossings by listed appearances within one competition scope."""
    if not hits or not lineup_ready(db):
        return
    requests = {}
    for hit in hits:
        for crossing in hit["crossings"]:
            metric, target = crossing["metric"], crossing["target"]
            if metric == "all-rounder double":
                key = tuple(sorted(target.items()))
            elif metric in ("runs", "wickets", "fours", "sixes"):
                key = ((metric, target),)
            else:
                continue
            requests.setdefault(key, []).append((hit, crossing))
    if not requests:
        return
    cutoff = (date.fromisoformat(max(h["date"] for h in hits)) + timedelta(days=1)).isoformat()
    # Unlisted substitute fielders can take catches without an appearance.
    # Unlisted batting/bowling activity instead makes the count uncertain.
    rows = db.execute(f"""
        WITH stats AS ({figure_appearances(db)}), events AS (
            SELECT l.player_id, l.match_id, m.date, 1 AS listed,
                   0 AS runs, 0 AS wickets, 0 AS fours, 0 AS sixes, 0 AS batting_innings, 0 AS balls,
                   0 AS bowling_innings, 0 AS legal_balls
            FROM lineups l JOIN matches m USING(match_id)
            WHERE m.competition=? AND m.gender=? AND m.level=? AND m.format=?
              AND m.balls_per_over=? AND m.date<?
            UNION ALL
            SELECT player_id, match_id, date, 0, runs, wickets, fours, sixes, batting_innings, balls,
                   bowling_innings, legal_balls
            FROM stats WHERE active
            UNION ALL
            SELECT x.player_id, x.match_id, m.date, 0, 0, 0, 0, 0, 0, 0, 0, 0
            FROM lineup_conflicts x JOIN matches m USING(match_id)
            WHERE m.competition=? AND m.gender=? AND m.level=? AND m.format=?
              AND m.balls_per_over=? AND m.date<?
        )
        SELECT player_id, date, match_id, max(listed)=0 AS missing,
               count(*) OVER (PARTITION BY player_id,date) AS same_day,
               sum(runs) AS runs, sum(wickets) AS wickets,
               sum(fours) AS fours, sum(sixes) AS sixes,
               sum(batting_innings) AS batting_innings, sum(balls) AS balls,
               sum(bowling_innings) AS bowling_innings, sum(legal_balls) AS legal_balls
        FROM events GROUP BY player_id, date, match_id
        ORDER BY player_id, date, match_id
    """, (*scope, cutoff) * 3)
    rows.row_factory = sqlite3.Row

    offsets = {}
    records = {key: {} for key in requests}
    for pid, games in groupby(rows, key=lambda r: r["player_id"]):
        totals = dict.fromkeys(("runs", "wickets", "fours", "sixes"), 0)
        innings = balls = bowling_innings = legal_balls = 0
        pending = set(requests)
        for count, row in enumerate(games, 1):
            if row["missing"] or not pending:
                break
            prior = totals.copy()
            for metric in totals:
                totals[metric] += row[metric] or 0
            for key in tuple(pending):
                if all(totals[metric] >= threshold for metric, threshold in key):
                    pending.remove(key)
                    if row["same_day"] == 1:
                        records[key][pid] = (row["date"], row["match_id"], count)
                        metric, target = key[0]
                        prefix = (bowling_innings, legal_balls) if metric == "wickets" else (innings, balls)
                        offsets[key, pid] = (*prefix, target - prior[metric])
            innings += row["batting_innings"]
            balls += row["balls"]
            bowling_innings += row["bowling_innings"]
            legal_balls += row["legal_balls"]
    for key, comparisons in requests.items():
        for hit, crossing in comparisons:
            own = records[key].get(hit["player_id"])
            if not own or own[1] != hit["match_id"]:
                continue
            sample = [n for day, _, n in records[key].values() if day <= hit["date"]]
            if len(sample) < 2:
                continue
            crossing["speed"] = {
                "appearances": own[2], "rank": 1 + sum(n < own[2] for n in sample),
                "tied": sample.count(own[2]) > 1, "players": len(sample),
                "fastest": min(sample),
            }

    add_delivery_pace(db, archives or (), requests, records, offsets)


def achieved_milestones(db, today, queue, archives=()):
    """Replay dated competition totals for recent or newly delivered matches."""
    history = db.execute("SELECT history FROM checkpoint").fetchone()[0]
    batches = json.loads(history or "[]")
    changed = set(queue.get("changed_matches", []))
    if batches:
        changed.update(batches[-1]["ids"])
    since = (today - timedelta(days=7)).isoformat()
    scopes = {}
    for mid, digest, day, *scope in db.execute(
        """SELECT match_id, sha256, date, competition, gender, level, format, balls_per_over
           FROM matches m WHERE date<? AND competition IS NOT NULL
           AND (date>=? OR match_id IN (SELECT value FROM json_each(?)))
           AND (result IN ('tie','draw','no result')
                OR (result='win' AND winner IN (team1,team2)))
           AND EXISTS (SELECT 1 FROM innings i WHERE i.match_id=m.match_id AND legal_balls>0)""",
        (today.isoformat(), since, json.dumps(sorted(changed))),
    ):
        tracked = queue.get("matches", {}).get(mid)
        if tracked and (tracked["state"] != "ready" or tracked.get("sha256") != digest):
            continue
        scopes.setdefault(tuple(scope), {})[mid] = digest

    found = []
    sources = [("figures", figure_appearances(db), {
        "runs": "runs", "wickets": "wickets", "fours": "fours", "sixes": "sixes",
        "centuries": "centuries", "fifties": "fifties", "five-wicket hauls": "hauls",
        "catches": "catches", "stumpings": "stumpings",
    })]
    if lineup_ready(db):
        sources.append(("lineups", """
            SELECT l.player_id, l.player, l.team, m.date, m.match_id, 1 AS games, l.award
            FROM matches m JOIN lineups l USING(match_id)
            WHERE m.competition=? AND m.gender=? AND m.level=? AND m.format=?
              AND m.balls_per_over=? AND m.date<?
        """, {"matches played": "games", "Player of the Match awards": "award"}))
    for scope, targets in scopes.items():
        start_index = len(found)
        for source, query, metrics in sources:
            sums = ", ".join(
                f"sum(coalesce({column},0)) OVER w AS total_{column}"
                for column in metrics.values()
            )
            rows = db.execute(f"""
                WITH games AS ({query}), running AS (
                    SELECT *, {sums},
                           count(*) OVER (PARTITION BY player_id,date) AS same_day
                    FROM games WINDOW w AS (PARTITION BY player_id ORDER BY date)
                )
                SELECT * FROM running WHERE same_day=1
                  AND match_id IN (SELECT value FROM json_each(?))
                """, (*scope, today.isoformat(), json.dumps(list(targets))))
            rows.row_factory = sqlite3.Row
            for row in rows:
                after = {k: row["total_" + v] for k, v in metrics.items()}
                before = {k: after[k] - (row[v] or 0) for k, v in metrics.items()}
                crossings = []
                for metric, total in after.items():
                    step = MILESTONES[metric][0]
                    start = (before[metric] // step + 1) * step
                    thresholds = list(range(start, total + 1, step))
                    if metric in ("centuries", "five-wicket hauls") and not before[metric] and total:
                        thresholds.insert(0, 1)
                    for target in thresholds:
                        crossings.append({"metric": metric, "target": target,
                                          "before": before[metric], "after": total})
                if source == "figures":
                    for runs, wickets in DOUBLES:
                        if (after["runs"] >= runs and after["wickets"] >= wickets
                                and (before["runs"] < runs or before["wickets"] < wickets)):
                            crossings.append({
                                "metric": "all-rounder double",
                                "target": {"runs": runs, "wickets": wickets},
                                "before": {k: before[k] for k in ("runs", "wickets")},
                                "after": {k: after[k] for k in ("runs", "wickets")},
                            })
                if crossings:
                    found.append({
                        "competition": scope[0], "gender": scope[1], "level": scope[2],
                        "format": scope[3], "balls_per_over": scope[4],
                        "match_id": row["match_id"], "sha256": targets[row["match_id"]],
                        "date": row["date"], "player_id": row["player_id"],
                        "player": row["player"], "team": row["team"], "source": source,
                        "crossings": crossings,
                    })
        compare_speeds(db, scope, found[start_index:], archives)
    return sorted(found, key=lambda r: (r["date"], r["match_id"], r["player_id"], r["source"]), reverse=True)


def milestone_value(value):
    if isinstance(value, dict):
        return f"{value['runs']:,} runs and {value['wickets']} wickets"
    return f"{value:,}"


def daily(
    root,
    rows,
    day,
    limit=5,
    platform=None,
    away=(),
    archives=None,
    *,
    policy=None,
    bilateral_allowlist=None,
):
    from .competition_policy import load_policy as _load_policy
    from .coverage_guardrails import filter_achieved_milestones, filter_milestones
    from .coverage_profile import CoverageIndex, build_coverage_profiles

    today = india_today()
    if not eligible(day, today, away):
        raise ValueError("Select today, tomorrow or an explicit absence date in IST")
    if not 1 <= limit <= 10:
        raise ValueError("Use a limit between 1 and 10")
    # Limit the calendar to the requested day. Evidence always stops before today.
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise ValueError("Expected a schedule array of objects")
    active_policy = (
        policy.with_allowlist(bilateral_allowlist)
        if policy is not None
        else _load_policy(root, bilateral_allowlist=bilateral_allowlist)
    )
    recent = recent_facts(root, today, platform)
    day_rows = [r for r in rows if date.fromisoformat(r["date"]) == day]
    requests = []
    skipped_policy = []
    for r in day_rows:
        ok, _tier, reason = active_policy.is_allowed(
            competition=r.get("competition"),
            level=r.get("level"),
            gender=r.get("gender"),
            fmt=r.get("format"),
            team1=r.get("team"),
            team2=r.get("opponent"),
            match_date=r.get("date"),
        )
        if ok:
            requests.append(r)
        else:
            skipped_policy.append({"request": r, "reason": f"Excluded by competition policy ({reason})"})
    with closing(
        sqlite3.connect(
            (root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        db.execute("BEGIN")
        queue_path = root / "recap-queue.json"
        queue = (
            json.loads(queue_path.read_text(encoding="utf8"))
            if queue_path.exists()
            else {}
        )
        unlinked = discover(db, today, queue.get("series", {}))
        version = db.execute("SELECT version FROM checkpoint").fetchone()[0]
        schedule = plan(
            db,
            requests,
            today,
            (day - today).days + 1,
            max(1, len(requests)),
            root / "story-reviews.sqlite",
            archives,
            ranked=True,
            away=away,
            recent=recent,
        )[-1]
        boundaries_available = boundary_ready(db)
        lineups_available = lineup_ready(db)
        conflicts = [
            mid for mid, in db.execute(
                "SELECT DISTINCT match_id FROM lineup_conflicts ORDER BY match_id"
            )
        ] if lineups_available else []
        replay_archives = archives or sorted(
            (root / "landing").glob("*/source.zip"), key=lambda p: -p.stat().st_size
        )
        latest_cat_date = db.execute("SELECT max(date) FROM matches").fetchone()[0]
        cat_lag_days = (today - date.fromisoformat(latest_cat_date)).days if latest_cat_date else None
        cov_index = CoverageIndex(
            build_coverage_profiles(db, policy=active_policy, archives=replay_archives, as_of=today)
        )
        raw_milestones = milestone_report(db, requests, today)
        milestones, suppressed_milestones = filter_milestones(
            raw_milestones,
            policy=active_policy,
            coverage_index=cov_index,
            catalog_lag_days=cat_lag_days,
        )
        raw_achievements = achieved_milestones(db, today, queue, replay_archives)
        achievements, suppressed_achievements = filter_achieved_milestones(
            raw_achievements,
            policy=active_policy,
            coverage_index=cov_index,
        )
    scheduled = []
    for entry in schedule["drafts"]:
        row = entry["request"]
        points = preview_score(entry["story"], entry["evidence_matches"], entry["latest_evidence"], today)
        evergreen = row.get("kind") == "evergreen"
        scheduled.append(
            {
                "points": points,
                "angle": preview_angle(entry["story"], entry["evidence_matches"]),
                "score": sum(points.values()),
                "kind": "evergreen" if evergreen else "fixture",
                "format": row.get("format"),
                "subject": entry["story"]["id"],
                "rank": entry["rank"],
                "fixture_link": not evergreen and bool(row.get("team") or row.get("opponent")),
                "competition_link": False,
                "team": row.get("team") or entry["story"].get("team"),
                "gender": row["gender"],
                "recent_publication_penalty": 12 if entry.get("recent_publication") else 0,
                "category": "Evergreen" if evergreen else "Fixture preview",
                "request": row,
                "topic": entry["story"]["topic"],
                "summary": entry["caption"],
                "competition": row["competition"],
                "date": entry["latest_evidence"],
                "slot": entry["slot"],
                "evidence_matches": entry["evidence_matches"],
                "matches": sorted({e["match_id"] for e in entry["story"].get("evidence", [])}),
                "source_revisions": {e["match_id"]:e.get("sha256") for e in entry["story"].get("evidence", [])},
                "story_id": entry["story"]["id"],
                "recent_publication": entry.get("recent_publication", False),
            }
        )
    report = shortlist(
        root, limit=limit, platform=platform, mix=True, fixtures=requests, recent=recent,
        scheduled=scheduled, achievements=achievements, archives=replay_archives,
        review_day=day, policy=active_policy,
    )
    if version != report["catalog_version"] or report["as_of"] != today.isoformat():
        raise ValueError("Date or catalog changed during selection. Retry.")
    picks = report.pop("picks")
    display_items = picks + report.get("research_library", [])
    for item in display_items:
        if "category" not in item:
            item["category"] = category(item)

    verified_names = load_player_names(root / "player-names.json")
    if display_items:
        with closing(
            sqlite3.connect(
                (root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True
            )
        ) as db:
            db.execute("BEGIN")
            if db.execute("SELECT version FROM checkpoint").fetchone() != (version,):
                raise ValueError("Catalog changed during presentation. Retry.")
            if db.execute("PRAGMA user_version").fetchone()[0] >= 9:
                prepare_display(db, display_items, [r for r in requests if r.get("team") and r.get("opponent")], verified_names, replay_archives)
            elif verified_names:
                from copy import deepcopy
                formatted = deepcopy(display_items)
                apply_to_daily_picks(db, formatted, verified_names)
                for item, shown in zip(display_items, formatted):
                    item["display"] = {k: shown[k] for k in ("headline","summary","why_selected","deep_thread")
                                       if k in shown and shown[k]!=item.get(k)}
    if verified_names:
        for group_key in ("milestones", "all_rounder_milestones", "record_watch"):
            for entry in milestones.get(group_key, ()):
                if entry.get("player") and entry.get("player_id"):
                    entry["player"] = resolve_name(entry["player"], entry["player_id"], verified_names)
        for entry in achievements:
            if entry.get("player") and entry.get("player_id"):
                entry["player"] = resolve_name(entry["player"], entry["player_id"], verified_names)

    held = [k for k, v in queue.get("series", {}).items() if v["state"] != "ready"]
    if report.get("catalog_lag_days") is None or report["catalog_lag_days"] > 1:
        for entry in milestones.get("milestones", ()):
            entry.pop("double_context", None)
            entry["verification_required"] = True
    return {
        **report,
        "posting_day": day.isoformat(),
        **milestones,
        "achieved_milestones": achievements,
        "boundaries_available": boundaries_available,
        "lineups_available": lineups_available,
        "lineup_conflict_matches": conflicts,
        "platform": platform or "both",
        "queue_available": bool(queue),
        "untracked": unlinked,
        "held_series": held,
        "tour_status": queue.get("tours", {}),
        "series_status": queue.get("series", {}),
        "requests": len(requests),
        "fixture_context": [
            {key: row.get(key) for key in ("date", "team", "opponent", "competition", "format", "gender", "level", "balls_per_over")}
            for row in requests if row.get("team") and row.get("opponent")
        ],
        "skipped": skipped_policy
        + schedule["skipped"]
        + [
            {"request": e["request"], "reason": "Outside the ranked daily shortlist"}
            for e in scheduled
            if e not in picks
        ],
        "suppressed_milestones": suppressed_milestones,
        "suppressed_achievements": suppressed_achievements,
        "picks": picks,
    }


def player_lines(g):
    if players := g.get("players"):
        bat = " · ".join(
            f"{escape(p['name'])} {p['runs']} ({p['balls']})"
            for p in players["batting"]
        )
        bowl = " · ".join(
            f"{escape(p['name'])} {p['wickets']}/{p['conceded']} ({p['balls']} legal balls)"
            for p in players["bowling"]
        )
        yield f"<small>From over 16 · Batting · {bat}<br>Bowling · {bowl}</small>"
    else:
        yield "<small>Player figures unavailable</small>"


def chase_table(games):
    yield "<h3>Chases after 15 overs</h3>"
    yield "<small>Standard T20 targets with 30 balls left. Includes early finishes. Ties reflect regulation scores before any Super Over.</small>"
    for high, label in ((True, "10+ runs per over"), (False, "Below 10 runs per over")):
        pool = [(mid, g) for mid, g in games.items() if (g["need"] >= 50) == high]
        if not pool:
            continue
        yield f"<h4>{label}</h4>"
        for many, band in ((True, "6–10 wickets left"), (False, "1–5 wickets left")):
            group = [g for _, g in pool if (g["left"] >= 6) == many]
            if group:
                counts = [
                    sum(g["state"] == state for g in group)
                    for state in ("won", "lost", "tie")
                ]
                yield f"<p>{band} · {counts[0]} wins, {counts[1]} losses, {counts[2]} ties</p>"
        yield f"<details><summary>Review {len(pool)} chases</summary>"
        for mid, g in sorted(pool, key=lambda pair: -pair[1]["need"]):
            finish = f" · {g['unused']} balls spare" if g["state"] == "won" else ""
            yield (
                f"<p><b>{escape(g['team'])}</b> v {escape(g['opponent'])} · {escape(mid)}<br>"
                f"Target {g['target']} · Needed {g['need']} off 30 ({g['need'] / 5:.1f} per over) · {g['left']} wickets left · {g['state']}{finish}</p>"
            )
            yield from player_lines(g)
        yield "</details>"


def finishing_table(sample):
    games = sample["games"]
    ranked = sample["ranked"]
    yield "<h3>Overs 16–20 batting first</h3>"
    yield f"<p>{len(ranked)} of {len(games)} full first innings had at least four other innings with the same wickets in hand after 15 overs.</p>"
    yield "<small>Standard 20-over games only. Each median excludes the innings being compared. All five overs had six legal balls each.</small>"
    if ranked:
        yield "<details><summary>Compare finishes by runs above or below median</summary>"
        for row in ranked:
            game = games[row["id"]]
            yield (
                f"<p><b>{escape(game['team'])} · {row['gap']:+g}</b> · {escape(row['id'])}<br>"
                f"{game['left']} wickets left · {game['runs']} runs vs {row['median']:g} median ({len(row['peers'])} others)</p>"
            )
        yield "</details>"

    yield "<details><summary>All first-innings player figures</summary>"
    for mid, g in games.items():
        yield f"<p><b>{escape(g['team'])}</b> v {escape(g['opponent'])} · {escape(mid)} · {g['runs']} runs in overs 16–20</p>"
        yield from player_lines(g)
    yield "</details>"
    if sample.get("repeated"):
        yield "<h4>Repeated finishes against teammates</h4><small>Compare rates within the same first innings in overs 16–20. Player and remaining teammates each need six balls. Minimum three games and 24 player balls. Equal rates count in the sample only.</small>"
        for role, title in (
            ("batting", "Scored faster"),
            ("bowling", "Conceded fewer runs per ball"),
        ):
            rows = [r for r in sample["repeated"] if r["role"] == role]
            if not rows:
                continue
            yield f"<details><summary>{title} · {len(rows)} qualifying players</summary>"
            for r in rows:
                yield f"<p><b>{escape(r['name'])} · {r['better']}/{len(r['matches'])}</b> · {escape(r['team'])} · {r['balls']} balls</p>"
                for mid, m in r["matches"].items():
                    yield f"<small>{escape(mid)} · {m['runs']} runs in {m['balls']} balls vs teammates’ {m['other_runs']} in {m['other_balls']}</small>"
            yield "</details>"


def recovery_table(sample):
    total = len(sample["cases"])
    n = sample["eligible"]
    yield "<h3>After three or more wickets in two overs</h3>"
    yield f"<p>{n} of {total} innings had five complete overs to follow. {total - n} excluded.</p>"
    yield "<small>One pair of full overs per innings. Most wickets first, then fewest runs, then earliest pair. Includes shortened games and regulation ties.</small>"
    if not n:
        return
    yield f"<p>{sample['clean']} of {n} went five overs without another wicket.</p>"
    yield "<details><summary>Compare all eligible innings</summary>"
    for c in sorted(
        (c for c in sample["cases"] if c["following"]),
        key=lambda c: (c["following"]["wickets"], -c["following"]["runs"]),
    ):
        after = c["following"]
        yield f"<p><b>{escape(c['team'])}</b> · {escape(str(c['match_id']))} · innings {c['innings']}<br>Overs {c['first_over']}–{c['first_over'] + 1} · {c['runs']}/{c['wickets']} → Next five · {after['runs']}/{after['wickets']}</p>"
    yield "</details>"


def window_table(sample):
    count = len(sample["games"])
    yield "<h3>Champion vs opponents</h3>"
    yield f"<p>{count} of {sample['total']} games qualified. Only outright results with an unadjusted 20-over chase and 12 complete overs per side.</p>"
    yield '<table style="width:100%;text-align:right"><tr><th>Overs</th><th>Runs</th><th>Against</th><th>Net</th><th>Ahead</th></tr>'
    for label, period in zip(("1–6", "7–12"), sample["periods"], strict=True):
        yield f"<tr><th>{label}</th><td>{period['runs']}</td><td>{period['conceded']}</td><td><b>{period['margin']:+}</b></td><td>{period['ahead']}/{count}</td></tr>"
    yield "</table><small>Ahead counts matches with more runs in that block alone. Regulation overs only. Source: Cricsheet.</small>"

    yield "<h4>Run difference after 12 overs</h4>"
    yield "<small>Left of centre means fewer runs than the opponent. W and L show the final result.</small>"
    scale = max(
        1, max(abs(sum(g["for"]) - sum(g["against"])) for g in sample["games"].values())
    )
    for mid, g in sample["games"].items():
        delta = sum(g["for"]) - sum(g["against"])
        span = abs(delta) * 50 / scale
        start = 50 - span if delta < 0 else 50
        color = "#b12615" if delta < 0 else "#20201c"
        yield (
            f'<div style="margin:.6rem 0"><small>{escape(g["date"])} · {escape(g["opponent"])} · {sum(g["for"])} vs {sum(g["against"])} · <b>{delta:+} / {"W" if g["won"] else "L"}</b> · {escape(str(mid))}</small>'
            f'<div style="position:relative;background:linear-gradient(to right,#eee4d6 49.8%,#665 49.8% 50.2%,#eee4d6 50.2%);height:10px"><div style="position:absolute;height:100%;background:{color};left:{start}%;width:{span}%"></div></div></div>'
        )


def _item_scope_label(item):
    gender = item.get("gender")
    fmt = item.get("format")
    if not gender or not fmt:
        return ""
    g = "men's" if gender == "male" else "women's" if gender == "female" else ""
    level = (item.get("evidence") or [{}])[0].get("level") if isinstance(item.get("evidence"), list) else None
    if not level and item.get("matchup"):
        level = item["matchup"][2]
    if fmt in ("T20", "IT20"):
        f = "T20I" if (fmt == "IT20" or level == "international") else "T20"
    elif fmt in ("ODI", "ODM"):
        f = "ODI" if (fmt == "ODI" or level == "international") else "one-day"
    else:
        f = fmt
    return f"{g} {f}".strip()


def batting_context(item):
    """Prefer a situation-specific comparison to repeating a scorecard."""
    if item.get("topic") not in ("individual_score", "losing_score"):
        return ""
    history = item.get("history", {})
    scope_txt = _item_scope_label(item)
    scope_prefix = f"{scope_txt} " if scope_txt else ""
    for key, label in (
        ("competition losing scores", f"{item.get('competition')} innings in defeat"),
        ("competition", f"{item.get('competition')} innings"),
        ("successful chase", f"{scope_prefix}innings in successful chases"),
        ("losing scores", f"{scope_prefix}innings in defeat"),
        ("career", "innings by this batter"),
    ):
        r = history.get(key)
        if not r or r["prior"] < 50 or r["rank"] > 3:
            continue
        if key in ("competition losing scores", "competition"):
            comp = item.get("competition") or ""
            if not comp or " tour of " in comp.lower() or comp.lower().endswith(" tour"):
                continue
        if key in ("competition", "career") and r["rank"] != 1:
            continue
        if r["order"] != "highest" or r["denominator"] != r["prior"] + 1:
            continue
        place = ("highest", "second-highest", "third-highest")[r["rank"] - 1]
        prefix = "Joint " if r["prior_ties"] else ""
        line = (f"{prefix}{place} score among {r['denominator']:,} recorded individual {label} "
                f"through this match.")
        return line[0].upper() + line[1:]
    return ""


def describe_rank(key, r):
    """Plain-English explanation of an archive rank instead of terse 'Rank 2 of 627, 4 ties'."""
    order = r["order"]
    better = r["rank"] - 1
    ties = r["prior_ties"]
    denom = r["denominator"]
    span = f"{r['first']} to {r['last']}"
    cmp_word = "lower" if order == "lowest" else "higher"
    if better == 0 and ties == 0:
        lead = f"Top recorded ({order}) among {denom:,}"
    elif better == 0:
        lead = f"Joint {order} among {denom:,} ({ties:,} earlier equal)"
    else:
        lead = (f"Rank {r['rank']:,} of {denom:,}. "
                f"{better:,} earlier {'result was' if better == 1 else 'results were'} {cmp_word}. "
                f"{ties:,} earlier {'tie' if ties == 1 else 'ties'}")
    return f"{key.title()} · {lead}. Earlier sample {span}."


def preview_text(title, summary):
    prefix = title.rstrip(".") + ". "
    return summary[len(prefix):] if summary.startswith(prefix) else summary


def comparison_table(headers, records):
    def cells(tag, row):
        return "".join(f"<{tag}>{escape(str(v))}</{tag}>" for v in row)

    return (
        '<div class="numbers"><table><thead><tr>'
        + cells("th", headers)
        + "</tr></thead><tbody>"
        + "".join("<tr>" + cells("td", r) + "</tr>" for r in records)
        + "</tbody></table></div>"
    )


def research_detail(item):
    """Show contrasts in cricket terms before the underlying source JSON."""
    ev = (item.get("evidence") or [{}])[0]
    topic = item["topic"]
    if ev.get("scoring_contrasts"):
        yield "<details><summary>Scoring contrasts in this match</summary>"
        for comparison in ev["scoring_contrasts"]:
            yield f"<p>{escape(comparison)}</p>"
        yield "</details>"
    if ev.get("lower_pairs"):
        for row in ev["lower_pairs"]:
            a, b = row["spells"]
            yield (
                f"<p>On {escape(row['date'])}, {escape(a['player'])} conceded {a['conceded']} and "
                f"{escape(b['player'])} conceded {b['conceded']}. That’s {row['runs']} runs combined.</p>"
            )
    for p in ev.get("recurring_centurions", []):
        yield (
            f"<p>{escape(p['player'])} made a hundred in {p['games']} of the {p['sample']} earlier matches "
            "with at least as many centuries. This pattern emerged from an exploratory search.</p>"
        )
        yield comparison_table(
            ("Date", "Against", "Runs"),
            [
                (s["date"], s["opponent"], str(s["runs"]) + ("" if s["outs"] else "*"))
                for s in p["scores"]
            ],
        )
    if item.get("linked_chase"):
        scores = ev.get("higher_ranked", []) + [
            item["calculation"] | {"target": ev["target"]}
        ]
        yield comparison_table(
            ("Batter", "Runs", "Balls", "SR", "Target"),
            [
                (
                    r["player"],
                    r["runs"],
                    r["balls"],
                    f"{100 * r['runs'] / r['balls']:.2f}",
                    r["target"],
                )
                for r in scores
                if r["balls"]
            ],
        )
        yield f"<small>{escape(describe_rank('successful chase', item['history']['successful chase']))}</small>"
    if topic == "losing_centuries":
        yield comparison_table(
            ("Date", "Against", "Runs", "Balls"),
            [
                (
                    s["date"],
                    s["opponent"],
                    str(s["runs"]) + ("*" if s["not_out"] else ""),
                    s["balls"],
                )
                for s in ev["scores"]
            ],
        )
        yield (
            f"<p>Combined strike rate {ev['strike_rate']}. In this archive {ev['multiple_unbeaten']} "
            f"{'player has' if ev['multiple_unbeaten'] == 1 else 'players have'} multiple unbeaten hundreds in defeat in one season. "
            f"The shortest same-season interval between losing hundreds was {ev['shortest'][0]} days.</p>"
        )
        yield "<b>Most runs in defeats in one recorded season</b>"
        yield comparison_table(
            ("Batter", "Season", "Runs"),
            [(s["player"], s["season"], s["runs"]) for s in ev["leaders"]],
        )
    if topic == "repeat_share":
        yield comparison_table(
            ("Date", "Runs", "Balls", "Team", "Share"),
            [
                (s["date"], s["runs"], s["balls"], s["total"], str(s["share"]) + "%")
                for s in ev["scores"]
            ],
        )
        yield f"<small>Combined strike rate in qualifying games · {ev['combined_sr']}</small>"
    if topic == "repeat_stands":
        yield (
            f"<p>Rank {ev['series_rank']:,} of {ev['denominator']:,} pair totals, "
            f"{ev['ties']} other pairs level. {escape(ev['scope'])}</p>"
        )
        yield comparison_table(
            ("Match", "Runs", "Legal balls"),
            [(s["match_id"], s["runs"], s["balls"]) for s in ev["stands"]],
        )
    if item["kind"] == "linked":
        yield (
            "<details><summary>Calculations and underlying matches</summary><pre>"
            + escape(json.dumps(ev, ensure_ascii=False, indent=2))
            + "</pre></details>"
        )


def pick_html(i, item, *, compact=False):
    item = {**item, **item.get("display", {})}

    def esc(value):
        return escape(str(value))

    title = (
        item.get("headline")
        or f"{item['competition'] or item['topic']} \u00b7 {item['topic'].replace('_', ' ')}"
    )
    context = ""
    if item["kind"] == "discovery":
        context = f"{item['competition'] or item['calculation']['ref']['level']} / {item['gender']} {item['format']} / "
    elif item["kind"] == "matchup":
        sample = item["evidence"][0]
        sides = (sample.get("batter_team"), sample.get("bowler_team"))
        event = " v ".join(sides) if all(sides) else item["competition"]
        context = f"{event} / {_item_scope_label(item)} / "
    elif item["kind"] in ("critical", "archive", "linked"):
        context = f"{item['competition']} / {_item_scope_label(item)} / "
    throwback = (
        f" &middot; Throwback ({esc(str(item['date'])[:4])})"
        if item.get("throwback") and item.get("date")
        else ""
    )
    parts = []
    summary = preview_text(title, item["summary"])
    if meta := item.get("story_context"):
        context = ""
        parts.append(f"<small>{esc(meta['kind'])} &middot; {esc(meta['source'])}</small>")
        if meta.get("fixture"):
            context = f"Fixture link · {meta['fixture']} / "
    series_tag = f"{esc(item['series'])} &middot; " if item.get("series") else ""
    cov = item.get("coverage") or {}
    cov_line = ""
    if cov.get("coverage_status"):
        tier_label = {
            "always_on_league": "League",
            "always_on_icc_tournament": "ICC tournament",
            "on_demand_bilateral": "On-demand bilateral",
        }.get(cov.get("competition_tier"), cov.get("competition_tier", ""))
        status_label = {
            "complete": "Complete coverage",
            "partial_historical": "Partial historical coverage (recorded Cricsheet matches)",
            "in_progress_incomplete": "In-progress season (incomplete)",
        }.get(cov["coverage_status"], cov["coverage_status"])
        dr = cov.get("date_range") or {}
        span = f" · {dr.get('first', '')} to {dr.get('last', '')}" if dr.get("first") else ""
        cov_line = (
            f"<small class='coverage'>Coverage: {esc(tier_label)} &middot; {esc(status_label)} "
            f"&middot; n={cov.get('sample_size', 0)}{esc(span)}</small>"
        )
    parts.append(
        f"<b>{i} / {series_tag}{esc(item['category'])}{throwback}</b><h2>{esc(title)}</h2><p>{esc(summary)}</p>"
        f"<small>{esc(context)}Evidence date {esc(item['date'])}</small>{cov_line}"
    )
    context_line = batting_context(item)
    if (
        context_line
        and context_line[:35].lower() not in (item.get("why_selected") or "").lower()
    ):
        parts.append(f"<p>{esc(context_line)}</p>")
    if item["kind"] == "matchup" and "other_balls" in item["evidence"][0]:
        ev = item["evidence"][0]
        parts.append(
            comparison_table(
                ("", ev["bowler"], "Rest of attack"),
                [
                    ("Runs", ev["runs"], ev["other_runs"]),
                    ("Balls", ev["balls"], ev["other_balls"]),
                    ("Dismissals", ev["dismissals"], ev["other_dismissals"]),
                    ("Strike rate", f"{100 * ev['runs'] / ev['balls']:.2f}",
                     f"{100 * ev['other_runs'] / ev['other_balls']:.2f}" if ev["other_balls"] else "—"),
                    ("Average", f"{ev['runs'] / ev['dismissals']:.2f}" if ev["dismissals"] else "—",
                     f"{ev['other_runs'] / ev['other_dismissals']:.2f}" if ev["other_dismissals"] else "—"),
                ],
            )
        )
        parts.append(
            f"<small>{ev['games']} games · {esc(item['first'])} to {esc(item['date'])} · Small sample</small>"
        )
    parts.append(
        f"<p class='why'><b>Why it matters</b> &middot; {esc(item['why_selected'])}</p>"
    )
    if compact:
        parts.append(
            "<details class='evidence'><summary>Evidence and scoring</summary>"
        )
    parts.extend(research_detail(item))
    if lead := item.get("lead_choice"):
        parts.append(
            f"<small>Chosen from {lead['candidates']} angles on this subject. "
            f"Lead preference +{lead['bonus']} applies only within the subject. "
            "A record, drought, combined achievement or linked chase receives ten points at this step.</small>"
        )
    if outside := item.get("outside_picks"):
        if outside["competing_angle"]:
            explanation = (
                "The story for this match led with "
                + outside["competing_angle"].replace("_", " ")
                + "."
            )
        elif outside.get("repeated_story"):
            explanation = "The shortlist already covers this type of story."
        elif outside["winner"]:
            explanation = f"At pick {outside['slot']} this scored {item['selection_score']} against {outside['cutoff']} for the selected story. Ties use date and stable source order."
        else:
            explanation = f"After diversity adjustments this fell below the {outside['cutoff']}-point floor."
        deductions = ", ".join(
            f"{k} {v}" for k, v in item["adjustments"].items() if v < 0
        )
        parts.append(
            f"<p><b>Why outside Editor’s Picks?</b> {esc(explanation)} {esc(deductions)}</p>"
        )
    factors = [
        f"{key} {value:+}"
        for group in (item["points"], item["adjustments"])
        for key, value in group.items()
        if value
    ]
    parts.append(
        f"<small>Selection score {item['selection_score']} &middot; "
        f"{esc(', '.join(factors) or 'No scoring factors')}</small>"
    )
    if audit := item.get("editorial"):
        for action in audit["actions"]:
            parts.append(f"<small>{esc(action)}</small>")
    if item.get("analysis_level"):
        parts.append(
            f"<small>{esc(item['analysis_level'].title())} · Editorial value {item['score']}/100. "
            "Mix bonuses can take the selection score above 100.</small>"
        )
    if item.get("visual"):
        parts.append(f"<p>Visual idea · {esc(item['visual'])}</p>")
    if item.get("comparison") or item.get("source_revisions"):
        parts.append("<details><summary>Sample and source IDs</summary><pre>"
                     + esc(json.dumps(item.get("comparison") or item["source_revisions"],indent=2))
                     + "</pre></details>")
    if item["kind"]=="linked":
        parts.append(f"<small>Recorded evidence · {esc(item['first'])} to {esc(item['date'])}. Research only.</small>")
    elif item["kind"] == "archive":
        ev = item["evidence"][0]
        inn_part = f", innings {ev['innings']}" if ev.get("innings") is not None else ""
        parts.append(f"<small>Research only · match {esc(item['subject'])}{inn_part} · "
                     f"{esc(ev['location'])} · {esc(ev['level'])}, {esc(ev['format'])}, "
                     f"{ev['balls_per_over']} balls per over. {esc(ev['outcome'])}. "
                     f"Export: on_demand critical {esc(item['subject'])}.</small>")
        if ev.get("centuries"):
            parts.append("<details open><summary>Centuries in this match</summary>")
            for c in ev["centuries"]:
                star = "*" if c.get("not_out") else ""
                parts.append(
                    f"<small>{esc(c['team'])} · {esc(c['display_name'])} {c['runs']}{star} "
                    f"({c['balls']} balls, {c['fours']} four{'s' if c['fours'] != 1 else ''}, "
                    f"{c['sixes']} six{'es' if c['sixes'] != 1 else ''})</small>"
                )
            for ff in ev.get("five_wicket_hauls") or ():
                parts.append(
                    f"<small>{esc(ff['team'])} · {esc(ff['display_name'])} {ff['wickets']}/{ff['conceded']} "
                    f"({ff['legal_balls']} legal balls)</small>"
                )
            parts.append("</details>")
        if ev.get("higher_ranked"):
            parts.append("<details><summary>Who ranked higher?</summary>")
            for hr in ev["higher_ranked"]:
                star = "*" if hr.get("not_out") else ""
                tgt = f", chasing {hr['target']}" if hr.get("target") else ""
                sr_txt = f" (SR {hr['strike_rate']:.1f})" if hr.get("strike_rate") else ""
                parts.append(
                    f"<small>{esc(hr['player'])} · {hr['runs']}{star} off {hr['balls']}{sr_txt} "
                    f"for {esc(hr['team'])} vs {esc(hr['opponent'])}{tgt} · {esc(hr['date'])} (match {esc(hr['match_id'])})</small>"
                )
            parts.append("</details>")
        if ev.get("higher_century_matches") or ev.get("tied_century_matches"):
            parts.append("<details><summary>Comparable earlier multi-century matches</summary>")
            for hm in ev.get("higher_century_matches") or ():
                parts.append(
                    f"<small>Higher ({hm['centuries_count']} centuries) · {esc(hm['date'])} · "
                    f"{esc(' vs '.join(hm['teams']))} (match {esc(hm['match_id'])}) · "
                    f"{esc(', '.join(hm['centurions']))}</small>"
                )
            for tm in ev.get("tied_century_matches") or ():
                parts.append(
                    f"<small>Equal ({tm['centuries_count']} centuries) · {esc(tm['date'])} · "
                    f"{esc(' vs '.join(tm['teams']))} (match {esc(tm['match_id'])}) · "
                    f"{esc(', '.join(tm['centurions']))}</small>"
                )
            parts.append("</details>")
        if ev.get("spells"):
            parts.append("<details open><summary>Opposing spells</summary>")
            for sp in ev["spells"]:
                parts.append(
                    f"<small>{esc(sp['team'])} · {esc(sp['player'])} {sp['wickets']}/{sp['charged_runs']} "
                    f"({sp['legal_balls']} legal balls, {sp['dots']} dots, {sp['boundaries']} boundaries)</small>"
                )
            parts.append("</details>")
        if ev.get("higher_droughts"):
            parts.append("<details><summary>Longest comparable droughts</summary>")
            for hd in ev["higher_droughts"]:
                kind_lbl = "maiden fifty" if hd.get("maiden") else "between fifties"
                parts.append(
                    f"<small>{esc(hd['player'])} · {hd['drought']} innings ({kind_lbl}) before {hd['runs']} "
                    f"for {esc(hd['team'])} vs {esc(hd['opponent'])} · {esc(hd['date'])} (match {esc(hd['match_id'])})</small>"
                )
            parts.append("</details>")
        if ev.get("duels"):
            parts.append("<details><summary>Against each bowler</summary>")
            for duel in ev["duels"]:
                parts.append(f"<small>{esc(duel['bowler'])} · {duel['runs']} {'run' if duel['runs']==1 else 'runs'} off {duel['balls']} {'ball' if duel['balls']==1 else 'balls'}, "
                             f"{duel['dismissals']} dismissal{'s' if duel['dismissals'] != 1 else ''}</small>")
            parts.append("</details>")
        if ev.get("recovery"):
            rec = ev["recovery"]
            parts.append(f"<p>{esc(' and '.join(rec['pair']))} added {rec['runs_after_six']} "
                         f"together after six overs in {rec['legal_balls']} legal balls.</p>")
        for fact in ev.get("follow_ups",[]):
            if fact not in item["why_selected"]:
                parts.append(f"<small>{esc(fact)}</small>")
        if item["history"]:
            parts.append(f"<p>{esc(next(iter(item['history'].values()))['qualification'])}</p>")
            parts.append("<p>Rank within available data through this performance. Only earlier completed matches "
                         "qualify. The total includes this result. Ties count earlier equals.</p>")
            for key, r in item["history"].items():
                parts.append(f"<small>{esc(describe_rank(key, r))}</small>")
        parts.append("<details><summary>Scorecard, follow-ups and source IDs</summary><pre>"
                     + esc(json.dumps([ev,item["history"]],ensure_ascii=False,indent=2)) + "</pre></details>")
    elif item["kind"] == "discovery":
        ref = item["calculation"]["ref"]
        scope = (f"Sample from {item['calculation']['sample'][0]['ref']['date']} to {ref['date']}"
                 if "sample" in item["calculation"] else f"{ref['venue']}, innings {ref['innings']}")
        parts.append(
            f"<small>Research only. {esc(item['basis'])}. {esc(scope)}. Source matches "
            f"{esc(', '.join(dict.fromkeys(e['match_id'] for e in item['evidence'])))}.</small>"
        )
    elif item.get("window") and item["kind"] == "bowling":
        parts.append(
            f"<small>Research only. Match {esc(item['subject'])}, innings {item['spells'][0]['innings']}, "
            f"{esc(item['window'])}. Fixed over window in a standard T20. Check prior posts.</small>"
        )
    elif item["kind"] == "matchup":
        ev = item["evidence"][0]
        avg_txt = f" · avg {ev['runs'] / ev['dismissals']:.2f}" if ev.get("dismissals") else ""
        lvl = item["matchup"][2] if item.get("matchup") else "international"
        comp_flag = (
            f" --competition \"{item['competition']}\""
            if lvl == "club" and item.get("competition")
            else ""
        )
        parts.append(
            f"<small>Head-to-head ({esc(item['first'])} to {esc(item['date'])}, {ev['games']} matches): "
            f"{ev['runs']} runs off {ev['balls']} balls · {ev['dismissals']} "
            f"{'dismissal' if ev['dismissals'] == 1 else 'dismissals'} · SR {ev['sr']:.1f}{avg_txt}. "
            f"Active players (last 18 months); minimum 24 balls and 3 games. "
            f"Export: on_demand matchup {esc(ev['batter_id'])} {esc(ev['bowler_id'])} "
            f"--gender {esc(item['gender'])} --format {esc(item['format'])} --level {esc(lvl)}{esc(comp_flag)}. "
            f"Match IDs {esc(', '.join(item['matches']))}.</small>"
        )
    elif item["kind"] == "bowling":
        parts.append(
            f"<small>Research only. Recorded T20 meetings from {esc(item['first'])} to {esc(item['date'])}. "
            "Five-year window, at least 12 legal balls per spell and 36 by teammates. "
            f"Verify coverage and prior posts. Match IDs {esc(', '.join(item['matches']))}</small>"
        )
    elif item["kind"] == "critical":
        if item.get("calculation"):
            parts.append("<details><summary>Calculation and sources</summary><pre>"
                         + esc(json.dumps([item.get("matches"), item["calculation"]],indent=2)) + "</pre></details>")
        if item["topic"] in ("repeat_pattern", "toss_bias", "knockout_split", "form_cycle"):
            span = (
                f"{item['first_date']} to {item['date']}"
                if item.get("first_date")
                else item["date"]
            )
            count_note = f" · {len(item['matches'])} matches" if item.get("matches") else ""
            parts.append(
                f"<small>Research only · Critical score {item['critical_score']}/100 · "
                f"{esc(item['basis'])}{count_note} ({esc(span)}). "
                "Verify coverage and prior posts.</small>"
            )
        elif item.get("supporting_finding"):
            parts.append(f"<small>Independent angle from match {esc(item['subject'])}. {esc(item['basis'])}. "
                         "Recheck the source before drafting. The default match export may lead with another angle.</small>")
        else:
            peer_note = (
                f" · {len(item['peer_match_ids'])} earlier peer matches"
                if item.get("peer_match_ids")
                else ""
            )
            parts.append(
                f"<small>Research only · Critical score {item['critical_score']}/100 · "
                f"{esc(item['basis'])} · Match {esc(item['subject'])}{peer_note} · "
                f"Export: on_demand critical {esc(item['subject'])}. "
                "Verify coverage and prior posts.</small>"
            )
    elif item["kind"] == "milestone":
        parts.append(
            f"<small>Research only &middot; Match {esc(item['subject'])} &middot; "
            "Verify competition coverage and prior posts before use.</small>"
        )
    elif "slot" not in item:
        parts.append(
            f"<small>Editorial score {item['score']}/100 · {esc(item['suggested_format'])} · {esc(item['kind'])} {esc(item['subject'])} · rank {item['rank']}</small>"
        )
        if item.get("recent_publication_penalty"):
            parts.append(
                "<small>Matching evidence logged as published in the last 14 days. "
                "Ranking reduced by 12 points. Check the earlier post.</small>"
            )
        if not item.get("story_context"):
            if item.get("competition_link"):
                parts.append(
                    "<small>Scheduled team in the same competition within the past 30 days. "
                    "Historical match only. Confirm the current fixture and edition.</small>"
                )
            elif item.get("matchup"):
                parts.append("<small>Both sides in the scheduled fixture</small>")
            elif item["fixture_link"]:
                parts.append("<small>Team in the selected schedule</small>")
        c = item["comparison"]
        if c:
            parts.append(
                f"<small>Comparison period {esc(c['first'])} to {esc(c['last'])} &middot; {esc(c['criterion'])}</small>"
            )
    else:
        parts.append(
            f"<small>Editorial score {item['score']}/100 &middot; {item['evidence_matches']} source matches · calendar slot {item['slot']}</small>"
        )
    if item.get("recent_publication"):
        parts.append("<small>Matching evidence logged as published in the last 14 days. Review before reuse.</small>")
    if compact:
        parts.append("</details>")
    if item.get("related"):
        parts.append("<details><summary>Other angles from this match</summary>")
        for angle in item["related"]:
            parts.append(f"<p>{esc(angle['headline'])}</p><small>{esc(angle['summary'])}</small>")
            if angle.get("explanation"):
                if angle["explanation"] not in angle["summary"]:
                    parts.append(f"<small>{esc(angle['explanation'])}</small>")
                parts.append("<details><summary>Supporting evidence</summary><pre>"
                             + esc(json.dumps(angle,ensure_ascii=False,indent=2)) + "</pre></details>")
        parts.append("</details>")
    if item.get("before_copy"):
        parts.append(f"<details><summary>Plain explanation</summary>{esc(item['before_copy'])}</details>")
    if item["kind"] == "critical":
        thread = item.get("deep_thread") or {}
        if thread.get("eligible"):
            parts.append(
                f'<details style="margin-top:10px"><summary>Deep research thread ({thread["card_count"]} cards)</summary>'
                '<ol style="margin:8px 0 0;padding-left:1.25rem;font-size:14px;line-height:1.5">'
            )
            for card in thread["cards"]:
                parts.append(
                    f"<li><b>{esc(card['role'])} — {esc(card['title'])}</b><br>{esc(card['body'])}</li>"
                )
            parts.append("</ol></details>")
    return "".join(parts)


def page(report):
    def esc(value):
        return escape(str(value))

    parts = [
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CricByNumbers daily review</title><style>
body{max-width:900px;margin:3rem auto;padding:0 5%;background:#fff7e9;color:#181612;font:17px/1.5 system-ui}
h1,h2{font-family:Georgia,serif;line-height:1.15}h1{font-size:clamp(2rem,6vw,4rem);margin:12px 0}
article{border-top:1px solid;padding:1.2rem 0;overflow-wrap:anywhere}b{color:#a12211}small{display:block;color:#514a40}
p{white-space:pre-wrap}strong{font: bold 1.5rem Georgia}em{color:#bf2313}</style>
<strong>Cric<em>By</em>Numbers</strong> / Editorial review""",
        f"<h1>{esc(report['posting_day'])} · IST</h1>",
        f"<p>Catalog through {esc(report['latest_catalog_date'])} · {esc(report['catalog_lag_days'])} days behind · {esc(report['platform'])}</p>",
        "<p>Ideas for review only. Confirm fixtures, squads and source coverage before use. Separate owner approval required for each platform.</p>",
    ]
    if not report["queue_available"]:
        parts.append("<p>Recap queue unavailable. Saved matches are research only.</p>")
    if not report["picks"]:
        parts.append("<p>No eligible recommendations.</p>")
    for i, item in enumerate(report["picks"], 1):
        parts.append(f"<article>{pick_html(i, item)}</article>")
    if report.get("reviewed_subjects_excluded"):
        parts.append(f"<p>Skipped {report['reviewed_subjects_excluded']} subjects reviewed in the previous seven days.</p>")
    if report.get("advanced_diagnostics", {}).get("only_repeated_stories"):
        parts.append("<p>The remaining ideas repeated story types already selected.</p>")
    elif report.get("below_floor"):
        parts.append("<p>Older stories outside the scheduled matchup need at least 60 selection points.</p>")
    elif report.get("stopped_early"):
        parts.append("<p>The remaining ideas scored zero or below after adjustments.</p>")
    if report.get("lineup_conflict_matches"):
        ids = ", ".join(esc(mid) for mid in report["lineup_conflict_matches"])
        parts.append(
            f"<p>Catalog coverage warning. Player IDs listed on both sides were excluded "
            f"from milestone totals for these matches only: {ids}.</p>"
        )
    if report.get("achieved_milestones"):
        parts.append("<h2>Milestones reached in recorded matches</h2>"
                     "<p>Competition totals by match start date. Verify missing games, lineups "
                     "and awards before making career or record claims.</p>")
        for m in report["achieved_milestones"]:
            parts.append(
                f"<article><b>{esc(m['player'])} &middot; {esc(m['team'])}</b>"
                f"<small>{esc(m['competition'])} &middot; {esc(m['gender'])} &middot; "
                f"{esc(m['level'])} &middot; {esc(m['format'])} &middot; {m['balls_per_over']} balls per over</small>"
                f"<small>{esc(m['date'])} &middot; Match {esc(m['match_id'])}</small>"
            )
            for c in m["crossings"]:
                parts.append(
                    f"<p>{esc(c['metric'])} &middot; target {milestone_value(c['target'])}"
                    f" &middot; {milestone_value(c['before'])} to {milestone_value(c['after'])}</p>"
                )
                if speed := c.get("speed"):
                    rank = "Joint rank" if speed["tied"] else "Rank"
                    parts.append(
                        f"<small>{speed['appearances']} listed appearances. "
                        f"{rank} {speed['rank']} of {speed['players']} recorded qualifiers "
                        f"through {esc(m['date'])}. Fewest appearances: {speed['fastest']}.</small>"
                    )
                if c.get("pace_warning"):
                    parts.append(f"<small>{esc(c['pace_warning'])}</small>")
                bowling = "bowling_pace" in c
                labels = ("bowling innings", "legal balls bowled") if bowling else ("batting innings", "balls faced")
                for unit, pace in c.get("bowling_pace", c.get("batting_pace", {})).items():
                    label = labels[0] if unit == "innings" else labels[1]
                    rank = "joint rank" if pace["tied"] else "rank"
                    parts.append(
                        f"<small>{pace['count']:,} {label} &middot; {rank} {pace['rank']} "
                        f"of {pace['players']} &middot; fewest {pace['fastest']:,}</small>"
                    )
            parts.append("</article>")
    if report.get("boundaries_available") is False:
        parts.append("<p>Refresh the catalog to enable fours and sixes milestones.</p>")
    if report.get("lineups_available") is False:
        parts.append("<p>Refresh the catalog to enable lineup and award milestones.</p>")
    if report.get("record_watch"):
        parts.append("<h2>Competition records in reach</h2>"
                     "<p>Recorded totals across teams and seasons. Verify missing games, "
                     "official records and squad selection. Gaps assume the lead stays unchanged.</p>")
        for item in report["record_watch"]:
            holders = ", ".join(esc(h["player"]) for h in item["holders"])
            gap = item["to_equal"]
            status = f"{gap} to tie" if gap else "Joint leader"
            parts.append(
                f"<article><b>{esc(item['player'])} &middot; {esc(item['team'])}</b>"
                f"<p>{item['total']:,} {esc(item['metric'])} &middot; {status} &middot; "
                f"{item['to_lead']} to lead outright</p>"
                f"<p>Recorded high: {item['record']:,} &middot; {holders}</p>"
                f"<small>{esc(item['competition'])} &middot; {esc(item['gender'])} &middot; "
                f"{esc(item['level'])} &middot; {esc(item['format'])} &middot; "
                f"{item['balls_per_over']} balls per over &middot; "
                f"Player figures through {esc(item['last'])}</small></article>"
            )
    if report.get("all_rounder_milestones"):
        parts.append("<h2>All-rounder doubles</h2><p>Recorded figures only. Check delayed matches and squad selection.</p>")
        for m in report["all_rounder_milestones"]:
            lines = []
            for target in m["targets"]:
                needed = " and ".join(
                    f"{count} {unit}" + ("s" if count != 1 else "")
                    for count, unit in ((target["runs_needed"], "run"), (target["wickets_needed"], "wicket"))
                    if count
                )
                lines.append(
                    f"<p>{needed} short of {target['run_target']:,} runs and {target['wicket_target']} wickets</p>"
                )
            parts.append(
                f"<article><b>{esc(m['player'])} &middot; {esc(m['team'])}</b>"
                f"{''.join(lines)}"
                f"<p>Recorded {m['runs']:,} runs and {m['wickets']} wickets</p>"
                f"<small>{esc(m['competition'])} &middot; {esc(m['gender'])} &middot; "
                f"{esc(m['level'])} &middot; {esc(m['format'])} &middot; {m['balls_per_over']} balls per over</small>"
                f"<small>{m['matches']} matches with figures &middot; {esc(m['first'])} to {esc(m['last'])}</small></article>"
            )
    if report.get("milestones"):
        lag = (date.fromisoformat(report["posting_day"]) - date.fromisoformat(report["latest_catalog_date"])).days
        lag_banner = (
            f"<p><b>Catalog lag warning:</b> Catalog ends {esc(report['latest_catalog_date'])} "
            f"({lag} days before {esc(report['posting_day'])}). Players near a mark may already have crossed it.</p>"
            if lag > 1
            else ""
        )
        parts.append(
            "<h2>Player milestone watch</h2><p>Recorded competition figures across teams "
            "and seasons. Verify missing matches, official totals and squad selection "
            f"before use. The team shown is the last recorded team.</p>{lag_banner}"
        )
        for m in report["milestones"]:
            basis = "listed appearances" if m.get("source") == "lineups" else "matches with figures"
            prio_tag = f" · {m.get('priority', 'medium').title()} priority"
            warning = ""
            if m["metric"] == "Player of the Match awards" and m["missing_awards"]:
                warning = f"<small>Award unconfirmed in {m['missing_awards']} listed matches. Verify before use.</small>"
            dbl = f"<small>{esc(m['double_context'])}</small>" if lag <= 1 and m.get("double_context") else ""
            parts.append(
                f"<article><b>{esc(m['player'])} &middot; {esc(m['team'])}{prio_tag}</b>"
                f"<p>{m['total']:,} {esc(m['metric'])} recorded &middot; "
                f"{m['gap']} short of {m['target']:,}</p>{dbl}"
                f"<small>{esc(m['competition'])} &middot; {esc(m['gender'])} &middot; "
                f"{esc(m['level'])} &middot; {esc(m['format'])} &middot; {m['balls_per_over']} balls per over</small>"
                f"<small>{m['matches']} {basis} &middot; {esc(m['first'])} to {esc(m['last'])}</small>{warning}</article>"
            )
    if report["tour_status"]:
        parts.append("<h2>Tour reviews</h2>")
    for name, t in report["tour_status"].items():
        parts.append(f"<article><b>{esc(name)}</b> · {esc(t['state'])}")
        for fmt, key in t["formats"].items():
            parts.append(
                f"<p>{esc(fmt)} · {esc(key)} · {esc(report['series_status'][key]['state'])}</p>"
            )
        for mid, missing in t.get("unlinked", {}).items():
            parts.append(
                f"<p>Check unlinked {esc(missing['format'])} · {esc(missing['date'])} · match {esc(mid)}</p>"
            )
        if not t["complete"]:
            parts.append("<small>Tour completion unconfirmed</small>")
        for lead in t["insights"]:
            parts.append(f"<p>{esc(lead['summary'])}</p>")
        parts.append("</article>")
    monitored = {k: v for k, v in report["series_status"].items() if "tournament" in v}
    if monitored:
        parts.append(
            "<h2>Tournament tracker</h2><p>Catalog counts include recorded matches only. A difference can include upcoming or washed-out fixtures.</p>"
        )
        for key, entry in monitored.items():
            t = entry["tournament"]
            parts.append(
                f"<article><b>{esc(key)}</b><p>{t['observed']} recorded / {t['scheduled']} scheduled</p>"
            )
            checks = t.get("fixture_checks", [])
            for check in checks:
                label = {
                    "unplayed": "Abandoned without play",
                    "missing": "Played, awaiting data",
                    "conflict": "Check conflicting record",
                    "recorded": "Record received",
                }[check["state"]]
                url = check["result_url"]
                if url.startswith("https://"):
                    parts.append(
                        f'<p>{esc(label)} · <a href="{esc(url)}">{esc(check["team"])} v {esc(check["opponent"])}</a></p>'
                    )
            if (
                t["scheduled"] == t["observed"]
                and not entry["complete"]
                and all(c["state"] == "recorded" for c in checks)
            ):
                parts.append(
                    "<small>Counts match. Verify individual fixtures before a full recap.</small>"
                )
            if t.get("revised"):
                parts.append(
                    "<p>Fixture membership or data changed. Repeat verification.</p>"
                )
            if t["champion"]:
                parts.append(f"<p>Champion · {esc(t['champion'])}</p>")
            if entry.get("champion_windows") and entry["state"] == "ready":
                parts.extend(window_table(entry["champion_windows"]))
            if entry.get("chases") and entry["state"] == "ready":
                parts.extend(chase_table(entry["chases"]))
            if entry.get("finishing") and entry["state"] == "ready":
                parts.extend(finishing_table(entry["finishing"]))
            if entry.get("recovery_sample") and entry["state"] == "ready":
                parts.extend(recovery_table(entry["recovery_sample"]))
            for label, url in (
                ("Schedule", t["schedule"]),
                ("Final result", t["source"]),
            ):
                if url and url.startswith("https://"):
                    parts.append(f'<a href="{esc(url)}" rel="noreferrer">{label}</a> ')
            parts.append(
                f"<small>Final check · {esc(t['final_state'])} · Full recap · {esc(entry['state'])}</small></article>"
            )
    if len(report["series_status"]) > len(monitored):
        parts.append("<h2>Series tracker</h2>")
    for key, entry in report["series_status"].items():
        if key in monitored:
            continue
        label = "Ready for review" if entry["state"] == "ready" else "On hold"
        parts.append(f"<article><b>{esc(key)}</b> · {label}")
        if not entry["complete"]:
            parts.append("<small>Series completion unconfirmed</small>")
        elif not entry["insights"] and entry["state"] == "ready":
            parts.append("<small>No qualifying series pattern</small>")
        for fixture in entry["fixtures"]:
            state = {
                "pending": "Awaiting local match data",
                "scheduled": "Scheduled · verify result",
                "ready": "Matched",
                "conflict": "Result or scorecard mismatch",
            }.get(fixture["state"], fixture["state"])
            parts.append(
                f"<p>{esc(fixture['date'])} · {esc(fixture['team'])} vs {esc(fixture['opponent'])} · {esc(state)}</p>"
            )
        parts.append("</article>")
    if report["untracked"]:
        parts.append(
            "<details><summary>Unlinked matches from recently active competitions</summary><p>Events active in the previous 30 days include earlier matches from the same season. Verify schedules and results before linking.</p>"
        )
        for group in report["untracked"]:
            parts.append(
                f"<p>{esc(group['event'])} · {esc(group['season'])} · {esc(group['gender'])} · {esc(group['format'])} · {len(group['matches'])} unlinked ({group['earlier']} older than 30 days) · latest {esc(group['latest'])}</p>"
            )
        parts.append("</details>")
    parts.append("<h2>Skipped requests</h2>")
    parts.extend(
        f"<p>{esc(e['request']['competition'])} · {esc(e['reason'])}</p>"
        for e in report["skipped"]
    )
    if not report["skipped"]:
        parts.append("<p>None recorded.</p>")
    return "".join(parts) + "</html>"


def main():
    from .competition_policy import allowlist_from_cli, load_policy as _load_policy

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--schedule", type=Path)
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--day", type=date.fromisoformat, default=india_today())
    p.add_argument("--platform", choices=("x", "instagram"))
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--archive", type=Path, action="append")
    p.add_argument("--html", type=Path, help="New offline review file")
    p.add_argument("--policy", type=Path, help="Optional competition policy JSON override")
    p.add_argument("--allow-bilateral-series", action="append", help="Opt-in bilateral series name (repeatable)")
    p.add_argument("--allow-bilateral-teams", action="append", help="Opt-in bilateral team pair 'TeamA,TeamB' (repeatable)")
    p.add_argument("--allow-bilateral-window", action="append", help="Opt-in bilateral date window 'YYYY-MM-DD..YYYY-MM-DD' (repeatable)")
    away_option(p)
    args = p.parse_args()
    try:
        rows = (
            json.loads(args.schedule.read_text(encoding="utf-8-sig"))
            if args.schedule
            else []
        )
        allowlist = allowlist_from_cli(
            series=args.allow_bilateral_series,
            teams=args.allow_bilateral_teams,
            windows=args.allow_bilateral_window,
        )
        pol = _load_policy(args.root, policy_path=args.policy, bilateral_allowlist=allowlist)
        report = daily(
            args.root,
            rows,
            args.day,
            args.limit,
            args.platform,
            args.away_date,
            args.archive,
            policy=pol,
        )
        if args.html:
            html = page(report)
            with args.html.open("x", encoding="utf8") as out:
                out.write(html)
        print(json.dumps(report, indent=2))
    except (ValueError, KeyError, TypeError, sqlite3.Error, OSError, BadZipFile) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
