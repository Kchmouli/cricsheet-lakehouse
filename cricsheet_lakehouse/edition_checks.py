"""Reviewed IPL and WPL samples. See COVERAGE.md for the independent references."""

import hashlib
import json
from typing import NamedTuple


class Edition(NamedTuple):
    year: int
    season: str
    matches: int
    digest: str
    runs: tuple[int, tuple[str, ...]]
    wickets: tuple[int, tuple[str, ...]]


# Pinned catalog membership and leader IDs. Never update from a live refresh.
EDITIONS = {
    'Indian Premier League': (
        Edition(2008, "2007/08", 58,
                "d0f409f36da5a8f61ebf435e34c9d1af6517113f6ca0231f883f5fc97daefe1f",
                (616, ('508a1ea7',)), (22, ('64d43928',))),
        Edition(2009, "2009", 57,
                "3e733631b6fee14a18f8cdad4efce10c03d790ed7fbd2a9caec3ad5f56bad4fd",
                (572, ('d8699ab7',)), (23, ('c3d1402f',))),
        Edition(2010, "2009/10", 60,
                "c7cc7222a94d1098af1a80e945054b0044cb6737d7f22bfcfff5588f95928db2",
                (618, ('d2c2b2d5',)), (21, ('6c6591ab',))),
        Edition(2011, "2011", 73,
                "03403815bd9bd4d2843e51c4bde949c0bacb71d2d29bcd81abefc1f72386ddd6",
                (608, ('db584dad',)), (28, ('a12e1d51',))),
        Edition(2012, "2012", 74,
                "61f22b18a3d2196d1062efac5f090d6fdfe695f822798f72e2aea36e9e941513",
                (733, ('db584dad',)), (25, ('5bb5a915',))),
        Edition(2013, "2013", 76,
                "75719d81e7585feec271fe0d3b8554b43082c434a59c26c49f3f8d9e7d502662",
                (733, ('48fd7349',)), (32, ('87e562a9',))),
        Edition(2014, "2014", 60,
                "8392b921d8f193bf0f89bb004a4a09f77a12d8d52012b01de87fc1358607518c",
                (660, ('1c17e270',)), (23, ('759ac88f',))),
        Edition(2015, "2015", 59,
                "ad938292f8fb48eccbbf3dc9b1aa6ae59e979371b4f16328fa958c70503c15d6",
                (562, ('dcce6f09',)), (26, ('87e562a9',))),
        Edition(2016, "2016", 60,
                "049bc8eae854117dee162e68176e91b57a7342807c091c2484103609d6eefe78",
                (973, ('ba607b88',)), (23, ('2e81a32d',))),
        Edition(2017, "2017", 59,
                "fc3c397ca9e525c65ed8612aee6ce447325266d56a355586a4f9caac0d5c3038",
                (641, ('dcce6f09',)), (26, ('2e81a32d',))),
        Edition(2018, "2018", 60,
                "cd655f636704a3dc1504f732d0464ad91e7d1ef43defaa47f57436d93470bc5f",
                (735, ('d027ba9f',)), (24, ('7c7d63a2',))),
        Edition(2019, "2019", 60,
                "8f30825287dddcbac46a23d5e94c727f71f5a8102c7614fd09b0b7cdbbbed60f",
                (692, ('dcce6f09',)), (26, ('acee4cc4',))),
        Edition(2020, "2020/21", 60,
                "08ddd9e9789b59ae30e18f3becf4a1e96ad6810a984da5224131e7d5f1aa4846",
                (670, ('b17e2f24',)), (30, ('e62dd25d',))),
        Edition(2021, "2021", 60,
                "9badd6a19627d88f3eef693f07bdd2003fa5692ec0dba9412818dfbde72fcc54",
                (635, ('45a43fe2',)), (32, ('f986ca1a',))),
        Edition(2022, "2022", 74,
                "e658c03460d0dbd4dbd6b7ae7c0ff6a17fe9323562082db8f806163f3140a75e",
                (863, ('99b75528',)), (27, ('57ee1fde',))),
        Edition(2023, "2023", 74,
                "814610082f1bd3be8da315795193e07243d5fd64894c64aae9857e95950364cf",
                (890, ('b4b99816',)), (28, ('8cf9814c',))),
        Edition(2024, "2024", 71,
                "4c9152151add5d48f46da1fef28b6394ceb61176cfb8e439a892bd7ea8dd92d7",
                (741, ('ba607b88',)), (24, ('f986ca1a',))),
        Edition(2025, "2025", 73,
                "cdb29310a8d08f7c4c86c60d55af8d58b377ed40352de61dd2dc5b5498e5ae10",
                (759, ('d5130a30',)), (25, ('85e0cf10',))),
        Edition(2026, "2026", 74,
                "a94b64f113934927afe8bb07ee5a6a9d22aa3a0dd2fcf13a828d89e56fa20254",
                (776, ('470f446b',)), (29, ('e62dd25d',))),
    ),
    "Women's Premier League": (
        Edition(2023, "2022/23", 22,
                "141d7b2f176ab58fbc478a8c38400d6b260fe4619e82a8f706645f0d333b43d1",
                (345, ('27e003ce',)), (16, ('cdb82f1c', 'd32cf49a'))),
        Edition(2024, "2023/24", 22,
                "fd01138071dbbbaadaabc3f7308c333d882beaf1639fa1431e9aaa83bc213df9",
                (347, ('be150fc8',)), (13, ('33946d69',))),
        Edition(2025, "2024/25", 22,
                "151d80834b938ff1f7b4fa7854229775d80aca700f60c573a2f3041b54ffead9",
                (523, ('f3a18a0c',)), (18, ('7673c908', 'd32cf49a'))),
        Edition(2026, "2025/26", 22,
                "5edf71aee542b5c49b4efbffe4b0f3afb36733a8900873c1894b27f0be68570b",
                (377, ('5d2eda89',)), (17, ('5f22ccae', 'de69af96'))),
    ),
}


