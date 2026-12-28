"""Local reserve drafts comparing both teams at the same over in a T20."""

import argparse
import json
import sqlite3
from contextlib import closing
from html import escape
from pathlib import Path
from zipfile import BadZipFile

from . import brand
from .discover import sources
from .social import CREDIT


def split(inn):
    overs = inn["overs"]
    if len(overs) != 20 or inn.get("penalty_runs") or inn.get("super_over"):
        raise ValueError("Need two full regulation innings without penalty adjustments")
    runs = wickets = 0
    for n, o in enumerate(overs, 1):
        legal = 0
        for ball in o["deliveries"]:
            legal += not {"wides", "noballs"}.intersection(ball.get("extras", {}))
            runs += ball["runs"]["total"]
            wickets += sum(
                w["kind"] not in ("retired hurt", "retired not out")
                for w in ball.get("wickets", [])
            )
        if legal != 6:
            raise ValueError("Expected six legal balls per over")
        if n == 15:
            start, down = runs, wickets
    return {
        "team": inn["team"],
        "after15": start,
        "down": down,
        "last5": runs - start,
        "final": runs,
        "wickets": wickets,
    }


def draft(mid, digest, doc):
    info = doc["info"]
    a, b = map(split, doc["innings"])
    target = doc["innings"][1].get("target")
    if target is not None and (
        target.get("overs") != 20 or target.get("runs") != a["final"] + 1
    ):
        raise ValueError("Revised or incomplete T20 target")
    margin = a["final"] - b["final"]
    lead = b["after15"] - a["after15"]
    if (
        info["match_type"] != "T20"
        or info["balls_per_over"] != 6
        or info.get("overs") != 20
        or info["outcome"].get("method")
        or info["outcome"].get("winner") != a["team"]
        or info["outcome"].get("by", {}).get("runs") != margin
        or margin <= 0
        or lead <= 0
    ):
        raise ValueError("Expected an unadjusted T20 reversal")
    event = info.get("event", {}).get("name", "T20")
    gender = "Men" if info["gender"] == "male" else "Women"
    day = info["dates"][0]
    hook = f"{b['team']} were {lead} {'run' if lead == 1 else 'runs'} ahead of {a['team']}'s 15-over score. They lost by {margin} {'run' if margin == 1 else 'runs'}."
    end = f"Last five overs\n{a['team']} {a['last5']} | {b['team']} {b['last5']}"
    text = f"{hook}\n\n{end}\n\n{event} | {day}"
    x = (
        text
        + "\n\nCricsheet https://cricsheet.org/ | ODC-By https://opendatacommons.org/licenses/by/1-0/"
    )
    if mid == "1348641":
        text = f"Pune, 2023. India were {lead} runs ahead at the 15-over mark and lost by {margin}.\n\n{end}\n\nA {lead + margin}-run swing in 30 balls per side. #INDvSL"
        x = (
            text
            + "\n\nCricsheet https://cricsheet.org/ | ODC-By https://opendatacommons.org/licenses/by/1-0/"
        )
    if len(x) > 280:
        x = f"{event} | {day}\n{hook}\nLast five overs: {b['last5']} vs {a['last5']}, respectively.\nCricsheet https://cricsheet.org/ | ODC-By https://opendatacommons.org/licenses/by/1-0/"
    if len(x) > 280:
        raise ValueError("Shorten the X copy")
    insta = f"{text}\n\nAt 15 overs, {b['team']} were {b['after15']}/{b['down']} against {a['team']}'s {a['after15']}/{a['down']}. The final 30 legal balls of each innings produced a {lead + margin}-run swing.\n\n{CREDIT}\n#CricketStats #T20"
    return {
        "match_id": mid,
        "sha256": digest,
        "date": day,
        "venue": info["venue"],
        "event": event,
        "gender": gender,
        "sides": [a, b],
        "swing": lead + margin,
        "posts": [x],
        "instagram": insta,
        "slides": [{"title": hook}],
    }


