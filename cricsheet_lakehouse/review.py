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


def tile(root, folder, day, db, inventory, verify_log=None):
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
        version = ""
        states = dict.fromkeys(("x", "instagram"), "missing")
        images = []
        captions = {}
    checks = {p: ("unchecked", []) for p in states}
    if not version:
        checks = {p: ("blocked", ["Incomplete export"]) for p in states}
    if version:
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
        inventory[label] = (keys, eligible, assigned)
    parts = [
        f'<article data-folder="{escape(label)}" data-group="{group}" data-x="{states["x"]}" data-instagram="{states["instagram"]}"><small>{escape(day or "Standalone")} &middot; {escape(label)}</small>'
    ]
    if images:
        parts.append('<div class="images">')
        for img in images:
            link = f"{url}/{quote(img.name)}"
            parts.append(
                f'<a href="{link}"><img loading="lazy" alt="{escape(img.name)}" src="{link}"></a>'
            )
        parts.append("</div>")
    else:
        parts.append("<p>Render complete graphics and captions before review.</p>")
    for p, title in [("x", "X"), ("instagram", "Instagram")]:
        state = states[p]
        level, notes = checks[p]
        badge = {"passed": "Check passed", "unchecked": "Not checked",
                 "blocked": "Blocked", "warning": "Review warning"}[level]
        messages = "".join(f"<li>{escape(note)}</li>" for note in notes)
        parts.append(
            f'<details class="{p}" data-check="{level}"><summary>{title} '
            f'<span class="{state}">{LABELS[state]}</span><br><small class="{level}">{badge}</small></summary>'
            + (f"<ul>{messages}</ul>" if messages else "")
            + f'<p>{escape(captions.get(p, ""))}</p></details>'
        )
    if version:
        evidence = next(p for p in folder.iterdir() if p.suffix.lower() == ".json")
        parts.append(
            f'<footer><a href="{url}/{quote(evidence.name)}">Evidence</a> &middot; Version {version[:12]}</footer>'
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
            problem = "Missing" if label else "Unassigned"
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
        + "<details open><summary>Full plan &middot; independent of draft filters</summary><table><tr><th>Date</th><th>Draft</th><th>X</th><th>Instagram</th></tr>"
        + "".join(lines)
        + "</table></details></section>"
    )


def build(root, ledger=Path("data/owner-decisions.sqlite"), *, verify=False):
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
            tile(root, folder, day, db, inventory, ledger if verify else None)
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
    page = (
        MARKER
        + """<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Editorial review</title><style>
.launch{margin:20px 5%;padding:16px;background:white;border-radius:12px;overflow:auto}table{width:100%;text-align:left}td,th{padding:6px;font-size:14px}body{margin:0;background:#f1f4ed;color:#123c3d;font:16px/1.5 system-ui}header{background:#092e34;color:white;padding:26px 5%}h1{margin:0;font-size:32px}
nav{display:flex;flex-wrap:wrap;gap:16px;align-items:center;margin:22px 5%}select{max-width:70vw}select,button{padding:10px;border:1px solid #829c95;border-radius:8px;background:white;color:inherit;font:inherit}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,340px),1fr));gap:20px;padding:0 5% 40px}
article{padding:18px;background:white;min-width:0;border-radius:14px;overflow-wrap:anywhere}small,footer{color:#436563}
.images{display:flex;overflow:auto;gap:8px;margin:12px 0;scroll-snap-type:x mandatory}.images a{flex:0 0 85%;scroll-snap-align:start}.images a:only-child{flex-basis:100%}
img{display:block;width:100%;border-radius:8px}summary{cursor:pointer;font-weight:bold;padding:12px 0;border-top:1px solid #dfebe6}
span{float:right;background:#fff0cb;padding:3px 9px;border-radius:6px;font-size:14px}.approve,.published{background:#c8f3df}.missing,.changed,.revoke,.reject{background:#ffdcd6}
.blocked{color:#8b1717;background:#ffe6e2}.warning{color:#794200;background:#fff1d1}
.passed{color:#125845;background:#e1f6eb}details small{padding:2px 6px;border-radius:4px}
p{white-space:pre-wrap}a{color:#046561}footer{font-size:14px;margin-top:12px}
</style><header><h1>Editorial review</h1>Read-only snapshot &middot; """
        + stamp
        + """<br>Rebuild after edits, refreshes or decisions. Checks never grant approval. Nothing is sent from this page.</header>"""
        + panel
        + """
<nav><label>Collection <select id="collection"><option value="">All</option></select></label><label>Platform <select id="platform"><option value="">Both</option><option value="x">X</option><option value="instagram">Instagram</option></select></label>
<label>Status <select id="state"><option value="">All</option>"""
        + options
        + """</select></label>
<label>Check <select id="checks"><option value="">All</option><option value="blocked">Blocked</option>
<option value="warning">Review warning</option><option value="passed">Passed</option>
<option value="unchecked">Not checked</option></select></label><button id="reset">Reset filters</button><output aria-live="polite"></output></nav>
<main>"""
        + "".join(cards)
        + """</main><script>
const checks=document.querySelector('#checks');
const platform=document.querySelector('#platform'),state=document.querySelector('#state');
const collection=document.querySelector('#collection');
const groups=new Set(Array.from(document.querySelectorAll('article'),el=>el.dataset.group));
for(const name of [...groups].sort())collection.add(new Option(name,name));
function filter(){
 let n=0;
 for(const card of document.querySelectorAll('article')){
 const keys=platform.value?[platform.value]:['x','instagram'];
 const matches=keys.filter(k=>(!state.value||card.dataset[k]===state.value)&&
   (!checks.value||card.querySelector('.'+k).dataset.check===checks.value));
 card.hidden=(!!collection.value&&card.dataset.group!==collection.value)||!matches.length;
 if(!card.hidden)n++;
 for(const k of ['x','instagram'])card.querySelector('.'+k).hidden=!matches.includes(k);
 }
 document.querySelector('output').textContent=n+' drafts';
}
collection.onchange=platform.onchange=state.onchange=checks.onchange=filter;
document.querySelector('#reset').onclick=()=>{collection.value=platform.value=state.value=checks.value='';filter()};
for(const jump of document.querySelectorAll('[data-target]'))jump.onclick=()=>{
 document.querySelector('#reset').click();
 const card=Array.from(document.querySelectorAll('article')).find(el=>el.dataset.folder===jump.dataset.target);
 card.querySelectorAll('details').forEach(el=>el.open=true);
 card.scrollIntoView({block:'start'});
};
filter()</script></html>"""
    )
    out.write_text(page, encoding="utf-8")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path("data/social"))
    parser.add_argument("--check", action="store_true", help="Replay evidence per platform and check publication history")
    args = parser.parse_args()
    try:
        print(build(args.root, verify=args.check))
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
