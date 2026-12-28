"""Local-only social drafts for the T20 editorial shortlist."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date
from html import escape
from pathlib import Path
from zipfile import BadZipFile

from . import brand, tournament
from .editorial import queue
from .eligibility import require_draft

CREDIT = "Data from Cricsheet https://cricsheet.org/ under the Open Data Commons Attribution License https://opendatacommons.org/licenses/by/1-0/"


def story(c, competition="IPL"):
    """Return kicker, subject, hero, measure, supporting text and caption."""
    topic = c["topic"]
    name = c.get("player") or c["team"]
    if topic == "finishing":
        return (
            "Chase pressure",
            name,
            f"{c['strike_rate']:.2f}",
            "strike rate in overs 19 and 20",
            f"{c['runs']} runs off {c['balls']} balls with 12+ runs per over required.",
            f"{name} scored {c['runs']} off {c['balls']} balls when the required rate was at least 12 before the delivery in overs 19 and 20. That is a strike rate of {c['strike_rate']:.2f} across {c['matches_faced']} standard {competition} chases, with {c['striker_outs']} striker dismissals.",
        )
    if topic == "collapse":
        return (
            "After a collapse",
            name,
            f"{c['rate_pct']:.2f}%",
            "first-innings recovery rate",
            f"In {c['recovered']} of {c['assessed']} cases, they scored 12+ without loss in the next 12 legal balls.",
            f"{name} lost three wickets within 12 legal-ball positions, then scored at least 12 without another wicket in the next 12 legal balls in {c['recovered']} of {c['assessed']} assessed {competition} first innings. Only the first cluster counts. Late clusters without time for 12 legal balls are excluded.",
        )
    if topic == "team-share":
        return (
            "Season share",
            name,
            f"{c['share_pct']:.2f}%",
            "of the team's season runs",
            f"{c['team']} in {c['season']} | {c['runs']:,} of {c['team_runs']:,} runs.",
            f"{name} scored {c['runs']:,} of {c['team']}'s {c['team_runs']:,} {competition} runs in {c['season']} ({c['share_pct']:.2f}%). The team total includes extras and every regulation innings, including playoffs.",
        )
    if topic == "dependency":
        return (
            "Boundary share",
            name,
            f"{c['rate_pct']:.2f}%",
            "of runs came in fours and sixes",
            f"{c['numerator']:,} boundary runs out of {c['denominator']:,} runs across {c['matches']} matches.",
            f"{name} scored {c['numerator']:,} of {c['denominator']:,} {competition} runs in fours and sixes ({c['rate_pct']:.2f}%). That excludes all-run fours and Super Overs.",
        )
    if topic == "rotation":
        return (
            "Strike rotation",
            name,
            f"{c['rate_pct']:.2f}%",
            "strike changes on eligible balls",
            f"{c['numerator']:,} swaps in {c['denominator']:,} eligible non-boundary deliveries.",
            f"{name} changed strike on {c['numerator']:,} of {c['denominator']:,} eligible {competition} deliveries ({c['rate_pct']:.2f}%). We checked the next ball in the same over with the same pair, excluding boundaries, extras and wickets on the measured ball.",
        )
    if topic == "pressure":
        m = c["matched"]
        a, b = m["sr_8_to_under_10"], m["sr_12_plus"]
        return (
            "Matched chases",
            name,
            f"{b:.2f}",
            "strike rate at 12+ required",
            f"At 8 to under 10 required, the matched strike rate was {a:.2f}.",
            f"{name} had a matched strike rate of {a:.2f} at 8 to under 10 required runs per over and {b:.2f} at 12+ in standard {competition} chases. We weighted the same overs and wickets remaining equally across both groups. Overlap weight was {m['overlap_weight']}. This comparison cannot establish causation.",
        )
    if topic not in ("dots", "boundaries"):
        raise ValueError("Unsupported topic")
    n, a, m, b = c["counts"]
    dots = topic == "dots"
    label = "after three dots" if dots else "after conceding a boundary"
    base = "one dot" if dots else "a non-boundary"
    verb = "hit" if dots else "conceded"
    return (
        "After three dots" if dots else "Back-to-back boundaries",
        name,
        f"{c['response_pct']:.2f}%",
        "next-ball boundary rate" if dots else "next-ball boundaries conceded",
        f"{b} in {m} attempts {label}, versus {a} in {n} after {base}.",
        f"{name} {verb} a boundary on {b} of {m} next deliveries {label} ({c['response_pct']:.2f}%), compared with {a} of {n} after {base} ({c['baseline_pct']:.2f}%). Only consecutive attempts in the same {competition} over count. Match situations vary.",
    )


def format_label(c, scope):
    gender = "Women" if scope["gender"] == "female" else "Men"
    if "edition_lead" in c:
        return f"{gender} / T20"
    if c["topic"].startswith("hundred-"):
        return f"{gender} / 100 balls"
    return f"{gender} / {scope['format']} / {scope['balls_per_over']}b"


def scoped_story(c, scope):
    if "t20_profile" in scope:
        parts = story(c, scope["competition"])
        title = scope["competition"]
        if "on_demand" in scope:
            title = " / ".join(
                x for x in (title, scope.get("team"), scope.get("opponent")) if x
            )
        parts = (title + " / " + parts[0], *parts[1:])
    else:
        parts = _scoped_story(c, scope)
    if "preview" in scope and "profile" in scope["schedule"]:
        return (
            *parts[:-1],
            f"{scope['preview']} History from {scope['first']} to {scope['last']}. {parts[-1]}",
        )
    return parts


def _scoped_story(c, scope):
    from .context import LABELS

    gender = {"male": "Men", "female": "Women"}[scope["gender"]]
    if c["topic"].startswith(("odi-", "odm-")):
        event = scope["competition"] or "ODI"
        filters = "".join(" / " + scope[k] for k in ("team", "opponent") if scope[k])
        title = event + filters
        caption = f"{title} ({gender}). {c['player']} | {c['value']} {c['measure']}. {c['detail']} Sample of {c['matches']} matches. {scope['sample_note']}"
        return title, c["player"], c["value"], c["measure"], c["detail"], caption
    if "headline" in c:
        topic = {
            "late-runs": "Overs 41-50",
            "hundred-finish": "Balls 81-100",
            "hundred-control": "Balls 81-100",
            "fourth": "Fourth innings",
            "rebuild": "Early wickets",
            "pressure": "Bowling pressure",
            "workload": "Bowling workload",
        }.get(c["topic"])
        event = scope["competition"] or scope["level"].title()
        if topic:
            event = ("Test" if scope["format"] == "Test" else event) + " / " + topic
        label = f"{gender}, {scope['format']}, {scope['balls_per_over']}-ball overs"
        if c["topic"].startswith("hundred-"):
            label = f"{gender}, five-ball sets"
        caption = f"{event} ({label}). {c['player']} | {c['headline']}. {c['detail']} {scope['sample_note']}"
        return (event, c["player"], c["value"], c["measure"], c["detail"], caption)
    measure = LABELS[c["topic"]]
    name = c["player"]
    event = scope["competition"] or scope["level"].title()
    filters = "".join(" / " + str(scope[k]) for k in ("team", "opponent") if scope[k])
    line = f"{event}{filters}"
    if "edition_lead" in c:
        lead = c["edition_lead"]
        role = "leading run-scorer" if c["topic"] == "runs" else "leading wicket-taker"
        if lead["leaders"] > 1:
            role = "joint " + role
        line = f"{event} {lead['year']} / {role}"
    day = date.fromisoformat(c["best_date"]).strftime("%d %b %Y")
    detail = f"Best in one innings: {c['best']} vs {c['best_opponent']} ({day})."
    text = f"{name} recorded {c['total']:,} {measure} across {c['contributing_matches']} contributing matches in {line} ({gender}, {scope['level']}, {scope['format']}, {scope['balls_per_over']}-ball overs). {detail}"
    if "preview" in scope:
        unit = {"runs": "runs", "wickets": "wickets"}.get(c["topic"], measure)
        text = (
            f"{scope['preview']} From {scope['first']} to {scope['last']}, "
            f"{name} recorded {c['total']:,} {unit} in the selected {gender.lower()}'s matches. {detail}"
        )
    if "edition_lead" in c:
        if lead["shared_with"]:
            detail = f"Level with {', '.join(lead['shared_with'])}. {detail}"
        text = f"{line} | {name}, {c['total']} {c['topic']}. {detail}"
    return (line, name, f"{c['total']:,}", measure, detail, text)


def card(parts, period, label="IPL"):
    kicker, name, value, measure, detail, _ = map(escape, parts)
    if " | " in detail and detail.endswith(".") and detail[-11:-7].isdigit():
        detail = (
            detail[:-11]
            + "<span style='white-space:nowrap'>"
            + detail[-11:]
            + "</span>"
        )
    if period[:4] == period[-4:]:
        period = period[:4]
    return f"""<!doctype html><meta charset="utf-8">
