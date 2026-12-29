"""Export critical & flagship match insights into CricByNumbers A2.2 cards and threads.

Read-only against analytics.sqlite and landing archives. Writes a new local draft
folder (story.json, 01..0N.png, x-01..x-0N.txt, instagram.txt, .a2-images) pending
manual owner review. Never records decisions or publishes posts.
"""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from zipfile import BadZipFile

from . import critical_insights as ci
from . import record_research as rr
from .discover import sources
from .player_names import load_player_names, name_matches_cricsheet, validate_entry
from .series import export as render_series, validate_slides
from .social import CREDIT
from .timing import india_today

VENUE_PROSE = {
    "Melbourne Cricket Ground": "the MCG",
    "Sydney Cricket Ground": "the SCG",
    "Brisbane Cricket Ground, Woolloongabba, Brisbane": "the Gabba",
    "Dubai International Cricket Stadium": "Dubai",
    "Sharjah Cricket Stadium": "Sharjah",
    "Lord's": "Lord's",
    "Wankhede Stadium, Mumbai": "Wankhede Stadium",
    "M Chinnaswamy Stadium, Bengaluru": "Chinnaswamy Stadium",
    "Eden Gardens, Kolkata": "Eden Gardens",
}

TEAM_SHORT_PROSE = {
    "Melbourne Stars": "The Stars",
    "Melbourne Renegades": "The Renegades",
    "Hobart Hurricanes": "The Hurricanes",
    "Sydney Sixers": "The Sixers",
    "Sydney Thunder": "The Thunder",
    "Perth Scorchers": "The Scorchers",
    "Brisbane Heat": "The Heat",
    "Adelaide Strikers": "The Strikers",
    "Desert Vipers": "The Vipers",
    "MI Emirates": "MI Emirates",
}

TEAM_DISPLAY_SHORT = {
    "United Arab Emirates": "UAE",
    "United States of America": "USA",
    "Papua New Guinea": "PNG",
}

X_CREDIT = "\nData: Cricsheet (ODC-By 1.0) https://cricsheet.org/"


def _short_team(team):
    return TEAM_DISPLAY_SHORT.get(team, team)


def _short_surname(name, other=""):
    p1 = name.strip().split()
    p2 = other.strip().split()
    if len(p1) >= 2 and (not p2 or p1[-1].lower() != p2[-1].lower()):
        return p1[-1]
    return name


def _innings_score(inn, *, include_overs=False, fmt=None):
    runs = inn["runs"]
    wkts = inn["wickets"]
    base = f"{runs}" if wkts >= 10 else f"{runs}/{wkts}"
    if include_overs and inn.get("legal_balls") and fmt in ("T20", "IT20", "ODI", "ODM"):
        return f"{base} ({rr._overs_text(inn['legal_balls'])})"
    return base


def _display_name(raw_name, player_id=None, player_names=None, used=None):
    """Resolve full display name strictly from verified player_names; fallback to Cricsheet label."""
    if player_id and player_names and player_id in player_names:
        entry = validate_entry(player_id, player_names[player_id])
        if name_matches_cricsheet(raw_name, entry["full_name"]):
            if used is not None:
                used[player_id] = entry
            return entry["full_name"]
    return raw_name


def _replace_names(text, name_map):
    out = text
    for raw, full in sorted(name_map.items(), key=lambda kv: -len(kv[0])):
        if raw and full and raw != full:
            out = out.replace(raw, full)
    return out


def _x_weight(text):
    return sum(2 if ord(ch) > 127 else 1 for ch in text)


def _trim_to_x(body, suffix="", limit=280):
    """Trim sentence-cleanly so body + suffix fits within X's conservative 280-char budget."""
    full = body + suffix
    if _x_weight(full) <= limit:
        return full
    sentences = [s.strip() for s in body.split(". ") if s.strip()]
    while len(sentences) > 1:
        sentences.pop()
        cand = ". ".join(sentences)
        if not cand.endswith((".", "!", "?")):
            cand += "."
        if _x_weight(cand + suffix) <= limit:
            return cand + suffix
    words = body.split()
    out = ""
    for w in words:
        trial = (out + " " + w).strip()
        if _x_weight(trial + "..." + suffix) > limit:
            break
        out = trial
    return (out + "..." + suffix).strip()


def _match_margin(meta):
    inns = [i for i in meta.get("innings", []) if i.get("runs") is not None]
    winner = meta.get("winner")
    if meta.get("result") != "win" or len(inns) != 2 or not winner:
        return ""
    first, second = inns
    win_disp = _short_team(winner)
    if winner == first["team"]:
        diff = first["runs"] - second["runs"]
        return f"{win_disp} won by {diff} {'run' if diff == 1 else 'runs'}"
    wkts = 10 - second["wickets"]
    return f"{win_disp} won by {wkts} {'wicket' if wkts == 1 else 'wickets'}"


def _short_comp(comp):
    return {
        "Big Bash League": "BBL",
        "Indian Premier League": "IPL",
        "Women's Big Bash League": "WBBL",
        "Women's Premier League": "WPL",
        "International League T20": "ILT20",
        "ICC Women's T20 World Cup": "Women's T20 WC",
        "ICC Men's T20 World Cup": "Men's T20 WC",
        "ICC Cricket World Cup Qualifier Play-off": "CWC Qualifier Play-off",
        "ICC Cricket World Cup Qualifier": "CWC Qualifier",
    }.get(comp, comp)


def _plain_innings_scope(meta):
    gender = "men's" if meta["gender"] == "male" else "women's" if meta["gender"] == "female" else ""
    fmt = meta["format"]
    if meta["level"] == "international":
        fmt_label = "T20I" if fmt in ("T20", "IT20") else "ODI" if fmt in ("ODI", "ODM") else fmt
    else:
        fmt_label = "T20" if fmt in ("T20", "IT20") else "one-day" if fmt in ("ODI", "ODM") else fmt
    return f"{gender} {fmt_label}".strip()


def _plain_phase_scope(meta):
    if meta["level"] == "club" and meta.get("competition"):
        return _short_comp(meta["competition"])
    return _plain_innings_scope(meta)


def _phase_headline(team, lo, hi, above, fmt):
    span = hi - lo + 1
    words = {3: "three", 4: "four", 5: "five", 6: "six", 10: "ten"}
    span_word = words.get(span, str(span))
    is_death = (fmt in ("T20", "IT20") and lo >= 16) or (fmt in ("ODI", "ODM") and lo >= 41)
    if is_death:
        return (
            f"{team} exploded in the last {span_word} overs"
            if above
            else f"{team} stalled in the last {span_word} overs"
        )
    if lo == 1:
        return (
            f"{team} flew out of the blocks in overs {lo}-{hi}"
            if above
            else f"{team} stumbled early in overs {lo}-{hi}"
        )
    return (
        f"{team} took control in overs {lo}-{hi}"
        if above
        else f"{team} slowed down in overs {lo}-{hi}"
    )


