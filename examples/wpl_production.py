"""Produce a portable, private editorial review from existing library exports."""

import base64
import json
import re
from html import escape
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from playwright.sync_api import sync_playwright

from cricsheet_lakehouse.approval import check
from cricsheet_lakehouse.campaign_copy import edits, revise
from examples.campaign_library import ROOT, folder, library, page, render

BASE = Path("data/wpl-2027")


def collect():
    rows = edits(Path("data"))
    originals = {d["wpl_draft"]["deck_id"]: d for d in library(as_of="2026-12-31")}
    for d in originals.values():
        if d != json.loads((folder(d) / "story.json").read_text(encoding="utf8")):
            raise ValueError(d["name"])
    chosen = [revise(originals.pop(k), row) for k, row in rows.items()]
    return chosen, [revise(d) for d in originals.values()]


def generate():
    chosen, remaining = collect()
    for d in chosen:
        print(d["rank"], sum(1 + (ord(c) > 127) for c in d["posts"][0]), flush=True)
    render(chosen + remaining)
    checks = {}
    for d in chosen + remaining:
        out = folder(d)
        checks[out.name] = {}
        for p in ("x", "instagram"):
            r = check(out, p, Path("data/owner-decisions.sqlite"))
            notes = r["blockers"] + r.get("warnings", [])
            level = "blocked" if r["blockers"] else "warning" if notes else "passed"
            if notes:
                print(d["rank"], p, notes, flush=True)
            checks[out.name][p] = [level, notes]
    (BASE / "production-checks.json").write_text(json.dumps(checks), encoding="utf8")


def contact(chosen, rows, target):
    cards = []
    for d in sorted(chosen, key=lambda d: rows[d["wpl_draft"]["deck_id"]][3]):
        day = rows[d["wpl_draft"]["deck_id"]][3]
        for i in range(1, len(d["slides"]) + 1):
            src = (folder(d) / f"{i:02}.png").resolve().as_uri()
            label = f"{day} · #{d['rank']} · {i}/{len(d['slides'])}"
            if d["dependency"] != "Historical":
                label += " · HOLD"
            cards.append(
                f'<figure><img src="{src}"><figcaption>{label}</figcaption></figure>'
            )
    sections = "".join(
        "<section><header>CricByNumbers · WPL 2027 proposals · Owner review required</header>"
        + "".join(cards[i : i + 6])
        + "</section>"
        for i in range(0, len(cards), 6)
    )
    html = (
        """<!doctype html><meta charset="utf-8"><style>
    @page{size:A4;margin:10mm}body,figure{margin:0;color:#10283a;font:9pt Arial}
    section{break-after:page;display:grid;grid-template-columns:repeat(2,1fr);grid-template-rows:9mm repeat(3,88mm);text-align:center}
    header{grid-column:span 2;font:bold 12pt Arial}img{height:80mm;display:block;margin:0 auto 1mm}
    </style>"""
        + sections
    )
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        tab = browser.new_page()
        tab.goto((ROOT / "wpl-production.html").resolve().as_uri())
        tab.set_content(html)
        tab.evaluate("Promise.all(Array.from(document.images,i=>i.decode()))")
        tab.pdf(path=target, prefer_css_page_size=True, print_background=True)
        browser.close()


def standalone(output, target):
    def embed(match):
        ref = match[1]
        path = output.parent / ref
        mime = "application/pdf" if ref.endswith(".pdf") else "application/json"
        content = base64.b64encode(path.read_bytes()).decode()
        return f'download="{ref.replace("/", "-")}" href="data:{mime};base64,{content}"'

    def picture(match):
        ref = match[1]
        content = base64.b64encode((output.parent / ref).read_bytes()).decode()
        return f'<a href="#" data-preview="{ref}"><img loading="lazy" src="data:image/png;base64,{content}"'

    html = output.read_text(encoding="utf8")
    html = re.sub(r'<a href="([^"]+\.png)"><img loading="lazy" src="\1"', picture, html)
    html = re.sub(r'href="([^"]+\.(?:json|pdf))"', embed, html)
    html = html.replace(
        "</html>",
        """<script>
    for(const link of document.querySelectorAll('[data-preview]')){
      link.onclick=event=>{
        event.preventDefault();
        const image=link.querySelector('img');
        const bytes=Uint8Array.from(atob(image.src.split(',')[1]),c=>c.charCodeAt(0));
        const url=URL.createObjectURL(new Blob([bytes],{type:'image/png'}));
        window.open(url,'_blank','noopener');
        setTimeout(()=>URL.revokeObjectURL(url),60000);
      };
    }
    </script></html>""",
    )
    target.write_text(html, encoding="utf8")


