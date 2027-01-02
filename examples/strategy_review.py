"""Generate local, non-approvable research reports from existing marts."""

import json
from html import escape
from pathlib import Path

from playwright.sync_api import sync_playwright

from cricsheet_lakehouse import brand, wpl_cards
from cricsheet_lakehouse.league_strategy import discover, group, load, matrix
from cricsheet_lakehouse.strategic_projects import IPL, WPL
from cricsheet_lakehouse.strategy_views import CSS, chart, frame, story

from .strategy_verify import verify


def benchmark(root):
    decks = []
    for i, k in enumerate(wpl_cards.DECK_SLUGS, 1):
        folder = root / "social" / f"a2-wpl2027-v5.1-{i:02}-{k.replace('_', '-')}"
        original = json.loads((folder / "story.json").read_text(encoding="utf8"))
        if (
            wpl_cards.compose(
                k, root, engine="5.1", as_of=original["wpl_draft"]["as_of"]
            )
            != original
        ):
            raise ValueError("Campaign replay changed")
        decks.append((original, folder / "01.png"))
    return decks


def select(pool, decks):
    groups = group(pool, "team")
    used = set()
    for d, old in decks:
        topic = d["topic"]
        options = groups.get(topic, [])
        used.add(topic)
        cards = d["slides"]
        ranked = sorted(
            (f for f in d["findings"] if f["eligible"]),
            key=lambda f: f["score"],
            reverse=True,
        )
        priority = max((f.get("editorial_priority", 0) for f in ranked), default=0)
        if options and options[0]["score"] > priority:
            updated = story(options[0])
            if len(cards) == 2 and cards[0]["layout"] == "units":
                updated.append(cards[0])
            cards = updated
        elif not options and ranked:
            top = ranked[0]["id"]
            lead = next((i for i, c in enumerate(cards) if c["finding"] == top), 0)
            if lead and cards[lead]["layout"] in ("paired", "line", "hero"):
                cards = [cards[lead], *cards[:lead], *cards[lead + 1 :]]
        yield topic, cards, old, [(f["id"], f["score"]) for f in ranked]
    for team, ideas in groups.items():
        if team not in used:
            yield team, story(ideas[0]), None, []


def render(page, html, path):
    page.set_viewport_size({"width": 1080, "height": 1350})
    brand.show(page, html)
    issues = page.evaluate("""()=>{
    const nodes=[...document.querySelectorAll('.viz b,.viz span,.viz .measure,h2,p,.credit div')].filter(n=>n.innerText.trim());
    const lum=c=>c.match(/[0-9.]+/g).slice(0,3).map(Number).map(n=>n/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((a,b,i)=>a+b*[.2126,.7152,.0722][i],0);
    return nodes.flatMap((n,i)=>{
      let r=n.getBoundingClientRect(),s=getComputedStyle(n),p=n;
      while(p.parentElement&&getComputedStyle(p).backgroundColor==='rgba(0, 0, 0, 0)')p=p.parentElement;
      let l=lum(s.color),b=lum(getComputedStyle(p).backgroundColor);
      if((Math.max(l,b)+.05)/(Math.min(l,b)+.05)<3)return ['contrast '+n.innerText];
      if(parseFloat(s.fontSize)*1.8/3<9)return ['small '+n.innerText];
      return nodes.slice(i+1).filter(m=>{
        let t=m.getBoundingClientRect();
        return !n.contains(m)&&!m.contains(n)&&Math.min(r.right,t.right)-Math.max(r.left,t.left)>2&&Math.min(r.bottom,t.bottom)-Math.max(r.top,t.top)>3;
      }).map(m=>n.innerText+' / '+m.innerText);
    })}""")
    if issues:
        raise ValueError((path, issues))
    page.screenshot(path=path)


