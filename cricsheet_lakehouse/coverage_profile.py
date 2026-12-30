"""Automated data-completeness profiling per competition, season, and format.

Produces auditable coverage metadata for every competition/season slice and
competition-level rollup, classifying each slice into one of three explicit
coverage statuses:

- ``complete``: Full expected played matches recorded (within normal 0-ball
  rain-washout tolerance), Final present where applicable, no known missing
  editions or withheld fixtures, and season finished.
- ``partial_historical``: Finished historical season or multi-season competition
  with missing editions, withheld Afghanistan fixtures, missing Finals, or
  missing match-number gaps exceeding washout tolerance.
- ``in_progress_incomplete``: Active/ongoing season (recent match activity
  without a completed Final) or season with known delayed/incomplete ingestion.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from .competition_policy import (
    TIER_ICC,
    TIER_LEAGUE,
    CompetitionPolicy,
    load_policy,
)

STATUS_COMPLETE = "complete"
STATUS_PARTIAL = "partial_historical"
STATUS_IN_PROGRESS = "in_progress_incomplete"

COVERAGE_PROFILE_SCHEMA = """
CREATE TABLE IF NOT EXISTS coverage_profiles(
    competition TEXT NOT NULL,
    season TEXT NOT NULL,
    gender TEXT NOT NULL,
    level TEXT NOT NULL,
    format TEXT NOT NULL,
    balls_per_over INTEGER NOT NULL,
    competition_tier TEXT NOT NULL,
    first_match_date TEXT NOT NULL,
    last_match_date TEXT NOT NULL,
    match_count INTEGER NOT NULL,
    max_match_number INTEGER,
    missing_match_count INTEGER NOT NULL,
    missing_match_numbers_json TEXT NOT NULL,
    has_final INTEGER NOT NULL,
    season_state TEXT NOT NULL,
    coverage_status TEXT NOT NULL,
    continuity_verified INTEGER NOT NULL,
    known_gaps_json TEXT NOT NULL,
    provenance_note TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    PRIMARY KEY (competition, season, gender, level, format, balls_per_over)
);
CREATE INDEX IF NOT EXISTS idx_cov_comp ON coverage_profiles(competition, gender, format, season);
CREATE INDEX IF NOT EXISTS idx_cov_status ON coverage_profiles(competition_tier, coverage_status);
"""

# Competitions that play round-robin league tables without a knockout Final.
NO_FINAL_LEAGUES = {
    "county championship",
    "specsavers county championship",
    "lv= county championship",
    "plunket shield",
    "cricket ireland inter-provincial twenty20 trophy",
    "cricket ireland inter-provincial limited over cup",
}


def _scan_archive_event_metadata(hashes: dict[str, str], archives: list[Path] | tuple[Path, ...]) -> dict[str, dict]:
    """Read info.event.match_number, info.event.stage, and teams from matching archive members."""
    if not archives or not hashes:
        return {}
    need = dict(hashes)
    meta: dict[str, dict] = {}
    for zp in archives:
        if not need:
            break
        zp = Path(zp)
        if not zp.is_file():
            continue
        try:
            with ZipFile(zp) as zf:
                for name in zf.namelist():
                    if not name.endswith(".json"):
                        continue
                    mid = Path(name).stem
                    expected = need.get(mid)
                    if expected is None:
                        continue
                    raw = zf.read(name)
                    if hashlib.sha256(raw).hexdigest() != expected:
                        continue
                    doc = json.loads(raw)
                    info = doc.get("info") or {}
                    ev = info.get("event") or {}
                    meta[mid] = {
                        "match_number": ev.get("match_number") if isinstance(ev.get("match_number"), int) else None,
                        "stage": ev.get("stage"),
                        "missing_meta": bool(info.get("missing")),
                    }
                    del need[mid]
        except (BadZipFile, OSError, json.JSONDecodeError):
            continue
    return meta


def _has_final_stage(stages: set[str]) -> bool:
    for s in stages:
        sl = s.casefold()
        if "final" in sl and "semi" not in sl and "quarter" not in sl and "preliminary" not in sl and "elimination" not in sl:
            return True
    return False


def build_coverage_profiles(
    db: sqlite3.Connection,
    *,
    policy: CompetitionPolicy | None = None,
    archives: list[Path] | tuple[Path, ...] | None = None,
    as_of: date | str | None = None,
) -> list[dict]:
    """Compute per-(competition, season, format) and competition-wide coverage profiles.

    Reads only from ``analytics.sqlite`` (plus optional source ZIPs for exact
    ``info.event.match_number`` gap detection). Never mutates ``db``.
    """
    pol = policy or load_policy()
    guard = pol.guardrails
    washout_tol = int(guard.get("washout_tolerance", 3))
    in_progress_days = int(guard.get("in_progress_recency_days", 30))

    has_ctx = bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='match_context'").fetchone()
    )
    has_dates = bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='match_dates'").fetchone()
    )
    stage_expr = "mc.stage" if has_ctx else "NULL"
    stage_join = "LEFT JOIN match_context mc USING(match_id)" if has_ctx else ""
    end_expr = "coalesce(md.end_date, m.date)" if has_dates else "m.date"
    end_join = "LEFT JOIN match_dates md USING(match_id)" if has_dates else ""

    as_of_iso = as_of.isoformat() if isinstance(as_of, date) else as_of
    if not as_of_iso:
        latest = db.execute("SELECT max(date) FROM matches").fetchone()[0]
        as_of_iso = latest or date.today().isoformat()
    as_of_dt = date.fromisoformat(as_of_iso)
    recent_cutoff = (as_of_dt - timedelta(days=in_progress_days)).isoformat()

    rows = db.execute(
        f"""SELECT m.match_id, m.competition, m.season, m.gender, m.level, m.format,
                   m.balls_per_over, m.date, {end_expr}, m.sha256, {stage_expr}
            FROM matches m {stage_join} {end_join}
            WHERE m.date <= ? AND m.competition IS NOT NULL AND m.competition != ''
            ORDER BY m.competition, m.season, m.date, m.match_id""",
        (as_of_iso,),
    ).fetchall()

    hashes = {r[0]: r[9] for r in rows if r[9]}
    archive_meta = _scan_archive_event_metadata(hashes, archives or ())
    any_stage_in_db = any(r[10] for r in rows) or any(am.get("stage") for am in archive_meta.values())

    by_slice: dict[tuple, list[dict]] = defaultdict(list)
    by_comp: dict[tuple, list[tuple]] = defaultdict(list)
    for mid, comp, season, gender, level, fmt, bpo, dt, end_dt, sha, stage in rows:
        am = archive_meta.get(mid, {})
        rec = {
            "match_id": mid,
            "date": dt,
            "end_date": end_dt or dt,
            "match_number": am.get("match_number"),
            "stage": am.get("stage") or stage,
            "missing_meta": am.get("missing_meta", False),
        }
        s_label = str(season or "unknown")
        slice_key = (comp, s_label, gender, level, fmt, int(bpo))
        by_slice[slice_key].append(rec)
        comp_key = (comp, gender, level, fmt, int(bpo))
        if slice_key not in by_comp[comp_key]:
            by_comp[comp_key].append(slice_key)

    profiles: list[dict] = []
    slice_map: dict[tuple, dict] = {}

    for slice_key, ms in sorted(by_slice.items()):
        comp, season, gender, level, fmt, bpo = slice_key
        tier, spec = pol.classify(competition=comp, level=level, gender=gender, fmt=fmt)
        ms_sorted = sorted(ms, key=lambda x: (x["date"], x["match_id"]))
        first_d = ms_sorted[0]["date"]
        last_d = ms_sorted[-1]["end_date"]
        n = len(ms_sorted)
        nums = [x["match_number"] for x in ms_sorted if isinstance(x["match_number"], int)]
        max_num = max(nums) if nums else None
        missing_nums = [k for k in range(1, max_num + 1) if k not in set(nums)] if max_num else []
        stages = {str(x["stage"]) for x in ms_sorted if x["stage"]}
        has_final = _has_final_stage(stages)

        known_gaps: list[str] = []
        if spec:
            if spec.get("all_seasons_partial"):
                known_gaps.append(spec.get("notes") or "Cricsheet coverage is structurally partial for this event.")
            if season in (spec.get("partial_seasons") or ()):
                known_gaps.append(f"known_partial_season:{season}")
            if season in (spec.get("afghanistan_withholding_seasons") or ()):
                known_gaps.append("cricsheet_afghanistan_withholding")

        no_final_ok = (
            comp.casefold() in NO_FINAL_LEAGUES
            or tier not in (TIER_LEAGUE, TIER_ICC)
            or fmt in ("Test", "MDM")
        )
        # In-progress detection: active recently without a Final when stage/numbering metadata exists
        # (or an active multi-season league clearly mid-season compared to prior editions).
        is_recent = last_d >= recent_cutoff
        has_stage_signal = any_stage_in_db or bool(nums)
        looks_in_progress = False
        if is_recent and not has_final and has_stage_signal:
            if tier in (TIER_LEAGUE, TIER_ICC) and not no_final_ok:
                looks_in_progress = True
            elif tier in (TIER_LEAGUE, TIER_ICC) and no_final_ok:
                sibling_counts = [len(by_slice[k]) for k in by_comp[(comp, gender, level, fmt, bpo)] if k != slice_key]
                if sibling_counts and n < 0.75 * sorted(sibling_counts)[len(sibling_counts) // 2]:
                    looks_in_progress = True
        sibling_counts = [len(by_slice[k]) for k in by_comp[(comp, gender, level, fmt, bpo)] if k != slice_key]
        if sibling_counts and is_recent and not has_final and n < 0.75 * sorted(sibling_counts)[len(sibling_counts) // 2]:
            looks_in_progress = True

        if looks_in_progress:
            season_state = "in_progress"
            coverage_status = STATUS_IN_PROGRESS
            known_gaps.append(f"season_in_progress_through_{last_d}")
        elif known_gaps or len(missing_nums) > washout_tol:
            season_state = "partial"
            coverage_status = STATUS_PARTIAL
            if len(missing_nums) > washout_tol:
                known_gaps.append(f"missing_{len(missing_nums)}_numbered_matches_of_{max_num}")
        elif (
            tier in (TIER_LEAGUE, TIER_ICC)
            and not no_final_ok
            and not has_final
            and any_stage_in_db
            and n >= 4
            and not (max_num and n >= max_num and len(missing_nums) == 0)
        ):
            # Missing Final in a finished knockout league/tournament signals incomplete season coverage
            season_state = "partial"
            coverage_status = STATUS_PARTIAL
            known_gaps.append("no_final_recorded")
        else:
            season_state = "complete"
            coverage_status = STATUS_COMPLETE

        continuity_verified = (
            coverage_status == STATUS_COMPLETE
            and len(missing_nums) == 0
            and not any(g.startswith(("known_partial", "cricsheet_afghanistan", "season_in_progress")) for g in known_gaps)
        )
        # Allow verified IPL/WPL editions with documented 0-ball washouts / void match to stay continuity_verified
        if spec and spec.get("externally_verified") and coverage_status == STATUS_COMPLETE:
            continuity_verified = True

        notes = []
        if coverage_status == STATUS_COMPLETE:
            if missing_nums:
                notes.append(f"Complete played season ({n} matches; {len(missing_nums)} unplayed/washout gap(s) within tolerance).")
            else:
                notes.append(f"Complete season ({n} matches, {first_d} to {last_d}).")
        elif coverage_status == STATUS_IN_PROGRESS:
            notes.append(f"Season in progress / incomplete ({n} matches recorded through {last_d}).")
        else:
            notes.append(
                f"Partial historical coverage ({n} matches, {first_d} to {last_d}; "
                + ("; ".join(known_gaps) if known_gaps else "missing fixtures")
                + ")."
            )

        prof = {
            "competition": comp,
            "season": season,
            "gender": gender,
            "level": level,
            "format": fmt,
            "balls_per_over": bpo,
            "competition_tier": tier,
            "first_match_date": first_d,
            "last_match_date": last_d,
            "match_count": n,
            "max_match_number": max_num,
            "missing_match_count": len(missing_nums),
            "missing_match_numbers": missing_nums,
            "has_final": has_final,
            "season_state": season_state,
            "coverage_status": coverage_status,
            "continuity_verified": continuity_verified,
            "known_gaps": known_gaps,
            "provenance_note": " ".join(notes),
            "as_of_date": as_of_iso,
        }
        profiles.append(prof)
        slice_map[slice_key] = prof

    # Competition-wide rollups ("__ALL__") so cross-season/all-time/career checks
    # can immediately verify whether the full historical competition is complete.
    for comp_key, slice_keys in sorted(by_comp.items()):
        comp, gender, level, fmt, bpo = comp_key
        tier, spec = pol.classify(competition=comp, level=level, gender=gender, fmt=fmt)
        children = [slice_map[k] for k in slice_keys]
        first_d = min(c["first_match_date"] for c in children)
        last_d = max(c["last_match_date"] for c in children)
        total_n = sum(c["match_count"] for c in children)
        total_missing = sum(c["missing_match_count"] for c in children)
        has_any_final = any(c["has_final"] for c in children)
        gaps: list[str] = []
        if spec and spec.get("missing_early_editions"):
            gaps.append("missing_earlier_historical_editions")
        if spec and spec.get("all_seasons_partial"):
            gaps.append(spec.get("notes") or "structurally_partial_event")
        partial_seasons = [c["season"] for c in children if c["coverage_status"] == STATUS_PARTIAL]
        in_prog_seasons = [c["season"] for c in children if c["coverage_status"] == STATUS_IN_PROGRESS]
        if partial_seasons:
            gaps.append(f"partial_seasons:{','.join(partial_seasons[:6])}")
        if in_prog_seasons:
            gaps.append(f"in_progress_seasons:{','.join(in_prog_seasons[:4])}")

        if in_prog_seasons and not partial_seasons and not (spec and spec.get("missing_early_editions")):
            status = STATUS_IN_PROGRESS
            state = "in_progress"
        elif gaps or partial_seasons:
            status = STATUS_PARTIAL
            state = "partial"
        else:
            status = STATUS_COMPLETE
            state = "complete"

        continuity = status == STATUS_COMPLETE and all(c["continuity_verified"] for c in children)
        if status == STATUS_COMPLETE:
            note = f"Complete across {len(children)} recorded season(s) ({total_n} matches, {first_d} to {last_d})."
        elif status == STATUS_IN_PROGRESS:
            note = (
                f"{len(children) - len(in_prog_seasons)} completed season(s) plus ongoing "
                f"{', '.join(in_prog_seasons)} ({total_n} matches through {last_d})."
            )
        else:
            note = f"Partial historical coverage across {len(children)} season(s) ({total_n} matches; {'; '.join(gaps)})."

        profiles.append(
            {
                "competition": comp,
                "season": "__ALL__",
                "gender": gender,
                "level": level,
                "format": fmt,
                "balls_per_over": bpo,
                "competition_tier": tier,
                "first_match_date": first_d,
                "last_match_date": last_d,
                "match_count": total_n,
                "max_match_number": None,
                "missing_match_count": total_missing,
                "missing_match_numbers": [],
                "has_final": has_any_final,
                "season_state": state,
                "coverage_status": status,
                "continuity_verified": continuity,
                "known_gaps": gaps,
                "provenance_note": note,
                "as_of_date": as_of_iso,
            }
        )

    return profiles


def persist_coverage_profiles(mart_conn: sqlite3.Connection, profiles: list[dict]) -> int:
    """Persist computed coverage profiles into a SQLite mart connection."""
    mart_conn.executescript(COVERAGE_PROFILE_SCHEMA)
    mart_conn.execute("DELETE FROM coverage_profiles")
    mart_conn.executemany(
        """INSERT INTO coverage_profiles VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [
            (
                p["competition"],
                p["season"],
                p["gender"],
                p["level"],
                p["format"],
                p["balls_per_over"],
                p["competition_tier"],
                p["first_match_date"],
                p["last_match_date"],
                p["match_count"],
                p["max_match_number"],
                p["missing_match_count"],
                json.dumps(p["missing_match_numbers"]),
                int(p["has_final"]),
                p["season_state"],
                p["coverage_status"],
                int(p["continuity_verified"]),
                json.dumps(p["known_gaps"]),
                p["provenance_note"],
                p["as_of_date"],
            )
            for p in profiles
        ],
    )
    mart_conn.commit()
    return len(profiles)