def _venue_prose(venue):
    if not venue:
        return ""
    if venue in VENUE_PROSE:
        return VENUE_PROSE[venue]
    return venue.split(",")[0].strip()


def _human_date(iso_day):
    d = date.fromisoformat(iso_day)
    return f"{d.day} {d.strftime('%b %Y')}"


def _age_labels(iso_day, today, comp, *, is_final=False):
    """Return (is_throwback, throwback_prefix, eyebrow) distinguishing same-year rewinds."""
    d = date.fromisoformat(iso_day)
    age_days = (today - d).days
    is_throwback = age_days > 30
    year = iso_day[:4]
    if not is_throwback:
        eyebrow = f"{comp} · Final" if is_final else comp
        return False, "", eyebrow
    if d.year == today.year:
        mon_abbr = d.strftime("%b")
        mon_full = d.strftime("%B")
        return True, f"Back in {mon_full} {year}: ", f"{comp} · {mon_abbr} {year}"
    return True, f"Throwback to {year}: ", f"{comp} · Throwback ({year})"


def _pronoun(meta, fallback):
    if meta.get("gender") == "male":
        return "he"
    if meta.get("gender") == "female":
        return "she"
    return fallback


def _slide_from_card(
    card, finding, bundle, meta, margin, throwback_prefix, name_map, *,
    is_throwback=False, player_names=None, used_names=None,
):
    """Turn one critical thread card into an A2.2 slide dict + plain-English post."""
    topic = card["topic"]
    comp = bundle["competition"]
    short_comp = _short_comp(comp)
    day = bundle["date"]
    calc = (finding or {}).get("calculation") or {}
    innings_scope = _plain_innings_scope(meta)
    phase_scope = _plain_phase_scope(meta)

    if topic == "impact_above_expected" and calc.get("role") == "batting":
        player = _display_name(calc["player"], calc.get("player_id"), player_names, used_names)
        runs = calc["runs"]
        balls = calc["balls"]
        star = "*" if calc.get("not_out") else ""
        rae = calc["rae"]
        xruns = calc["expected_runs"]
        top_pct = calc["top_pct"]
        hist_n = calc["historical_sample"]
        opp = calc["opponent"]
        pronoun = _pronoun(meta, player)
        if calc.get("is_record"):
            comp_n = calc["competition_matches"]
            title = f"{player} · Highest {short_comp} score"
            value = f"{runs}{star}"
            unit = f"off {balls} balls · {rae:+.1f} vs expected"
            detail = (
                f"Highest score in {comp_n:,} recorded {short_comp} matches. "
                f"Expected from the same match situations: {xruns:.1f} "
                f"(top {top_pct:.1f}% of {hist_n:,} earlier {innings_scope} innings)."
            )
            post = (
                f"{throwback_prefix}{player} hit {runs}{star} off {balls} balls against {opp}, "
                f"the highest score in {short_comp} history. "
                f"Our model expected {xruns:.1f} from the same match situations, "
                f"so {pronoun} finished {rae:.1f} runs ahead."
            )
        else:
            title = f"{player} vs {opp}"
            value = f"{runs}{star}"
            unit = f"off {balls} balls · {rae:+.1f} vs expected"
            detail = (
                f"Expected from the same match situations: {xruns:.1f} "
                f"(top {top_pct:.1f}% of {hist_n:,} earlier {innings_scope} innings)."
            )
            post = (
                f"{throwback_prefix}{player} hit {runs}{star} off {balls} balls against {opp}. "
                f"Our model expected {xruns:.1f} from the same match situations, "
                f"so {pronoun} finished {rae:.1f} runs ahead."
            )
        return {
            "title": title,
            "value": value,
            "unit": unit,
            "detail": detail,
            "period": day,
            "scope_label": f"{meta['team1']} vs {meta['team2']}",
            "text": post,
        }

    if topic == "impact_above_expected" and calc.get("role") == "bowling":
        player = _display_name(calc["player"], calc.get("player_id"), player_names, used_names)
        impact = calc["impact"]
        wkts = calc["wickets"]
        legal = calc["legal_balls"]
        runs_a = calc["runs_allowed"]
        xruns = calc["expected_runs"]
        top_pct = calc["top_pct"]
        title = f"{player} · Bowling impact"
        value = f"{impact:+.1f}"
        unit = f"runs saved · {wkts}/{runs_a} in {legal} balls"
        detail = (
            f"Conceded {runs_a} vs {xruns:.1f} expected from the same match situations and took {wkts} wickets "
            f"(top {top_pct:.1f}% of {calc['historical_sample']:,} earlier {innings_scope} spells)."
        )
        post = (
            f"{throwback_prefix}{player} finished with {wkts}/{runs_a} in {legal} balls against {calc['opponent']} — "
            f"{impact:+.1f} runs better than expected from the same match situations."
        )
        return {
            "title": title,
            "value": value,
            "unit": unit,
            "detail": detail,
            "period": day,
            "scope_label": f"{meta['team1']} vs {meta['team2']}",
            "text": post,
        }

    if topic == "turning_point_wpa":
        tp = calc["turning_point"]
        winner = calc["winner"]
        bat1 = meta["innings"][0]["team"]
        w_before = tp["wp_bat1_before"] if winner == bat1 else 1.0 - tp["wp_bat1_before"]
        w_after = tp["wp_bat1_after"] if winner == bat1 else 1.0 - tp["wp_bat1_after"]
        swing = round(tp["abs_wpa"] * 100, 1)
        ov = tp["over"]
        hero = calc.get("hero") or {}
        hero_str = ""
        if hero and hero.get("runs", 0) >= 40 and tp["batting_team"] == winner:
            hero_name = _display_name(hero["player"], hero.get("player_id"), player_names, used_names)
            star = "*" if hero.get("not_out") else ""
            hero_str = f" {hero_name} finished {hero['runs']}{star} off {hero['balls']}."
        clean_title = _replace_names(card["title"], name_map)
        title = clean_title
        if len(title) > 46:
            title = f"Over {ov} turned the chase" if tp["innings"] == 2 else f"Over {ov} swung the match"
        value = f"{w_before * 100:.0f}% → {w_after * 100:.0f}%"
        unit = f"+{swing:.1f} pts win probability · {tp['runs']}/{tp['wickets']} in over {ov}"
        detail = (
            f"{clean_title}.{hero_str} "
            f"Bigger swing than {calc['swing_percentile']:.1f}% of {calc['train_matches']:,} earlier {innings_scope} matches."
        )
        post = (
            f"{throwback_prefix}{clean_title}. "
            f"{winner}'s win probability jumped from {w_before * 100:.0f}% to {w_after * 100:.0f}% on our model.{hero_str}"
        )
        return {
            "title": title,
            "value": value,
            "unit": unit,
            "detail": detail,
            "period": day,
            "scope_label": f"{meta['team1']} vs {meta['team2']}",
            "text": post,
        }

    if topic == "state_par_phase":
        lo, hi = calc["start_over"], calc["end_over"]
        runs, wkts = calc["runs"], calc["wickets"]
        med = calc["median_par"]
        diff = calc["runs_vs_median"]
        hits, n_peers = calc["hits"], calc["peer_count"]
        above = diff > 0
        team = calc["team"]
        title = _phase_headline(team, lo, hi, above, meta["format"])
        value = f"{runs}/{wkts}"
        unit = f"{abs(diff):g} runs {'above' if above else 'below'} the median of {med:g}"
        rare_txt = f"None of {n_peers}" if hits == 0 else f"Only {hits} of {n_peers}"
        cmp_card = "matched or beat it" if above else "matched or went lower"
        cmp_post = f"matched or beat {runs}" if above else f"matched or went lower than {runs}"
        score_prose = f"{runs} without loss" if wkts == 0 else f"{runs}/{wkts}"
        detail = (
            f"{team} made {runs}/{wkts} in overs {lo}-{hi} from {calc['start_score']}/{calc['start_wickets']}. "
            f"{rare_txt} comparable earlier {phase_scope} innings {cmp_card}."
        )
        post = (
            f"{throwback_prefix}{team} scored {score_prose} in overs {lo}-{hi}. "
            f"The median was {med:g}, and {rare_txt.lower()} comparable earlier innings {cmp_post}."
        )
        return {
            "title": title,
            "value": value,
            "unit": unit,
            "detail": detail,
            "period": day,
            "scope_label": f"{meta['team1']} vs {meta['team2']}",
            "text": post,
        }

    if topic == "pressure_profile":
        pctx = bundle["pressure_context"]
        player = _display_name(pctx["player"], pctx.get("player_id"), player_names, used_names)
        hi = pctx["high_rrr_10_plus"]
        cm = pctx["calm_rrr_6_to_10"]
        title = f"{player} at 10+ required"
        value = f"{hi['sr']:.1f} SR"
        unit = f"{pctx['sr_delta']:+.1f} vs {cm['sr']:.1f} at 6-10 required"
        bpd_hi = f"{hi['balls'] / hi['outs']:.1f}" if hi["outs"] else "-"
        bpd_cm = f"{cm['balls'] / cm['outs']:.1f}" if cm["outs"] else "-"
        detail = (
            f"{hi['runs']} off {hi['balls']} ({hi['outs']} outs, 1 every {bpd_hi} balls) at 10+ required, "
            f"vs {cm['runs']} off {cm['balls']} ({cm['outs']} outs, 1 every {bpd_cm} balls) at 6-10."
        )
        post = (
            f"{player} at 10+ required: {hi['sr']:.1f} SR ({hi['runs']} off {hi['balls']}, "
            f"{hi['outs']} outs) vs {cm['sr']:.1f} SR at 6-10 ({cm['outs']} outs in {cm['balls']} balls)."
        )
        return {
            "title": title,
            "value": value,
            "unit": unit,
            "detail": detail,
            "period": pctx["date_range"],
            "scope_label": phase_scope,
            "text": post,
        }

    # Public match result slide (no internal methodology notes; "Final:" only for actual finals).
    return _result_slide(meta, margin, short_comp, comp, day, is_throwback)


