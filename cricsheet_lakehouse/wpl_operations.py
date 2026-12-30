"""WPL 2027 Match Packets (All 22 Fixtures), Editorial Library, Operations & Milestones.

Companion module to cricsheet_lakehouse.wpl_research:
- Phase 4: Historical research packets for all 22 official WPL 2027 matches
  (Matches 1-20 populated; Matches 21 Eliminator & 22 Final templated until
  teams qualify, then auto-populated on refresh).
- Phase 5: Tournament desk integration via existing league_desk.py (3 evidence
  levels: fixtures/standings, verified provisional scorecards, verified
  delivery-level Cricsheet records — never silently mixing populations).
- Phase 6: Pre-tournament CricByNumbers editorial content library across
  Did You Know?, Behind the Numbers, and Beyond the Scorecard (strictly
  human-approval-only; never schedules or posts).
- Phase 7: Reusable in-season & post-tournament milestone workflows (strictly
  refusing to fabricate unplayed 2027 match results).
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from . import league_desk as desk
from . import strategic_analytics as sa
from . import strategic_editorial as se
from . import strategic_hypotheses as sh
from .wpl_research import TEAM_SHORT, TEAM_SLUGS, WPL, _md_table, _r, _rate, _syr


def _h2h_summary(mart_db: sqlite3.Connection, team_a: str, team_b: str) -> dict:
    rows = [
        dict(r) for r in mart_db.execute(
            """SELECT match_id, date, season, venue, stage, team1, team2, winner, result
               FROM mart_matches
               WHERE competition=? AND ((team1=? AND team2=?) OR (team1=? AND team2=?))
               ORDER BY date, match_id""",
            (WPL, team_a, team_b, team_b, team_a),
        )
    ]
    w_a = sum(1 for r in rows if r["winner"] == team_a)
    w_b = sum(1 for r in rows if r["winner"] == team_b)
    return {
        "matches": len(rows),
        "wins_a": w_a,
        "wins_b": w_b,
        "recent": rows[-5:],
        "all_ids": [r["match_id"] for r in rows],
    }


def _fixture_matchups(
    cat_db: sqlite3.Connection,
    team_a: str,
    team_b: str,
    squad_idx: dict,
    display_name,
    min_balls: int = 12,
) -> list[dict]:
    """Return strongest WPL batter-vs-bowler duels between players in the two 2027 squads."""
    ids_a = {pid for p in squad_idx["by_team"].get(team_a, []) for pid in p["player_ids"]}
    ids_b = {pid for p in squad_idx["by_team"].get(team_b, []) for pid in p["player_ids"]}
    if not ids_a or not ids_b:
        return []
    rows = cat_db.execute(
        """SELECT d.batter_id, d.batter_id AS b_raw, d.bowler_id, MAX(d.bowler) AS bw_raw,
                  COUNT(DISTINCT d.match_id) AS matches, SUM(d.runs) AS runs,
                  SUM(d.balls) AS balls, SUM(d.dismissals) AS outs
           FROM duels d JOIN matches m USING(match_id)
           WHERE m.competition=?
           GROUP BY d.batter_id, d.bowler_id
           HAVING balls >= ?
           ORDER BY outs DESC, balls DESC""",
        (WPL, min_balls),
    ).fetchall()
    hits = []
    for r in rows:
        bid, bwid = r[0], r[2]
        if (bid in ids_a and bwid in ids_b) or (bid in ids_b and bwid in ids_a):
            bat_team = team_a if bid in ids_a else team_b
            bowl_team = team_b if bid in ids_a else team_a
            hits.append({
                "batter": display_name(bid, r[1]),
                "batter_team": bat_team,
                "bowler": display_name(bwid, r[3]),
                "bowler_team": bowl_team,
                "matches": r[4],
                "runs": r[5],
                "balls": r[6],
                "outs": r[7],
                "sr": round(100.0 * r[5] / r[6], 1),
            })
    hits.sort(key=lambda x: (-x["outs"], -x["balls"], x["sr"]))
    return hits[:8]


def _potential_milestones(
    mart_db: sqlite3.Connection,
    teams: list[str],
    squad_idx: dict,
    display_name,
) -> list[dict]:
    """Identify 2027-squad players close to round WPL run (500/1000/1500) or wicket (25/50/75) marks."""
    target_pids = {}
    for t in teams:
        for p in squad_idx["by_team"].get(t, []):
            for pid in p["player_ids"]:
                target_pids[pid] = (t, p["name"])
    if not target_pids:
        return []
    ph = ",".join("?" for _ in target_pids)
    rows = mart_db.execute(
        f"""SELECT player_id, SUM(bat_runs) AS runs, SUM(bowl_wickets) AS wkts,
                   COUNT(DISTINCT match_id) AS matches
            FROM gold_player_match_phase
            WHERE competition=? AND player_id IN ({ph})
            GROUP BY player_id""",
        (WPL, *target_pids.keys()),
    ).fetchall()
    alerts = []
    for r in rows:
        pid, runs, wkts, m = r[0], r[1] or 0, r[2] or 0, r[3] or 0
        team, name = target_pids[pid]
        for mark in (500, 1000, 1500):
            gap = mark - runs
            if 0 < gap <= 120:
                alerts.append({
                    "player": display_name(pid, name), "team": team, "metric": "WPL runs",
                    "current": runs, "target": mark, "needed": gap, "matches": m,
                })
        for mark in (25, 50, 75):
            gap = mark - wkts
            if 0 < gap <= 8:
                alerts.append({
                    "player": display_name(pid, name), "team": team, "metric": "WPL wickets",
                    "current": wkts, "target": mark, "needed": gap, "matches": m,
                })
    alerts.sort(key=lambda x: (x["needed"] / x["target"], x["player"]))
    return alerts[:8]


def _h2h_highlights(mart_db: sqlite3.Connection, match_ids: list[str], display_name) -> tuple[list, list]:
    if not match_ids:
        return [], []
    ph = ",".join("?" for _ in match_ids)
    bat = mart_db.execute(
        f"""SELECT m.date, m.match_id, p.team, p.player_id, MAX(p.player) AS raw_name,
                   SUM(p.bat_runs) AS runs, SUM(p.bat_balls) AS balls
            FROM gold_player_match_phase p JOIN mart_matches m USING(match_id)
            WHERE p.match_id IN ({ph}) AND p.bat_balls>0
            GROUP BY p.match_id, p.player_id
            ORDER BY runs DESC, balls ASC LIMIT 4""",
        tuple(match_ids),
    ).fetchall()
    bowl = mart_db.execute(
        f"""SELECT m.date, m.match_id, p.team, p.player_id, MAX(p.player) AS raw_name,
                   SUM(p.bowl_wickets) AS wkts, SUM(p.bowl_runs) AS runs, SUM(p.bowl_legal_balls) AS balls
            FROM gold_player_match_phase p JOIN mart_matches m USING(match_id)
            WHERE p.match_id IN ({ph}) AND p.bowl_legal_balls>0
            GROUP BY p.match_id, p.player_id
            ORDER BY wkts DESC, runs ASC LIMIT 4""",
        tuple(match_ids),
    ).fetchall()
    return (
        [[r[0], display_name(r[3], r[4]), TEAM_SHORT.get(r[2], r[2]), f"{r[5]} ({r[6]})", r[1]] for r in bat],
        [[r[0], display_name(r[3], r[4]), TEAM_SHORT.get(r[2], r[2]), f"{r[5]}/{r[6]} ({r[7]//6}.{r[7]%6})", r[1]] for r in bowl],
    )


def _opening_summary(mart_db: sqlite3.Connection, team: str) -> dict:
    r = mart_db.execute(
        """SELECT COUNT(*) AS m, SUM(stand_runs) AS runs,
                  SUM(both_survive_pp) AS both_surv,
                  SUM(CASE WHEN both_survive_pp=1 THEN won ELSE 0 END) AS surv_w,
                  SUM(both_out_pp) AS both_out,
                  SUM(CASE WHEN both_out_pp=1 THEN won ELSE 0 END) AS out_w
           FROM gold_opening_pair_performance WHERE competition=? AND team=?""",
        (WPL, team),
    ).fetchone()
    return {
        "matches": r[0] or 0,
        "avg_stand": round(r[1] / r[0], 1) if r[0] else None,
        "both_surv": r[2] or 0,
        "surv_win_pct": round(100.0 * r[3] / r[2], 1) if r[2] else None,
        "both_out": r[4] or 0,
        "out_win_pct": round(100.0 * r[5] / r[4], 1) if r[4] else None,
    }


def _top_squad_contributors(mart_db: sqlite3.Connection, team: str, squad_idx: dict, display_name) -> tuple[list, list]:
    pids = [pid for p in squad_idx["by_team"].get(team, []) for pid in p["player_ids"]]
    if not pids:
        return [], []
    ph = ",".join("?" for _ in pids)
    bat = mart_db.execute(
        f"""SELECT player_id, MAX(player), SUM(bat_runs) AS r, SUM(bat_balls) AS b
            FROM gold_player_match_phase WHERE competition=? AND player_id IN ({ph}) AND bat_balls>0
            GROUP BY player_id ORDER BY r DESC LIMIT 4""",
        (WPL, *pids),
    ).fetchall()
    bowl = mart_db.execute(
        f"""SELECT player_id, MAX(player), SUM(bowl_wickets) AS w, SUM(bowl_runs) AS r, SUM(bowl_legal_balls) AS b
            FROM gold_player_match_phase WHERE competition=? AND player_id IN ({ph}) AND bowl_legal_balls>0
            GROUP BY player_id ORDER BY w DESC, r ASC LIMIT 4""",
        (WPL, *pids),
    ).fetchall()
    return (
        [f"{display_name(r[0], r[1])} ({r[2]} runs, SR {_rate(r[2], r[3], 100.0, 1)})" for r in bat],
        [f"{display_name(r[0], r[1])} ({r[2]} wkts, Econ {_rate(r[3], r[4], 6.0, 2)})" for r in bowl],
    )


def build_all_match_packets(
    cat_db: sqlite3.Connection,
    mart_db: sqlite3.Connection,
    registry: dict,
    combined_teams: list[dict],
    wpl_venues: list[dict],
    display_name,
    squad_idx: dict,
    packets_dir: Path,
) -> list[dict]:
    """Generate reusable historical research packets for all 22 official WPL 2027 matches."""
    packets_dir.mkdir(parents=True, exist_ok=True)
    team_map = {r["team"]: r for r in combined_teams}
    venue_map = {v["venue"]: v for v in wpl_venues}
    all_fixtures = (registry.get("matches") or []) + (registry.get("playoffs") or [])
    manifest = []

    for fx in all_fixtures:
        mno = int(fx["id"])
        fname = f"match_{mno:02d}.md"
        fpath = packets_dir / fname
        teams = fx.get("teams") or []
        stage = fx.get("stage", "League")
        venue = fx.get("venue", "")

        if len(teams) != 2:
            # Playoff template (Eliminator / Final) — populated automatically once qualified teams are set
            lines = [
                f"# WPL 2027 Match {mno} — {stage} (Playoff Template)",
                "",
                "## 1. Fixture & Venue",
                f"- **Match:** Match {mno} — **{stage}** (`{'2nd vs 3rd' if stage == 'Eliminator' else '1st vs Eliminator Winner'}`)",
                f"- **Date & Time:** `{fx['date']}` · `{fx.get('time', '19:30 IST')}`",
                f"- **Venue:** **{venue}**",
                "- **Status:** `awaiting_qualification` — do not fabricate participants before league stage concludes (Feb 3, 2027).",
                "",
                "## 2–13. Auto-Populated Post-Qualification Sections",
                "Once the qualified teams are written into `data/wpl-2027/registry.json` (and verified 2027 results are refreshed), rerun:",
                "```powershell",
                ".\\.venv\\Scripts\\python.exe -m cricsheet_lakehouse.wpl_research --milestone playoff_preview",
                "```",
                "This automatically populates: Head-to-Head History, 2027 + Historical Team Comparison, Squad-Verified Player Matchups, Phase Differentials, Opening-Pair Dependency, Venue Context (including live Wankhede WPL 2027 matches 12–20!), Historical Achievements, Milestones, 3 Editorial Angles, Suggested Charts, and Source Match IDs.",
                "",
            ]
            fpath.write_text("\n".join(lines), encoding="utf-8")
            manifest.append({"match_no": mno, "stage": stage, "date": fx["date"], "teams": [], "venue": venue, "file": str(fpath), "state": "template"})
            continue

        ta, tb = teams[0], teams[1]
        tma, tmb = team_map[ta], team_map[tb]
        h2h = _h2h_summary(mart_db, ta, tb)
        duels = _fixture_matchups(cat_db, ta, tb, squad_idx, display_name, min_balls=12)
        op_a, op_b = _opening_summary(mart_db, ta), _opening_summary(mart_db, tb)
        bat_a, bowl_a = _top_squad_contributors(mart_db, ta, squad_idx, display_name)
        bat_b, bowl_b = _top_squad_contributors(mart_db, tb, squad_idx, display_name)
        hi_bat, hi_bowl = _h2h_highlights(mart_db, h2h["all_ids"], display_name)
        milestones = _potential_milestones(mart_db, [ta, tb], squad_idx, display_name)
        vinfo = venue_map.get(venue)

        # Phase contrast edges
        phase_edges = [
            ("Powerplay (1–6)", tma["pp_diff"], tmb["pp_diff"], f"{_r(tma['pp_bat_rr'])} vs {_r(tmb['pp_bowl_rr'])}", f"{_r(tmb['pp_bat_rr'])} vs {_r(tma['pp_bowl_rr'])}"),
            ("Middle (7–15)", tma["mid_diff"], tmb["mid_diff"], f"{_r(tma['mid_bat_rr'])} vs {_r(tmb['mid_bowl_rr'])}", f"{_r(tmb['mid_bat_rr'])} vs {_r(tma['mid_bowl_rr'])}"),
            ("Death (16–20)", tma["death_diff"], tmb["death_diff"], f"{_r(tma['death_bat_rr'])} vs {_r(tmb['death_bowl_rr'])}", f"{_r(tmb['death_bat_rr'])} vs {_r(tma['death_bowl_rr'])}"),
        ]
        biggest_gap_ph = max(phase_edges, key=lambda x: abs(x[1] - x[2]))
        top_duel = duels[0] if duels else None

        angles = [
            f"**Head-to-Head & Phase Edge:** {TEAM_SHORT[ta]} vs {TEAM_SHORT[tb]} sits at `{h2h['wins_a']}-{h2h['wins_b']}` across `{h2h['matches']}` WPL meetings; the sharpest historical phase separation is in **{biggest_gap_ph[0]}** (`{biggest_gap_ph[1]:+.2f}` vs `{biggest_gap_ph[2]:+.2f}` net RPO).",
            (
                f"**Key Matchup Watch:** {top_duel['bowler']} ({TEAM_SHORT[top_duel['bowler_team']]}) vs {top_duel['batter']} ({TEAM_SHORT[top_duel['batter_team']]}) — `{top_duel['outs']}` {'dismissal' if top_duel['outs'] == 1 else 'dismissals'} in `{top_duel['balls']}` WPL balls (`{top_duel['runs']}` {'run' if top_duel['runs'] == 1 else 'runs'}, SR `{top_duel['sr']}`)."
                if top_duel
                else f"**Squad Transition Angle:** Both {TEAM_SHORT[ta]} and {TEAM_SHORT[tb]} reshaped their 2027 squads; track how new additions alter historical `{tma['worst_phase']}` / `{tmb['worst_phase']}` vulnerabilities."
            ),
            (
                f"**Venue Pressure ({venue.split(',')[0]}):** Across `{vinfo['matches']}` historical WPL matches here, chasing teams won `{vinfo['chase_win_pct']}%` with average 1st innings `{vinfo['avg_1st']}`."
                if vinfo
                else f"**Wankhede Debut Factor:** Wankhede Stadium has **`0` historical WPL matches** — toss/chase assumptions from Brabourne or DY Patil cannot be assumed blindly."
            ),
        ]

        lines = [
            f"# WPL 2027 Match {mno} Research Packet — {ta} vs {tb}",
            "",
            "> **Note:** Historical metrics cover WPL 2023–2026 (88 verified matches). Player matchups and milestones are filtered to verified WPL 2027 squads (`registry.json`), **not** confirmed matchday playing XIs.",
            "",
            "## 1. Fixture & Venue",
            f"- **Match:** Match {mno} ({stage}) — **{ta}** vs **{tb}**",
            f"- **Date & Time:** `{fx['date']}` · `{fx.get('time', '19:30 IST')}`",
            f"- **Venue:** **{venue}**",
            "",
            "## 2. Head-to-Head History (WPL 2023–2026)",
            f"- **Record:** `{h2h['matches']}` matches — **{ta} `{h2h['wins_a']}`**, **{tb} `{h2h['wins_b']}`**.",
            "",
            _md_table(
                ["Date", "Year", "Stage", "Venue", "Winner", "Match ID"],
                [[r["date"], _syr(r["season"]), r["stage"] or "League", r["venue"].split(",")[0], r["winner"], r["match_id"]] for r in h2h["recent"]],
            ),
            "## 3. Historical Team Comparison (2023–2026)",
            _md_table(
                ["Team", "W-L (Win%)", "Titles", "Bat RR", "Bowl Econ", "Avg Open", "Chasing%", "Defending%", "Recovery (2+ PP Wkts)"],
                [
                    [t["team"], f"{t['wins']}-{t['matches']-t['wins']} ({t['win_pct']:.1f}%)", t["titles"],
                     _r(t["bat_rr"]), _r(t["bowl_econ"]), _r(t["avg_opening"], 1),
                     f"{t['chase_win_pct']:.1f}%", f"{t['defend_win_pct']:.1f}%", f"{_r(t['recovery_win_pct'], 1)}%"]
                    for t in (tma, tmb)
                ],
            ),
            "## 4. Strongest Supported Player Matchups (2027 Squads, min 12 WPL balls)",
            _md_table(
                ["Batter (2027)", "Bowler (2027)", "M", "Balls", "Runs", "Outs", "SR"],
                [[f"{d['batter']} ({TEAM_SHORT[d['batter_team']]})", f"{d['bowler']} ({TEAM_SHORT[d['bowler_team']]})",
                  d["matches"], d["balls"], d["runs"], d["outs"], d["sr"]] for d in duels],
            ),
            "## 5. Phase Strengths vs. Opposition Weaknesses",
            _md_table(
                ["Phase", f"{TEAM_SHORT[ta]} Net Diff", f"{TEAM_SHORT[tb]} Net Diff", f"{TEAM_SHORT[ta]} Bat vs {TEAM_SHORT[tb]} Bowl", f"{TEAM_SHORT[tb]} Bat vs {TEAM_SHORT[ta]} Bowl"],
                [[p, f"{da:+.2f}", f"{db_:+.2f}", avb, bva] for p, da, db_, avb, bva in phase_edges],
            ),
            "## 6. Opening-Pair Dependency",
            _md_table(
                ["Team", "Matches", "Avg Opening Stand", "Both Survive PP (Win%)", "Both Out in PP (Win%)"],
                [
                    [ta, op_a["matches"], _r(op_a["avg_stand"], 1), f"{op_a['both_surv']} ({_r(op_a['surv_win_pct'], 1)}%)", f"{op_a['both_out']} ({_r(op_a['out_win_pct'], 1)}%)"],
                    [tb, op_b["matches"], _r(op_b["avg_stand"], 1), f"{op_b['both_surv']} ({_r(op_b['surv_win_pct'], 1)}%)", f"{op_b['both_out']} ({_r(op_b['out_win_pct'], 1)}%)"],
                ],
            ),
            "## 7. Key Batting & Bowling Contrasts (Verified 2027 Squads, WPL Career)",
            f"- **{ta} Batting:** {'; '.join(bat_a) or 'No prior WPL data'}",
            f"- **{ta} Bowling:** {'; '.join(bowl_a) or 'No prior WPL data'}",
            f"- **{tb} Batting:** {'; '.join(bat_b) or 'No prior WPL data'}",
            f"- **{tb} Bowling:** {'; '.join(bowl_b) or 'No prior WPL data'}",
            "",
            "## 8. Venue Context",
            (
                f"- **{venue} (`{vinfo['matches']}` WPL matches):** Avg 1st innings `{vinfo['avg_1st']}` (median `{vinfo['med_1st']}`, winning 1st innings `{vinfo['avg_winning_1st']}`), chase win rate **`{vinfo['chase_win_pct']}%`**, phase RPO `PP {vinfo['pp_rpo']} / Mid {vinfo['mid_rpo']} / Death {vinfo['death_rpo']}`."
                if vinfo
                else f"- **{venue}:** **`0` historical WPL matches.** Do not pool Brabourne (`15` WPL) or DY Patil (`22` WPL) stats as Wankhede baselines; update once WPL 2027 Leg 2 begins on Jan 26."
            ),
            "",
            "## 9. Relevant Historical Achievements in This Fixture",
            "### Top Individual Batting Scores (H2H)",
            _md_table(["Date", "Batter", "Team", "Score", "Match ID"], hi_bat),
            "### Best Bowling Spells (H2H)",
            _md_table(["Date", "Bowler", "Team", "Figures", "Match ID"], hi_bowl),
            "## 10. Potential Milestones (Verify Live Playing XI & Current 2027 Tally Before Use)",
            _md_table(
                ["Player", "Team", "Milestone", "Through WPL 2026", "Remaining"],
                [[m["player"], TEAM_SHORT[m["team"]], f"{m['target']:,} {m['metric']}", m["current"], m["needed"]] for m in milestones],
            ),
            "## 11. Three Strongest Editorial Angles",
            *[f"{i}. {a}" for i, a in enumerate(angles, 1)],
            "",
            "## 12. Suggested Charts",
            f"- Phase-by-phase net RPO comparison bar chart (`{TEAM_SHORT[ta]}` vs `{TEAM_SHORT[tb]}` across PP / Middle / Death).",
            "- Opening survival vs early-wicket collapse win-rate comparison.",
            f"- Top 2027-squad head-to-head duel matrix (`{TEAM_SHORT[ta]}` batters vs `{TEAM_SHORT[tb]}` bowlers).",
            "",
            "## 13. Supporting Evidence & Source IDs",
            f"- **H2H Cricsheet Match IDs ({len(h2h['all_ids'])}):** `{', '.join(h2h['all_ids']) if h2h['all_ids'] else 'None'}`.",
            "- **Attribution:** Cricsheet (ODC-By 1.0) + official WPL 2027 schedule & squad registry (`data/wpl-2027/registry.json`).",
            "",
        ]
        fpath.write_text("\n".join(lines), encoding="utf-8")
        manifest.append({"match_no": mno, "stage": stage, "date": fx["date"], "teams": teams, "venue": venue, "file": str(fpath), "state": "populated"})

    return manifest


# ---------------------------------------------------------------------------
# PHASE 5 — TOURNAMENT DESK INTEGRATION (LEAGUE_DESK.PY)
# ---------------------------------------------------------------------------
def sync_tournament_desk(root: Path, registry_path: Path) -> dict:
    """Ingest official WPL 2027 schedule into data/tournaments/evidence.sqlite & render index.html."""
    reg = json.loads(registry_path.read_text(encoding="utf-8-sig"))
    # Include all 20 scheduled league fixtures (plus any playoff fixture whose teams are confirmed)
    desk_matches = []
    for m in (reg.get("matches") or []) + (reg.get("playoffs") or []):
        if len(m.get("teams") or []) == 2:
            desk_matches.append({
                "id": f"wpl2027-m{int(m['id']):02d}",
                "date": m["date"],
                "teams": m["teams"],
                "venue": m["venue"],
                "status": m.get("status", "scheduled"),
            })
    doc = {
        "provider": reg.get("provider", "WPL"),
        "competition": reg.get("competition", WPL),
        "season": reg.get("season", "2026/27"),
        "gender": reg.get("gender", "female"),
        "format": reg.get("format", "T20"),
        "source": reg["source"],
        "revision": reg["revision"],
        "retrieved": reg["retrieved"],
        "rights": reg.get("rights", "local-retention-confirmed"),
        "standard_table": {"legal_balls": 120, "win_points": 2},
        "matches": desk_matches,
    }
    folder = root / "tournaments"
    folder.mkdir(parents=True, exist_ok=True)
    db_path = folder / "evidence.sqlite"
    with closing(sqlite3.connect(db_path)) as db:
        desk.ingest(db, doc)
        stamp = datetime.now(timezone.utc).isoformat()
        aliases_path = folder / "provider-aliases.json"
        aliases = json.loads(aliases_path.read_text(encoding="utf-8")) if aliases_path.exists() else {}
        docs = desk.snapshots(db, stamp, aliases)
    html = desk.render(root, docs, stamp)
    index_path = folder / "index.html"
    tmp = folder / "index.tmp"
    tmp.write_text(html, encoding="utf-8")
    tmp.replace(index_path)
    return {
        "evidence_db": str(db_path),
        "desk_html": str(index_path),
        "ingested_fixtures": len(desk_matches),
        "evidence_levels_supported": [
            "1. Fixtures & standings (official WPL schedule)",
            "2. Verified provisional scorecards (league_desk.py arithmetic-checked)",
            "3. Verified delivery-level records (Cricsheet SHA-256 reconciled)",
        ],
    }


# ---------------------------------------------------------------------------
# PHASE 6 — PRE-TOURNAMENT EDITORIAL CONTENT LIBRARY
# ---------------------------------------------------------------------------
def _make_editorial_piece(
    *,
    piece_id: str,
    series: str,
    category: str,
    title: str,
    exec_summary: str,
    findings: list[str],
    chart: str,
    x_thread: list[str],
    ig_slides: list[str],
    yt_chapters: list[str],
    limitations: str,
    evidence_ids: list[str],
) -> dict:
    return {
        "id": piece_id,
        "brand": "CricByNumbers",
        "tagline": "Every ball tells a story.",
        "series": series,
        "category": category,
        "title": title,
        "executive_summary": exec_summary,
        "key_findings": findings,
        "chart": chart,
        "x_thread": x_thread,
        "instagram_carousel": ig_slides,
        "youtube_outline": yt_chapters,
        "methodology_and_limitations": limitations,
        "evidence_ids": evidence_ids,
        "human_approval_required": True,
        "status": "research_recommendation_only",
    }


def build_editorial_library(
    mart_db: sqlite3.Connection,
    registry: dict,
    r1: dict,
    r2: dict,
    r3: dict,
    r5: dict,
    r6: dict,
    display_name,
    squad_idx: dict,
    ed_dir: Path,
) -> dict:
    ed_dir.mkdir(parents=True, exist_ok=True)
    seasons = r1["seasons"]
    combined = r3["combined"]
    team_map = {t["team"]: t for t in combined}
    kot = next((v for v in r6["wpl_venues"] if "Kotambi" in v["venue"]), None)
    hyps = sh.discover_hypotheses(mart_db, WPL, era_split_season="2024/25")
    hyp_briefs = se.build_editorial_package(hyps)["briefs"]

    pieces = []
    # 1. Tournament Introduction
    pieces.append(_make_editorial_piece(
        piece_id="wpl27-01-intro",
        series="Did You Know?",
        category="Tournament introduction",
        title="WPL 2027 by the Numbers: 88 Matches of History, Two Venues, One Question",
        exec_summary=f"WPL enters Season 5 (Jan 14–Feb 7, 2027) after 88 verified matches across 2023–2026: MI (2 titles) and RCB (2 titles) split the trophies while Delhi Capitals reached all 4 Finals without winning one.",
        findings=[
            "22 matches split evenly: 11 at Kotambi Stadium, Vadodara (Jan 14–24) and 11 at Wankhede Stadium, Mumbai (Jan 26–Feb 7).",
            "RCB and MI open the season on Jan 14 in Vadodara — a clash of the league's only two champions.",
            "Wankhede Stadium hosts WPL cricket for the very first time, including both the Eliminator (Feb 5) and Final (Feb 7).",
        ],
        chart="charts/03_five_team_comparison.svg",
        x_thread=[
            "1/3 WPL 2027 begins Jan 14: 22 matches across Vadodara (Kotambi) and Mumbai (Wankhede), ending Feb 7. After 88 verified matches (2023–2026), RCB and MI have 2 titles each while Delhi Capitals have reached all 4 Finals.",
            "2/3 What changed? Kotambi already has 17 WPL matches on file, but Wankhede Stadium makes its WPL debut on Jan 26 — and hosts both the Eliminator and Final.",
            "3/3 Follow our pre-tournament series across Did You Know?, Behind the Numbers, and Beyond the Scorecard. Data: Cricsheet (ODC-By 1.0) + official WPL 2027 schedule.",
        ],
        ig_slides=[
            "Slide 1: WPL 2027 — 22 Matches, 2 Venues, 4 Years of Data",
            "Slide 2: 2 titles each for MI & RCB; 4 straight Finals for DC",
            "Slide 3: Leg 1 Vadodara (17 WPL games on file) vs Leg 2 Wankhede (0 WPL games)",
            "Slide 4: Key storylines & Cricsheet ODC-By 1.0 source credit",
        ],
        yt_chapters=["0:00 WPL 2027 Overview", "1:30 What 88 Matches Tell Us", "3:30 The Two-Venue Split", "5:30 Title Race Questions"],
        limitations="Historical statistics cover WPL 2023–2026 (88 matches); 2027 rosters include post-auction changes.",
        evidence_ids=["WPL-2023..2026 (88 matches)"],
    ))

    # 2. Historical Evolution Feature
    s23, s26 = seasons[0], seasons[-1]
    pieces.append(_make_editorial_piece(
        piece_id="wpl27-02-evolution",
        series="Behind the Numbers",
        category="Historical evolution",
        title="How WPL Scoring Evolved From 2023 to 2026",
        exec_summary=f"WPL scoring moved from {s23['overall_rpo']:.2f} RPO in 2023 to {s26['overall_rpo']:.2f} RPO in 2026, with phase tempos and chase win rates shifting sharply across host cities.",
        findings=[
            f"Overall RPO: {s23['overall_rpo']:.2f} (2023) → {seasons[1]['overall_rpo']:.2f} (2024) → {seasons[2]['overall_rpo']:.2f} (2025) → {s26['overall_rpo']:.2f} (2026).",
            f"Death-over tempo climbed from {s23['death_rpo']:.2f} RPO (2023) to {s26['death_rpo']:.2f} RPO (2026).",
            f"Six-hitting rate shifted from {s23['sixes_per_100b']:.2f} to {s26['sixes_per_100b']:.2f} sixes per 100 balls.",
        ],
        chart="charts/01_wpl_evolution.svg",
        x_thread=[
            f"1/3 How has WPL cricket changed across 4 seasons (88 matches)? Overall scoring moved from {s23['overall_rpo']:.2f} RPO in 2023 to {s26['overall_rpo']:.2f} RPO in 2026.",
            f"2/3 By phase in 2026: Powerplay {s26['pp_rpo']:.2f} RPO, Middle {s26['mid_rpo']:.2f} RPO, Death {s26['death_rpo']:.2f} RPO — with {s26['sixes_per_100b']:.2f} sixes per 100 legal balls.",
            "3/3 Venue rotation drives big chase-rate swings every year, making Kotambi vs Wankhede the defining tactical pivot of WPL 2027. Data: Cricsheet (ODC-By 1.0).",
        ],
        ig_slides=["Slide 1: WPL Evolution 2023–2026", "Slide 2: Phase RPO Line Chart", "Slide 3: Sixes & Dot Balls Shift", "Slide 4: Venue Rotation Caveat & Source"],
        yt_chapters=["0:00 Four Seasons of WPL", "1:45 Phase-by-Phase Tempo", "4:00 Venue vs Tactical Shifts", "6:00 What It Means for 2027"],
        limitations="Host venues rotated every edition; era shifts reflect both tactical evolution and ground mix.",
        evidence_ids=["WPL-2023..2026 (88 matches)"],
    ))

    # 3–7. Five Franchise Profile Features
    for team, slug in TEAM_SLUGS.items():
        tm = team_map[team]
        sq = squad_idx["by_team"].get(team, [])
        adds = [p["name"] for p in sq if p["status"] in ("addition", "trade")]
        pieces.append(_make_editorial_piece(
            piece_id=f"wpl27-03-team-{slug}",
            series="Behind the Numbers",
            category="Franchise profile",
            title=f"{team} WPL 2027 Blueprint: {tm['best_phase']} Strength vs {tm['worst_phase']} Test",
            exec_summary=f"{team} enter WPL 2027 with a {tm['win_pct']:.1f}% historical win rate ({tm['wins']}-{tm['matches']-tm['wins']}, {tm['titles']} title(s)), strongest in {tm['best_phase']} and most exposed in {tm['worst_phase']}.",
            findings=[
                f"Historical rates: Bat RR {_r(tm['bat_rr'])} (#{tm['rank_bat_rr']}), Bowl Econ {_r(tm['bowl_econ'])} (#{tm['rank_bowl_econ']}), Avg Opening Stand {_r(tm['avg_opening'], 1)}.",
                f"Phase differentials: PP {tm['pp_diff']:+.2f}, Middle {tm['mid_diff']:+.2f}, Death {tm['death_diff']:+.2f} net RPO.",
                f"2027 squad refresh: {len(adds)} incoming additions/trades ({', '.join(adds[:4])}{'...' if len(adds)>4 else ''}).",
            ],
            chart="charts/03_five_team_comparison.svg",
            x_thread=[
                f"1/3 WPL 2027 Team Profile — {team}: {tm['wins']}-{tm['matches']-tm['wins']} ({tm['win_pct']:.1f}%) across 2023–2026 with {tm['titles']} title(s) and {tm['finals']} Final(s).",
                f"2/3 Phase profile: PP {tm['pp_diff']:+.2f}, Middle {tm['mid_diff']:+.2f}, Death {tm['death_diff']:+.2f} net RPO. Chasing: {tm['chase_win_pct']:.1f}%, Defending: {tm['defend_win_pct']:.1f}%.",
                f"3/3 Entering 2027 with {len(adds)} new additions/trades, closing the {tm['worst_phase']} gap is the clear priority. Data: Cricsheet (ODC-By 1.0).",
            ],
            ig_slides=[f"Slide 1: {team} WPL 2027 Profile", "Slide 2: 3-Phase Net RPO Breakdown", "Slide 3: Chasing, Defending & Recovery", "Slide 4: Verified 2027 Additions & Source"],
            yt_chapters=[f"0:00 {team} 2023–2026 Arc", "2:00 Phase Strengths & Weaknesses", "4:00 2027 Squad Changes", "5:30 Path to the Final"],
            limitations="Separates 2023–2026 historical franchise metrics from 2027 post-auction squad expectations; playing XIs unconfirmed.",
            evidence_ids=[f"reports/04_franchise_profiles/{slug}.md"],
        ))

    # 8. Championship Characteristics Feature
    pieces.append(_make_editorial_piece(
        piece_id="wpl27-04-champions",
        series="Beyond the Scorecard",
        category="Championship characteristics",
        title="What Separates WPL Champions From Runners-Up? (League-Stage Evidence)",
        exec_summary="Across 4 completed WPL seasons, 3 of 4 champions came through the Eliminator rather than topping the table, and balanced multi-phase teams outperformed single-discipline extremes.",
        findings=[
            "Table-toppers won only 1 of 4 Finals (RCB 2026); Delhi Capitals topped the table 3 times (2023–2025) and lost all 4 Finals.",
            "Winning 2+ of 3 innings phases converted to match victory at the highest rate across all 88 matches.",
            "Small-sample warning: n=4 seasons (20 team-seasons) provides directional insight, not deterministic proof.",
        ],
        chart="charts/02_wpl_champions.svg",
        x_thread=[
            "1/3 Does finishing 1st in the WPL league stage guarantee the title? Across 2023–2026, table-toppers won just 1 of 4 Finals (RCB 2026).",
            "2/3 Champions didn't rely on being #1 in batting alone or bowling alone — they combined positive league-stage phase differentials without a major collapse phase.",
            "3/3 With only 4 seasons on file, treat this as directional evidence, not a law — playoffs in T20 remain high-variance. Data: Cricsheet (ODC-By 1.0).",
        ],
        ig_slides=["Slide 1: What Makes a WPL Champion?", "Slide 2: 3 of 4 Came Via the Eliminator", "Slide 3: League-Stage Phase Diffs Chart", "Slide 4: n=4 Caveat & Cricsheet Credit"],
        yt_chapters=["0:00 The Delhi Capitals Paradox", "2:00 League-Stage Predictors Only", "4:30 Why Eliminator Momentum Matters", "6:30 Caveats (n=4 Seasons)"],
        limitations="Strictly league-stage predictors (no playoff leakage); tiny n=4 seasons sample.",
        evidence_ids=["reports/02_what_makes_a_wpl_champion.md"],
    ))

    # 9. Venue Comparison Feature
    pieces.append(_make_editorial_piece(
        piece_id="wpl27-05-venues",
        series="Behind the Numbers",
        category="Venue intelligence",
        title="Kotambi vs. Wankhede: WPL 2027's Two-Leg Tactical Split",
        exec_summary=f"Leg 1 in Vadodara has 17 WPL matches of evidence (avg 1st innings {kot['avg_1st']}, chase win% {kot['chase_win_pct']}%), while Leg 2 & Playoffs at Wankhede enter with zero historical WPL data.",
        findings=[
            f"Kotambi Stadium, Vadodara (17 WPL matches): avg 1st innings {kot['avg_1st']}, overall RPO {kot['overall_rpo']}, chasing won {kot['chase_win_pct']}%." if kot else "Kotambi Stadium hosts Leg 1.",
            "Wankhede Stadium, Mumbai: 0 historical WPL matches (and only 5 non-WPL women's T20s in Cricsheet).",
            "Brabourne (15 WPL) and DY Patil (22 WPL) are kept strictly separate — never pooled into Wankhede baselines.",
        ],
        chart="charts/06_venue_intelligence.svg",
        x_thread=[
            f"1/3 WPL 2027 splits 11-11 between Kotambi Stadium (Vadodara) and Wankhede Stadium (Mumbai). At Kotambi (17 WPL matches), chasing sides have won {kot['chase_win_pct']}% with an average 1st innings of {kot['avg_1st']}." if kot else "1/3 WPL 2027 splits 11-11 between Vadodara and Mumbai.",
            "2/3 The catch for Leg 2 & Playoffs: Wankhede Stadium has ZERO historical WPL matches (all prior Mumbai WPL games were at Brabourne or DY Patil).",
            "3/3 Watch how fast teams adapt after Match 12 (Jan 26) — the Finals will be decided on a brand-new WPL ground. Data: Cricsheet (ODC-By 1.0).",
        ],
        ig_slides=["Slide 1: Two Venues, Two Unknowns", "Slide 2: Kotambi Vadodara (17 WPL Games)", "Slide 3: Wankhede's WPL Debut (0 Games)", "Slide 4: Why We Don't Pool Brabourne/DY Patil"],
        yt_chapters=["0:00 The 11-11 Schedule Split", "1:45 Kotambi Stadium Deep Dive", "3:45 Wankhede Unknowns", "5:30 Playoff Implications"],
        limitations="Wankhede non-WPL women's T20 sample (n=5) is exploratory and not pooled with WPL.",
        evidence_ids=["reports/06_venue_intelligence.md"],
    ))

    # 10. Opening-Match Tactical Preview (Match 1: RCB vs MI, Jan 14, Vadodara)
    rcb, mi = team_map["Royal Challengers Bengaluru"], team_map["Mumbai Indians"]
    pieces.append(_make_editorial_piece(
        piece_id="wpl27-06-opener-rcb-mi",
        series="Behind the Numbers",
        category="Opening match tactical preview",
        title="WPL 2027 Opener Tactical Preview: RCB vs. Mumbai Indians in Vadodara",
        exec_summary=f"The league's only two champions (2 titles each) open WPL 2027 on Jan 14 at Kotambi Stadium. MI hold a {mi['win_pct']:.1f}% overall win rate vs RCB's {rcb['win_pct']:.1f}%, setting up a classic phase battle.",
        findings=[
            f"RCB phase diffs: PP {rcb['pp_diff']:+.2f}, Mid {rcb['mid_diff']:+.2f}, Death {rcb['death_diff']:+.2f}.",
            f"MI phase diffs: PP {mi['pp_diff']:+.2f}, Mid {mi['mid_diff']:+.2f}, Death {mi['death_diff']:+.2f}.",
            "Full H2H, 2027-squad duels, opening dependency & milestones live in `packets/match_01.md`.",
        ],
        chart="charts/03_five_team_comparison.svg",
        x_thread=[
            "1/3 WPL 2027 opens Jan 14 in Vadodara with the only two champions in league history: defending champs RCB vs 2-time winners Mumbai Indians.",
            f"2/3 Phase contrast (2023–2026): MI ({mi['pp_diff']:+.2f} PP / {mi['mid_diff']:+.2f} Mid / {mi['death_diff']:+.2f} Death) vs RCB ({rcb['pp_diff']:+.2f} / {rcb['mid_diff']:+.2f} / {rcb['death_diff']:+.2f}).",
            "3/3 At Kotambi (17 WPL games), chasing has been a major edge — toss strategy and early-wicket survival could tilt Match 1 immediately. Data: Cricsheet (ODC-By 1.0).",
        ],
        ig_slides=["Slide 1: Opener — RCB vs MI (Jan 14)", "Slide 2: Champions Clash — Phase Diffs", "Slide 3: Key 2027-Squad Matchups", "Slide 4: Kotambi Toss Factor & Source"],
        yt_chapters=["0:00 Two Champions Open WPL 2027", "2:00 Phase-by-Phase Matchup", "4:00 Key Duels to Watch", "5:30 Kotambi Conditions"],
        limitations="Matchday playing XIs and pitch conditions are unconfirmed until toss on Jan 14, 2027.",
        evidence_ids=["packets/match_01.md"],
    ))

    # 11+ Additional Qualified Statistical Stories (Hypotheses + Top Matchups + All-Rounders + Recovery)
    for idx_b, b in enumerate(hyp_briefs, 1):
        pieces.append(_make_editorial_piece(
            piece_id=f"wpl27-stat-hyp-{idx_b:02d}",
            series=b["series"],
            category=b["research_category"],
            title=b["headline"],
            exec_summary=b["short_answer"],
            findings=[
                f"Research question: {b['research_question']}",
                f"Verdict: **{b['verdict']}** ({b['historical_context']}).",
                f"Comparison: {b['relevant_comparison']}.",
            ],
            chart="charts/02_wpl_champions.svg",
            x_thread=[b["potential_x_post"]],
            ig_slides=[s["copy"] for s in b["potential_instagram_carousel"]],
            yt_chapters=b["potential_youtube_analysis"]["chapters"],
            limitations=b["statistical_limitations"],
            evidence_ids=[str(m) for m in (b.get("source_match_ids") or [])[:10]] or ["WPL-2023..2026"],
        ))

    # Add top verified player matchup & all-rounder & recovery quick stories so library has 10+ extra stories
    for idx_m, m in enumerate(r5["matchups"][:4], 1):
        b_name = display_name(m["batter_id"], m["batter_raw"])
        bw_name = display_name(m["bowler_id"], m["bowler_raw"])
        sr = round(100.0 * m["runs"] / m["balls"], 1)
        pieces.append(_make_editorial_piece(
            piece_id=f"wpl27-stat-duel-{idx_m:02d}",
            series="Did You Know?",
            category="Player matchup",
            title=f"WPL Matchup Watch: {bw_name} vs. {b_name} ({m['dismissals']} Outs in {m['balls']} Balls)",
            exec_summary=f"Across {m['matches']} WPL meetings (2023–2026), {bw_name} has dismissed {b_name} {m['dismissals']} times in {m['balls']} legal balls for {m['runs']} runs (SR {sr}).",
            findings=[
                f"Balls: {m['balls']}, Runs: {m['runs']}, Dismissals: {m['dismissals']}, Strike Rate: {sr}.",
                "Minimum 24-ball WPL matchup qualification gate applied.",
            ],
            chart="charts/05_player_intelligence.svg",
            x_thread=[
                f"WPL Matchup Watch: {bw_name} has dismissed {b_name} {m['dismissals']} times in {m['balls']} WPL balls ({m['runs']} runs, SR {sr}) across {m['matches']} matches.\nData: Cricsheet (ODC-By 1.0)"
            ],
            ig_slides=[f"Slide 1: {bw_name} vs {b_name}", f"Slide 2: {m['dismissals']} Outs in {m['balls']} Balls (SR {sr})", "Slide 3: WPL 2027 Context & Cricsheet Credit"],
            yt_chapters=[f"0:00 {bw_name} vs {b_name}", "1:00 WPL Numbers", "2:00 2027 Tactical Outlook"],
            limitations="Small-sample head-to-head matchup (descriptive historical record only; confirm 2027 XIs).",
            evidence_ids=["datasets/matchups_h2h.csv"],
        ))

    for idx_a, a in enumerate(r5["allrounders"][:3], 1):
        name = display_name(a["player_id"], a["raw_name"])
        sr = _rate(a["runs"], a["balls"], 100.0, 1)
        econ = _rate(a["bowl_runs"], a["bowl_balls"], 6.0, 2)
        pieces.append(_make_editorial_piece(
            piece_id=f"wpl27-stat-ar-{idx_a:02d}",
            series="Behind the Numbers",
            category="All-round impact",
            title=f"Dual-Threat Engine: {name}'s WPL All-Round Record ({a['runs']} Runs & {a['wickets']} Wickets)",
            exec_summary=f"Across {a['matches']} WPL matches, {name} has paired {a['runs']} runs (SR {sr}) with {a['wickets']} wickets (Econ {econ}).",
            findings=[
                f"Batting: {a['runs']} runs off {a['balls']} balls (SR {sr}).",
                f"Bowling: {a['wickets']} wickets at economy {econ}.",
            ],
            chart="charts/05_player_intelligence.svg",
            x_thread=[
                f"Dual-threat WPL value: {name} enters 2027 with {a['runs']} runs (SR {sr}) and {a['wickets']} wickets (Econ {econ}) in {a['matches']} WPL matches.\nData: Cricsheet (ODC-By 1.0)"
            ],
            ig_slides=[f"Slide 1: {name} — All-Round Value", f"Slide 2: {a['runs']} Runs (SR {sr}) + {a['wickets']} Wkts (Econ {econ})", "Slide 3: Source Cricsheet ODC-By 1.0"],
            yt_chapters=[f"0:00 {name} WPL Profile", "1:30 Bat + Ball Value", "3:00 WPL 2027 Role"],
            limitations="Historical WPL 2023–2026 totals; role and batting order in 2027 depend on matchday XI.",
            evidence_ids=["datasets/player_intelligence_allrounders.csv"],
        ))

    # Add 4 verified macro contrast stories (recovery, powerplay dominance, death leak, Kotambi chase edge)
    best_rec = max(combined, key=lambda x: x["recovery_win_pct"] or 0)
    worst_rec = min(combined, key=lambda x: x["recovery_win_pct"] if x["recovery_win_pct"] is not None else 100)
    pieces.append(_make_editorial_piece(
        piece_id="wpl27-stat-recovery",
        series="Behind the Numbers",
        category="Early-wicket recovery",
        title=f"Surviving the Storm: {best_rec['team']} Win {best_rec['recovery_win_pct']:.1f}% After Losing 2+ Powerplay Wickets",
        exec_summary=f"When losing 2+ wickets in overs 1–6 (2023–2026), {best_rec['team']} won {best_rec['recovery_win_pct']:.1f}% ({best_rec['recovery_record']}, avg total {best_rec['recovery_avg_score']}) versus {worst_rec['team']}'s {worst_rec['recovery_win_pct']:.1f}% ({worst_rec['recovery_record']}).",
        findings=[
            f"{best_rec['team']}: {best_rec['recovery_win_pct']:.1f}% win rate ({best_rec['recovery_record']}) after 2+ PP wickets.",
            f"{worst_rec['team']}: {worst_rec['recovery_win_pct']:.1f}% win rate ({worst_rec['recovery_record']}) in the same position.",
        ],
        chart="charts/03_five_team_comparison.svg",
        x_thread=[
            f"Losing 2+ powerplay wickets doesn't hit every WPL team equally: {best_rec['team']} still won {best_rec['recovery_win_pct']:.1f}% ({best_rec['recovery_record']}), while {worst_rec['team']} won {worst_rec['recovery_win_pct']:.1f}% ({worst_rec['recovery_record']}).\nData: Cricsheet (ODC-By 1.0)"
        ],
        ig_slides=["Slide 1: Who Recovers Best From 2+ PP Wickets?", f"Slide 2: {best_rec['short']} {best_rec['recovery_win_pct']:.1f}% vs {worst_rec['short']} {worst_rec['recovery_win_pct']:.1f}%", "Slide 3: Source Cricsheet ODC-By 1.0"],
        yt_chapters=["0:00 Powerplay Collapses in WPL", "1:30 Team Recovery Rankings", "3:00 WPL 2027 Middle-Order Depth"],
        limitations="Historical 2023–2026 team samples; 2027 middle orders include auction additions.",
        evidence_ids=["datasets/team_comparison_combined.csv"],
    ))

    best_pp = max(combined, key=lambda x: x["pp_diff"] if x["pp_diff"] is not None else -99)
    pieces.append(_make_editorial_piece(
        piece_id="wpl27-stat-pp-edge",
        series="Did You Know?",
        category="Phase dominance",
        title=f"Powerplay Juggernaut: {best_pp['team']} Hold a {best_pp['pp_diff']:+.2f} Net RPO Edge in Overs 1–6",
        exec_summary=f"Across 2023–2026, {best_pp['team']} scored at {best_pp['pp_bat_rr']:.2f} RPO and conceded just {best_pp['pp_bowl_rr']:.2f} RPO in the powerplay ({best_pp['pp_diff']:+.2f} net RPO, avg opening stand {best_pp['avg_opening']}).",
        findings=[
            f"Powerplay batting: {best_pp['pp_bat_rr']:.2f} RPO; Powerplay bowling: {best_pp['pp_bowl_rr']:.2f} RPO.",
            f"Average opening stand: {best_pp['avg_opening']} runs across {best_pp['matches']} matches.",
        ],
        chart="charts/03_five_team_comparison.svg",
        x_thread=[
            f"No WPL side dominates overs 1–6 like {best_pp['team']}: {best_pp['pp_bat_rr']:.2f} batting RPO vs {best_pp['pp_bowl_rr']:.2f} bowling RPO ({best_pp['pp_diff']:+.2f} net RPO) and a {best_pp['avg_opening']} average opening stand.\nData: Cricsheet (ODC-By 1.0)"
        ],
        ig_slides=[f"Slide 1: {best_pp['team']} Powerplay Dominance", f"Slide 2: {best_pp['pp_diff']:+.2f} Net RPO & {best_pp['avg_opening']} Avg Open", "Slide 3: Source Cricsheet ODC-By 1.0"],
        yt_chapters=["0:00 Overs 1–6 Leaders", "1:30 Why Opening Stands Matter", "3:00 WPL 2027 Powerplay Watch"],
        limitations="Historical 2023–2026 franchise rates; 2027 opening pairs depend on matchday selection.",
        evidence_ids=["datasets/team_comparison_combined.csv"],
    ))

    worst_dth = min(combined, key=lambda x: x["death_diff"] if x["death_diff"] is not None else 99)
    pieces.append(_make_editorial_piece(
        piece_id="wpl27-stat-death-leak",
        series="Beyond the Scorecard",
        category="Death-over vulnerability",
        title=f"The Overs 16–20 Cost: {worst_dth['team']} Trail by {worst_dth['death_diff']:+.2f} Net RPO at the Death",
        exec_summary=f"Across 2023–2026, {worst_dth['team']} conceded {worst_dth['death_bowl_rr']:.2f} RPO in overs 16–20 while scoring {worst_dth['death_bat_rr']:.2f} RPO ({worst_dth['death_diff']:+.2f} net RPO).",
        findings=[
            f"Death bowling RPO: {worst_dth['death_bowl_rr']:.2f}; Death batting RPO: {worst_dth['death_bat_rr']:.2f}.",
            "Closing the death-over gap is the single highest-leverage improvement path for WPL 2027.",
        ],
        chart="charts/03_five_team_comparison.svg",
        x_thread=[
            f"Where WPL games swing late: {worst_dth['team']} have conceded {worst_dth['death_bowl_rr']:.2f} RPO in overs 16–20 while scoring {worst_dth['death_bat_rr']:.2f} ({worst_dth['death_diff']:+.2f} net RPO) across 2023–2026.\nData: Cricsheet (ODC-By 1.0)"
        ],
        ig_slides=["Slide 1: Death-Over Pressure in WPL", f"Slide 2: {worst_dth['short']} {worst_dth['death_diff']:+.2f} Net RPO in Overs 16–20", "Slide 3: Source Cricsheet ODC-By 1.0"],
        yt_chapters=["0:00 Overs 16–20 Leverage", "1:45 Team Death Differentials", "3:15 2027 Bowling Additions"],
        limitations="Includes all innings reaching overs 16–20; early chases shorten death overs.",
        evidence_ids=["datasets/team_comparison_combined.csv"],
    ))

    if kot:
        pieces.append(_make_editorial_piece(
            piece_id="wpl27-stat-kotambi-chase",
            series="Did You Know?",
            category="Venue chase trend",
            title=f"Kotambi Stadium's Chase Factor: {kot['chase_win_pct']}% Chasing Win Rate Ahead of Leg 1",
            exec_summary=f"Across {kot['matches']} WPL matches at Kotambi Stadium, Vadodara (host of Matches 1–11), chasing sides won {kot['chase_win_pct']}% while winning 1st-innings totals averaged {kot['avg_winning_1st']}.",
            findings=[
                f"Average 1st innings: {kot['avg_1st']} (median {kot['med_1st']}); average winning 1st innings: {kot['avg_winning_1st']}.",
                f"Chasing won {kot['chase_win_pct']}% across {kot['matches']} WPL matches.",
            ],
            chart="charts/06_venue_intelligence.svg",
            x_thread=[
                f"WPL 2027 Leg 1 (Matches 1–11) is at Kotambi Stadium, Vadodara. Across {kot['matches']} WPL games there, chasing teams won {kot['chase_win_pct']}% — defending sides needed {kot['avg_winning_1st']} on average to win.\nData: Cricsheet (ODC-By 1.0)"
            ],
            ig_slides=["Slide 1: Kotambi Stadium by the Numbers", f"Slide 2: {kot['chase_win_pct']}% Chase Win Rate (n={kot['matches']})", "Slide 3: Winning 1st Innings Avg & Source"],
            yt_chapters=["0:00 Leg 1 Venue Preview", "1:30 Kotambi Chasing Splits", "3:00 Target Benchmarks"],
            limitations=f"Sample of {kot['matches']} WPL matches (2025–2026); dew and pitch prep vary by night.",
            evidence_ids=["datasets/venue_intelligence.csv"],
        ))

    by_series = defaultdict(int)
    for p in pieces:
        by_series[p["series"]] += 1

    json_path = ed_dir / "content_library.json"
    json_path.write_text(
        json.dumps(
            {
                "brand": "CricByNumbers",
                "tagline": "Every ball tells a story.",
                "total_items": len(pieces),
                "series_counts": dict(by_series),
                "approval_policy": "Research drafts only. Explicit human owner approval required per platform before any scheduling or publication.",
                "items": pieces,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    md_lines = [
        "# CricByNumbers — WPL 2027 Pre-Tournament Editorial Content Library",
        "",
        f"- **Total Pieces:** `{len(pieces)}` (`Did You Know?`: `{by_series['Did You Know?']}`, `Behind the Numbers`: `{by_series['Behind the Numbers']}`, `Beyond the Scorecard`: `{by_series['Beyond the Scorecard']}`)",
        "- **Approval Policy:** Strictly research recommendations & drafts. **No automated approval, scheduling, or posting.**",
        "",
    ]
    for i, p in enumerate(pieces, 1):
        md_lines.extend([
            f"## {i}. [{p['series']}] {p['title']}",
            f"- **Category:** {p['category']} · **Chart:** `{p['chart']}`",
            f"- **Executive Summary:** {p['executive_summary']}",
            "- **Key Findings:**",
            *[f"  - {f}" for f in p["key_findings"]],
            "- **X Thread Draft:**",
            *[f"  > {t}" for t in p["x_thread"]],
            "- **Instagram Carousel Outline:** " + " | ".join(p["instagram_carousel"]),
            "- **YouTube Narrative Outline:** " + " → ".join(p["youtube_outline"]),
            f"- **Limitations & Evidence:** {p['methodology_and_limitations']} (`{', '.join(p['evidence_ids'][:6])}`)",
            "",
        ])
    md_path = ed_dir / "content_library.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    return {
        "total_items": len(pieces),
        "series_counts": dict(by_series),
        "markdown": str(md_path),
        "json": str(json_path),
    }


# ---------------------------------------------------------------------------
# PHASE 7 — IN-SEASON & POST-TOURNAMENT MILESTONE WORKFLOWS
# ---------------------------------------------------------------------------
MILESTONE_SPECS = {
    "mid_tournament": (10, "Mid-Tournament Strategic Review (After Match 10)"),
    "league_stage": (20, "Complete League-Stage Review (After Match 20)"),
    "playoff_preview": (20, "Playoff & Final Preview (Eliminator & Final)"),
    "season_review": (22, "Complete WPL 2027 Season Review (After Final)"),
    "championship_analysis": (22, "WPL 2027 Championship Analysis (After Final)"),
    "preseason_vs_observed": (22, "Preseason Expectations vs. Observed WPL 2027 Performance"),
}


def generate_milestone_report(
    mart_db: sqlite3.Connection,
    registry: dict,
    milestone: str,
    milestones_dir: Path,
) -> dict:
    """Generate an in-season or post-tournament milestone report ONLY if real 2027 matches exist."""
    milestones_dir.mkdir(parents=True, exist_ok=True)
    needed, title = MILESTONE_SPECS[milestone]
    recorded = mart_db.execute(
        "SELECT COUNT(*) FROM mart_matches WHERE competition=? AND season='2026/27'",
        (WPL,),
    ).fetchone()[0]
    out_path = milestones_dir / f"{milestone}.md"
    if recorded < needed:
        out_path.write_text(
            "\n".join([
                f"# {title} — Awaiting Verified WPL 2027 Matches",
                "",
                f"- **Status:** `awaiting_data` (`{recorded}` of `{needed}` required verified 2027 matches recorded in `wpl.sqlite`).",
                "- **Guardrail:** Future match results are **never fabricated**.",
                "- **Command to run once matches complete & Cricsheet refreshes:**",
                f"  ```powershell\n  .\\.venv\\Scripts\\python.exe -m cricsheet_lakehouse.wpl_research --milestone {milestone}\n  ```",
                "",
            ]),
            encoding="utf-8",
        )
        return {"milestone": milestone, "status": "awaiting_data", "recorded_2027": recorded, "required": needed, "file": str(out_path)}

    # Live computation once required 2027 matches are recorded
    rows_27 = [
        dict(r) for r in mart_db.execute(
            """SELECT team, league_table_rank, league_matches, league_wins, league_losses,
                      league_nrr, bat_rr_league, bowl_rr_league, playoff_qualified, finalist, champion
               FROM gold_team_season_performance
               WHERE competition=? AND season='2026/27' ORDER BY league_table_rank""",
            (WPL,),
        )
    ]
    out_path.write_text(
        "\n".join([
            f"# {title} — Verified WPL 2027 Report",
            "",
            f"- **Verified 2027 Matches Included:** `{recorded}` (strictly verified Cricsheet delivery records).",
            "",
            _md_table(
                ["Rank", "Team", "P", "W", "L", "NRR", "Bat RR", "Bowl Econ", "Stage"],
                [[r["league_table_rank"], r["team"], r["league_matches"], r["league_wins"], r["league_losses"],
                  f"{r['league_nrr']:+.3f}" if r["league_nrr"] is not None else "—",
                  _r(r["bat_rr_league"]), _r(r["bowl_rr_league"]),
                  "Champion" if r["champion"] else "Runner-Up" if r["finalist"] else "Playoff" if r["playoff_qualified"] else "Eliminated"]
                 for r in rows_27],
            ),
            "_Source: Cricsheet (ODC-By 1.0)._",
            "",
        ]),
        encoding="utf-8",
    )
    return {"milestone": milestone, "status": "generated", "recorded_2027": recorded, "required": needed, "file": str(out_path)}


def write_milestone_templates(mart_db: sqlite3.Connection, registry: dict, milestones_dir: Path) -> list[dict]:
    return [generate_milestone_report(mart_db, registry, m, milestones_dir) for m in MILESTONE_SPECS]


# ---------------------------------------------------------------------------
# ACCESSIBLE LOCAL HTML INDEX (data/wpl-2027/index.html)
# ---------------------------------------------------------------------------
def render_wpl_index(
    out_dir: Path,
    registry: dict,
    p0: dict,
    r1: dict,
    r2: dict,
    r3: dict,
    r4: dict,
    r5: dict,
    r6: dict,
    packets: list[dict],
    editorial: dict,
    desk_info: dict | None,
) -> Path:
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %z")
    packet_links = "".join(
        f'<li><a href="packets/match_{p["match_no"]:02d}.md">Match {p["match_no"]:02d}</a> · {escape(p["date"])} · '
        f'{escape(" vs ".join(p["teams"]) if p["teams"] else p["stage"] + " (Template)")} · {escape(p["venue"].split(",")[0])}</li>'
        for p in packets
    )
    profile_links = "".join(
        f'<li><a href="reports/04_franchise_profiles/{TEAM_SLUGS[t]}.md">{escape(t)}</a></li>'
        for t in sorted(TEAM_SLUGS)
    )
    charts_html = "".join(
        f'<figure><img src="charts/{Path(c).name}" alt="{escape(Path(c).stem)}"><figcaption>{escape(Path(c).stem.replace("_", " ").title())}</figcaption></figure>'
        for c in (r1["chart"], r2["chart"], r3["chart"], r5["chart"], r6["chart"])
    )
    desk_link = '<a href="../tournaments/index.html">Live Tournament Desk</a>' if desk_info else ""
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CricByNumbers · WPL 2027 Research Hub</title>
<style>
body{{margin:0;background:#f7f4ee;color:#1b1b1b;font:15px/1.55 Georgia,serif}}
header{{background:#141414;color:#f7f4ee;padding:24px 5%;border-bottom:4px solid #b93824}}
header h1{{margin:0;font-size:26px}}header p{{margin:6px 0 0;color:#d6d0c4;font:13px/1.4 system-ui,sans-serif}}
main{{max-width:1120px;margin:24px auto;padding:0 5% 48px;font-family:system-ui,sans-serif}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px;margin:18px 0}}
.card{{background:#fff;border:1px solid #dfd8cc;border-radius:8px;padding:16px 18px}}
.card h2{{margin:0 0 10px;font:700 17px/1.3 Georgia,serif;color:#b93824}}
ul{{margin:0;padding-left:18px}}li{{margin:5px 0}}a{{color:#1f5a5c;text-decoration:none;font-weight:600}}a:hover{{text-decoration:underline}}
.charts{{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:16px;margin-top:14px}}
figure{{margin:0;background:#fff;border:1px solid #dfd8cc;border-radius:8px;padding:12px}}
figure img{{width:100%;height:auto;display:block}}figcaption{{font-size:12px;color:#555;margin-top:6px}}
.pill{{display:inline-block;background:#eee6d8;padding:3px 9px;border-radius:99px;font-size:12px;margin-right:6px}}
</style></head><body>
<header>
  <h1>CricByNumbers · WPL 2027 Research &amp; Coverage Hub</h1>
  <p>Every ball tells a story. · Jan 14 – Feb 7, 2027 · 22 Matches · Kotambi (Vadodara) &amp; Wankhede (Mumbai) · Built {escape(stamp)}</p>
</header>
<main>
  <p>
    <span class="pill">88/88 Historical Matches Verified</span>
    <span class="pill">6 Strategic Reports + 5 Team Profiles</span>
    <span class="pill">22 Match Research Packets</span>
    <span class="pill">{editorial['total_items']} Editorial Briefs (Human Approval Only)</span>
    {desk_link} &middot; <a href="../strategic/dashboard.html">Strategic Explorer</a>
  </p>
  <div class="grid">
    <section class="card">
      <h2>Historical Reports (Phases 1 &amp; 3)</h2>
      <ul>
        <li><a href="reports/00_data_readiness.md">00 · Data Readiness &amp; Reconciliation</a></li>
        <li><a href="reports/01_wpl_evolution_2023_2026.md">01 · Evolution of WPL (2023–2026)</a></li>
        <li><a href="reports/02_what_makes_a_wpl_champion.md">02 · What Makes a WPL Champion?</a></li>
        <li><a href="reports/03_five_team_comparison.md">03 · Complete Five-Team Comparison</a></li>
        <li><a href="reports/05_player_intelligence.md">05 · Player Intelligence &amp; Matchups</a></li>
        <li><a href="reports/06_venue_intelligence.md">06 · Venue Intelligence (Kotambi &amp; Wankhede)</a></li>
      </ul>
    </section>
    <section class="card">
      <h2>Five Franchise Profiles (Report 4)</h2>
      <ul>{profile_links}</ul>
      <h2 style="margin-top:16px">Editorial &amp; In-Season Workflows</h2>
      <ul>
        <li><a href="editorial/content_library.md">Pre-Tournament Editorial Library ({editorial['total_items']} pieces)</a></li>
        <li><a href="editorial/content_library.json">Editorial Library JSON</a></li>
        <li><a href="milestones/mid_tournament.md">In-Season &amp; Post-Tournament Templates (Phase 7)</a></li>
        <li><a href="datasets/team_comparison_combined.csv">Datasets Folder (CSV &amp; JSON)</a></li>
      </ul>
    </section>
  </div>
  <section class="card">
    <h2>All 22 WPL 2027 Match Research Packets (Phase 4)</h2>
    <ul style="columns:2;column-gap:28px">{packet_links}</ul>
  </section>
  <h2 style="font-family:Georgia,serif;margin-top:24px">Original Analytical Charts</h2>
  <div class="charts">{charts_html}</div>
  <p style="font-size:12px;color:#666;margin-top:24px">Source: Cricsheet (ODC-By 1.0) &amp; Official WPL 2027 Schedule/Squad Registry. Research recommendations only — no automated approval, scheduling, or posting.</p>
</main></body></html>"""
    idx_path = out_dir / "index.html"
    idx_path.write_text(html, encoding="utf-8")
    return idx_path
