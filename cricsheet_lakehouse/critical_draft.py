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
from .discover import sources
from .series import export as render_series
from .social import CREDIT
from .timing import india_today


def _x_weight(text):
    return sum(2 if ord(ch) > 127 else 1 for ch in text)


def _trim_to_x(body, suffix="", limit=280):
    """Trim sentence-cleanly so body + suffix fits within X's conservative 280-char budget."""
    full = body + suffix
    if _x_weight(full) <= limit:
        return full
    # Drop trailing sentences until it fits.
    sentences = [s.strip() for s in body.split(". ") if s.strip()]
    while len(sentences) > 1:
        sentences.pop()
        cand = ". ".join(sentences)
        if not cand.endswith((".", "!", "?")):
            cand += "."
        if _x_weight(cand + suffix) <= limit:
            return cand + suffix
    # Fallback hard trim on word boundary.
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
    if winner == first["team"]:
        diff = first["runs"] - second["runs"]
        return f"{winner} won by {diff} {'run' if diff == 1 else 'runs'}"
    wkts = 10 - second["wickets"]
    return f"{winner} won by {wkts} {'wicket' if wkts == 1 else 'wickets'}"


def _short_comp(comp):
    return {
        "Big Bash League": "BBL",
        "Indian Premier League": "IPL",
        "Women's Big Bash League": "WBBL",
        "Women's Premier League": "WPL",
        "International League T20": "ILT20",
        "ICC Women's T20 World Cup": "Women's T20 WC",
        "ICC Men's T20 World Cup": "Men's T20 WC",
    }.get(comp, comp)


