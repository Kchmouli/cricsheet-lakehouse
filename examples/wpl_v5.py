"""Versioned A2.2 proofs, comparison sheets and offline editorial package."""

import argparse
import json
from html import escape
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from cricsheet_lakehouse import approval, brand
from cricsheet_lakehouse import wpl_cards as w


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--refine", action="store_true")
    args = parser.parse_args()
    version, prior, engine = ("v5.1", "v5", "5.1") if args.refine else ("v5", "v4", 5)
    decks = []
    social = Path("data/social")
    out = Path(f"data/wpl-2027/{version}-review")
    out.mkdir(exist_ok=True)
    if not brand.local_theme():
        raise ValueError("Missing brand pack")
    body = [
        """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
 <title>CricByNumbers | Campaign proofs</title>
 <style>body{background:#f8f1e5;color:#181611;margin:4%;font:17px/1.5 system-ui}h1,h2{font:900 2.4em/1.1 Georgia}a{color:#aa2011}section{border-top:2px solid;margin:3em 0}div{display:flex;gap:10px;flex-wrap:wrap}img{display:block;width:100%;max-width:360px}pre{white-space:pre-wrap;font:inherit;max-width:72ch}summary{font-weight:bold;cursor:pointer;padding:8px 0}nav a{margin-right:14px}</style>
 <h1>CricByNumbers / WPL 2027</h1>Private proofs · Pending owner review · Select any card for full resolution
 <nav><a href="covers.png">All covers</a><a href="slides.png">Every slide</a><a href="compare.png">V4 and V5</a></nav>"""
    ]
    files = []
    covers = []
    images = []
    pairs = []
    for i, d in enumerate(w.DECK_SLUGS, 1):
        suffix = f"{i:02}-{d.replace('_', '-')}"
        folder = social / (f"a2-wpl2027-{version}-" + suffix)
        if args.render:
            w.export(w.compose(d, engine=engine), folder, "msedge")
        for platform in ("x", "instagram"):
            report = approval.check(
                folder, platform, Path("data/owner-decisions.sqlite")
            )
            if report["blockers"] or report["decision"] != "pending":
                raise ValueError(report)
        s = json.loads((folder / "story.json").read_text())
        decks.append(s)
        files.extend(
            p for p in folder.iterdir() if p.suffix in (".png", ".txt", ".json")
        )
        covers.append(folder / "01.png")
        old = social / (f"a2-wpl2027-{prior}-" + suffix)
        pairs.extend([old / "01.png", covers[-1]])
        body.append(f"<section><h2>{escape(s['topic'])}</h2><div>")
        for j, c in enumerate(s["slides"], 1):
            path = folder / f"{j:02}.png"
            images.append(path)
            url = f"{folder.name}/{path.name}"
            body.append(
                f'<a href="{url}"><img src="{url}" alt="{escape(c["alt"])}"></a>'
            )
        body.append("</div>")
        if args.refine:
            body.append(
                "<p>X media · "
                + " / ".join(
                    f"Post {n} uses slides {', '.join(map(str, g))}"
                    for n, g in enumerate(s["x_media"], 1)
                )
                + "</p>"
            )
        for platform, value in [
            ("X", "\n\n".join(s["posts"])),
            ("Instagram", s["instagram"]),
        ]:
            body.append(
                f"<details><summary>{platform}</summary><pre>{escape(value)}</pre></details>"
            )
        body.append(
            f'<a href="{folder.name}/story.json">Evidence and sample definitions</a></section>'
        )
    html = out / "index.html"
    content = "".join(body).replace(
        "V4 and V5", f"{prior.upper()} and {version.upper()}"
    )
    html.write_text(content, encoding="utf8")
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        page = b.new_page()
        import base64

        for name, paths, cols in [
            ("covers", covers, 5),
            ("slides", images, 4),
            ("compare", pairs, 4),
        ]:
            page.set_viewport_size({"width": cols * 368, "height": 600})
            page.set_content(
                f"<style>body{{margin:0;background:#ddd;display:grid;grid-template-columns:repeat({cols},368px)}}img{{width:360px;display:block}}figure{{margin:4px;font:bold 18px Arial}}</style>"
                + "".join(
                    f'<figure>{x.parent.name.split("-")[2].upper()} · {x.parent.name.split("-", 4)[-1]} / {x.stem}<img src="data:image/png;base64,{base64.b64encode(x.read_bytes()).decode()}"></figure>'
                    for x in paths
                )
            )
            page.evaluate("Promise.all([...document.images].map(i=>i.decode()))")
            page.screenshot(path=out / (name + ".png"), full_page=True)
        extras = []
        if args.refine:
            from cricsheet_lakehouse.story_refinement import audit

            report = out / "diversity.json"
            report.write_text(json.dumps(audit(decks), indent=2), encoding="utf8")
            mobile = out / "mobile"
            mobile.mkdir(exist_ok=True)
            page.set_viewport_size({"width": 360, "height": 450})
            for x in images:
                url = f"{x.parent.name}/{x.name}"
                src = (
                    "data:image/png;base64," + base64.b64encode(x.read_bytes()).decode()
                )
                page.set_content(
                    f'<style>body{{margin:0}}</style><img width="360" src="{src}">'
                )
                page.evaluate("document.images[0].decode()")
                preview = mobile / f"{x.parent.name}-{x.name}"
                page.screenshot(path=preview)
                extras.append(preview)
                content = content.replace(f'src="{url}"', f'src="{src}"').replace(
                    f'href="{url}"', f'download="{preview.name}" href="{src}"'
                )
            for x in [
                *out.glob("*.png"),
                *(f for f in files if f.name == "story.json"),
            ]:
                url = x.name if x.parent == out else x.relative_to(social).as_posix()
                mime = "image/png" if x.suffix == ".png" else "application/json"
                content = content.replace(
                    f'href="{url}"',
                    f'download="{x.name}" href="data:{mime};base64,{base64.b64encode(x.read_bytes()).decode()}"',
                )
            embedded = out / "standalone.html"
            embedded.write_text(content, encoding="utf8")
            extras.extend([report, embedded])
        b.close()
    with ZipFile(out.with_name(out.name + ".zip"), "w", ZIP_DEFLATED) as z:
        for f in files:
            from shutil import copyfile

            target = out / f.relative_to(social)
            target.parent.mkdir(parents=True, exist_ok=True)
            copyfile(f, target)
            z.write(target, target.relative_to(out))
        for f in [html, *out.glob("*.png"), *extras]:
            z.write(f, f.relative_to(out))
    print(len(images), "cards checked", out)


if __name__ == "__main__":
    main()