def reference(scope):
    """Only compare an explicit single edition, never a team or matchup subset."""
    if scope.get("team") or scope.get("opponent") or scope.get("level") != "club":
        return None
    if scope["format"] != "T20" or scope["balls_per_over"] != 6:
        return None
    for name, editions in EDITIONS.items():
        if (scope.get("competition") or "").casefold() != name.casefold():
            continue
        if scope["gender"] != ("female" if name.startswith("Women") else "male"):
            return None
        for entry in editions:
            if scope.get("season") == entry.season or scope.get("year") == entry.year:
                return entry
            if scope.get("last_seasons") == 1 and scope["last"][:4] == str(entry.year):
                return entry
    return None


def verify_edition(db, scope, selection, values, groups):
    entry = reference(scope)
    if entry is None:
        return
    rows = db.execute(
        f"SELECT m.match_id,m.sha256 FROM matches m WHERE {selection} ORDER BY m.match_id",
        values,
    ).fetchall()
    digest = hashlib.sha256(json.dumps([tuple(row) for row in rows]).encode()).hexdigest()
    matched = len(rows) == entry.matches and digest == entry.digest
    check = scope["edition_check"] = {
        "year": entry.year, "season": entry.season,
        "expected_matches": entry.matches, "fixture_hashes_match": matched,
        "leader_checks": {},
    }
    if not matched:
        scope["research_only"] = "Research only. Edition fixtures or source hashes differ from the reviewed archive."
        return
    for metric, candidates in groups.items():
        if metric not in ("runs", "wickets"):
            continue
        total, ids = getattr(entry, metric)
        best = candidates[0]["total"] if candidates else None
        leaders = [c for c in candidates if c["total"] == best]
        ok = bool(leaders) and leaders[0]["total"] == total and tuple(
            c["player_id"] for c in leaders
        ) == ids
        check["leader_checks"][metric] = ok
        if not ok:
            scope["research_only"] = f"Research only. Recheck the {entry.year} {metric} leaders."
            continue
        for c in leaders:
            c["edition_lead"] = {
                "year": entry.year,
                "leaders": len(leaders),
                "shared_with": [other["player"] for other in leaders if other is not c],
            }


def edition_inventory(db):
    """Replay the same scope and metric checks used for on-demand research."""
    from .context import context

    results = []
    for name, editions in EDITIONS.items():
        for entry in editions:
            row = {"competition": name, "year": entry.year, "season": entry.season}
            try:
                scope = context(db, competition=name, season=entry.season)["scope"]
                check = scope.get("edition_check", {})
                row.update(check, fixtures=scope["fixtures"])
                if check.get("leader_checks") != {"runs": True, "wickets": True}:
                    row["hold"] = scope.get("research_only", "Edition scope mismatch")
            except ValueError as exc:
                row["hold"] = str(exc)
            results.append(row)
    return {
        "catalog_version": db.execute("SELECT version FROM checkpoint").fetchone()[0],
        "editions": results,
        "held": sum("hold" in r for r in results),
    }
