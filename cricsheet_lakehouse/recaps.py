"""Local review opportunities after a catalog refresh. Never generates posts."""

import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from .freshness import coverage, fixture_matches
from .operations import save
from .recap_insights import match_leads, series_leads
from .timing import india_today
from .tournament_watch import (
    champion_lead,
    champion_windows,
    chase_lead,
    chase_player_leads,
    chase_sample,
    finishing_lead,
    finishing_sample,
    monitor,
    recovery_lead,
    recovery_sample,
    repeated_leads,
)
from .tours import tours


def match_record(db, mid, today, checks, digest, lookup):
    row = db.execute(
        "SELECT date,team1,team2,competition,gender,format,winner,result FROM matches WHERE match_id=?",
        (mid,),
    ).fetchone()
    if not row:
        return {"state": "missing"}
    day, a, b, event, gender, fmt, winner, result = row
    innings = db.execute(
        "SELECT team,runs,wickets,legal_balls FROM innings WHERE match_id=? ORDER BY number",
        (mid,),
    ).fetchall()
    valid = (
        (
            result in ("draw", "tie", "no result")
            or (result == "win" and winner in (a, b))
        )
        and day <= today.isoformat()
        and any(i[3] for i in innings)
    )
    state = checks.get(mid, "ready" if valid else "hold")
    leads, teams = (
        (lookup(mid) if lookup else match_leads(db, mid))
        if state == "ready"
        else ([], [])
    )
    return {
        "insights": leads,
        "window_teams": teams,
        "date": day,
        "teams": [a, b],
        "competition": event,
        "gender": gender,
        "format": fmt,
        "winner": winner,
        "result": result,
        "state": state,
        "innings": [
            {"team": t, "runs": r, "wickets": w, "balls": n} for t, r, w, n in innings
        ],
        "sha256": digest,
    }