def _slide_from_card(card, finding, bundle, meta, margin, throwback_tag):
    """Turn one critical thread card into an A2.2 slide dict + natural prose post."""
    topic = card["topic"]
    comp = bundle["competition"]
    short_comp = _short_comp(comp)
    day = bundle["date"]
    calc = (finding or {}).get("calculation") or {}

    if topic == "impact_above_expected" and calc.get("role") == "batting":
        player = calc["player"]
        runs = calc["runs"]
        balls = calc["balls"]
        star = "*" if calc.get("not_out") else ""
        rae = calc["rae"]
        xruns = calc["expected_runs"]
        top_pct = calc["top_pct"]
        hist_n = calc["historical_sample"]
        opp = calc["opponent"]
        if calc.get("is_record"):
            comp_n = calc["competition_matches"]
            title = f"{player} · Highest {short_comp} score"
            value = f"{runs}{star}"
            unit = f"off {balls} balls · {rae:+.1f} vs expected"
            detail = (
                f"Highest score in {comp_n:,} recorded {short_comp} matches. "
                f"Expected score in those states: {xruns:.1f} (top {top_pct:.1f}% of {hist_n:,} innings)."
            )
            post = (
                f"{throwback_tag}{player} made {runs}{star} off {balls} vs {opp} ({day}) — "
                f"the highest score in {comp_n:,} recorded {short_comp} matches. "
                f"Expected in those states: {xruns:.1f} ({rae:+.1f} above expected, top {top_pct:.1f}%)."
            )
        else:
            title = f"{player} vs {opp}"
            value = f"{runs}{star}"
            unit = f"off {balls} balls · {rae:+.1f} vs expected"
            detail = (
                f"Expected score in those states: {xruns:.1f}. "
                f"Top {top_pct:.1f}% of {hist_n:,} earlier innings (venue par {calc['venue_par']})."
            )
            post = (
                f"{throwback_tag}{player} hit {runs}{star} off {balls} vs {opp} ({day}) — "
                f"{rae:+.1f} above the {xruns:.1f} expected in those states "
                f"(top {top_pct:.1f}% of {hist_n:,} earlier innings)."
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
        player = calc["player"]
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
            f"Allowed {runs_a} vs {xruns:.1f} expected and took {wkts} wickets "
            f"(top {top_pct:.1f}% of {calc['historical_sample']:,} earlier spells)."
        )
        post = (
            f"{throwback_tag}{player} saved {impact:+.1f} runs above expected vs {calc['opponent']} ({day}): "
            f"{wkts}/{runs_a} in {legal} balls vs {xruns:.1f} expected (top {top_pct:.1f}%)."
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
        actors = calc.get("actors") or {}
        hero = calc.get("hero") or {}
        hero_str = ""
        if hero and hero.get("runs", 0) >= 40 and tp["batting_team"] == winner:
            star = "*" if hero.get("not_out") else ""
            hero_str = f" {hero['player']} finished {hero['runs']}{star} off {hero['balls']}."
        title = card["title"]
        if len(title) > 46:
            title = f"Over {ov} turned the chase" if tp["innings"] == 2 else f"Over {ov} swung the match"
        value = f"{w_before * 100:.0f}% → {w_after * 100:.0f}%"
        unit = f"+{swing:.1f} pts win prob · {tp['runs']}/{tp['wickets']} in over {ov}"
        detail = (
            f"{card['title']}.{hero_str} "
            f"Larger swing than {calc['swing_percentile']:.1f}% of {calc['train_matches']:,} earlier {calc['scope_label']} matches."
        )
        post = (
            f"{throwback_tag}{card['title']} ({day}). "
            f"{winner}'s model win probability moved from {w_before * 100:.0f}% to {w_after * 100:.0f}% "
            f"(+{swing:.1f} pts).{hero_str}"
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
        role = card["role"]
        title = f"{role} · Overs {lo}-{hi}" if role not in ("Lead hook", "Supporting mechanism") else card["title"]
        value = f"{runs}/{wkts}"
        unit = f"{diff:+g} vs {med:g} median · overs {lo}-{hi}"
        rare_txt = f"None of {n_peers}" if hits == 0 else f"Only {hits} of {n_peers}"
        detail = (
            f"{calc['team']} made {runs}/{wkts} from {calc['start_score']}/{calc['start_wickets']}. "
            f"{rare_txt} earlier comparable {calc['scope']} innings went {'higher' if above else 'lower'}."
        )
        post = (
            f"{throwback_tag}{card['title']} ({day}): {calc['team']} made {runs}/{wkts} in overs {lo}-{hi} "
            f"vs a {med:g} median ({diff:+g} vs par; {rare_txt.lower()} earlier innings matched it)."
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
        hi = pctx["high_rrr_10_plus"]
        cm = pctx["calm_rrr_6_to_10"]
        title = f"{pctx['player']} at 10+ required"
        value = f"{hi['sr']:.1f} SR"
        unit = f"{pctx['sr_delta']:+.1f} vs {cm['sr']:.1f} at 6-10 RRR"
        bpd_hi = f"{hi['balls'] / hi['outs']:.1f}" if hi["outs"] else "-"
        bpd_cm = f"{cm['balls'] / cm['outs']:.1f}" if cm["outs"] else "-"
        detail = (
            f"{hi['runs']} off {hi['balls']} ({hi['outs']} outs, 1 every {bpd_hi} balls) at 10+ RRR, "
            f"vs {cm['runs']} off {cm['balls']} ({cm['outs']} outs, 1 every {bpd_cm} balls) at 6-10."
        )
        post = (
            f"{pctx['player']} at 10+ required before {day}: {hi['sr']:.1f} SR ({hi['runs']} off {hi['balls']}, "
            f"{hi['outs']} outs) vs {cm['sr']:.1f} SR at 6-10 ({cm['outs']} outs in {cm['balls']} balls)."
        )
        return {
            "title": title,
            "value": value,
            "unit": unit,
            "detail": detail,
            "period": pctx["date_range"],
            "scope_label": pctx["scope"],
            "text": post,
        }

    # Provenance / final match summary slide (distinct title, compact score hero, margin subtitle)
    inns = [i for i in meta.get("innings", []) if i.get("runs") is not None]
    title = f"{meta['team1']} vs {meta['team2']}"
    if len(inns) == 2:
        value = f"{inns[0]['runs']}/{inns[0]['wickets']} vs {inns[1]['runs']}/{inns[1]['wickets']}"
    else:
        value = day
    unit = margin or bundle["scoreline"]
    peer_n = len(bundle.get("peer_match_ids") or [])
    detail = (
        f"{meta['venue']} · {day}. "
        + (f"Baselines use {peer_n} strictly earlier peer matches. " if peer_n else "")
        + "Descriptive historical evidence only."
    )
    post = f"Final: {bundle['scoreline']} at {meta['venue']} ({day}). {margin}." if margin else f"{bundle['scoreline']} at {meta['venue']} ({day})."
    return {
        "title": title,
        "value": value,
        "unit": unit,
        "detail": detail,
        "period": day,
        "scope_label": comp,
        "text": post,
    }


def _unbeaten_chase_story(db, meta, today):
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
        """SELECT player, runs, balls, outs FROM figures
           WHERE match_id=? AND number=2 AND batted=1
           ORDER BY runs DESC, balls ASC""",
        (meta["match_id"],),
    ).fetchall()
    if len(batters) < 2:
        return None
    b1, b2 = batters[0], batters[1]
    s1 = f"{b1[1]}{'*' if b1[3] == 0 else ''}"
    s2 = f"{b2[1]}{'*' if b2[3] == 0 else ''}"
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
    age_days = (today - date.fromisoformat(day)).days
    is_throwback = age_days > 30
    year = day[:4]
    throwback_tag = f"Throwback ({year}): " if is_throwback else ""
    eyebrow = (
        f"{comp} · Final"
        if is_final and not is_throwback
        else f"{comp} · Throwback ({year})"
        if is_throwback
        else comp
    )
    final_bit = f" to win the {short_comp} final and the title" if is_final else ""
    headline = (
        f"{b1[0]} ({s1}) & {b2[0]} ({s2}) sealed the {short_comp} final by 10 wickets"
        if is_final
        else f"{b1[0]} ({s1}) & {b2[0]} ({s2}) chased {second['runs']} by 10 wickets"
    )
    detail = (
        f"{first['team']} made {first['runs']}/{first['wickets']}. "
        f"{b1[0]} ({s1} off {b1[2]}) and {b2[0]} ({s2} off {b2[2]}) chased {second['runs']}"
        f"{final_bit} by 10 wickets{spare}."
    )
    post = (
        f"{throwback_tag}{first['team']} made {first['runs']}/{first['wickets']}. "
        f"{b1[0]} ({s1}) and {b2[0]} ({s2}) chased {second['runs']}{final_bit} "
        f"by 10 wickets{spare} ({day})."
    )
    slide = {
        "title": f"{b1[0]} & {b2[0]}",
        "value": f"{second['runs']}*",
        "unit": (
            f"unbroken chase · 10-wicket title win"
            if is_final
            else f"unbroken chase · 10-wicket win"
        ),
        "detail": detail,
        "period": day,
        "scope_label": f"{first['team']} vs {second['team']}",
        "text": post,
    }
    x_post = _trim_to_x(
        post, "\n\nData: Cricsheet https://cricsheet.org/ (ODC-By 1.0)", limit=280
    )
    instagram = f"{detail}\n\n{meta['venue']} · {day}.\n\n{CREDIT}\n#CricketStats"
    return {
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


def compose(db, match_id, archives, *, today=None, single=False):
    """Build a deterministic A2.2-compatible story payload from critical_insights.bundle_match."""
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

    model = ci._cached_model(db, meta, {})
    bundle = ci.bundle_match(db, meta, ci.CriticalRules(), doc=doc, model=model)
    if meta.get("stage") == "Final":
        final_chase = _unbeaten_chase_story(db, meta, today)
        if final_chase and (
            not bundle
            or (
                not bundle.get("is_record")
                and bundle["quick_post"]["topic"] != "turning_point_wpa"
            )
        ):
            return final_chase
    if not bundle or not bundle["copy_hygiene"]["ok"]:
        fallback = _unbeaten_chase_story(db, meta, today)
        if fallback:
            return fallback
        raise ValueError(f"No qualifying critical insight for match {match_id}")

    margin = _match_margin(meta)
    age_days = (today - date.fromisoformat(meta["date"])).days
    is_throwback = age_days > 30
    year = meta["date"][:4]
    throwback_tag = f"Throwback ({year}): " if is_throwback else ""
    eyebrow = f"{bundle['competition']} · Throwback ({year})" if is_throwback else bundle["competition"]

    # Map each thread card back to its source finding for exact hero numbers.
    finding_by_key = {}
    for f in bundle["findings"]:
        finding_by_key.setdefault((f["topic"], f["headline"]), f)

    cards = bundle["deep_thread"]["cards"]
    if single or len(cards) < 3:
        # Single-card post uses the lead hook card and appends match margin cleanly.
        lead_f = bundle["findings"][0]
        lead_card = {
            "card": 1,
            "role": "Lead hook",
            "title": bundle["quick_post"]["headline"],
            "body": bundle["quick_post"]["text"],
            "topic": bundle["quick_post"]["topic"],
        }
        s = _slide_from_card(lead_card, lead_f, bundle, meta, margin, throwback_tag)
        if margin and margin not in s["detail"]:
            s["detail"] = f"{s['detail']} {margin}."
        if margin and margin not in s["text"]:
            s["text"] = f"{s['text']} {margin}."
        slides = [s]
    else:
        slides = []
        for idx, card in enumerate(cards):
            f = finding_by_key.get((card["topic"], card["title"]))
            tag = throwback_tag if idx == 0 else ""
            slides.append(_slide_from_card(card, f, bundle, meta, margin, tag))

    thread = len(slides) > 1
    posts = []
    for i, s in enumerate(slides, 1):
        suffix = ""
        if i == len(slides):
            suffix += "\n\nData: Cricsheet https://cricsheet.org/ (ODC-By 1.0)"
        if thread:
            suffix += f"\n\n{i}/{len(slides)}"
        posts.append(_trim_to_x(s["text"], suffix, limit=280))

    ig_lines = [s["text"] for s in slides]
    if margin and not any(margin in line for line in ig_lines):
        ig_lines.append(f"{bundle['scoreline']}. {margin}.")
    instagram = "\n\n".join(ig_lines) + "\n\n" + CREDIT + "\n#CricketStats"
    if len(instagram) > 2200:
        instagram = instagram[:2190].rsplit(" ", 1)[0] + "..."

    return {
        "name": bundle["quick_post"]["headline"],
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


def export_match(root, match_id, out, *, channel="msedge", brand_dir=None, single=False, today=None):
    """Compose and render an A2.2 critical-insight draft into a new local folder."""
    out = Path(out)
    if out.exists():
        raise ValueError("Choose a new output folder")
    archives = sorted((root / "landing").glob("*/source.zip"), key=lambda p: (-p.stat().st_size, str(p)))
    if not archives:
        raise ValueError("Local Cricsheet source archives required")
    with closing(sqlite3.connect((root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        data = compose(db, match_id, archives, today=today, single=single)
    render_series(data, out, channel, brand_dir=brand_dir)
    return {
        "match_id": match_id,
        "headline": data["name"],
        "slides": len(data["slides"]),
        "local_draft": str(out),
        "status": "pending owner review",
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("match_id", help="Catalog match ID")
    p.add_argument("--out", type=Path, required=True, help="New local draft directory")
    p.add_argument("--root", type=Path, default=Path("data"))
    p.add_argument("--single", action="store_true", help="Render a single hero card instead of a thread")
    p.add_argument("--channel", default="msedge")
    p.add_argument("--brand-dir", type=Path)
    args = p.parse_args(argv)
    try:
        res = export_match(
            args.root, args.match_id, args.out,
            channel=args.channel, brand_dir=args.brand_dir, single=args.single,
        )
        print(json.dumps(res, indent=2))
    except (OSError, ValueError, KeyError, sqlite3.Error, BadZipFile) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
