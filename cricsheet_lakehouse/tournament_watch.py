"""Catalog-backed tournament monitoring. Only verified finals identify champions."""

from datetime import date

from .freshness import coverage


def _fixture_checks(watch, rows, today, include, exclude):
    observed = {(r["date"], frozenset((r["team"], r["opponent"]))) for r in rows}
    seen = set()
    checks = []
    for item in watch.get("fixture_checks", []):
        teams = frozenset((item["team"], item["opponent"]))
        day = date.fromisoformat(item["date"])
        key = (day.isoformat(), teams)
        if (
            len(teams) != 2
            or key in seen
            or day > today
            or (include and not teams <= include)
            or exclude.intersection(teams)
            or item["status"] not in ("abandoned_without_play", "played")
            or not item["result_url"].startswith("https://")
        ):
            raise ValueError("Invalid tournament fixture evidence")
        seen.add(key)
        if item["status"] == "played":
            state = "recorded" if key in observed else "missing"
        else:
            state = "conflict" if key in observed else "unplayed"
        checks.append({**item, "state": state})
    return checks


def monitor(db, edition, today):
    watch = edition["watch"]
    expected = watch["scheduled"]
    if (
        type(expected) is not int
        or expected < 1
        or "tour" in edition
        or "fixtures" in edition
    ):
        raise ValueError("Use a standalone tournament with a positive schedule size")
    include = set(watch.get("include", []))
    exclude = set(watch.get("exclude", []))
    if include and exclude:
        raise ValueError("Choose one division filter")
    rows = []
    for mid, day, a, b in db.execute(
        """SELECT match_id,date,team1,team2 FROM matches
        WHERE competition=? AND season=? AND gender=? AND level='club' AND format=?
        AND date<=? ORDER BY date,match_id""",
        (
            watch["competition"],
            watch["season"],
            watch["gender"],
            watch["format"],
            today.isoformat(),
        ),
    ):
        if (include and not {a, b} <= include) or exclude.intersection((a, b)):
            continue
        rows.append({"match_id": mid, "date": day, "team": a, "opponent": b})
    final = watch.get("final")
    status = "unconfirmed"
    champion = None
    final_id = None
    if final:
        if not final.get("scorecard") or not final.get("expected_winner"):
            raise ValueError("Supply a sourced final winner and scorecard")
        fixture = {
            **final,
            "gender": watch["gender"],
            "level": "club",
            "format": watch["format"],
            "competition": watch["competition"],
        }
        check = coverage(db, today, [fixture])["result_checks"][0]
        status = check["comparison"]
        found = [
            r["match_id"]
            for r in rows
            if r["date"] == final["date"]
            and {r["team"], r["opponent"]} == {final["team"], final["opponent"]}
        ]
        if len(found) == 1:
            final_id = found[0]
        elif status == "matched":
            status = "conflict"
        if status == "matched":
            champion = final["expected_winner"]
    checks = _fixture_checks(watch, rows, today, include, exclude)
    verified = watch.get("verified_ids", [])
    complete = bool(
        edition["complete"]
        and all(c["state"] == "recorded" for c in checks)
        and champion
        and len(rows) == expected
        and len(verified) == expected
        and set(verified) == {r["match_id"] for r in rows}
    )
    return {
        "fixtures": rows,
        "complete": complete,
        "tournament": {
            "fixture_checks": checks,
            "scheduled": expected,
            "observed": len(rows),
            "champion": champion,
            "final_state": status,
            "final_id": final_id,
            "source": final["result_url"] if final else None,
            "schedule": watch["schedule_url"],
        },
    }