def report(
    root, out, comp, file, decks, page, theme, registry=None, *, relationships=False
):
    out.mkdir(parents=True, exist_ok=True)
    rows, meta = load(root / file, root, comp)
    table = matrix(rows)
    pool = discover(table, rows)
    checks = verify(rows, [d for d, p in decks], registry) if decks else {}
    if registry:
        meta.update(
            registry=registry["retrieved"],
            sources=registry["sources"],
            fixtures=len(registry["matches"] + registry["playoffs"]),
        )
    period = rows[0]["season"] + "–" + rows[-1]["season"]
    parts = [
        '<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">'
        + CSS,
        f"<h1>{escape(comp)} · {period}</h1><p>Private strategy research · Evidence through {meta['through']} · Cricsheet.org (ODC-By 1.0)</p>",
        f'<p>{len(meta["revisions"])} standard decided matches including playoffs. {len(meta["excluded"])} excluded. League tables use group games only. <a href="#league">Explore rankings</a> · <a href="evidence.json">Evidence and alternatives</a></p>',
    ]
    if registry:
        parts.append(
            f'<p>Fixture and squad registry checked {registry["retrieved"][:10]}. <a href="comparison.png">Previous and current covers</a> · <a href="all-slides.png">Compare all slides</a></p>'
        )
    previous = {}
    research = {}
    if relationships:
        from collections import Counter

        from cricsheet_lakehouse.league_strategy import PHASES
        from cricsheet_lakehouse.phase_research import players
        from cricsheet_lakehouse.phase_research import research as investigate
        from cricsheet_lakehouse.phase_stories import choose, compose, league_cards

        used = Counter()
        baseline = root / "phase-strategy" / out.name
        if not (baseline / "evidence.json").exists():
            baseline = root / "strategy-review" / out.name
        prior = json.loads((baseline / "evidence.json").read_text(encoding="utf8"))
        if prior["meta"]["revisions"] != meta["revisions"]:
            raise ValueError("Benchmark inputs changed")
        previous = {s["topic"]: (s, i) for i, s in enumerate(prior["selections"], 1)}
        research = investigate(
            table,
            rows,
            players(root / file, root, rows, comp),
            comp,
            PHASES,
            rows[-1]["season"],
        )
        aliases = json.loads(
            Path(__file__)
            .with_name("league_abbreviations.json")
            .read_text(encoding="utf8")
        )

        league = league_cards(table, PHASES, rows[-1]["season"], aliases)
        parts.append(
            '<p><a href="comparison.png">Before and after</a> · <a href="all-slides.png">All slides</a> · <a href="research.json">Player evidence and ranking</a></p><div class="grid">'
        )
        meta["league_graphics"] = league
        for n, c in enumerate(league):
            path = out / f"league-{n + 1}.png"
            render(
                page,
                frame(
                    theme, comp, rows[-1]["season"], "League · all opponents", league, n
                ),
                path,
            )
            parts.append(
                f'<a href="{path.name}"><img src="{path.name}" alt="{escape(str(c["cells"]))}"></a>'
            )
        parts.append("</div>")
    pairs = []
    sheets = []
    selections = []
    for i, (topic, cards, old, ranked) in enumerate(select(pool, decks), 1):
        parts.append(f'<section><h2>{escape(topic)}</h2><div class="grid">')
        if relationships:
            prior_card, idx = previous[topic]
            old = baseline / f"{idx:02}-1.png"
            if topic in research:
                item = research[topic]
                selected = choose(item, used)
                if selected:
                    cards = compose(item, selected)
                    used[selected["kind"]] += 1
                    item["selected"] = selected
                for rank, alt in enumerate(item["alternatives"], 1):
                    preview = compose(item, alt)[0]
                    alt["headline"] = preview["title"]
                    if alt["kind"] == "player":
                        path = out / f"alternative-{i:02}-{rank}.png"
                        render(
                            page,
                            frame(
                                theme,
                                comp,
                                item["season"] + " · League · all opponents",
                                topic,
                                [preview],
                                0,
                            ),
                            path,
                        )
                        alt["proof"] = path.name
                item["before"] = prior_card["cards"][0]["title"]
                item["after"] = cards[0]["title"]
                parts.append(
                    f"<p>Earlier lead · {escape(item['before'])}</p></div><div class='grid'>"
                )
        if old:
            for title, files in [
                (
                    "Previous" if relationships else "V5.1",
                    [
                        baseline / f"{idx:02}-{n + 1}.png"
                        for n in range(len(prior_card["cards"]))
                    ]
                    if relationships
                    else sorted(old.parent.glob("*.png")),
                ),
                ("Strategy", [out / f"{i:02}-{n + 1}.png" for n in range(len(cards))]),
            ]:
                images = "".join(f'<img src="{p.resolve().as_uri()}">' for p in files)
                sheets.append(
                    f"<section><b>{escape(topic)} · {title}</b><div>{images}</div></section>"
                )
        selections.append(
            {"topic": topic, "cards": cards, "previous_candidates": ranked}
        )
        for j, c in enumerate(cards):
            path = out / f"{i:02}-{j + 1}.png"
            if c["layout"] == "signed" and not min(c["values"]) < 0 < max(c["values"]):
                raise ValueError("Signed trend needs a zero crossing")
            if c["layout"] in ("contribution", "diverging") and c.get(
                "scale", max(map(abs, c["values"]))
            ) < max(map(abs, c["values"])):
                raise ValueError("Bar scale clips observations")
            if registry and c["layout"] in ("units", "venue"):
                c["registry_label"] = f"{comp} · Registry {registry['retrieved'][:10]}"
            scope = period
            if relationships:
                if topic in research:
                    scope = (
                        period
                        if research[topic].get("selected", {}).get("historical")
                        else str(rows[-1]["season"])
                    ) + " · League"
                elif c["layout"] == "results" or c["finding"].endswith("/Titles"):
                    scope += " · Finals"
                else:
                    scope += " · All opponents" if " v " in topic else " · Competition"
            if relationships and topic in research:
                if c["layout"] == "contribution" and any(
                    str(year) in c["unit"]
                    for year in (rows[0]["season"], rows[-1]["season"])
                ):
                    scope = period + " · League"
                if c.get("comparison"):
                    scope = rows[-1]["season"] + " · League"
                scope += " · all opponents"
            render(page, frame(theme, comp, scope, topic, cards, j), path)
            if (
                c["layout"] == "signed"
                and not page.locator("svg [stroke-dasharray]").count()
            ):
                raise ValueError("Missing zero line")
            if not j and old:
                pairs.extend([old, path])
            alt = " ".join([c["title"], c["unit"], *c["display"], c["detail"]])
            parts.append(
                f'<a href="{path.name}"><img src="{path.name}" alt="{escape(alt)}"></a>'
            )
        parts.append("</div>")
        if topic in research:
            from .phase_review import detail

            parts.append(detail(research[topic]))
        if registry and topic in registry["squads"]:
            from collections import Counter

            counts = Counter(p["status"] for p in registry["squads"][topic])
            parts.append(
                "<p>Post-auction squad · "
                + " · ".join(f"{n} {escape(k)}" for k, n in counts.items())
                + "</p>"
            )
        for x in [x for x in pool if x["team"] == topic]:
            a, b = x["history"][0], x["history"][-1]
            first, second = x["split"]
            note = (
                "The win rate moved in the opposite direction." if x["conflict"] else ""
            )
            parts.append(
                f"<details><summary>{x['phase'].capitalize()} · {x['change']:+.2f} net runs per over · #{x['rank']} in {b['season']}</summary><p>{a['season']} to {b['season']} · batting {x['bat']:+.2f}, defence {x['defence']:+.2f}. League wins {a['Win %']:.1f}% to {b['Win %']:.1f}%. {note} Latest wins batting first {first[0]}/{first[1]}, chasing {second[0]}/{second[1]}. Small samples cannot establish cause.</p>"
            )
            if x["roles"]:
                parts.append(
                    f"<p>{len(x['roles'])} returning bowlers changed their share of team innings bowling in this phase by at least 40 percentage points. Availability may affect usage.</p>"
                )
            parts.append("</details>")
        parts.append("</section>")
    parts.append(
        '<section id="league"><h2>League comparisons</h2><p>Dark marks the leading third, peach the bottom third. Ranks use unrounded values and share ties. Lower is better for economy, wickets lost and batting dot rate. Dashes mean missing exposure. Scroll horizontally for more columns.</p><p>Bat and Net use team runs per six legal balls. Economy charges batter runs, wides and no-balls. Lost and Taken are dismissal counts including run-outs. Boundary % uses fours and sixes per non-wide delivery. Dot % uses legal scoreless balls. Season win % repeats across phases. Incomplete phases count actual balls. Group games only, no tiebreak deliveries.</p>'
    )
    overall = [r for r in table if r["phase"] == "overall"]
    for relation in ("bump", "scatter"):
        parts.append(chart(relation, overall))
    for season, g in reversed(list(group(table, "season").items())):
        parts.append(f"<h2>{escape(season)}</h2>")
        for phase, h in group(g, "phase").items():
            parts.append(f"<h3>{phase.title()}</h3>" + chart("league", h))
    parts.append("</section>")
    (out / "evidence.json").write_text(
        json.dumps(
            {
                "meta": meta,
                "checks": checks,
                "matrix": table,
                "candidates": pool,
                "selections": selections,
            },
            indent=2,
            allow_nan=False,
        ),
        encoding="utf8",
    )
    if research:
        (out / "research.json").write_text(
            json.dumps(research, indent=2, allow_nan=False), encoding="utf8"
        )
    html = out / "index.html"
    html.write_text("".join(parts), encoding="utf8")
    page.set_viewport_size({"width": 360, "height": 800})
    page.goto(html.resolve().as_uri())
    if not page.evaluate(
        "document.body.scrollWidth<=360 && [...document.images].every(i=>i.naturalWidth===1080)"
    ):
        raise ValueError("Mobile layout")
    page.set_viewport_size({"width": 1200, "height": 900})
    page.locator("figure").first.evaluate("e=>e.scrollIntoView()")
    page.screenshot(path=out / "charts.png")
    page.locator("#league").screenshot(path=out / "league.png")
    if pairs:
        page.set_viewport_size({"width": 1440, "height": 900})
        page.set_content(
            "<style>body{margin:0;display:grid;grid-template-columns:repeat(4,360px)}img{display:block;width:360px}div{font:700 18px Arial}</style>"
            + "".join(
                f'<div>{("Previous" if relationships else "V5.1") if i % 2 == 0 else "Strategy"}<img src="{p.resolve().as_uri()}"></div>'
                for i, p in enumerate(pairs)
            )
        )
        page.evaluate("Promise.all([...document.images].map(i=>i.decode()))")
        page.screenshot(path=out / "comparison.png", full_page=True)
        page.set_content(
            "<style>body{margin:0;background:#eee;display:grid;grid-template-columns:1fr 1fr;font:20px Arial}section{padding:8px}div{display:flex}img{width:230px}</style>"
            + "".join(sheets)
        )
        page.evaluate("Promise.all([...document.images].map(i=>i.decode()))")
        page.screenshot(path=out / "all-slides.png", full_page=True)
    print(comp, len(selections), len(table), len(checks))


def main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--relationships", action="store_true")
    relationships = parser.parse_args().relationships
    root = Path("data")
    dest = root / ("editorial-reports" if relationships else "strategy-review")
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        page = b.new_page()
        theme = brand.local_theme()
        report(
            root,
            dest / "wpl",
            WPL,
            "wpl-2027/wpl.sqlite",
            benchmark(root),
            page,
            theme,
            wpl_cards.load(root)[1],
            relationships=relationships,
        )
        report(
            root,
            dest / "ipl",
            IPL,
            "strategic/research_mart.sqlite",
            [],
            page,
            theme,
            relationships=relationships,
        )
        b.close()


if __name__ == "__main__":
    main()
