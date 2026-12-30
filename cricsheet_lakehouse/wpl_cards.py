"""Export verified WPL 2027 pre-tournament research into CricByNumbers A2.2 card decks.

Read-only against data/wpl-2027/wpl.sqlite, data/wpl-2027/datasets/, and
data/wpl-2027/registry.json. Writes local pending draft folders under data/social/
(story.json, 01..0N.png, x-01..x-0N.txt, instagram.txt, .a2-images).
Never records owner approvals, schedules, or publishes posts.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from . import brand
from . import wpl_research as wr
from .series import export as render_series, validate_slides
from .social import CREDIT
from .timing import india_today

X_CREDIT = "\nData: Cricsheet (ODC-By 1.0) https://cricsheet.org/"

DECK_SLUGS = (
    "intro",
    "evolution",
    "venues",
    "opener_rcb_mi",
    "champions",
    "profile_rcb",
    "profile_mi",
    "profile_dc",
    "profile_gg",
    "profile_upw",
)

BATCH_2_SLUGS = (
    "champions",
    "profile_rcb",
    "profile_mi",
    "profile_dc",
    "profile_gg",
    "profile_upw",
)


def _x_posts(texts: list[str]) -> list[str]:
    total = len(texts)
    out = []
    for idx, body in enumerate(texts, 1):
        suffix = f"{X_CREDIT}\n\n{idx}/{total}" if idx == total else f"\n\n{idx}/{total}"
        post = body.strip() + suffix
        if len(post) > 280:
            raise ValueError(f"X post {idx}/{total} exceeds 280 chars ({len(post)}): {post}")
        out.append(post)
    return out


def _ig_caption(texts: list[str], footer_scope: str) -> str:
    body = "\n\n".join(t.strip() for t in texts)
    return f"{body}\n\n{footer_scope}\n\n{CREDIT}\n#WPL2027 #CricketStats"


def _load_wpl_context(root: Path) -> dict:
    wpl_dir = root / "wpl-2027"
    mart_path = wpl_dir / "wpl.sqlite"
    reg_path = wpl_dir / "registry.json"
    if not mart_path.is_file():
        raise ValueError(f"Missing WPL mart at {mart_path}. Run wpl_research first.")
    if not reg_path.is_file():
        raise ValueError(f"Missing WPL 2027 registry at {reg_path}.")

    ds_dir = wpl_dir / "datasets"
    season_rows = json.loads((ds_dir / "season_evolution.json").read_text(encoding="utf-8"))
    combined = json.loads((ds_dir / "team_comparison_combined.json").read_text(encoding="utf-8"))
    by_season = json.loads((ds_dir / "team_comparison_by_season.json").read_text(encoding="utf-8"))
    champ_profiles = json.loads((ds_dir / "championship_profiles.json").read_text(encoding="utf-8"))
    venues = json.loads((ds_dir / "venue_intelligence.json").read_text(encoding="utf-8"))
    reg = json.loads(reg_path.read_text(encoding="utf-8"))

    with closing(sqlite3.connect(mart_path.resolve().as_uri() + "?mode=ro", uri=True)) as mart:
        mart.row_factory = sqlite3.Row
        summary_row = mart.execute(
            """SELECT COUNT(DISTINCT match_id) AS matches,
                      MIN(date) AS first_date,
                      MAX(date) AS last_date
               FROM gold_team_match_outcome
               WHERE competition = ?""",
            (wr.WPL,),
        ).fetchone()
        h2h_rows = mart.execute(
            """SELECT match_id, date, season, team, opponent, won
               FROM gold_team_match_outcome
               WHERE competition = ?
                 AND team = 'Mumbai Indians'
                 AND opponent = 'Royal Challengers Bengaluru'
               ORDER BY date""",
            (wr.WPL,),
        ).fetchall()
        finals_rows = mart.execute(
            """SELECT season,
                      MAX(CASE WHEN champion = 1 THEN team END) AS champion,
                      MAX(CASE WHEN finalist = 1 AND champion = 0 THEN team END) AS runner_up
               FROM gold_team_season_performance
               WHERE competition = ?
               GROUP BY season
               ORDER BY season""",
            (wr.WPL,),
        ).fetchall()
        perry_runs = mart.execute(
            """SELECT SUM(bat_runs) AS runs
               FROM gold_player_match_phase
               WHERE competition = ? AND player = 'EA Perry'""",
            (wr.WPL,),
        ).fetchone()["runs"]
        matthews_wkts = mart.execute(
            """SELECT SUM(bowl_wickets) AS wickets
               FROM gold_player_match_phase
               WHERE competition = ? AND player = 'HK Matthews'""",
            (wr.WPL,),
        ).fetchone()["wickets"]

    short_map = {r["team"]: r["short"] for r in combined}
    finals = [
        {
            "year": wr._syr(r["season"]),
            "winner": short_map.get(r["champion"], r["champion"]),
            "runner": short_map.get(r["runner_up"], r["runner_up"]),
        }
        for r in finals_rows
    ]

    return {
        "registry": reg,
        "seasons": season_rows,
        "teams": {r["team"]: r for r in combined},
        "by_season": by_season,
        "champ_profiles": {r["group"]: r for r in champ_profiles},
        "venues": {v["venue"]: v for v in venues},
        "finals": finals,
        "matches": int(summary_row["matches"]),
        "first_date": summary_row["first_date"],
        "last_date": summary_row["last_date"],
        "h2h_rcb_mi": [dict(r) for r in h2h_rows],
        "perry_runs": int(perry_runs or 0),
        "matthews_wkts": int(matthews_wkts or 0),
    }


def _build_intro(ctx: dict, as_of: str) -> dict:
    n_matches = ctx["matches"]
    n_fixtures = len(ctx["registry"].get("fixtures", []))
    kotambi = ctx["venues"]["Kotambi Stadium, Vadodara"]
    kotambi_games = int(kotambi["matches"])
    dc = ctx["teams"]["Delhi Capitals"]

    t1 = (
        "Two teams own all four WPL titles (2023–2026): MI, RCB, MI, RCB. "
        f"Delhi Capitals have reached all {dc['finals']} Finals — and won none. "
        "WPL 2027 starts Jan 14 with a two-venue twist."
    )
    t2 = (
        f"The 22-match season splits 11–11: Vadodara first (Jan 14–24, {kotambi_games} WPL games on file), "
        "then Wankhede Stadium from Jan 26 — a brand-new WPL ground hosting both playoffs."
    )
    t3 = (
        "Defending champions RCB and two-time winners Mumbai Indians open Season 5 on Jan 14 "
        "(19:30 IST). Eliminator: Feb 5. Final: Feb 7. Lineups confirmed at the toss."
    )
    posts = _x_posts([t1, t2, t3])
    slides = [
        {
            "title": "Two champions. One bridesmaid.",
            "value": "",
            "unit": "",
            "title_strip": {
                "seasons": ctx["finals"],
                "callout": f"Delhi Capitals: {dc['finals']} Finals in 4 seasons, 0 titles",
            },
            "detail": (
                f"Across {n_matches} WPL matches (2023–2026), Mumbai Indians and RCB have split every trophy. "
                "Season 5 begins Jan 14."
            ),
            "period": "2023–2026",
            "scope_label": "Women's Premier League",
            "text": t1,
            "page": 1,
        },
        {
            "title": "The two-venue twist",
            "value": f"{kotambi_games} vs 0",
            "unit": "prior WPL games: Vadodara vs Wankhede",
            "split_bar": {
                "left_label": "11 · Vadodara (Jan 14–24)",
                "left_val": 11,
                "right_label": "11 · Wankhede + Playoffs",
                "right_val": 11,
            },
            "detail": (
                "Leg 1 plays on familiar Kotambi turf. From Jan 26, Wankhede makes its WPL debut "
                "and decides both the Eliminator and Final."
            ),
            "period": "Jan 14 – Feb 7, 2027",
            "scope_label": "WPL 2027 Schedule",
            "text": t2,
            "page": 2,
        },
        {
            "title": "Champions open Season 5",
            "value": f"{n_fixtures} matches",
            "unit": "Jan 14 – Feb 7 · all 19:30 IST",
            "detail": (
                "RCB vs Mumbai Indians opens the season in Vadodara. "
                "20 league games, Eliminator (Feb 5), and Final (Feb 7). Playing XIs confirmed at the toss."
            ),
            "period": "WPL 2027 Preview",
            "scope_label": "Women's Premier League",
            "text": t3,
            "page": 3,
        },
    ]
    return {
        "name": "Two Champions, Four DC Finals, and a Two-Venue Twist",
        "competition": "WPL 2027 · Preview",
        "date": ctx["last_date"],
        "slides": slides,
        "posts": posts,
        "instagram": _ig_caption(
            [t1, t2, t3],
            f"WPL 2023–2026 ({n_matches} matches, {ctx['first_date']} to {ctx['last_date']}) · Official WPL 2027 schedule.",
        ),
        "selection": {
            "automatic": False,
            "format": "thread",
            "reason": "Tension-led WPL 2027 intro with 4-season title strip and 11-11 two-venue schedule split.",
        },
        "wpl_draft": {
            "deck_id": "intro",
            "as_of": as_of,
            "matches": n_matches,
            "first_date": ctx["first_date"],
            "last_date": ctx["last_date"],
        },
        "evidence": [
            {
                "story": {"id": "wpl2027-v2-intro", "deck": "intro", "matches": n_matches},
                "date_range": f"{ctx['first_date']} to {ctx['last_date']}",
                "matches": n_matches,
            }
        ],
    }


def _build_evolution(ctx: dict, as_of: str) -> dict:
    seasons = ctx["seasons"]
    s23, s24, s25, s26 = seasons[0], seasons[1], seasons[2], seasons[-1]
    n_matches = ctx["matches"]
    first_jump = round(s26["avg_first_inn"] - s23["avg_first_inn"], 1)
    dot_drop = round(s23["dot_pct"] - s26["dot_pct"], 1)

    t1 = (
        f"WPL 1st-innings totals jumped +{first_jump:.1f} runs in four seasons "
        f"({s23['avg_first_inn']:.1f} to {s26['avg_first_inn']:.1f}). "
        f"Run rate by year: {s23['overall_rpo']:.2f} (2023) → {s24['overall_rpo']:.2f} (2024) → "
        f"{s25['overall_rpo']:.2f} (2025) → {s26['overall_rpo']:.2f} (2026)."
    )
    t2 = (
        f"How it happened: death overs (16–20) crossed 10 RPO — "
        f"{s23['death_rpo']:.2f} (2023) → {s24['death_rpo']:.2f} (2024) → "
        f"{s25['death_rpo']:.2f} (2025) → {s26['death_rpo']:.2f} (2026) — "
        f"while dot balls fell {dot_drop:.1f} points ({s23['dot_pct']:.1f}% to {s26['dot_pct']:.1f}%)."
    )
    t3 = (
        f"The 2027 twist: chasing win rate swings sharply by host city — "
        f"{s23['chase_win_pct']:.1f}% (2023) → {s24['chase_win_pct']:.1f}% (2024) → "
        f"{s25['chase_win_pct']:.1f}% (2025) → {s26['chase_win_pct']:.1f}% (2026). "
        "And WPL 2027's playoffs hit a brand-new venue."
    )
    posts = _x_posts([t1, t2, t3])
    slides = [
        {
            "title": f"1st-innings totals jumped +{first_jump:.1f} runs",
            "value": f"{s26['overall_rpo']:.2f} RPO",
            "unit": f"2026 high · avg 1st inn {s23['avg_first_inn']:.1f} → {s26['avg_first_inn']:.1f}",
            "sparkline": {
                "unit": "Overall scoring rate (RPO) by season",
                "fmt": "{:.2f}",
                "points": [{"label": s["year"], "value": s["overall_rpo"]} for s in seasons],
            },
            "detail": (
                f"After a 2024 dip ({s24['overall_rpo']:.2f}), scoring surged two straight seasons "
                f"across {n_matches} WPL matches."
            ),
            "period": "2023–2026",
            "scope_label": "Women's Premier League",
            "text": t1,
            "page": 1,
        },
        {
            "title": "Death overs crossed 10 RPO",
            "value": f"{s26['death_rpo']:.2f} RPO",
            "unit": f"overs 16–20 in 2026 · dots down {dot_drop:.1f} pts",
            "sparkline": {
                "unit": "Death-over scoring rate (overs 16–20) by season",
                "fmt": "{:.2f}",
                "points": [{"label": s["year"], "value": s["death_rpo"]} for s in seasons],
            },
            "detail": (
                f"Dot-ball rate fell from {s23['dot_pct']:.1f}% (2023) to {s26['dot_pct']:.1f}% (2026) "
                "as finishers accelerated late."
            ),
            "period": "2023–2026",
            "scope_label": "Women's Premier League",
            "text": t2,
            "page": 2,
        },
        {
            "title": "Host venues flip the chase edge",
            "value": f"{s26['chase_win_pct']:.1f}%",
            "unit": "chasing win rate in 2026 · volatile every year",
            "sparkline": {
                "unit": "Chasing win % by season",
                "fmt": "{:.1f}%",
                "points": [{"label": s["year"], "value": s["chase_win_pct"]} for s in seasons],
            },
            "detail": (
                "Host grounds rotated each season. In 2027, the playoffs move to Wankhede — "
                "a venue with zero WPL history."
            ),
            "period": "2023–2026",
            "scope_label": "Women's Premier League",
            "text": t3,
            "page": 3,
        },
    ]
    return {
        "name": f"WPL 1st-Innings Totals Jumped {first_jump:.1f} Runs in Four Seasons",
        "competition": "WPL · Behind the Numbers",
        "date": ctx["last_date"],
        "slides": slides,
        "posts": posts,
        "instagram": _ig_caption(
            [t1, t2, t3],
            f"WPL 2023–2026 ({n_matches} matches, {ctx['first_date']} to {ctx['last_date']}).",
        ),
        "selection": {
            "automatic": False,
            "format": "thread",
            "reason": "Year-by-year 4-season WPL scoring, death-over, and chase-rate curves with 2026 red accent.",
        },
        "wpl_draft": {
            "deck_id": "evolution",
            "as_of": as_of,
            "matches": n_matches,
            "first_date": ctx["first_date"],
            "last_date": ctx["last_date"],
        },
        "evidence": [
            {
                "story": {"id": "wpl2027-v2-evolution", "deck": "evolution", "matches": n_matches},
                "date_range": f"{ctx['first_date']} to {ctx['last_date']}",
                "matches": n_matches,
            }
        ],
    }


def _build_venues(ctx: dict, as_of: str) -> dict:
    kotambi = ctx["venues"]["Kotambi Stadium, Vadodara"]
    brabourne = ctx["venues"].get("Brabourne Stadium, Mumbai", {})
    dyp = ctx["venues"].get("Dr DY Patil Sports Academy, Navi Mumbai", {})
    n_matches = ctx["matches"]

    t1 = (
        f"WPL 2027 is a tale of two grounds: Kotambi Stadium in Vadodara ({kotambi['matches']} WPL matches, "
        f"{kotambi['chase_win_pct']:.1f}% chasing win rate) vs Wankhede Stadium in Mumbai — "
        "0 WPL matches on file."
    )
    t2 = (
        f"In Vadodara (Jan 14–24), chasing teams have won {kotambi['chase_win_pct']:.1f}% of WPL games. "
        f"Average 1st innings is {kotambi['avg_1st']:.1f}, but sides batting first needed "
        f"{kotambi['avg_winning_1st']:.1f} on average to defend."
    )
    t3 = (
        f"Earlier Mumbai WPL games (2023–2026) were at Brabourne ({brabourne.get('matches', 0)}) "
        f"and DY Patil ({dyp.get('matches', 0)}), so Wankhede starts with a clean slate on Jan 26 — "
        "and hosts both playoffs."
    )
    posts = _x_posts([t1, t2, t3])
    slides = [
        {
            "title": "Known turf vs. clean slate",
            "value": "",
            "unit": "",
            "versus_split": {
                "left": {
                    "name": "Kotambi",
                    "sub": "Vadodara · Leg 1",
                    "hero": f"{kotambi['matches']}",
                    "unit": "WPL matches",
                    "stats": [
                        ["Chase win %", f"{kotambi['chase_win_pct']:.1f}%"],
                        ["Avg 1st inn", f"{kotambi['avg_1st']:.1f}"],
                        ["Winning 1st", f"{kotambi['avg_winning_1st']:.1f}"],
                    ],
                },
                "right": {
                    "name": "Wankhede",
                    "sub": "Mumbai · Leg 2 & Playoffs",
                    "hero": "0",
                    "unit": "WPL matches",
                    "stats": [
                        ["Debut", "Jan 26"],
                        ["Eliminator", "Feb 5"],
                        ["Final", "Feb 7"],
                    ],
                },
            },
            "detail": (
                "Half the season is played on a ground with 17 WPL matches of history; "
                "the title will be decided on a brand-new WPL venue."
            ),
            "period": "WPL 2023–2026",
            "scope_label": "Vadodara vs Mumbai",
            "text": t1,
            "page": 1,
        },
        {
            "title": "Why Vadodara favours the chase",
            "value": f"{kotambi['chase_win_pct']:.1f}%",
            "unit": f"chasing win rate across {kotambi['matches']} WPL games",
            "detail": (
                f"Average 1st innings at Kotambi is {kotambi['avg_1st']:.1f} (overall RPO {kotambi['overall_rpo']:.2f}), "
                f"but defending sides averaged {kotambi['avg_winning_1st']:.1f} to win."
            ),
            "period": "WPL 2025–2026",
            "scope_label": "Kotambi Stadium, Vadodara",
            "text": t2,
            "page": 2,
        },
        {
            "title": "Playoffs on a blank canvas",
            "value": "11 + 11",
            "unit": "Vadodara (Leg 1) · Wankhede (Leg 2 & Playoffs)",
            "split_bar": {
                "left_label": "11 · Kotambi (Known)",
                "left_val": 11,
                "right_label": "11 · Wankhede (Debut)",
                "right_val": 11,
            },
            "detail": (
                f"Previous Mumbai WPL games were at Brabourne ({brabourne.get('matches', 0)}) and "
                f"DY Patil ({dyp.get('matches', 0)}), so Wankhede starts with a clean slate."
            ),
            "period": "WPL 2027 Schedule",
            "scope_label": "Wankhede Stadium, Mumbai",
            "text": t3,
            "page": 3,
        },
    ]
    return {
        "name": "Known Turf vs. Clean Slate: WPL 2027's Venue Split",
        "competition": "WPL 2027 · Venues",
        "date": ctx["last_date"],
        "slides": slides,
        "posts": posts,
        "instagram": _ig_caption(
            [t1, t2, t3],
            f"WPL 2023–2026 ({n_matches} matches, {ctx['first_date']} to {ctx['last_date']}) · Official WPL 2027 schedule.",
        ),
        "selection": {
            "automatic": False,
            "format": "thread",
            "reason": "Split-screen contrast between Kotambi Stadium (17 WPL games) and Wankhede Stadium (0 WPL games).",
        },
        "wpl_draft": {
            "deck_id": "venues",
            "as_of": as_of,
            "matches": n_matches,
            "first_date": ctx["first_date"],
            "last_date": ctx["last_date"],
        },
        "evidence": [
            {
                "story": {"id": "wpl2027-v2-venues", "deck": "venues", "matches": n_matches},
                "date_range": f"{ctx['first_date']} to {ctx['last_date']}",
                "matches": n_matches,
            }
        ],
    }


def _build_opener_rcb_mi(ctx: dict, as_of: str) -> dict:
    rcb = ctx["teams"]["Royal Challengers Bengaluru"]
    mi = ctx["teams"]["Mumbai Indians"]
    kotambi = ctx["venues"]["Kotambi Stadium, Vadodara"]
    h2h = ctx["h2h_rcb_mi"]
    mi_wins = sum(1 for m in h2h if m["won"] == 1)
    rcb_wins = sum(1 for m in h2h if m["won"] == 0)
    perry_left = max(0, 1000 - ctx["perry_runs"])
    matthews_left = max(0, 50 - ctx["matthews_wkts"])
    n_matches = ctx["matches"]

    t1 = (
        f"The only two champions in WPL history open Season 5 on Jan 14 in Vadodara: "
        f"defending champs RCB vs two-time winners Mumbai Indians. MI lead head-to-head {mi_wins}–{rcb_wins}."
    )
    t2 = (
        f"The phase clash (2023–2026): Mumbai squeeze teams in the middle ({mi['mid_diff']:+.2f} net RPO) "
        f"and death ({mi['death_diff']:+.2f}). RCB bring the league's fastest batting ({rcb['bat_rr']:.2f} RPO) "
        f"and a {rcb['death_diff']:+.2f} death edge."
    )
    t3 = (
        f"Two milestones within reach on opening night: Ellyse Perry needs {perry_left} runs for 1,000 WPL runs "
        f"({ctx['perry_runs']}, plus 6/15 vs MI); Hayley Matthews needs {matthews_left} wickets for 50 ({ctx['matthews_wkts']})."
    )
    t4 = (
        f"Kotambi toss factor: chasing won {kotambi['chase_win_pct']:.1f}% across {kotambi['matches']} WPL games. "
        "Their last Vadodara clash (Jan 2026) saw Nat Sciver-Brunt hit 100 (57) and Richa Ghosh 90 (50). Lineups at toss."
    )
    posts = _x_posts([t1, t2, t3, t4])
    slides = [
        {
            "title": "Champions open WPL",
            "value": f"MI {mi_wins}–{rcb_wins} RCB",
            "unit": "head-to-head · 2 titles each · Jan 14",
            "detail": (
                f"The league's only two champions meet in Match 1 at Kotambi Stadium. "
                f"Overall WPL win rate: MI {mi['win_pct']:.1f}% vs RCB {rcb['win_pct']:.1f}%."
            ),
            "period": "WPL 2023–2026",
            "scope_label": "RCB vs Mumbai Indians",
            "text": t1,
            "page": 1,
        },
        {
            "title": "Where each side wins phases",
            "value": "",
            "unit": "",
            "diverging_phases": {
                "left_name": "MI (Net RPO)",
                "right_name": "RCB (Net RPO)",
                "phases": [
                    {"label": "Powerplay", "left": mi["pp_diff"], "right": rcb["pp_diff"]},
                    {"label": "Middle", "left": mi["mid_diff"], "right": rcb["mid_diff"]},
                    {"label": "Death", "left": mi["death_diff"], "right": rcb["death_diff"]},
                ],
            },
            "detail": (
                f"Mumbai dominate middle ({mi['mid_diff']:+.2f}) and death ({mi['death_diff']:+.2f}) overs. "
                f"RCB lead overall batting pace ({rcb['bat_rr']:.2f} RPO) and hit back at the death."
            ),
            "period": "2023–2026",
            "scope_label": "RCB vs Mumbai Indians",
            "text": t2,
            "page": 2,
        },
        {
            "title": "Milestones in reach",
            "value": f"{perry_left} runs · {matthews_left} wkts",
            "unit": f"Ellyse Perry ({ctx['perry_runs']}) · Hayley Matthews ({ctx['matthews_wkts']})",
            "detail": (
                f"Perry sits {perry_left} short of 1,000 WPL runs — and already owns 6/15 against Mumbai. "
                f"Matthews is {matthews_left} wickets shy of 50 in WPL."
            ),
            "period": "WPL 2023–2026",
            "scope_label": "RCB vs Mumbai Indians",
            "text": t3,
            "page": 3,
        },
        {
            "title": "Kotambi toss factor",
            "value": f"{kotambi['chase_win_pct']:.1f}% chased",
            "unit": f"{kotambi['matches']} WPL games · avg 1st inn {kotambi['avg_1st']:.1f}",
            "detail": (
                "Last Vadodara meeting (Jan 26, 2026): Nat Sciver\u2011Brunt 100 (57) and Richa Ghosh 90 (50). "
                "Playing XIs confirmed at the toss on Jan 14."
            ),
            "period": "Jan 14, 2027 · 19:30 IST",
            "scope_label": "Kotambi Stadium, Vadodara",
            "text": t4,
            "page": 4,
        },
    ]
    return {
        "name": "Match 1 Preview: MI vs. RCB Phase Clash in Vadodara",
        "competition": "WPL 2027 · Match 1",
        "date": ctx["last_date"],
        "slides": slides,
        "posts": posts,
        "instagram": _ig_caption(
            [t1, t2, t3, t4],
            f"Kotambi Stadium, Vadodara · WPL 2023–2026 ({n_matches} matches, {ctx['first_date']} to {ctx['last_date']}).",
        ),
        "selection": {
            "automatic": False,
            "format": "thread",
            "reason": "Match 1 tactical preview featuring 3-phase diverging bar chart, MI 5-4 RCB H2H, milestones, and Kotambi toss edge.",
        },
        "wpl_draft": {
            "deck_id": "opener_rcb_mi",
            "as_of": as_of,
            "matches": n_matches,
            "first_date": ctx["first_date"],
            "last_date": ctx["last_date"],
        },
        "evidence": [
            {
                "story": {"id": "wpl2027-v2-opener-rcb-mi", "deck": "opener_rcb_mi", "matches": n_matches},
                "date_range": f"{ctx['first_date']} to {ctx['last_date']}",
                "matches": n_matches,
            }
        ],
    }


def _build_champions(ctx: dict, as_of: str) -> dict:
    n_matches = ctx["matches"]
    champ = ctx["champ_profiles"]["Champion"]
    elim = ctx["champ_profiles"]["Eliminated"]
    by_s = ctx["by_season"]
    short_map = {t["team"]: t["short"] for t in ctx["teams"].values()}
    champ_seasons = [
        {
            "year": r["year"],
            "winner": short_map.get(r["team"], r["team"]),
            "sub": f"#{r['league_rank']} seed",
        }
        for r in sorted(
            (x for x in by_s if x["final_stage"] == "Champion"),
            key=lambda x: x["year"],
        )
    ]
    top_wins = sum(1 for r in by_s if r["final_stage"] == "Champion" and r["league_rank"] == 1)
    elim_wins = len(champ_seasons) - top_wins
    death_gap = round(champ["avg_death_diff"] - elim["avg_death_diff"], 2)

    t1 = (
        f"Finishing 1st in the WPL league table rarely wins the trophy: across 4 seasons (2023–2026), "
        f"table-toppers won just {top_wins} of 4 Finals. {elim_wins} of 4 champions came through the Eliminator."
    )
    t2 = (
        f"What separates WPL champions from eliminated teams in the league stage? "
        f"Death-over net RPO: {champ['avg_death_diff']:+.2f} vs {elim['avg_death_diff']:+.2f} "
        f"(a {death_gap:.2f}-run gap), plus {champ['avg_mid_diff']:+.2f} in middle overs."
    )
    t3 = (
        f"Champions averaged {champ['avg_bat_rr']:.2f} RPO with the bat and {champ['avg_bowl_econ']:.2f} "
        f"economy with the ball (+{champ['avg_nrr']:.2f} NRR). Only 4 seasons on file — directional evidence, not a law."
    )
    posts = _x_posts([t1, t2, t3])
    slides = [
        {
            "title": "Table-toppers won 1 of 4 Finals",
            "value": "",
            "unit": "",
            "title_strip": {
                "seasons": champ_seasons,
                "callout": f"{elim_wins} of 4 WPL champions won via the Eliminator",
            },
            "detail": (
                "Delhi Capitals topped the table three straight years (2023–2025) and lost every Final. "
                "RCB (2026) is the only #1 seed to lift the trophy."
            ),
            "period": "2023–2026",
            "scope_label": "Women's Premier League",
            "text": t1,
            "page": 1,
        },
        {
            "title": "Champions own overs 7 to 20",
            "value": "",
            "unit": "",
            "diverging_phases": {
                "left_name": "Champions",
                "right_name": "Eliminated",
                "phases": [
                    {"label": "Powerplay", "left": champ["avg_pp_diff"], "right": elim["avg_pp_diff"]},
                    {"label": "Middle", "left": champ["avg_mid_diff"], "right": elim["avg_mid_diff"]},
                    {"label": "Death", "left": champ["avg_death_diff"], "right": elim["avg_death_diff"]},
                ],
            },
            "detail": (
                f"League-stage averages (2023–2026): champions outpace eliminated teams by "
                f"{death_gap:.2f} RPO at the death ({champ['avg_death_diff']:+.2f} vs {elim['avg_death_diff']:+.2f})."
            ),
            "period": "League Stage · 2023–2026",
            "scope_label": "Women's Premier League",
            "text": t2,
            "page": 2,
        },
        {
            "title": "Balance over one-note power",
            "value": f"{champ['avg_bat_rr']:.2f} / {champ['avg_bowl_econ']:.2f}",
            "unit": "champion avg bat RR vs bowl economy",
            "detail": (
                f"Champions averaged +{champ['avg_nrr']:.2f} NRR and {champ['avg_league_win_pct']:.1f}% league wins. "
                "With just 4 seasons played, treat this as directional — T20 knockouts stay volatile."
            ),
            "period": "n = 4 seasons",
            "scope_label": "Beyond the Scorecard",
            "text": t3,
            "page": 3,
        },
    ]
    return {
        "name": "Table-Toppers Won 1 of 4 WPL Finals: What Makes a Champion?",
        "competition": "WPL · Beyond the Scorecard",
        "date": ctx["last_date"],
        "slides": slides,
        "posts": posts,
        "instagram": _ig_caption(
            [t1, t2, t3],
            f"WPL league-stage profiles 2023–2026 ({n_matches} matches, {ctx['first_date']} to {ctx['last_date']}).",
        ),
        "selection": {
            "automatic": False,
            "format": "thread",
            "reason": "League-stage WPL championship characteristics with 4-season seed strip and Champion vs Eliminated phase bars.",
        },
        "wpl_draft": {
            "deck_id": "champions",
            "as_of": as_of,
            "matches": n_matches,
            "first_date": ctx["first_date"],
            "last_date": ctx["last_date"],
        },
        "evidence": [
            {
                "story": {"id": "wpl2027-v2-champions", "deck": "champions", "matches": n_matches},
                "date_range": f"{ctx['first_date']} to {ctx['last_date']}",
                "matches": n_matches,
            }
        ],
    }


_PROFILE_META = {
    "profile_rcb": {
        "team": "Royal Challengers Bengaluru",
        "short": "RCB",
        "hook": "From 25% to two titles",
        "identity": "Fastest batting in WPL ({bat_rr:.2f} RPO) and {recovery_win_pct:.1f}% wins after losing 2+ powerplay wickets.",
        "question": "Can their 2027 middle order close the -0.16 middle-over gap?",
    },
    "profile_mi": {
        "team": "Mumbai Indians",
        "short": "MI",
        "hook": "WPL's highest win rate",
        "identity": "Best chasers in the league ({chase_win_pct:.1f}% win rate) with elite middle ({mid_diff:+.2f}) and death ({death_diff:+.2f}) control.",
        "question": "Can their revamped top order fix a -0.53 powerplay drag?",
    },
    "profile_dc": {
        "team": "Delhi Capitals",
        "short": "DC",
        "hook": "Four Finals. Zero titles.",
        "identity": "Powerplay juggernauts ({pp_diff:+.2f} net RPO, {avg_opening:.1f} avg opening stand) and #1 bowling economy ({bowl_econ:.2f}).",
        "question": "Can DC turn league-stage dominance into a first trophy?",
    },
    "profile_gg": {
        "team": "Gujarat Giants",
        "short": "GG",
        "hook": "Climbing, but leaking late",
        "identity": "Death overs have been the Achilles heel ({death_diff:+.2f} net RPO; {death_bowl_rr:.2f} conceded at the death).",
        "question": "Can 3 targeted additions plug WPL's leakiest death bowling?",
    },
    "profile_upw": {
        "team": "UP Warriorz",
        "short": "UPW",
        "hook": "The biggest 2027 rebuild",
        "identity": "High dot-ball rate ({dot_pct:.1f}%) and a {death_diff:+.2f} death-over deficit pulled them to {win_pct:.1f}% overall.",
        "question": "Can 8 incoming additions spark a turnaround from 2026?",
    },
}


def _build_franchise_profile(deck_id: str, ctx: dict, as_of: str) -> dict:
    meta = _PROFILE_META[deck_id]
    team_name = meta["team"]
    short = meta["short"]
    t = ctx["teams"][team_name]
    champ = ctx["champ_profiles"]["Champion"]
    n_matches = ctx["matches"]
    team_seasons = sorted(
        (r for r in ctx["by_season"] if r["team"] == team_name),
        key=lambda r: r["year"],
    )
    squad_info = ctx["registry"]["squads"][team_name]
    additions = [p["name"] for p in squad_info if p.get("status") in ("addition", "trade")]
    top_adds = ", ".join(additions[:4]) + ("..." if len(additions) > 4 else "")
    yr_seq = " → ".join(f"{r['win_pct']:.0f}% ({r['year']})" for r in team_seasons)
    identity_line = meta["identity"].format(**t)

    t1 = (
        f"{team_name} WPL 2027 Blueprint: {t['wins']}–{t['matches'] - t['wins']} ({t['win_pct']:.1f}%) "
        f"across 2023–2026 with {t['titles']} {'title' if t['titles'] == 1 else 'titles'}. "
        f"League win % by year: {yr_seq}."
    )
    t2 = (
        f"{short} vs WPL Champion blueprint: PP {t['pp_diff']:+.2f}, Middle {t['mid_diff']:+.2f}, "
        f"Death {t['death_diff']:+.2f} net RPO. {identity_line}"
    )
    t3 = (
        f"2027 refresh: {len(additions)} incoming additions/trades ({top_adds}). "
        f"{meta['question']} Lineups confirmed at the toss."
    )
    posts = _x_posts([t1, t2, t3])
    slides = [
        {
            "title": meta["hook"],
            "value": f"{t['win_pct']:.1f}%",
            "unit": f"{t['wins']}–{t['matches'] - t['wins']} overall · {t['titles']} titles · {t['finals']} Finals",
            "sparkline": {
                "unit": f"{short} league win % by season (2023–2026)",
                "fmt": "{:.0f}%",
                "points": [{"label": r["year"], "value": r["win_pct"]} for r in team_seasons],
            },
            "detail": (
                f"2023–2026 rates: #{t['rank_bat_rr']} batting ({t['bat_rr']:.2f} RPO) "
                f"and #{t['rank_bowl_econ']} bowling economy ({t['bowl_econ']:.2f})."
            ),
            "period": "2023–2026",
            "scope_label": team_name,
            "text": t1,
            "page": 1,
        },
        {
            "title": f"{short} vs. Champion blueprint",
            "value": "",
            "unit": "",
            "diverging_phases": {
                "left_name": f"{short} (Net RPO)",
                "right_name": "Champs Avg",
                "phases": [
                    {"label": "Powerplay", "left": t["pp_diff"], "right": champ["avg_pp_diff"]},
                    {"label": "Middle", "left": t["mid_diff"], "right": champ["avg_mid_diff"]},
                    {"label": "Death", "left": t["death_diff"], "right": champ["avg_death_diff"]},
                ],
            },
            "detail": identity_line,
            "period": "2023–2026",
            "scope_label": team_name,
            "text": t2,
            "page": 2,
        },
        {
            "title": f"2027 question for {short}",
            "value": f"{len(additions)} additions",
            "unit": top_adds,
            "detail": (
                f"{meta['question']} "
                "Historical record covers 2023–2026; 2027 playing XIs confirmed at the toss."
            ),
            "period": "WPL 2027 Squad",
            "scope_label": team_name,
            "text": t3,
            "page": 3,
        },
    ]
    return {
        "name": f"{team_name} WPL 2027 Blueprint: {meta['hook']}",
        "competition": f"WPL 2027 · {short} Profile",
        "date": ctx["last_date"],
        "slides": slides,
        "posts": posts,
        "instagram": _ig_caption(
            [t1, t2, t3],
            f"{team_name} · WPL 2023–2026 ({n_matches} matches, {ctx['first_date']} to {ctx['last_date']}).",
        ),
        "selection": {
            "automatic": False,
            "format": "thread",
            "reason": f"{team_name} WPL 2027 blueprint with 4-season win-% curve, Champion-benchmark phase bars, and verified 2027 additions.",
        },
        "wpl_draft": {
            "deck_id": deck_id,
            "as_of": as_of,
            "matches": n_matches,
            "first_date": ctx["first_date"],
            "last_date": ctx["last_date"],
        },
        "evidence": [
            {
                "story": {"id": f"wpl2027-v2-{deck_id.replace('_', '-')}", "deck": deck_id, "matches": n_matches},
                "date_range": f"{ctx['first_date']} to {ctx['last_date']}",
                "matches": n_matches,
            }
        ],
    }


BUILDERS = {
    "intro": _build_intro,
    "evolution": _build_evolution,
    "venues": _build_venues,
    "opener_rcb_mi": _build_opener_rcb_mi,
    "champions": _build_champions,
    "profile_rcb": lambda ctx, day: _build_franchise_profile("profile_rcb", ctx, day),
    "profile_mi": lambda ctx, day: _build_franchise_profile("profile_mi", ctx, day),
    "profile_dc": lambda ctx, day: _build_franchise_profile("profile_dc", ctx, day),
    "profile_gg": lambda ctx, day: _build_franchise_profile("profile_gg", ctx, day),
    "profile_upw": lambda ctx, day: _build_franchise_profile("profile_upw", ctx, day),
}


def compose(deck_id: str, root: Path = Path("data"), *, as_of: str | None = None) -> dict:
    if deck_id not in BUILDERS:
        raise ValueError(f"Unknown WPL deck_id {deck_id!r}. Choose from {DECK_SLUGS}")
    ctx = _load_wpl_context(root)
    day = as_of or india_today().isoformat()
    data = BUILDERS[deck_id](ctx, day)
    validate_slides(data)
    return data


def export_decks(
    deck_ids: list[str] | tuple[str, ...] = DECK_SLUGS,
    *,
    root: Path = Path("data"),
    social_dir: Path | None = None,
    channel: str = "msedge",
    brand_dir: Path | None = None,
    prefix: str = "a2-wpl2027-v2",
    as_of: str | None = None,
) -> list[Path]:
    out_root = social_dir or (root / "social")
    out_root.mkdir(parents=True, exist_ok=True)
    exported: list[Path] = []
    for deck_id in deck_ids:
        idx = DECK_SLUGS.index(deck_id) + 1
        data = compose(deck_id, root=root, as_of=as_of)
        slug = deck_id.replace("_", "-")
        folder = out_root / f"{prefix}-{idx:02d}-{slug}"
        render_series(data, folder, channel, brand_dir=brand_dir)
        exported.append(folder)
    return exported


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--social-dir", type=Path, default=None)
    parser.add_argument("--decks", nargs="+", default=list(DECK_SLUGS), choices=list(DECK_SLUGS))
    parser.add_argument("--channel", default="msedge")
    parser.add_argument("--prefix", default="a2-wpl2027-v2")
    brand.option(parser)
    args = parser.parse_args(argv)
    folders = export_decks(
        args.decks,
        root=args.data_root,
        social_dir=args.social_dir,
        channel=args.channel,
        brand_dir=args.brand_dir,
        prefix=args.prefix,
    )
    print(json.dumps({"exported": [str(f) for f in folders]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