def _unbeaten_chase_story(db, meta, today, player_names=None):
    """Build a storytelling draft for an unbeaten 10-wicket chase (e.g. ILT20 Final)."""
    inns = [i for i in meta.get("innings", []) if i.get("runs") is not None]
    if (
        meta.get("result") != "win"
        or len(inns) != 2
        or inns[1]["team"] != meta.get("winner")
        or inns[1]["wickets"] != 0
    ):
        return None
    first, second = inns
    batters = db.execute(
        """SELECT player_id, player, runs, balls, outs FROM figures
           WHERE match_id=? AND number=2 AND batted=1
           ORDER BY runs DESC, balls ASC""",
        (meta["match_id"],),
    ).fetchall()
    if len(batters) < 2:
        return None
    b1, b2 = batters[0], batters[1]
    used_names = {}
    n1 = _display_name(b1[1], b1[0], player_names, used_names)
    n2 = _display_name(b2[1], b2[0], player_names, used_names)
    s1 = f"{b1[2]}{'*' if b1[4] == 0 else ''}"
    s2 = f"{b2[2]}{'*' if b2[4] == 0 else ''}"
    fmt = meta["format"]
    quota = 120 if fmt in ("T20", "IT20") else 300 if fmt in ("ODI", "ODM") else 0
    balls_used = second.get("legal_balls") or second.get("balls") or 0
    balls_left = quota - balls_used if quota and 0 < balls_used <= quota else None
    spare = (
        f" with {balls_left} {'ball' if balls_left == 1 else 'balls'} left"
        if balls_left is not None and balls_left > 0
        else ""
    )
    comp = meta["competition"] or meta["level"]
    short_comp = _short_comp(comp)
    day = meta["date"]
    stage = meta.get("stage")
    is_final = stage == "Final"
    is_throwback, throwback_prefix, eyebrow = _age_labels(day, today, comp, is_final=is_final)
    final_bit = f" to win the {short_comp} final and the title" if is_final else ""
    headline = (
        f"{n1} ({s1}) & {n2} ({s2}) sealed the {short_comp} final by 10 wickets"
        if is_final
        else f"{n1} ({s1}) & {n2} ({s2}) chased {second['runs']} by 10 wickets"
    )
    detail = (
        f"{first['team']} made {first['runs']}/{first['wickets']}. "
        f"{n1} ({s1} off {b1[3]}) and {n2} ({s2} off {b2[3]}) chased {second['runs']}"
        f"{final_bit} by 10 wickets{spare}."
    )
    date_tail = "" if is_throwback else f" ({_human_date(day)})"
    post = (
        f"{throwback_prefix}{first['team']} made {first['runs']}/{first['wickets']}. "
        f"{n1} ({s1}) and {n2} ({s2}) chased {second['runs']}{final_bit} "
        f"by 10 wickets{spare}{date_tail}."
    )
    slide = {
        "page": 1,
        "title": f"{n1} & {n2}",
        "value": f"{second['runs']}*",
        "unit": (
            "unbroken chase · 10-wicket title win"
            if is_final
            else "unbroken chase · 10-wicket win"
        ),
        "detail": detail,
        "period": day,
        "scope_label": f"{first['team']} vs {second['team']}",
        "text": post,
    }
    x_post = _trim_to_x(post, X_CREDIT, limit=280)
    instagram = f"{detail}\n\n{meta['venue']} · {day}.\n\n{CREDIT}\n#CricketStats"
    data = {
        "name": headline,
        "competition": eyebrow,
        "date": day,
        "match_id": meta["match_id"],
        "sha256": meta["sha256"],
        "slides": [slide],
        "posts": [x_post],
        "instagram": instagram,
        "selection": {
            "automatic": False,
            "format": "single",
            "reason": "Unbeaten chase final / match story",
        },
        "critical_draft": {
            "match_id": meta["match_id"],
            "sha256": meta["sha256"],
            "topic": "unbeaten_chase",
            "single": True,
            "as_of": today.isoformat(),
            **({"player_names": used_names} if used_names else {}),
        },
        "evidence": [
            {
                "match_id": meta["match_id"],
                "sha256": meta["sha256"],
                "date": day,
                "topic": "unbeaten_chase",
                "scoreline": f"{first['team']} {first['runs']}/{first['wickets']} vs {second['team']} {second['runs']}/{second['wickets']}",
                "peer_matches": 0,
            }
        ],
    }
    validate_slides(data)
    return data