def package():
    chosen, remaining = collect()
    all_stories = chosen + remaining
    rows = edits(Path("data"))
    checks = {
        ROOT / k: v
        for k, v in json.loads((BASE / "production-checks.json").read_text()).items()
    }
    launch = json.loads((ROOT / "launch-plan.json").read_text())
    backups = {
        "venues": "rcb-player-death-721e0199-bat",
        "opener_rcb_mi": "mi-player-death-7673c908-bowl",
    }
    by_key = {d["wpl_draft"]["deck_id"]: d for d in all_stories}

    def link(d):
        return f'<a href="#r{d["rank"]}">#{d["rank"]} {escape(d["name"])}</a>'

    proposals = {}
    calendar = []
    plan = {}
    for d in chosen:
        k = d["wpl_draft"]["deck_id"]
        day = rows[k][3]
        rank = d["rank"]
        primary = by_key[backups[k]] if k in backups else d
        if primary["dependency"] != "Historical" or any(
            v[0] == "blocked" for v in checks[folder(primary)].values()
        ):
            raise ValueError(f"Blocked primary on {day}")
        hold = f" · On hold {link(d)}" if primary is not d else ""
        plan[day] = {
            "primary": primary["wpl_draft"]["deck_id"],
            "held": k if hold else None,
            "displaced": launch["days"].get(day),
        }
        if hold:
            primary["backup_day"] = day
        proposals[rank] = (
            f"<p>Proposed {day} IST · "
            + ("On hold. Historical backup " + link(primary) if hold else "Primary")
            + "</p>"
        )
        calendar.append((day, f"<li>{day} · {link(primary)}{hold}</li>"))
    if len({day for day, _ in calendar}) != len(calendar):
        raise ValueError("Multiple primaries on a single date")
    inventory = "".join(
        f"<li>{day} · {escape(path)}</li>"
        for day, path in sorted(launch["days"].items())
    )
    intro = (
        """<h2>WPL first · Proposed calendar · IST</h2>
    <p>One primary per day. The 13 original selections stay in the contact sheet. Historical backups take the primary slot while a preview is blocked. No dates are booked. Each version requires separate owner approval for X and Instagram.</p>
    <p><a href="wpl-contact-sheet.pdf">Contact sheet · all shortlisted slides</a></p>
    <details open><summary>Proposed primary stories</summary><ol>"""
        + "".join(v for _, v in sorted(calendar))
        + "</ol></details><details><summary>Displaced launch inventory · unpublished alternatives</summary><ul>"
        + inventory
        + "</ul>Original reserves · "
        + escape(", ".join(launch["reserves"]))
        + """</details>
    <p>Possible repetition · #10 and #13 share the four finals. #3 and #6 share Gujarat’s powerplay. #2 and #3 use opposite phase contrasts. #1 supplies context for both.</p>
    <p>Official checks · 31 December 2026. The <a href="https://www.wplt20.com/news/article/tata-wpl-2027-vadodara-and-mumbai-to-host-fifth-edition">WPL announcement</a> confirms RCB v MI in Vadodara on 14 January.
    The <a href="https://www.wplt20.com/news/article/wankhede-stadium-to-host-mumbai-leg-of-tata-womens-premier-league-2027">revised venue notice</a> supersedes Brabourne with Wankhede for the last 11 matches.
    #12 and #21 remain on publication hold for current checks before use. Squad alternative #19 remains blocked.</p>
    <p>All 56 stories include production copy. Shortlist changes leave this proposal unchanged.</p>"""
    )
    for group in ({10, 13}, {3, 6}, {1, 2, 3}):
        for d in chosen:
            if d["rank"] in group:
                d["related"] = sorted((set(d["related"]) | group) - {d["rank"]})
    output = ROOT / "wpl-production.html"
    page(all_stories, checks, proposals, output, intro)
    sheet = ROOT / "wpl-contact-sheet.pdf"
    contact(chosen, rows, sheet)
    standalone(output, BASE / "wpl-production-standalone.html")
    with ZipFile(BASE / "wpl-production.zip", "w", ZIP_DEFLATED) as z:
        z.write(output, "index.html")
        z.write(sheet, sheet.name)
        z.write(ROOT / "launch-plan.json", "original-launch-inventory.json")
        z.writestr("proposed-calendar.json", json.dumps(plan, sort_keys=True, indent=2))
        z.write(BASE / "production.json", "editorial-selection.json")
        z.write(BASE / "production-checks.json", "validation.json")
        z.writestr(
            "shortlist.json",
            json.dumps({"campaign": "WPL 2027", "ids": list(rows)}, indent=2),
        )
        for d in all_stories:
            out = folder(d)
            for path in out.iterdir():
                if path.is_file():
                    z.write(path, path.relative_to(ROOT))


if __name__ == "__main__":
    generate()
    package()
