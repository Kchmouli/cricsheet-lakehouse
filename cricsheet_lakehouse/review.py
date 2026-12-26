"""Create a read-only local snapshot of social approval states."""

import argparse
import json
import sqlite3
from contextlib import closing, nullcontext
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.parse import quote

from .approval import snapshot, status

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
    return sorted(found.items(), key=lambda pair: (not pair[1], pair[1], str(pair[0])))


def tile(root, folder, day, db):
    label = folder.relative_to(root).as_posix()
    url = quote(label)
    group = escape(label.partition("/")[0])
    try:
        version, names = snapshot(folder, "x")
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
        states = {
            p: status(db, folder, p, version) if db else "pending" for p in captions
        }
    except (ValueError, KeyError, OSError, TypeError):
        version = ""
        states = dict.fromkeys(("x", "instagram"), "missing")
        images = []
        captions = {}
    parts = [
        f'<article data-group="{group}" data-x="{states["x"]}" data-instagram="{states["instagram"]}"><small>{escape(day or "Standalone")} &middot; {escape(label)}</small>'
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
        parts.append(
            f'<details class="{p}"><summary>{title} <span class="{state}">{LABELS[state]}</span></summary><p>{escape(captions.get(p, ""))}</p></details>'
        )
    if version:
        evidence = next(p for p in folder.iterdir() if p.suffix.lower() == ".json")
        parts.append(
            f'<footer><a href="{url}/{quote(evidence.name)}">Evidence</a> &middot; Version {version[:12]}</footer>'
        )
    parts.append("</article>")
    return "".join(parts)


def build(root, ledger=Path("data/owner-decisions.sqlite")):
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
        cards = [tile(root, folder, day, db) for folder, day in folders(root)]
    options = "".join(f'<option value="{k}">{v}</option>' for k, v in LABELS.items())
    stamp = datetime.now().astimezone().strftime("%d %b %Y, %H:%M %z")
    page = (
        MARKER
        + """<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Editorial review</title><style>
body{margin:0;background:#f1f4ed;color:#123c3d;font:16px/1.5 system-ui}header{background:#092e34;color:white;padding:26px 5%}h1{margin:0;font-size:32px}
nav{display:flex;flex-wrap:wrap;gap:16px;align-items:center;margin:22px 5%}select{max-width:70vw}select,button{padding:10px;border:1px solid #829c95;border-radius:8px;background:white;color:inherit;font:inherit}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,340px),1fr));gap:20px;padding:0 5% 40px}
article{padding:18px;background:white;min-width:0;border-radius:14px;overflow-wrap:anywhere}small,footer{color:#436563}
.images{display:flex;overflow:auto;gap:8px;margin:12px 0;scroll-snap-type:x mandatory}.images a{flex:0 0 85%;scroll-snap-align:start}.images a:only-child{flex-basis:100%}
img{display:block;width:100%;border-radius:8px}summary{cursor:pointer;font-weight:bold;padding:12px 0;border-top:1px solid #dfebe6}
span{float:right;background:#fff0cb;padding:3px 9px;border-radius:6px;font-size:14px}.approve,.published{background:#c8f3df}.missing,.changed,.revoke,.reject{background:#ffdcd6}
p{white-space:pre-wrap}a{color:#046561}footer{font-size:14px;margin-top:12px}
</style><header><h1>Editorial review</h1>Read-only snapshot &middot; """
        + stamp
        + """<br>Rebuild after edits or decisions. Nothing is sent from this page.</header>
<nav><label>Collection <select id="collection"><option value="">All</option></select></label><label>Platform <select id="platform"><option value="">Both</option><option value="x">X</option><option value="instagram">Instagram</option></select></label>
<label>Status <select id="state"><option value="">All</option>"""
        + options
        + """</select></label><button id="reset">Reset filters</button><output aria-live="polite"></output></nav>
<main>"""
        + "".join(cards)
        + """</main><script>
const platform=document.querySelector('#platform'),state=document.querySelector('#state');
const collection=document.querySelector('#collection');
const groups=new Set(Array.from(document.querySelectorAll('article'),el=>el.dataset.group));
for(const name of [...groups].sort())collection.add(new Option(name,name));
function filter(){
 let n=0;
 for(const card of document.querySelectorAll('article')){
 const keys=platform.value?[platform.value]:['x','instagram'];
 card.hidden=(!!collection.value&&card.dataset.group!==collection.value)||!!state.value&&!keys.some(k=>card.dataset[k]===state.value);
 if(!card.hidden)n++;
 for(const k of ['x','instagram'])card.querySelector('.'+k).hidden=!keys.includes(k);
 }
 document.querySelector('output').textContent=n+' drafts';
}
collection.onchange=platform.onchange=state.onchange=filter;
document.querySelector('#reset').onclick=()=>{collection.value=platform.value=state.value='';filter()};
filter()</script></html>"""
    )
    out.write_text(page, encoding="utf-8")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path("data/social"))
    args = parser.parse_args()
    try:
        print(build(args.root))
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