def _build_name_map(db, match_id, player_names=None, used_names=None):
    rows = db.execute(
        "SELECT DISTINCT player_id, player FROM figures WHERE match_id=?",
        (match_id,),
    ).fetchall()
    name_map = {}
    pid_by_raw = {}
    for pid, raw in rows:
        pid_by_raw[raw] = pid
        resolved = _display_name(raw, pid, player_names, used=None)
        if resolved != raw:
            name_map[raw] = (resolved, pid)
    return name_map


def _replace_with_tracking(text, name_map, player_names, used_names):
    out = text
    for raw, (full, pid) in sorted(name_map.items(), key=lambda kv: -len(kv[0])):
        if raw and raw in out:
            out = out.replace(raw, full)
            if used_names is not None and player_names and pid in player_names:
                used_names[pid] = validate_entry(pid, player_names[pid])
    return out


def _result_slide(meta, margin, short_comp, comp, day, is_throwback):
    """Build the clean public match-result slide shared across thread formats."""
    inns = [i for i in meta.get("innings", []) if i.get("runs") is not None]
    t1, t2 = _short_team(meta["team1"]), _short_team(meta["team2"])
    title = f"{t1} vs {t2}"
    fmt = meta.get("format")
    if len(inns) == 2:
        has_overs = bool(inns[0].get("legal_balls") and inns[1].get("legal_balls"))
        value = (
            f"{_innings_score(inns[0], include_overs=has_overs, fmt=fmt)} vs "
            f"{_innings_score(inns[1], include_overs=has_overs, fmt=fmt)}"
        )
    else:
        value = day
    unit = margin or title
    is_final = meta.get("stage") == "Final"
    detail = f"{short_comp} Final · {meta['venue']}" if is_final else meta["venue"]
    prefix = "Final: " if is_final else "Result: "
    venue_short = _venue_prose(meta["venue"])
    date_tail = "" if is_throwback else f" ({_human_date(day)})"
    if len(inns) == 2 and margin and meta.get("winner"):
        winner = meta["winner"]
        win_disp = _short_team(winner)
        winner_short = TEAM_SHORT_PROSE.get(winner, win_disp)
        margin_tail = (
            margin[len(win_disp):].strip()
            if margin.startswith(win_disp)
            else margin[len(winner):].strip()
            if margin.startswith(winner)
            else margin
        )
        score_txt = (
            f"{_short_team(inns[0]['team'])} {_innings_score(inns[0])}, "
            f"{_short_team(inns[1]['team'])} {_innings_score(inns[1])}."
        )
        post = (
            f"{prefix}{score_txt} {winner_short} {margin_tail} at {venue_short}{date_tail}."
            if venue_short
            else f"{prefix}{score_txt} {winner_short} {margin_tail}{date_tail}."
        )
    else:
        post = f"{prefix}{unit} at {venue_short}{date_tail}."
    return {
        "title": title,
        "value": value,
        "unit": unit,
        "detail": detail,
        "period": day,
        "scope_label": title,
        "text": post,
    }


def _track_pids(pids, player_names, used_names):
    if not player_names:
        return
    for pid in pids:
        if pid and pid in player_names:
            used_names[pid] = validate_entry(pid, player_names[pid])


def _finalize_story(
    meta, eyebrow, headline, reason, topic, slides, used_names, today, *,
    single=False, peer_matches=0, archive_story=False,
):
    for idx, s in enumerate(slides, 1):
        s["page"] = idx
    thread = len(slides) > 1
    posts = []
    for i, s in enumerate(slides, 1):
        suffix = ""
        if i == len(slides):
            suffix += X_CREDIT
        if thread:
            suffix += f"\n\n{i}/{len(slides)}"
        posts.append(_trim_to_x(s["text"], suffix, limit=280))
    inns = [i for i in meta.get("innings", []) if i.get("runs") is not None]
    scoreline = (
        f"{_short_team(inns[0]['team'])} {_innings_score(inns[0])} vs "
        f"{_short_team(inns[1]['team'])} {_innings_score(inns[1])}"
        if len(inns) == 2
        else f"{_short_team(meta['team1'])} vs {_short_team(meta['team2'])}"
    )
    ig_lines = [s["text"] for s in slides]
    ig_lines.append(f"{meta['venue']} · {meta['date']}.")
    instagram = "\n\n".join(ig_lines) + "\n\n" + CREDIT + "\n#CricketStats"
    if len(instagram) > 2200:
        instagram = instagram[:2190].rsplit(" ", 1)[0] + "..."
    cfg = {
        "match_id": meta["match_id"],
        "sha256": meta["sha256"],
        "topic": topic,
        "single": bool(single),
        "as_of": today.isoformat(),
    }
    if archive_story:
        cfg["source_kind"] = "archive"
    if used_names:
        cfg["player_names"] = dict(sorted(used_names.items()))
    data = {
        "name": headline,
        "competition": eyebrow,
        "date": meta["date"],
        "match_id": meta["match_id"],
        "sha256": meta["sha256"],
        "slides": slides,
        "posts": posts,
        "instagram": instagram,
        "selection": {
            "automatic": False,
            "format": "thread" if thread else "single",
            "reason": reason,
        },
        "critical_draft": cfg,
        "evidence": [
            {
                "match_id": meta["match_id"],
                "sha256": meta["sha256"],
                "date": meta["date"],
                "topic": topic,
                "scoreline": scoreline,
                "peer_matches": peer_matches,
            }
        ],
    }
    validate_slides(data)
    return data


