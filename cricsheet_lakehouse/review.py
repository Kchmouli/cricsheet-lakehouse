"""Create a read-only local snapshot of social approval states."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing, nullcontext
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path
from urllib.parse import quote

from .approval import REVIEW_ERRORS, check, claim_keys, snapshot, status
from .brand import has_brand
from .context import METRICS
from .eligibility import aggregate_restriction

LABELS = {
    "pending": "Pending",
    "approve": "Approved",
    "changes": "Changes requested",
    "defer": "Deferred",
    "reject": "Rejected",
    "changed": "Edited since decision",
    "revoke": "Revoked",
    "published": "Published",
    "missing": "Incomplete export",
    "over": "Over text budget",
    "blocked": "Check blocked",
}
MARKER = "<!doctype html><!-- lakehouse review -->"


def folders(root):
    found = {}
    for path in root.rglob("calendar.json"):
        for day in json.loads(path.read_text(encoding="utf-8")):
            for item in day["drafts"]:
                folder = path.parent / f"{day['date']}-{item['slot']}"
                if folder.resolve().is_relative_to(root.resolve()):
                    found[folder] = day["date"]
    for path in root.rglob("story.json"):
        if path.resolve().is_relative_to(root.resolve()):
            found[path.parent] = ""
    for path in root.rglob("*-portrait.png"):
        if path.resolve().is_relative_to(root.resolve()):
            found.setdefault(path.parent, "")
    return sorted(found.items(), key=lambda pair: (not pair[1], pair[1], str(pair[0])))


def validation(folder, platform, ledger, version, state):
    try:
        result = check(folder, platform, ledger)
        if result["version"] != version or result["decision"] != state:
            return "blocked", ["Draft or decision changed during review. Rebuild the page."]
    except REVIEW_ERRORS:
        return "blocked", ["Could not verify this export. Run the individual check."]
    issues = result["blockers"] + result.get("warnings", [])
    dates = result.get("evidence_dates", [])
    level = "blocked" if result["blockers"] else "warning" if issues else "passed"
    if dates:
        issues.append("Evidence dates: " + ", ".join(dates))
    return level, issues


def restricted_story(entry):
    scope = entry.get("coverage") or entry.get("scope") or {}
    if isinstance(scope, str) and entry.get("wpl_draft", {}).get("engine") == 6:
        scope = {}
    story = entry.get("story") or {}
    return scope.get("research_only") or (
        story.get("topic") in METRICS and aggregate_restriction(scope)
    )


def tile(root, folder, day, db, inventory, verify_log=None, results=None):
    label = folder.relative_to(root).as_posix()
    url = quote(label)
    group = escape(label.partition("/")[0])
    try:
        version, names = snapshot(folder, "x")
        data = json.loads(
            next(p for p in folder.iterdir() if p.suffix.lower() == ".json").read_text(
                encoding="utf-8"
            )
        )
        evidence = data.get("evidence")
        if restricted_story(data) or (
            isinstance(evidence, list) and any(restricted_story(entry) for entry in evidence)
        ):
            return ""
        images = sorted(folder.glob("*.png"))
        captions = {
            p: "\n\n".join((folder / n).read_text(encoding="utf-8") for n in files)
            for p, files in [
                ("x", names),
                (
                    "instagram",
                    ["instagram.txt"] if (folder / "story.json").exists() else names,
                ),
            ]
        }
        if "recap" in data:
            keys = claim_keys(data["evidence"]["leads"])
        elif "match_id" in data:
            keys = {"match:" + data["match_id"]}
        elif "story" in data:
            keys = {data["story"]["id"]}
        else:
            keys = {e["story"]["id"] for e in data.get("evidence", [])}
        assigned = data.get("coverage", {}).get("schedule", {}).get("date", day)
        if "evidence" in data and "recap" not in data and not day:
            assigned = data.get("date", "")
        states = {
            p: status(db, folder, p, version) if db else "pending" for p in captions
        }
    except (ValueError, KeyError, OSError, TypeError, AttributeError, StopIteration):
        return ""
    if not version or not images or any(not text.strip() for text in captions.values()):
        return ""
    checks = {p: ("unchecked", []) for p in states}
    eligible = states.copy()
    for platform, caption in captions.items():
        limit = 280 if platform == "x" else 2200
        texts = (
            [(folder / n).read_text(encoding="utf-8") for n in names]
            if platform == "x"
            else [caption]
        )
        if any(
            sum(2 if platform == "x" and ord(ch) > 127 else 1 for ch in t) > limit
            for t in texts
        ):
            eligible[platform] = "over"
        if verify_log is not None:
            checks[platform] = validation(folder, platform, verify_log, version, states[platform])
        level, notes = checks[platform]
        if eligible[platform] == "over":
            checks[platform] = ("blocked", ["Over text budget", *notes])
        elif level == "blocked" and states[platform] == "approve":
            eligible[platform] = "blocked"
    if results is not None:
        results[folder] = checks
    if all(level == "blocked" for level, _ in checks.values()) and not any(
        "changed during review" in note for _, notes in checks.values() for note in notes
    ):
        return ""
    inventory[label] = (keys, eligible, assigned)
    artwork = "incomplete"
    modified = ""
    if images:
        artwork = "A2.2" if has_brand(folder) else "unverified"
        modified = datetime.fromtimestamp(max(p.stat().st_mtime for p in images)).date().isoformat()
    title = label.replace("/", " / ").replace("-", " ")
    subtitle = day or "Incomplete export"
    if version:
        story = data.get("story", {})
        first = captions["x"].splitlines()[0]
        title = story.get("headline") or data.get("name") or first
        if data.get("name") and " | " in first:
            title = f"{title} / {first.split(' | ', 1)[1]}"
        if story.get("player") and not story.get("headline"):
            title = f"{story['player']} / {story.get('topic', '').replace('_', ' ').title()}"
        subtitle = ("Planned for " + day) if day else data.get("competition") or data.get("date") or label.partition("/")[0]
    cfg = data.get("wpl_draft", {})
    if not isinstance(cfg, dict):
        return ""
    campaign = str(data.get("campaign", ""))
    edition = campaign + " · v" + str(cfg.get("engine", "")) if campaign else ""
    competition = str(data.get("competition", "")).split(" · ")[0]
    if cfg and not edition:
        edition = "WPL 2027 · v2"
        competition = "WPL"
    parts = [(
        f'<article hidden data-campaign="{escape(edition)}" data-comp="{escape(competition)}" data-deck="{escape(str(cfg.get("deck_id", "")))}" data-art="{artwork}" data-modified="{modified}" data-version="{version[:12]}" data-folder="{escape(label)}" data-group="{group}" data-x="{states["x"]}" data-instagram="{states["instagram"]}">'
        f'<small class="meta">{escape(str(subtitle))}</small><h2>{escape(str(title))}</h2><div class="spread"><section>'
    )]
    if images:
        label_art = "CricByNumbers A2.2" if artwork == "A2.2" else "Older or unverified artwork"
        parts.append(f'<div class="art">{label_art} &middot; Image modified {modified}</div>')
        parts.append('<div class="images">')
        for index, img in enumerate(images):
            slides = data.get("slides", [])
            alt = slides[index].get("alt", img.name) if index < len(slides) and isinstance(slides[index], dict) else img.name
            link = f"{url}/{quote(img.name)}"
            parts.append(
                f'<a href="{link}" target="_blank" rel="noopener"><img loading="lazy" alt="{escape(alt)}" src="{link}"></a>'
            )
        parts.append("</div>")
        if data.get("x_media"):
            mapping = " · ".join(f"Post {i} uses slides {', '.join(map(str, g))}" for i, g in enumerate(data["x_media"], 1))
            parts.append(f"<small>X media · {escape(mapping)}</small>")
        if edition:
            parts.append('<div class="thumbs"></div>')
        if cfg.get("engine") and isinstance(cfg.get("retrieved"), str) and isinstance(data.get("findings"), list):
            parts.append(f'<small class="fresh" data-time="{escape(cfg["retrieved"])}">Registry checked {escape(cfg["retrieved"][:10])}</small>')
            parts.append("<details><summary>Findings and samples</summary>")
            for f in data["findings"]:
                if not isinstance(f, dict) or not all(k in f for k in ("id", "unit", "sample", "kind", "uncertainty", "comparison_group", "values")):
                    parts.append("<p>Incomplete finding. Check the source export.</p>")
                    continue
                parts.append(f'<p><b>{escape(f["id"])}</b> · {escape(f["kind"])} · {escape(str(f["sample"]))} matches · {escape(f["uncertainty"])}</p><small>{escape(str(f["comparison_group"]))} · {escape(str([round(x, 3) if x is not None else None for x in f["values"]]))} {escape(f["unit"])}</small>')
            parts.append("</details>")
    else:
        parts.append("<p>Render complete graphics and captions before review.</p>")
    parts.append('</section><section class="copy">')
    for p, title in [("x", "X"), ("instagram", "Instagram")]:
        state = states[p]
        level, notes = checks[p]
        badge = {"passed": "Check passed", "unchecked": "Not checked",
                 "blocked": "Blocked", "warning": "Review warning"}[level]
        messages = "".join(f"<li>{escape(note)}</li>" for note in notes)
        parts.append(
            f'<section class="{p}" data-check="{level}"><div class="badges">'
            f'<span class="{state}">{LABELS[state]}</span><small class="{level}">{badge}</small></div>'
            + (f"<ul>{messages}</ul>" if messages else "")
            + (
                f'<div class="row"><h3>{title} caption</h3><button class="copy-cap" type="button">Copy caption</button></div><p>{escape(captions[p])}</p>'
                if captions
                else ""
            )
            + '</section>'
        )
    parts.append('</section></div>')
    if version:
        evidence = next(p for p in folder.iterdir() if p.suffix.lower() == ".json")
        parts.append(
            f'<footer><a href="{url}/{quote(evidence.name)}" target="_blank" rel="noopener">View evidence</a> &middot; {escape(label)} &middot; {version[:12]}</footer>'
        )
    parts.append("</article>")
    return "".join(parts)


def readiness(plan, inventory):
    start = date.fromisoformat(plan["start"])
    used = set()
    counts = Counter()
    lines = []
    for i in range(7 + len(plan["reserves"])):
        reserve = i >= 7
        day = (start + timedelta(days=i)).isoformat()
        label = plan["reserves"][i - 7] if reserve else plan["days"].get(day, "")
        keys, states, scheduled = inventory.get(label, (set(), {}, None))
        problem = None
        if not keys:
            problem = "Needs replacement" if label else "Unassigned"
        elif scheduled and (reserve or day != scheduled):
            problem = "Wrong date"
        elif keys & used:
            problem = "Duplicate"
        else:
            used.update(keys)
        cells = []
        for platform in ("x", "instagram"):
            state = states.get(platform, "missing")
            if not problem and state == "approve":
                counts[(platform, reserve)] += 1
            cells.append(
                f'<td class="{state if not problem else "missing"}">{problem or LABELS[state]}</td>'
            )
        name = "Backup" if reserve else day
        link = (
            f'<button data-target="{escape(label)}">{escape(label)}</button>'
            if label in inventory
            else escape(label or "Unassigned")
        )
        lines.append(f"<tr><th>{name}</th><td>{link}</td>{''.join(cells)}</tr>")
    summary = []
    for platform, title in (("x", "X"), ("instagram", "Instagram")):
        n = counts[platform, False]
        backups = counts[platform, True]
        summary.append(
            f"{title} &middot; {n} days approved &middot; {backups} backups approved"
        )
    return (
        '<section class="launch"><h2>Draft inventory</h2>'
        + "<br>".join(summary)
        + "<details><summary>Full plan</summary><table><tr><th>Date</th><th>Draft</th><th>X</th><th>Instagram</th></tr>"
        + "".join(lines)
        + "</table></details></section>"
    )


def ideas_panel(report):
    from .daily import pick_html
    from .editorial_rank import SERIES, VIEWS
    from .editorial_rank import series as item_series
    from .eligibility import team_key
    from .storycraft import MARKS, fingerprint

    picks = report["picks"]
    try:
        lag = (
            date.fromisoformat(str(report["posting_day"]))
            - date.fromisoformat(str(report["latest_catalog_date"]))
        ).days
    except ValueError:
        lag = None
    fixtures = report.get("fixture_context", [])
    items = picks + report.get("research_library", [])
    parts = [
        '<section id="ideas" hidden>',
        (f'<div class="deskHeader"><span>Research · {escape(str(report["posting_day"]))} IST</span>'
        f"<span>Catalog through {escape(str(report['latest_catalog_date']))}</span>"),
    ]
    if lag is None or lag > 1:
        warning = f"{lag} days behind" if lag is not None else "Coverage unknown"
        parts.append(f"<strong>{warning} · Verify milestones before use</strong>")
    parts.append(
        f"<span>{len(fixtures)} scheduled {'match' if len(fixtures) == 1 else 'matches'}</span></div>"
    )
    if not report["queue_available"]:
        parts.append(
            "<small>Recap queue unavailable. Saved matches are research only.</small>"
        )
    parts.append(
        '<div class="deskNav"><h2 id="deskTitle">Today’s strongest stories</h2>'
        '<button data-view="Upcoming fixtures">Upcoming matches</button>'
        '<button data-view="All research">Research explorer</button>'
        '<button data-view="Saved">Saved stories</button>'
        '<button data-view="Feedback">Editorial feedback</button></div>'
    )
    if picks:
        s_counts = Counter(p.get("series") or item_series(p) for p in picks)
        mix_str = " &middot; ".join(f"{escape(s)} {s_counts[s]}" for s in SERIES)
        parts.append(
            f"<small>Series mix (picks): {mix_str} (target 40% / 40% / 20%)</small>"
        )
    if fixtures:
        parts.append(
            '<div id="fixtureOptions" hidden><label>Match <select id="fixtureSelect"><option value="">All fixtures</option>'
        )
        for i, f in enumerate(fixtures):
            when = escape(str(f.get("date") or report["posting_day"]))
            parts.append(
                f'<option value="{i}">{when} · {escape(f["team"])} vs {escape(f["opponent"])} · {escape(f["gender"])} {escape(f["format"])}</option>'
            )
        parts.append(
            "</select></label> <small>Schedule supplied locally. Check dates, squads and availability.</small></div>"
        )
    sorts = (
        "Shortlist order",
        "Editorial value",
        "Historical significance",
        "Rarity",
        "Fixture relevance",
        "Most recent",
        "Most surprising",
        "Strongest matchup",
        "Unexplored stories",
    )
    parts.append(
        '<div class="researchTools"><label>Explore <select id="researchView">'
        + "".join(
            f"<option>{escape(v)}</option>"
            for v in (*VIEWS, "All research", "Feedback")
        )
        + '</select></label><label>Sort <select id="ideaSort">'
        + "".join(f'<option value="{i}">{v}</option>' for i, v in enumerate(sorts))
        + '</select></label><input id="ideaSearch" type="search" placeholder="Player, team or match ID" '
        'aria-label="Search research"><small id="researchCount" aria-live="polite"></small></div>'
    )
    if report.get("milestones"):
        stale = lag is None or lag > 1
        label = (
            "Milestone watch · verification needed"
            if stale
            else "Upcoming milestones in recorded matches"
        )
        parts.append(
            f'<details class="watch"><summary>{label} ({len(report["milestones"])})</summary>'
        )
        if stale:
            parts.append(
                "<p>Hold these leads until the catalog is refreshed. The gaps below are historical.</p>"
            )
        parts.append(
            "<small>Verify official totals and squad selection. Teams reflect the last recorded appearance.</small>"
        )
        for m in report["milestones"]:
            extra = "" if stale else m.get("double_context", "")
            parts.append(
                f"<p>{escape(m.get('priority', 'medium').upper())} · {escape(m['player'])} · {escape(m['team'])} · "
                f"{m['gap']} short of {m['target']:,} {escape(m['metric'])} in {escape(m['competition'] or m['format'])}. "
                f"{m['matches']} matches from {escape(m['first'])} to {escape(m['last'])}. {escape(extra)}</p>"
            )
        parts.append("</details>")
    if diag := report.get("advanced_diagnostics"):
        parts.append(
            '<details id="advancedBreakdown"><summary>Advanced discovery audit</summary>'
            f"<p>{diag.get('screened', 0)} matches screened, {diag.get('source_replays', 0)} source replays, "
            f"{diag.get('models', 0)} with a fitted model, {diag.get('no_signal', 0)} without a qualifying finding, "
            f"{diag.get('copy_holds', 0)} held for wording.</p>"
        )
        from .daily import comparison_table

        metrics = (
            "candidates",
            "evidence hold",
            "below floor",
            "qualified",
            "copy hold",
            "other angle",
            "capacity",
            "picks",
            "explorer",
        )
        parts.append(
            comparison_table(
                ("Route", *metrics),
                [
                    (k.replace("_", " "), *(v.get(m, 0) for m in metrics))
                    for k, v in sorted(diag.get("routes", {}).items())
                ],
            )
        )
        parts.append(
            "<small>Other angle means a different story led for that subject. Capacity includes mix adjustments and limits on the number of ideas displayed. The explorer keeps an example of each qualifying analysis where copy checks pass.</small></details>"
        )
    parts.append(
        '<div id="compareTray" hidden><b>Choose a second idea to compare</b> <button id="clearCompare">Clear</button></div>'
        '<dialog id="compareBox"><button id="closeCompare">Close comparison</button><div id="compareGrid"></div></dialog>'
        '<small id="localNote" hidden>Marks and saved stories stay in this browser. Copy a feedback request to share it. No approval is recorded.</small><div id="ideaGrid">'
    )
    for index, item in enumerate(items, 1):
        views = ([VIEWS[0]] if index <= len(picks) else []) + item.get("views", [])
        context = item.get("story_context")
        if context:
            views = [v for v in views if v != VIEWS[1]]
            if context["links"]:
                views.append(VIEWS[1])
        tags = escape("|".join(views))
        key = escape(fingerprint(item))
        ranks = [r for r in item.get("history", {}).values() if r["prior"] >= 20]
        best = max(
            (r["denominator"] / (r["rank"] + r["prior_ties"]) for r in ranks), default=0
        )
        broad = max((r["denominator"] for r in ranks if r["rank"] <= 3), default=0)
        ev = (item.get("evidence") or [{}])[0]
        duel = 0
        if item["topic"] == "player_matchup":
            duel = (
                item.get("strength", 0) * 1000
                + ev.get("dismissals", 0) * 10
                + ev.get("balls", 0)
            )
        scores = [
            -index,
            item.get("score", 0),
            broad,
            best,
            ({"Head-to-head": 2, "Team history": 1}.get(context["kind"], 0) if context
             else 2 if item.get("matchup") else int(bool(item.get("fixture_link")))),
            int(item["date"].replace("-", "")),
            item["points"].get("surprise", 0),
            duel,
        ]
        pair = item.get("matchup")
        linked = []
        for i, f in enumerate(fixtures if not context else ()):
            if item.get("gender") != f["gender"] or item.get("format") != f["format"]:
                continue
            sides = {team_key(f.get("competition"), f[k]) for k in ("team", "opponent")}
            exact = (
                pair
                and set(pair[-1]) == sides
                and (
                    not f.get("level")
                    or (
                        pair[2] == f["level"]
                        and (
                            pair[2] == "international"
                            or pair[4] == f.get("competition")
                        )
                    )
                )
            )
            if exact or (
                not pair
                and team_key(item.get("competition"), item.get("team") or "") in sides
            ):
                linked.append(str(i))
        if context:
            linked = [str(i) for i in context["links"]]
        options = "".join(f"<option>{escape(mark)}</option>" for mark in MARKS)
        parts.append(
            f'<article data-views="{tags}" data-key="{key}" data-topic="{escape(item["topic"])}" '
            f'data-scores="{escape(json.dumps(scores))}" data-fixtures="{",".join(linked)}" '
            f'data-subject="{escape(item["subject"])}"><div>{pick_html(index, item, compact=True)}</div><div class="actions">'
            '<button data-action="draft">Request draft</button> '
            '<button data-action="deeper">Explore deeper</button>'
            '<button data-action="compare" aria-pressed="false">Compare</button>'
            '<button data-action="save" aria-pressed="false">Save</button>'
            '<button data-action="skip" title="Hidden until restored or reloaded">Skip</button>'
            '</div><details class="feedbackTools"><summary>Editorial feedback and alternatives</summary>'
            '<div class="actions"><button data-action="alternative">Request another angle</button> '
            f'<label>Feedback <select class="ideaMark"><option value="">Choose reason</option>{options}</select></label>'
            '<button data-action="feedback">Prepare feedback</button></div></details></article>'
        )
    parts.append("</div>")
    if not picks:
        parts.append("<p>No eligible recommendations.</p>")
    if items:
        parts.append('<button id="restoreIdeas" hidden>Restore skipped ideas</button>')
    return "".join(parts) + "</section>"


def build(root, ledger=Path("data/owner-decisions.sqlite"), *, verify=False, ideas=None, results=None):
    out = root / "review.html"
    if out.is_symlink() or (
        out.exists() and not out.read_text(encoding="utf-8").startswith(MARKER)
    ):
        raise ValueError("Refusing to replace an unrelated review page")
    with (
        closing(sqlite3.connect(ledger.resolve().as_uri() + "?mode=ro", uri=True))
        if ledger.exists()
        else nullcontext() as db
    ):
        if db:
            db.execute("BEGIN")
        inventory = {}
        cards = [
            tile(root, folder, day, db, inventory, ledger if verify else None, results)
            for folder, day in folders(root)
        ]
    options = "".join(
        f'<option value="{k}">{v}</option>' for k, v in LABELS.items() if k not in ("over", "blocked")
    )
    stamp = datetime.now().astimezone().strftime("%d %b %Y, %H:%M %z")
    plan = root / "launch-plan.json"
    panel = (
        readiness(json.loads(plan.read_text(encoding="utf-8")), inventory)
        if plan.exists()
        else ""
    )
    template = Path(__file__).with_name("review.html").read_text(encoding="utf-8")
    if (root / "wpl-library.html").is_file() or results is not None:
        panel = '<p><a href="wpl-library.html">WPL 2027 editorial library</a></p>' + panel
    before, after = template.split("{{cards}}")
    before = before.replace("{{options}}", options).replace("{{plan}}", panel)
    before = before.replace("{{ideas}}", ideas_panel(ideas) if ideas is not None else "")
    page = MARKER + before + "".join(cards) + after.replace("{{stamp}}", stamp)
    out.write_text(page, encoding="utf-8")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path("data/social"))
    parser.add_argument("--check", action="store_true", help="Replay evidence per platform and check publication history")
    parser.add_argument("--ideas", type=Path, metavar="SCHEDULE", help="Rank daily ideas from a schedule JSON file")
    parser.add_argument("--day", type=date.fromisoformat, help="Posting day in IST (today or tomorrow)")
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--policy", type=Path, help="Optional competition policy JSON override")
    parser.add_argument("--allow-bilateral-series", action="append", help="Opt-in bilateral series name")
    parser.add_argument("--allow-bilateral-teams", action="append", help="Opt-in bilateral team pair 'TeamA,TeamB'")
    parser.add_argument("--allow-bilateral-window", action="append", help="Opt-in bilateral date window 'YYYY-MM-DD..YYYY-MM-DD'")
    args = parser.parse_args()
    try:
        ideas = None
        if args.ideas:
            from .competition_policy import allowlist_from_cli, load_policy
            from .daily import daily, india_today

            rows = json.loads(args.ideas.read_text(encoding="utf-8-sig"))
            if not isinstance(rows, list):
                raise ValueError("Expected a schedule list")
            day = args.day
            if day is None:
                today = india_today()
                tomorrow = today + timedelta(days=1)
                remembered = (args.data_root / "idea-history" / f"{today.isoformat()}.json").is_file()
                has_tomorrow = any(
                    isinstance(r, dict) and r.get("date") == tomorrow.isoformat() for r in rows
                )
                day = tomorrow if (remembered and has_tomorrow) else today
            allowlist = allowlist_from_cli(
                series=args.allow_bilateral_series,
                teams=args.allow_bilateral_teams,
                windows=args.allow_bilateral_window,
            )
            pol = load_policy(args.data_root, policy_path=args.policy, bilateral_allowlist=allowlist)
            ideas = daily(args.data_root, rows, day, policy=pol)
        print(build(args.root, verify=args.check, ideas=ideas))
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