def export_coverage_profiles(profiles: list[dict], out_dir: Path) -> tuple[Path, Path]:
    """Export coverage profiles to JSON and CSV."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "coverage_profiles.json"
    csv_path = out_dir / "coverage_profiles.csv"
    json_path.write_text(json.dumps(profiles, indent=2), encoding="utf-8")
    if profiles:
        fields = [
            "competition", "season", "gender", "level", "format", "balls_per_over",
            "competition_tier", "first_match_date", "last_match_date", "match_count",
            "max_match_number", "missing_match_count", "has_final", "season_state",
            "coverage_status", "continuity_verified", "provenance_note", "as_of_date",
        ]
        with csv_path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(profiles)
    return json_path, csv_path


class CoverageIndex:
    """Fast lookup helper over computed coverage profiles."""

    def __init__(self, profiles: list[dict]):
        self.profiles = profiles
        self._exact: dict[tuple, dict] = {}
        self._by_comp: dict[tuple, dict] = {}
        self._by_name: dict[str, dict] = {}
        for p in profiles:
            key = (p["competition"], p["season"], p["gender"], p["level"], p["format"], int(p["balls_per_over"]))
            self._exact[key] = p
            if p["season"] == "__ALL__":
                ck = (p["competition"], p["gender"], p["level"], p["format"])
                self._by_comp[ck] = p
                self._by_name.setdefault(p["competition"], p)

    def lookup(
        self,
        *,
        competition: str | None,
        season: str | None = None,
        gender: str | None = None,
        level: str | None = None,
        fmt: str | None = None,
        balls_per_over: int = 6,
    ) -> dict | None:
        if not competition:
            return None
        if season and gender and level and fmt:
            hit = self._exact.get((competition, str(season), gender, level, fmt, int(balls_per_over)))
            if hit:
                return hit
        if gender and level and fmt:
            hit = self._by_comp.get((competition, gender, level, fmt))
            if hit:
                return hit
        # Match by competition + gender + format regardless of level when caller omits level
        if gender and fmt:
            for (c, g, _lvl, f), p in self._by_comp.items():
                if c == competition and g == gender and f == fmt:
                    return p
        return self._by_name.get(competition)

    def summary(self) -> dict:
        rollups = [p for p in self.profiles if p["season"] == "__ALL__"]
        seasons = [p for p in self.profiles if p["season"] != "__ALL__"]
        by_tier: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for p in rollups:
            by_tier[p["competition_tier"]][p["coverage_status"]] += 1
        return {
            "competition_rollups": len(rollups),
            "season_slices": len(seasons),
            "by_tier_status": {k: dict(v) for k, v in sorted(by_tier.items())},
        }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    p.add_argument("--archive", type=Path, action="append")
    p.add_argument("--as-of", type=date.fromisoformat)
    p.add_argument("--out-dir", type=Path)
    args = p.parse_args()
    archives = args.archive or sorted(
        (args.db.parent / "landing").glob("*/source.zip"), key=lambda path: -path.stat().st_size
    )
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        profiles = build_coverage_profiles(db, archives=archives, as_of=args.as_of)
    idx = CoverageIndex(profiles)
    if args.out_dir:
        export_coverage_profiles(profiles, args.out_dir)
    print(json.dumps(idx.summary(), indent=2))


if __name__ == "__main__":
    main()