def _archive_story(db, meta, archives, today, player_names=None, *, single=False, requested_topic=None):
    """Build an A2.2 storytelling thread/card from high-impact record_research combined stories."""
    cards, _ = rr.research(
        db, archives, today, ids=(meta["match_id"],), names=player_names or {}
    )
    if not cards:
        return None
    by_topic = {}
    for c in cards:
        by_topic.setdefault(c["topic"], []).append(c)

    chosen = None
    if requested_topic == "archive_chase":
        chase_cards = [
            c for c in by_topic.get("individual_score", [])
            if c["evidence"][0].get("chase_bundle") and c["evidence"][0].get("higher_ranked")
        ]
        if chase_cards:
            chosen = max(chase_cards, key=lambda c: c["evidence"][0].get("runs", 0))
    elif requested_topic == "dominant_share":
        share_cards = [
            c for c in by_topic.get("individual_score", [])
            if c["evidence"][0].get("share", 0) >= 60.0
        ]
        if share_cards:
            chosen = max(share_cards, key=lambda c: c["evidence"][0].get("share", 0))
    elif requested_topic:
        pool = by_topic.get(requested_topic) or []
        if pool:
            chosen = max(pool, key=lambda c: (c.get("strength", 0), c["evidence"][0].get("runs", 0)))
    else:
        if "multi_century" in by_topic:
            chosen = by_topic["multi_century"][0]
        elif "opposing_spells" in by_topic:
            chosen = by_topic["opposing_spells"][0]
        else:
            # Prefer Wolvaardt-style chase dominance bundles (knock + big stand + higher-ranked curiosity)
            chase_cards = [
                c for c in by_topic.get("individual_score", [])
                if c["evidence"][0].get("chase_bundle") and c["evidence"][0].get("higher_ranked")
            ]
            if chase_cards:
                chosen = max(chase_cards, key=lambda c: c["evidence"][0].get("runs", 0))
            else:
                share_cards = [
                    c for c in by_topic.get("individual_score", [])
                    if c["evidence"][0].get("share", 0) >= 60.0 and c["evidence"][0].get("runs", 0) < 100
                ]
                if share_cards:
                    chosen = max(share_cards, key=lambda c: c["evidence"][0].get("share", 0))
    if not chosen:
        return None

    ev = chosen["evidence"][0]
    topic = chosen["topic"]
    comp = meta["competition"] or meta["level"].title()
    short_comp = _short_comp(comp)
    kicker_comp = short_comp if len(comp) > 34 else comp
    day = meta["date"]
    margin = _match_margin(meta)
    is_throwback, throwback_prefix, eyebrow = _age_labels(
        day, today, kicker_comp, is_final=meta.get("stage") == "Final"
    )
    scope_label = f"{_short_team(meta['team1'])} vs {_short_team(meta['team2'])}"
    used_names = {}
    inns = [i for i in meta.get("innings", []) if i.get("runs") is not None]

    if topic == "multi_century":
        cents = ev["centuries"]
        fivefers = ev.get("five_wicket_hauls") or []
        _track_pids(
            [c["player_id"] for c in cents] + [f["player_id"] for f in fivefers],
            player_names,
            used_names,
        )
        fmt_r = chosen["history"].get("format")
        fmt_plain = _plain_innings_scope(meta)
        n_c = ev["centuries_count"]
        total_cent_runs = sum(c["runs"] for c in cents)
        cent_short = " · ".join(
            f"{c['display_name']} {c['runs']}{'*' if c['not_out'] else ''} ({c['balls']})"
            for c in cents
        )
        if fivefers:
            ff = fivefers[0]
            s1 = {
                "title": "Three centuries & a five-wicket haul" if n_c == 3 else f"{n_c} centuries & a five-wicket haul",
                "value": f"{n_c} tons & {ff['wickets']}/{ff['conceded']}",
                "unit": f"1st of {fmt_r['denominator']:,} recorded {fmt_plain}s" if fmt_r else f"{n_c} centuries + {ff['wickets']}/{ff['conceded']}",
                "detail": (
                    f"{cent_short}. {ff['display_name']} also took {ff['wickets']}/{ff['conceded']}."
                ),
                "period": day,
                "scope_label": scope_label,
                "text": (
                    f"{throwback_prefix}{n_c} centuries and a five-wicket haul in one {fmt_plain} — "
                    f"{cent_short}, plus {ff['display_name']} {ff['wickets']}/{ff['conceded']}."
                ),
            }
        else:
            s1 = {
                "title": chosen["headline"],
                "value": f"{n_c} centuries",
                "unit": f"{total_cent_runs} combined runs",
                "detail": f"{cent_short}.",
                "period": day,
                "scope_label": scope_label,
                "text": f"{throwback_prefix}{chosen['headline']} — {cent_short}.",
            }
        def _cent_bnds(c):
            parts = []
            if c.get("fours"):
                parts.append(f"{c['fours']} {'four' if c['fours'] == 1 else 'fours'}")
            if c.get("sixes"):
                parts.append(f"{c['sixes']} {'six' if c['sixes'] == 1 else 'sixes'}")
            return ", ".join(parts)

        tot_fours = sum(c.get("fours", 0) for c in cents)
        tot_sixes = sum(c.get("sixes", 0) for c in cents)
        tot_bnds_parts = []
        if tot_fours:
            tot_bnds_parts.append(f"{tot_fours} {'four' if tot_fours == 1 else 'fours'}")
        if tot_sixes:
            tot_bnds_parts.append(f"{tot_sixes} {'six' if tot_sixes == 1 else 'sixes'}")
        tot_bnds_txt = f" ({', '.join(tot_bnds_parts)})" if tot_bnds_parts else ""
        cent_lines = [
            f"{c['display_name']} — {c['runs']}{'*' if c['not_out'] else ''} ({c['balls']})"
            + (f", {_cent_bnds(c)}" if _cent_bnds(c) else "")
            for c in cents
        ]
        cent_post_items = [
            f"{c['display_name']} {c['runs']}{'*' if c['not_out'] else ''}"
            + (f" ({_cent_bnds(c)})" if _cent_bnds(c) else "")
            for c in cents
        ]
        s2 = {
            "title": "The centurions",
            "value": f"{total_cent_runs}",
            "unit": f"combined runs across {n_c} hundreds",
            "detail": "\n".join(cent_lines),
            "period": day,
            "scope_label": scope_label,
            "text": (
                f"{total_cent_runs} combined runs across {n_c} hundreds{tot_bnds_txt}: "
                + ", ".join(cent_post_items) + "."
            ),
        }
        prior_ge = ev.get("prior_matches_with_as_many") or 0
        prior_n = fmt_r["prior"] if fmt_r else 0
        higher_m = ev.get("higher_century_matches") or []
        higher_note = (
            f" Only {higher_m[0]['teams'][0]} vs {higher_m[0]['teams'][1]} ({higher_m[0]['date'][:4]}, "
            f"{higher_m[0]['centuries_count']} centuries) had more."
            if higher_m
            else ""
        )
        if fivefers and ev.get("prior_matches_with_combo") == 0:
            s3 = {
                "title": f"How rare in {fmt_plain}s?",
                "value": f"0 of {prior_n:,}",
                "unit": "earlier matches had both",
                "detail": (
                    f"Only {prior_ge} of {prior_n:,} earlier recorded {fmt_plain} matches had {n_c}+ centuries, "
                    f"and none featured a five-wicket haul.{higher_note}"
                ),
                "period": day,
                "scope_label": scope_label,
                "text": (
                    f"Only {prior_ge} of {prior_n:,} earlier recorded {fmt_plain}s had {n_c}+ centuries "
                    f"— and none also had a five-wicket haul.{higher_note}"
                ),
            }
        else:
            s3 = {
                "title": f"How rare in {fmt_plain}s?",
                "value": f"{prior_ge} of {prior_n:,}",
                "unit": f"earlier matches had {n_c}+ centuries",
                "detail": f"Only {prior_ge} of {prior_n:,} earlier recorded {fmt_plain} matches had {n_c}+ centuries.{higher_note}",
                "period": day,
                "scope_label": scope_label,
                "text": f"Only {prior_ge} of {prior_n:,} earlier recorded {fmt_plain} matches had {n_c}+ centuries.{higher_note}",
            }
        s4 = _result_slide(meta, margin, short_comp, comp, day, is_throwback)
        slides = [s1] if single else [s1, s2, s3, s4]
        return _finalize_story(
            meta, eyebrow, chosen["headline"], chosen["angle"], topic, slides,
            used_names, today, single=single, peer_matches=prior_n, archive_story=True,
        )

    if topic == "opposing_spells":
        sp1, sp2 = ev["spells"]
        _track_pids([sp1["player_id"], sp2["player_id"]], player_names, used_names)
        comb_runs = ev["combined_conceded"]
        comb_ov = rr._overs_text(ev["combined_legal_balls"])
        comb_dots = ev["combined_dots"]
        comb_bnds = ev["combined_boundaries"]
        comb_econ = ev["combined_economy"]
        oth_econ = ev["other_bowlers_economy"]
        pool_r = chosen["history"].get("competition" if meta["level"] == "club" else "format") or chosen["history"].get("format")
        pool_name = short_comp if (meta["level"] == "club" and meta.get("competition")) else _plain_innings_scope(meta)
        prior_le = (pool_r["rank"] - 1) + pool_r["prior_ties"] if pool_r else 0
        prior_n = pool_r["prior"] if pool_r else 0
        s1 = {
            "title": f"{sp1['player']} & {sp2['player']}",
            "value": f"{comb_ov} ov · {comb_runs} runs",
            "unit": (
                f"{_short_surname(sp1['player'], sp2['player'])} {sp1['wickets']}/{sp1['charged_runs']} · "
                f"{_short_surname(sp2['player'], sp1['player'])} {sp2['wickets']}/{sp2['charged_runs']}"
            ),
            "detail": (
                f"Two opposing bowlers combined for {comb_runs} runs in {comb_ov} overs "
                f"({comb_econ:.2f} economy vs {oth_econ:.2f} by the other bowlers)."
            ),
            "period": day,
            "scope_label": scope_label,
            "text": (
                f"{throwback_prefix}{comb_ov} overs, {comb_runs} runs on opposite sides — "
                f"{sp1['player']} ({sp1['wickets']}/{sp1['charged_runs']}) for {sp1['team']} and "
                f"{sp2['player']} ({sp2['wickets']}/{sp2['charged_runs']}) for {sp2['team']}."
            ),
        }
        bnd_txt = "no boundaries" if comb_bnds == 0 else f"just {comb_bnds} {'boundary' if comb_bnds == 1 else 'boundaries'}"
        s2 = {
            "title": f"How rare in {pool_name}?",
            "value": f"{prior_le} of {prior_n:,}",
            "unit": f"earlier {pool_name} matches matched or beat {comb_runs} runs",
            "detail": (
                f"Together they bowled {comb_dots} dot balls ({sp1['dots']} + {sp2['dots']}) "
                f"and conceded {bnd_txt} across {ev['combined_legal_balls']} legal balls."
            ),
            "period": day,
            "scope_label": scope_label,
            "text": (
                f"They bowled {comb_dots} dots and conceded {bnd_txt} ({comb_econ:.2f} economy vs {oth_econ:.2f} by the rest). "
                f"Only {prior_le} of {prior_n:,} earlier {pool_name} matches matched or beat {comb_runs} combined runs."
            ),
        }
        s3 = _result_slide(meta, margin, short_comp, comp, day, is_throwback)
        slides = [s1] if single else [s1, s2, s3]
        return _finalize_story(
            meta, eyebrow, chosen["headline"], chosen["angle"], topic, slides,
            used_names, today, single=single, peer_matches=prior_n, archive_story=True,
        )

    if topic == "individual_score" and ev.get("chase_bundle") and ev.get("higher_ranked"):
        cb = ev["chase_bundle"]
        hr = ev["higher_ranked"]
        pid = chosen["player_id"]
        bat_row = db.execute(
            "SELECT player FROM figures WHERE match_id=? AND player_id=? LIMIT 1",
            (meta["match_id"], pid),
        ).fetchone()
        player = _display_name(bat_row[0] if bat_row else "", pid, player_names, used_names)
        _track_pids([h["player_id"] for h in hr], player_names, used_names)
        # Resolve stand partner display name cleanly
        stand_row = db.execute(
            "SELECT first_batter, second_batter FROM partnerships WHERE match_id=? AND number=2 ORDER BY runs DESC LIMIT 1",
            (meta["match_id"],),
        ).fetchone()
        partner_txt = ""
        if stand_row:
            pid_map = {
                raw: p for p, raw in db.execute(
                    "SELECT player_id, player FROM figures WHERE match_id=? AND number=2",
                    (meta["match_id"],),
                )
            }
            p_names = [
                _display_name(raw, pid_map.get(raw), player_names, used_names)
                for raw in stand_row
            ]
            partner_txt = " & ".join(p_names)
        runs, balls = ev["runs"], ev["balls"]
        own_sr = round(100 * runs / balls, 1) if balls else 0.0
        chase_r = chosen["history"].get("successful chase")
        rank_num = chase_r["rank"] if chase_r else 3
        denom = chase_r["denominator"] if chase_r else 0
        fmt_plain = _plain_innings_scope(meta)
        first_team, second_team = inns[0]["team"], inns[1]["team"]
        headline = f"{first_team} made {inns[0]['runs']}. {second_team} needed {cb['overs_used']} overs."
        s1 = {
            "title": headline,
            "value": f"{runs}",
            "unit": f"off {balls} balls · {player}",
            "detail": (
                f"{cb['boundary_runs']} runs in boundaries ({ev['fours']} fours, {ev['sixes']} sixes) "
                f"as {second_team} chased {cb['target']} with {cb['balls_left']} balls left."
            ),
            "period": day,
            "scope_label": scope_label,
            "text": (
                f"{throwback_prefix}{first_team} made {inns[0]['runs']}. {second_team} needed just {cb['overs_used']} overs — "
                f"{player} smashed {runs} off {balls} ({cb['boundary_runs']} in boundaries) with {cb['balls_left']} balls left."
            ),
        }
        stand_pct = round(100 * cb["best_stand_runs"] / inns[1]["runs"])
        s2 = {
            "title": "The decisive stand",
            "value": f"{cb['best_stand_runs']}",
            "unit": f"off {cb['best_stand_balls']} balls · {partner_txt or second_team}",
            "detail": (
                f"A stand of {cb['best_stand_runs']} supplied {stand_pct}% of "
                f"{rr._possessive(second_team)} {inns[1]['runs']} against {first_team}."
            ),
            "period": day,
            "scope_label": scope_label,
            "text": (
                f"{partner_txt or second_team} put on {cb['best_stand_runs']} off {cb['best_stand_balls']} balls "
                f"— {stand_pct}% of {rr._possessive(second_team)} chase."
            ),
        }
        higher_str = _join_list_draft(
            [
                f"{h['player']} ({h['runs']} off {h['balls']}, chasing {h['target']})"
                for h in hr
            ]
        )
        sr_note = (
            f" {player}'s strike rate ({own_sr:.1f}) was faster than both."
            if ev.get("highest_sr_among_top") and len(hr) == 2
            else f" {player} struck at {own_sr:.1f}."
        )
        if ev.get("highest_sr_among_top") and rank_num == 3:
            s3_title = "Faster than #1 and #2"
        elif ev.get("highest_sr_among_top") and rank_num == 2:
            s3_title = "Faster than #1"
        else:
            s3_title = "Rare company"
        s3 = {
            "title": s3_title,
            "value": f"#{rank_num}",
            "unit": f"of {denom:,} successful-chase innings",
            "detail": (
                f"Only {higher_str} scored more in recorded {fmt_plain} successful-chase innings.{sr_note}"
            ),
            "period": day,
            "scope_label": scope_label,
            "text": (
                f"Ranked #{rank_num} of {denom:,} recorded {fmt_plain} successful-chase innings — "
                f"behind only {higher_str}.{sr_note}"
            ),
        }
        s4 = _result_slide(meta, margin, short_comp, comp, day, is_throwback)
        slides = [s1] if single else [s1, s2, s3, s4]
        return _finalize_story(
            meta, eyebrow, headline, chosen["angle"], "archive_chase", slides,
            used_names, today, single=single, peer_matches=denom - 1 if denom else 0, archive_story=True,
        )

    if topic == "individual_score" and ev.get("share", 0) >= 60.0:
        pid = chosen["player_id"]
        bat_row = db.execute(
            "SELECT player, outs FROM figures WHERE match_id=? AND player_id=? LIMIT 1",
            (meta["match_id"], pid),
        ).fetchone()
        player = _display_name(bat_row[0] if bat_row else "", pid, player_names, used_names)
        star = "*" if (bat_row and bat_row[1] == 0) else ""
        runs, balls = ev["runs"], ev["balls"]
        share = ev["share"]
        inn_no = ev["innings"]
        inn_obj = next((x for x in inns if x["number"] == inn_no), inns[-1])
        team_disp = _short_team(inn_obj["team"])
        rest_all = inn_obj["runs"] - runs
        s1 = {
            "title": f"{player} · {share:g}% of the total",
            "value": f"{runs}{star}",
            "unit": f"of {rr._possessive(team_disp)} {inn_obj['runs']} ({balls} balls)",
            "detail": (
                f"Everyone else, including {ev['extras']} extras, added just {rest_all}. "
                f"{ev['fours']} fours and {ev['sixes']} sixes accounted for {4 * ev['fours'] + 6 * ev['sixes']} runs."
            ),
            "period": day,
            "scope_label": scope_label,
            "text": (
                f"{throwback_prefix}One batter scored {share:g}% of the team total — "
                f"{player} made {runs}{star} off {balls} as {team_disp} finished on {_innings_score(inn_obj)}. "
                f"Everyone else, including {ev['extras']} extras, added just {rest_all}."
            ),
        }
        s2 = _result_slide(meta, margin, short_comp, comp, day, is_throwback)
        slides = [s1] if single else [s1, s2]
        return _finalize_story(
            meta, eyebrow, chosen["headline"], chosen["angle"], "dominant_share", slides,
            used_names, today, single=single, peer_matches=0, archive_story=True,
        )
    return None