def build(db, editions, today, previous, *, lookup=None):
    if not isinstance(editions, list):
        raise TypeError("Expected a list of series")
    hashes = dict(db.execute("SELECT match_id,sha256 FROM matches"))
    old = previous["hashes"] if previous is not None else hashes
    tracked = set(previous["matches"] if previous else ())
    tracked.update(mid for mid, h in hashes.items() if old.get(mid) != h)
    series = {}
    assigned = set()
    checks = {}
    for edition in editions:
        key = edition["id"]
        if "watch" in edition:
            if (
                not isinstance(key, str)
                or not key.strip()
                or key in series
                or type(edition["complete"]) is not bool
            ):
                raise ValueError("Use unique tournament IDs and boolean completion")
            entry = monitor(db, edition, today)
            for member in entry["fixtures"]:
                mid = member["match_id"]
                if mid in assigned:
                    raise ValueError("Duplicate match in tournament")
                assigned.add(mid)
                tracked.add(mid)
            event = entry["tournament"]
            if event["final_id"] and event["final_state"] != "matched":
                checks[event["final_id"]] = "conflict"
            series[key] = entry
            continue
        rows = edition["fixtures"]
        if (
            not isinstance(key, str)
            or not key.strip()
            or key in series
            or type(edition["complete"]) is not bool
            or not isinstance(rows, list)
            or not rows
        ):
            raise ValueError(
                "Use unique series IDs, boolean completion and nonempty fixtures"
            )
        members = []
        scope = None
        for row in rows:
            group = (row["competition"], row["format"], row["gender"], row["level"])
            if scope and scope != group:
                raise ValueError("Separate editions and formats")
            scope = group
            day = date.fromisoformat(row["date"])
            status = row.get("status", "played")
            item = {k: row[k] for k in ("date", "team", "opponent")}
            members.append(item)
            if status in ("cancelled", "postponed", "scheduled"):
                if fixture_matches(db, row):
                    item["state"] = "check schedule"
                    continue
                item["state"] = status
                continue
            if status != "played" or day > today:
                raise ValueError(
                    "Mark future fixtures scheduled and check fixture status"
                )
            if not row["team"] or not row["opponent"] or row["team"] == row["opponent"]:
                raise ValueError("Expected two different teams")
            found = fixture_matches(db, row)
            result = coverage(db, today, [row])["result_checks"]
            if not found:
                item["state"] = "pending"
                continue
            if len(found) != 1:
                item["state"] = "ambiguous"
                for _, mid in found:
                    tracked.add(mid)
                    checks[mid] = "ambiguous"
                continue
            mid = found[0][1]
            if mid in assigned:
                raise ValueError("Duplicate match in series list")
            assigned.add(mid)
            tracked.add(mid)
            item["match_id"] = mid
            if result and result[0]["comparison"] != "matched":
                checks[mid] = "conflict"
        series[key] = {"fixtures": members, "complete": edition["complete"]}

    matches = {}
    for mid in sorted(tracked):
        matches[mid] = match_record(db, mid, today, checks, hashes.get(mid), lookup)
    for key, entry in series.items():
        for item in entry["fixtures"]:
            if "match_id" in item:
                m = matches[item["match_id"]]
                item.update(state=m["state"], sha256=m["sha256"])
        states = {i["state"] for i in entry["fixtures"]}
        entry["state"] = (
            "ready"
            if entry["complete"]
            and "ready" in states
            and states <= {"ready", "cancelled"}
            else "hold"
        )

        if "tournament" in entry:
            entry["champion_windows"] = champion_windows(db, entry, matches)
        entry["insights"] = (
            series_leads(entry["fixtures"], matches)
            if entry["state"] == "ready"
            else []
        )

        if entry.get("champion_windows"):
            entry["insights"].insert(0, champion_lead(entry["champion_windows"]))

        if "tournament" in entry:
            response = recovery_sample(db, entry, matches)
            entry["recovery_sample"] = response
            if response and response["eligible"] >= 3 and response["clean"]:
                entry["insights"].append(recovery_lead(response))

            finish = finishing_sample(db, entry)
            entry["finishing"] = finish
            if lead := finishing_lead(finish):
                entry["insights"].append(lead)

            entry["chases"] = chase_sample(db, entry)
            if lead := chase_lead(entry["chases"]):
                entry["insights"].append(lead)

            entry["insights"].extend(chase_player_leads(entry["chases"]))

            entry["insights"].extend(repeated_leads(finish))

    linked = tours(db, editions, series, matches)

    def changed(group, items):
        prior = previous.get(group, {}) if previous else {}
        return sorted(k for k, v in items.items() if v != prior.get(k))

    return {
        "as_of": today.isoformat(),
        "hashes": hashes,
        "matches": matches,
        "series": series,
        "tours": linked,
        "changed_tours": changed("tours", linked),
        "changed_matches": sorted(
            changed("matches", matches),
            key=lambda k: matches[k].get("date", ""),
            reverse=True,
        ),
        "changed_series": changed("series", series),
    }


def refresh(root: Path):
    config = root / "recap-series.json"
    path = root / "recap-queue.json"
    previous = json.loads(path.read_text(encoding="utf8")) if path.exists() else None
    with closing(
        sqlite3.connect(
            (root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        db.execute("BEGIN")
        editions = json.loads(config.read_text(encoding="utf-8-sig"))
        today = india_today()
        path_store = root / "insights.sqlite"
        if path_store.is_file():
            from .insight_store import cached, sync

            with closing(sqlite3.connect(path_store)) as store:
                sync(db, store, editions, today)
                queue = build(
                    db, editions, today, previous, lookup=lambda mid: cached(store, mid)
                )
        else:
            queue = build(db, editions, today, previous)
    save(path, queue)
    return {
        key: len(queue[key])
        for key in ("changed_matches", "changed_series", "changed_tours")
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data"))
    print(json.dumps(refresh(parser.parse_args().root)))