def graphic(data, brand):
    a, b = data["sides"]
    rows = ""
    for team, color in [(a, "#cefa73"), (b, "#ff967e")]:
        rows += f"""<div class="row"><b>{escape(team["team"])}</b><span>{team["after15"]}/{team["down"]}</span><strong style="color:{color}">+{team["last5"]}</strong><span>{team["final"]}/{team["wickets"]}</span></div>"""
    place = "Pune" if data["match_id"] == "1348641" else data["event"]
    return f"""<!doctype html><meta charset=utf-8><style>
    *{{box-sizing:border-box}}body{{margin:0;font:34px Arial;color:#f7f5ec;background:radial-gradient(circle at 93% 10%,#155b60,#082e35 60%)}}
    main{{height:1350px;padding:78px 65px;display:flex;flex-direction:column;justify-content:space-between}}
    header,footer{{display:flex;align-items:center;justify-content:space-between;font-weight:bold;font-size:25px;letter-spacing:1px}}
    header b{{color:#cefa73}} h1{{font-size:79px;letter-spacing:-3px;line-height:1.04;margin:20px 0}}small{{color:#acd6d0}}
    .row{{display:grid;grid-template-columns:42% 18% 22% 18%;text-align:right;border-top:2px solid #477172;padding:30px 0;align-items:center;font-size:38px}}.row b{{text-align:left}}.row strong{{font-size:65px}}
    .head{{font-size:25px;color:#acd6d0;border:none;padding:0 0 20px}}
    section{{display:flex;gap:28px;align-items:center;font-size:43px;font-weight:bold}}section b{{font-size:154px;color:#cefa73;letter-spacing:-8px}}footer{{font-size:23px}}
    </style><main><header><b>{escape(brand)}</b>{data["gender"]} / T20 / {data["date"]}</header>
    <div><small>{escape(place)} &nbsp; / &nbsp; MATCH ARCHIVE</small><h1>{escape(data["slides"][0]["title"])}</h1></div>
    <div><div class="row head"><b>TEAM</b><span>15 OVERS</span><span>LAST 5</span><span>FINAL</span></div>{rows}</div>
    <section><b>{data["swing"]}</b>run swing in the final five overs</section>
    <footer>Data from Cricsheet.org<span>Open Data Commons Attribution 1.0</span></footer></main>"""


def main():
    from playwright.sync_api import sync_playwright

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--players",
        nargs="+",
        help="One bat:name, running:name or dots:name per match, in order. Place after match IDs.",
    )
    p.add_argument("matches", nargs="+")
    p.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    p.add_argument("--archive", type=Path, action="append", required=True)
    group = p.add_mutually_exclusive_group()
    brand.option(group)
    group.add_argument("--brand")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    try:
        theme = brand.local_theme(args.brand_dir) if args.brand is None else None
        if not all(mid.isdecimal() for mid in args.matches):
            raise ValueError("Use numeric catalog IDs")
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            needed = dict(
                db.execute(
                    "SELECT match_id,sha256 FROM matches WHERE match_id IN ("
                    + ",".join("?" for _ in args.matches)
                    + ")",
                    args.matches,
                )
            )
        if set(needed) != set(args.matches):
            raise ValueError("Unknown match ID")
        render = graphic
        if args.players:
            from .moments import card, moment

            render = card
            if len(args.players) != len(args.matches) or len(needed) != len(
                args.matches
            ):
                raise ValueError("Supply one player per distinct match")
            picks = dict(zip(args.matches, args.players, strict=True))
        drafts = {
            mid: moment(mid, needed[mid], doc, picks[mid])
            if args.players
            else draft(mid, needed[mid], doc)
            for mid, doc in sources(needed, args.archive)
        }
        args.out.mkdir(parents=True)
        tiles = []
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1080, "height": 1350})
            for mid in dict.fromkeys(args.matches):
                data = drafts[mid]
                folder = args.out / mid
                folder.mkdir()
                if theme:
                    brand.show(page, theme.match(data))
                else:
                    page.set_content(render(data, args.brand or "CRICKET / IN NUMBERS"))
                    page.evaluate(
                        """() => {for(const el of document.querySelectorAll('.row b,h1')){let n=parseFloat(getComputedStyle(el).fontSize);while((el.scrollWidth>el.clientWidth||el.clientHeight>(el.tagName=='H1'?420:110))&&n>28)el.style.fontSize=(--n)+'px'}if(document.body.scrollHeight>1350||document.body.scrollWidth>1080)throw Error('overflow')}"""
                    )
                page.screenshot(path=folder / "01.png")
                brand.mark_export(folder, theme)
                (folder / "story.json").write_text(
                    json.dumps(data, indent=2), encoding="utf-8"
                )
                for name, text in [
                    ("x-01", data["posts"][0]),
                    ("instagram", data["instagram"]),
                ]:
                    (folder / (name + ".txt")).write_text(text, encoding="utf-8")
                tiles.append(
                    f'<article><a href="{mid}/01.png"><img src="{mid}/01.png" alt="{escape(data["slides"][0]["title"])}"></a><p><a href="{mid}/x-01.txt">X copy</a> / <a href="{mid}/instagram.txt">Instagram copy</a> / <a href="{mid}/story.json">Evidence</a></p></article>'
                )
            browser.close()
        (args.out / "index.html").write_text(
            '<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Reserve drafts</title><style>body{background:#eef3ec;font:18px Arial;margin:4vw}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,330px),1fr));gap:24px}img{width:100%}</style><h1>Match archives / pending review</h1><main>'
            + "".join(tiles)
            + "</main>",
            encoding="utf-8",
        )
    except (ValueError, OSError, sqlite3.Error, BadZipFile) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