def _join_list_draft(items):
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def compose(db, match_id, archives, *, today=None, single=False, player_names=None, topic=None):
    """Build a deterministic A2.2-compatible story payload from critical or archive research."""
    today = today or india_today()
    meta = ci.load_match_meta(db, match_id)
    if not meta:
        raise ValueError(f"Match {match_id} not found in catalog")
    if meta["date"] >= today.isoformat():
        raise ValueError("Only completed historical matches before today can be exported")
    docs = dict(sources({match_id: meta["sha256"]}, archives))
    doc = docs.get(match_id)
    if not doc:
        raise ValueError(f"Verified source archive missing for match {match_id}")
    city = (doc.get("info") or {}).get("city")
    venue = meta.get("venue") or ""
    if city and venue and city.lower() not in venue.lower():
        meta = {**meta, "venue": f"{venue}, {city}"}

    # Archive combined stories (three centuries + 5-fer, opposing spells, chase dominance, dominant share)
    if topic in ("multi_century", "opposing_spells", "archive_chase", "dominant_share"):
        arch = _archive_story(db, meta, archives, today, player_names=player_names, single=single, requested_topic=topic)
        if arch:
            return arch
        raise ValueError(f"No qualifying {topic} archive story for match {match_id}")

    model = ci._cached_model(db, meta, {})
    bundle = ci.bundle_match(db, meta, ci.CriticalRules(), doc=doc, model=model)

    # Prefer rich archive combined stories unless this match has a flagship BBL/competition record or WPA turning point.
    if topic is None and (
        not bundle
        or (not bundle.get("is_record") and bundle["quick_post"]["topic"] != "turning_point_wpa")
    ):
        arch = _archive_story(db, meta, archives, today, player_names=player_names, single=single)
        if arch:
            return arch

    if meta.get("stage") == "Final":
        final_chase = _unbeaten_chase_story(db, meta, today, player_names=player_names)
        if final_chase and (
            not bundle
            or (
                not bundle.get("is_record")
                and bundle["quick_post"]["topic"] != "turning_point_wpa"
            )
        ):
            return final_chase
    if not bundle or not bundle["copy_hygiene"]["ok"]:
        fallback = _unbeaten_chase_story(db, meta, today, player_names=player_names)
        if fallback:
            return fallback
        raise ValueError(f"No qualifying critical insight for match {match_id}")

    used_names = {}
    name_map_full = _build_name_map(db, match_id, player_names=player_names)
    simple_name_map = {raw: full for raw, (full, _) in name_map_full.items()}
    margin = _match_margin(meta)
    is_throwback, throwback_prefix, eyebrow = _age_labels(
        meta["date"], today, bundle["competition"], is_final=meta.get("stage") == "Final"
    )

    finding_by_key = {}
    for f in bundle["findings"]:
        finding_by_key.setdefault((f["topic"], f["headline"]), f)

    cards = bundle["deep_thread"]["cards"]
    if single or len(cards) < 3:
        lead_f = bundle["findings"][0]
        lead_card = {
            "card": 1,
            "role": "Lead hook",
            "title": bundle["quick_post"]["headline"],
            "body": bundle["quick_post"]["text"],
            "topic": bundle["quick_post"]["topic"],
        }
        s = _slide_from_card(
            lead_card, lead_f, bundle, meta, margin, throwback_prefix, simple_name_map,
            is_throwback=is_throwback, player_names=player_names, used_names=used_names,
        )
        s["page"] = 1
        if margin and margin not in s["detail"]:
            s["detail"] = f"{s['detail']} {margin}."
        if margin and margin not in s["text"]:
            s["text"] = f"{s['text']} {margin}."
        slides = [s]
    else:
        slides = []
        for idx, card in enumerate(cards, 1):
            f = finding_by_key.get((card["topic"], card["title"]))
            tag = throwback_prefix if idx == 1 else ""
            s = _slide_from_card(
                card, f, bundle, meta, margin, tag, simple_name_map,
                is_throwback=is_throwback, player_names=player_names, used_names=used_names,
            )
            s["page"] = idx
            slides.append(s)

    # Track any player_names substituted through headline/title string replacement as well.
    headline = _replace_with_tracking(bundle["quick_post"]["headline"], name_map_full, player_names, used_names)
    for card in cards:
        _replace_with_tracking(card.get("title", ""), name_map_full, player_names, used_names)

    thread = len(slides) > 1
    posts = []
    for i, s in enumerate(slides, 1):
        suffix = ""
        if i == len(slides):
            suffix += X_CREDIT
        if thread:
            suffix += f"\n\n{i}/{len(slides)}"
        posts.append(_trim_to_x(s["text"], suffix, limit=280))

    ig_lines = [s["text"] for s in slides]
    if not thread and margin and not any(margin in line for line in ig_lines):
        ig_lines.append(f"{bundle['scoreline']}. {margin}.")
    ig_lines.append(f"{meta['venue']} · {bundle['date']}.")
    instagram = "\n\n".join(ig_lines) + "\n\n" + CREDIT + "\n#CricketStats"
    if len(instagram) > 2200:
        instagram = instagram[:2190].rsplit(" ", 1)[0] + "..."

    data = {
        "name": headline,
        "competition": eyebrow,
        "date": bundle["date"],
        "match_id": match_id,
        "sha256": meta["sha256"],
        "slides": slides,
        "posts": posts,
        "instagram": instagram,
        "selection": {
            "automatic": False,
            "format": "thread" if thread else "single",
            "reason": bundle["quick_post"]["basis"],
        },
        "critical_draft": {
            "match_id": match_id,
            "sha256": meta["sha256"],
            "topic": bundle["quick_post"]["topic"],
            "single": bool(single),
            "as_of": today.isoformat(),
            **({"player_names": dict(sorted(used_names.items()))} if used_names else {}),
        },
        "evidence": [
            {
                "match_id": match_id,
                "sha256": meta["sha256"],
                "date": bundle["date"],
                "topic": bundle["quick_post"]["topic"],
                "scoreline": bundle["scoreline"],
                "peer_matches": len(bundle.get("peer_match_ids") or []),
            }
        ],
    }
    validate_slides(data)
    return data