<style>
*{{box-sizing:border-box}}body{{margin:0;color:#f3f5ed;font-family:Arial,sans-serif;background:#092a30}}
main{{height:100vh;padding:64px 72px;display:flex;flex-direction:column;justify-content:space-between;position:relative;overflow:hidden;background:radial-gradient(ellipse at 93% 7%,#185254,transparent 56%)}}
header,footer{{display:flex;align-items:center;justify-content:space-between;font-weight:bold;font-size:26px;letter-spacing:2px}}
header span{{display:flex;align-items:center;gap:18px}}
i{{width:40px;height:35px;background:repeating-linear-gradient(90deg,#cafa70 0 8px,transparent 8px 15px);transform:skew(-13deg)}}
header small{{font-size:22px;color:#b8d9d5}}
section{{position:relative;z-index:1}}
.tag{{font-size:30px;font-weight:700;color:#cafa70;letter-spacing:4px;text-transform:uppercase;margin-bottom:28px}}
h1{{font-size:86px;letter-spacing:-3px;margin:0;line-height:1.1}}
strong{{font-size:228px;line-height:1.12;display:block;letter-spacing:-12px;color:#cafa70;margin:14px 0}}
h2{{margin:0;font-size:50px;letter-spacing:-1px}}
p{{margin:0;font-size:40px;line-height:1.24;color:#e0eeea;max-width:925px;padding-left:30px;border-left:7px solid #ff896e}}
footer{{border-top:2px solid #4c7374;padding-top:28px;color:#bfdbd7;font-size:23px;letter-spacing:0}}
svg{{position:absolute;top:13%;right:-65px}}
@media(min-height:1200px){{main{{padding-block:85px}}strong{{margin:40px 0}}p{{font-size:44px}}}}
</style><main>
<header><span><i></i> CRICSHEET LAKEHOUSE</span><small>{escape(label)} <span style="display:inline;white-space:nowrap">/ {escape(period)}</span></small></header>
<svg width="470" height="470" viewBox="-235 -235 470 470">
<g fill="none" stroke="#598784" stroke-width="2" opacity=".55"><circle r="222"/><circle r="170"/><circle r="120"/><path d="M-220 0H220M0 -220V220" stroke-dasharray="4 10"/></g>
<g transform="rotate(38)"><path d="M0 83V230M-22 83V181M22 83V154" stroke="#7baba3" stroke-width="5"/>
<circle r="86" fill="#ff896e"/><path d="M0 -86Q-33 0 0 86" stroke="#932d2b" fill="none" stroke-width="5"/>
<path d="M-12 -85Q-45 0 -12 85M12 -85Q-21 0 12 85" fill="none" stroke="#fff2d8" stroke-width="5" stroke-dasharray="5 6"/></g></svg>
<section><div class="tag">{kicker}</div><h1>{name}</h1><strong>{value}</strong><h2>{measure}</h2></section>
<p>{detail}</p><footer><span>Data from Cricsheet.org</span><span>Open Data Commons Attribution 1.0</span></footer></main>"""


def matchup_caption(c, scope):
    """Short shared text for a scheduled team matchup."""
    from .context import LABELS

    gender = "Women's" if scope["gender"] == "female" else "Men's"
    event = scope["competition"] or "International"
    unit = {"runs": "runs", "wickets": "wickets"}.get(c["topic"], LABELS[c["topic"]])
    line = (
        f"{gender} {scope['format']} | {event} | {scope['team']} vs {scope['opponent']}"
    )
    period = f"{scope['first']} to {scope['last']}"
    text = f"{line}\n{period}\n\n{c['player']} recorded {c['total']:,} {unit} for {scope['team']}. Best in one innings: {c['best']}."
    return (
        text
        + "\n\nCricsheet https://cricsheet.org/ | ODC-By https://opendatacommons.org/licenses/by/1-0/"
    )


def export_caption(parts, label, dates, c, scope):
    if scope and "on_demand" in scope:
        if c["topic"] in ("dots", "boundaries"):
            n, a, m, b = c["counts"]
            compare = (
                ("3 dots", "1 dot", "hit")
                if c["topic"] == "dots"
                else ("boundary", "non-boundary", "conceded")
            )
            event = " / ".join(
                x
                for x in (
                    scope["competition"],
                    scope.get("team"),
                    scope.get("opponent"),
                )
                if x
            )
            return (
                f"{event} | {label} | {dates}\n"
                f"{c['player']} | Next-ball boundaries {compare[2]} (same over)\n"
                f"After {compare[0]} {b}/{m} ({c['response_pct']:g}%) vs after {compare[1]} {a}/{n} ({c['baseline_pct']:g}%)."
                "\nCricsheet https://cricsheet.org/ | ODC-By https://opendatacommons.org/licenses/by/1-0/"
            )
        fact = f"{parts[1]} | {parts[2]} {parts[3]}"
        if "edition_lead" in c and c["edition_lead"]["shared_with"]:
            fact += " (level with " + ", ".join(c["edition_lead"]["shared_with"]) + ")"
        detail = parts[4] if "headline" in c else dates
        return (
            f"{parts[0]} | {label}\n{fact}\n{detail}"
            "\n\nCricsheet https://cricsheet.org/ | ODC-By https://opendatacommons.org/licenses/by/1-0/"
        )
    caption = parts[-1] + f"\n\n{label} snapshot {dates}.\n{CREDIT}\n\n#CricketStats"
    if (
        scope
        and scope.get("schedule")
        and scope.get("opponent")
        and "total" in c
        and not scope["schedule"].get("profile")
    ):
        caption = matchup_caption(c, scope)
    return caption


def render(report, period, out, channel, *, brand_dir=None):
    require_draft(report.get("scope"))
    theme = brand.local_theme(brand_dir)
    from playwright.sync_api import sync_playwright

    if not report["candidates"]:
        raise ValueError("No unreviewed stories")
    out.mkdir(parents=True, exist_ok=False)
    tiles = []
    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel=channel, headless=True)
        page = browser.new_page()
        page.route("**/*", lambda route: route.abort())
        for index, c in enumerate(report["candidates"], 1):
            scope = report.get("scope")
            label = report.get("label", "IPL")
            dates = period
            if scope:
                parts = scoped_story(c, scope)
                label = format_label(c, scope)
                dates = scope["first"] + " to " + scope["last"]
                if "headline" in c:
                    dates = c["evidence"][0]["date"]
            else:
                parts = story(c, label)
                if "competition" in report:
                    event = report["competition"]
                    dates = event["first"] + " to " + event["last"]
            stem = f"{index:02d}-{c['topic']}"
            caption = export_caption(parts, label, dates, c, scope)
            (out / f"{stem}.txt").write_text(caption, encoding="utf-8")
            evidence = {
                "period": period,
                "catalog_version": report["catalog_version"],
                "coverage": report["topics"][c["topic"]],
                "story": c,
            }
            (out / f"{stem}.json").write_text(
                json.dumps(evidence, indent=2), encoding="utf-8"
            )
            for size, height in (("square", 1080), ("portrait", 1350)):
                page.set_viewport_size({"width": 1080, "height": height})
                if theme:
                    brand.show(page, theme.stat(parts, dates, label, height))
                else:
                    page.set_content(
                        card(parts, dates[:4] if "headline" in c else period, label)
                    )
                    page.evaluate("""() => {
                        const heading=document.querySelector('header small')
                        heading.style.maxWidth='460px'
                        heading.style.textAlign='right'
                        heading.style.overflowWrap='anywhere'
                        for(const [tag,width] of [['.tag',690],['h1',680],['strong',760],['h2',915]]){
                            const el=document.querySelector(tag)
                            el.style.width=width+'px'
                            el.style.whiteSpace='nowrap'
                            let n=parseFloat(getComputedStyle(el).fontSize)
                            while(el.scrollWidth>width && n>22) el.style.fontSize=(--n)+'px'
                            if(tag==='.tag' && el.scrollWidth>width){
                                el.style.whiteSpace='normal'
                                el.style.letterSpacing='1px'
                            }
                            if(el.scrollWidth>width)throw Error('Text too wide: '+tag)
                        }
                        if(document.querySelector('footer').getBoundingClientRect().bottom>innerHeight-40)throw Error('Card overflow')
                    }""")
                page.screenshot(path=out / f"{stem}-{size}.png")
            tiles.append(f"""<article><a href="{stem}-portrait.png"><img alt="{escape(parts[1])}" src="{stem}-portrait.png"></a>
            <h2>{escape(parts[0])}</h2><nav><a href="{stem}-square.png">Square</a>
            <a href="{stem}-portrait.png">Portrait</a> <a href="{stem}.txt">Caption</a> <a href="{stem}.json">Evidence</a></nav>
            <p>{escape(caption)}</p><code>{escape(c["review_key"])}</code></article>""")
        browser.close()
    brand.mark_export(out, theme)
    (out / "index.html").write_text(
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Cricket draft review</title>
<style>body{font:16px/1.45 Arial;background:#edf2eb;color:#092a30;margin:4vw}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,350px),1fr));gap:24px}article{background:white;padding:18px;border-radius:14px;overflow-wrap:anywhere}img{width:100%}p{white-space:pre-line}nav{display:flex;flex-wrap:wrap;gap:14px}a{color:#00635e;font-weight:bold}code{color:#546965}</style>
<h1>Cricket draft review</h1>Local drafts only. Check the figures and wording before posting.<br><br><main>"""
        + "".join(tiles)
        + "</main></html>",
        encoding="utf-8",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/analytics.sqlite"))
    parser.add_argument(
        "--history", type=Path, default=Path("data/story-reviews.sqlite")
    )
    parser.add_argument("--archive", type=Path, action="append", required=True)
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--channel", default="msedge")
    tournament.arguments(parser)
    brand.option(parser)
    args = parser.parse_args()
    try:
        if args.out.exists():
            raise ValueError(
                "Select a new output directory to preserve existing drafts"
            )
        with closing(
            sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("BEGIN")
            report = queue(
                db,
                args.archive,
                args.history,
                args.limit,
                tournament.from_args(db, args),
            )
            lo = report["competition"]["first"][:4]
            hi = report["competition"]["last"][:4]
        render(report, f"{lo}-{hi}", args.out, args.channel, brand_dir=args.brand_dir)
        print(args.out / "index.html")
    except (ValueError, OSError, sqlite3.Error, BadZipFile, ImportError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
