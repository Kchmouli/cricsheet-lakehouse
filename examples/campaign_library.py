"""Export the private WPL library without recording editorial decisions."""

import json
from html import escape
from pathlib import Path

from playwright.sync_api import sync_playwright

from cricsheet_lakehouse.campaign_copy import PUBLIC
from cricsheet_lakehouse.campaign_library import library
from cricsheet_lakehouse.review import build
from cricsheet_lakehouse.series import export

ROOT = Path("data/social")


def folder(d):
    if "production" in d:
        return ROOT / (
            "wpl2027-production-"
            + d["wpl_draft"]["deck_id"]
            + "-"
            + d["production"][:12]
        )
    return ROOT / ("a2-wpl2027-v6-" + d["wpl_draft"]["deck_id"])


def render(drafts):
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        for d in drafts:
            out = folder(d)
            if not out.exists():
                export(d, out, "msedge", browser=b)
            if json.loads((out / "story.json").read_text(encoding="utf-8")) != d:
                raise ValueError(
                    f"Preserve existing draft and use a fresh version for {out}"
                )
        b.close()


def article(d, checks, proposal=""):
    path = escape(folder(d).name)
    rank = d["rank"]
    media = "".join(
        f'<a href="{path}/{i:02}.png"><img loading="lazy" src="{path}/{i:02}.png" alt="{escape(c["alt"])}"></a>'
        for i, c in enumerate(d["slides"], 1)
    )
    notes = "".join(
        f'<p class="{level}">{p.upper()} · {level} · {escape(" / ".join(messages))}</p>'
        for p, (level, messages) in checks.items()
    )
    related = ", ".join("#" + str(i) for i in d["related"]) or "no shared tags detected"
    key = escape(d["wpl_draft"]["deck_id"])
    group = escape(d["topic"].split(" · ")[0])
    return f"""<article id="r{rank}" data-id="{key}" data-group="{group}" data-kind="{escape(d["dependency"])}" data-series="{escape(d["series"])}">
    <label><input type="checkbox" {"checked" if proposal else ""}> Shortlist #{rank}</label>
    {proposal}
    {("<p>Historical backup · Proposed primary on " + escape(d["backup_day"]) + " IST</p>") if d.get("backup_day") else ""}
    <p>{PUBLIC[d["series"]]} · {key}</p>
    <b>{escape(d["topic"])} · {escape(d["series"])} · {d["dependency"]}</b>
    <h2>{escape(d["name"])}</h2>
    {escape(d["scope"])} · {len(d["revisions"])} source matches · {d["selection"]["format"]}
    {notes}<p>Possible overlap · {related}</p><button class="related" type="button">Compare related stories</button>
    <div class="media">{media}</div>
    <h3>X draft</h3><pre>{escape(d["posts"][0])}</pre>
    <h3>Instagram caption</h3><pre>{escape(d["instagram"])}</pre>
    <details><summary>Evidence and comparison samples</summary>
    <p>Source match IDs · {escape(", ".join(d["revisions"]))}</p>
    <pre>{escape(json.dumps(d["evidence"][0]["support"], ensure_ascii=False, indent=2))}</pre></details>
    <a href="{path}/story.json">{path} · sources and revisions</a></article>"""


def page(drafts, results, proposals=None, output=None, intro=""):
    options = "".join(
        f"<option>{escape(s)}</option>" for s in sorted({d["series"] for d in drafts})
    )
    body = "".join(
        article(d, results[folder(d)], (proposals or {}).get(d["rank"], "")).replace(
            "<article ",
            f"""<article data-related="{",".join(map(str, d["related"]))}" """,
            1,
        )
        for d in drafts
    )
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    if proposals:
        template = template.replace('id="only"', 'id="only" checked')
    (output or ROOT / "wpl-library.html").write_text(
        template.replace("{{options}}", options)
        .replace("{{intro}}", intro or '<a href="review.html">All drafts</a>')
        .replace("{{body}}", body),
        encoding="utf-8",
    )


if __name__ == "__main__":
    drafts = library()
    render(drafts)
    results = {}
    build(ROOT, verify=True, results=results)
    page(drafts, results)