def export_match(root, match_id, out, *, channel="msedge", brand_dir=None, single=False, today=None, names_path=None, topic=None):
    """Compose and render an A2.2 critical-insight or combined archive draft into a new local folder."""
    root = Path(root)
    out = Path(out)
    if out.exists():
        raise ValueError("Choose a new output folder")
    archives = sorted((root / "landing").glob("*/source.zip"), key=lambda p: (-p.stat().st_size, str(p)))
    if not archives:
        raise ValueError("Local Cricsheet source archives required")
    player_names = load_player_names(names_path if names_path else root / "player-names.json")
    with closing(sqlite3.connect((root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        data = compose(db, match_id, archives, today=today, single=single, player_names=player_names, topic=topic)
    render_series(data, out, channel, brand_dir=brand_dir)
    return {
        "match_id": match_id,
        "topic": data["critical_draft"]["topic"],
        "headline": data["name"],
        "slides": len(data["slides"]),
        "verified_player_names": sorted(data["critical_draft"].get("player_names", {})),
        "local_draft": str(out),
        "status": "pending owner review",
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("match_id", help="Catalog match ID")
    p.add_argument("--out", type=Path, required=True, help="New local draft directory")
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--names", type=Path, help="Optional verified player-names.json path (default data/player-names.json)")
    p.add_argument("--topic", help="Optional explicit story topic (e.g. multi_century, opposing_spells, archive_chase, dominant_share)")
    p.add_argument("--single", action="store_true", help="Render a single hero card instead of a thread")
    p.add_argument("--channel", default="msedge")
    p.add_argument("--brand-dir", type=Path)
    args = p.parse_args(argv)
    try:
        res = export_match(
            args.root, args.match_id, args.out,
            channel=args.channel, brand_dir=args.brand_dir, single=args.single,
            names_path=args.names, topic=args.topic,
        )
        print(json.dumps(res, indent=2))
    except (OSError, ValueError, KeyError, sqlite3.Error, BadZipFile) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
