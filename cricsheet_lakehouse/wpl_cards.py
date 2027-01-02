"""Replayable WPL campaign using the shared findings and A2.2 visual grammar."""

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from . import brand
from . import story_findings as sf
from . import wpl_research as wr
from .series import export, validate_slides
from .story_graphics import slide
from .timing import india_today

DECK_SLUGS = (
    "intro",
    "evolution",
    "venues",
    "opener_rcb_mi",
    "champions",
    *("profile_" + s for s in wr.TEAM_SLUGS.values()),
)
BATCH_2_SLUGS = DECK_SLUGS[4:]
PREFIX = "a2-wpl2027-v4"


def load(root):
    folder = root / "wpl-2027"
    raw = (folder / "registry.json").read_bytes()
    reg = json.loads(raw)
    fixtures = sorted(reg["matches"] + reg["playoffs"], key=lambda f: f["date"])
    start = fixtures[0]["date"]
    if (
        reg["competition"] != wr.WPL
        or len({m["id"] for m in fixtures}) != len(fixtures)
        or len(fixtures) != 22
        or any(m["status"] != "scheduled" for m in fixtures)
    ):
        raise ValueError("Refresh the verified preseason registry")

    def connect(path):
        return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))

    with (
        connect(folder / "wpl.sqlite") as db,
        connect(root / "analytics.sqlite") as cat,
    ):
        db.row_factory = sqlite3.Row
        args = (wr.WPL, start)
        catalog = dict(
            cat.execute(
                "select match_id,sha256 from matches where competition=? and date<?",
                args,
            )
        )
        rows = [
            dict(r)
            for r in db.execute(
                """select t.*,m.year,m.winner,m.sha256,m.has_super_over,
  p.dots,p.balls,p.runs from gold_team_match_outcome t join mart_matches m using(match_id)
  join (select match_id,innings,sum(dots) dots,sum(legal_balls) balls,sum(runs) runs
  from gold_team_match_phase group by match_id,innings) p using(match_id,innings)
  where t.competition=? and t.date<? order by t.date,t.match_id,t.innings""",
                args,
            )
        ]
    if (
        not rows
        or catalog != {r["match_id"]: r["sha256"] for r in rows}
        or len(rows) != 2 * len(catalog)
    ):
        raise ValueError("WPL mart coverage or match revisions changed")
    for r in rows:
        if (
            not r["is_standard"]
            or r["balls"] != r["legal_balls_faced"]
            or r["runs"] != r["runs_for"]
            or not r["winner"]
        ):
            raise ValueError("Incomplete or nonstandard match needs research review")
    for yr, g in sf.group(rows, "year").items():
        if len(g) != 44 or sum(r["stage"] == "Final" for r in g) != 2:
            raise ValueError(f"Incomplete edition {yr}")
    return rows, reg, fixtures, hashlib.sha256(raw).hexdigest()


def plural(n, word):
    return f"{n} {word}" + (
        ("es" if word.endswith(("s", "ch")) else "s") if n != 1 else ""
    )


def team_story(options, short):
    if not options:
        raise ValueError("No eligible team evidence")
    primary = options[0]
    facts = {f["metric"]: f for f in options}
    league = facts.get("League wins")
    if not league:
        raise ValueError("Insufficient league sample for a team profile")
    phase = next((f for f in options if "aggregate" in f), None)
    order = [primary, league]
    if primary["metric"] in ("League wins", "Squad"):
        order += [phase]
    if primary["kind"] in ("decline", "rebuild") or (
        (league["difference"] or 0) < 0 and primary["kind"] != "drought"
    ):
        order.append(facts.get("Squad"))
    if primary["kind"] == "transformation":
        order.append(facts.get("Finals"))
    seen = set()
    for f in order:
        if not f or f["id"] in seen:
            continue
        seen.add(f["id"])
        vals = f["values"]
        years = f["scope"]
        m = f["metric"]
        if m == "Finals":
            n, t = vals
            title = f"{short} in the finals"
            if not t:
                title = (
                    f"{short} are still chasing a title"
                    if n > 1
                    else f"{short} reached the final"
                )
            note = "Final appearances in " + ", ".join(map(str, f["years"])) + "."
            yield slide(
                f,
                title,
                "Finals record",
                note,
                context="They won every final they reached."
                if n == t
                else "Their search for a title continues."
                if not t
                else "Only completed finals count.",
            )
        elif m == "League wins":
            a, b = f["numerator"][0], f["numerator"][-1]
            n = f["denominator"][-1]
            title = (
                (
                    f"{short} won half as often"
                    if a == 2 * b
                    else f"{short} went from {a} wins to {b}"
                )
                if len(set(f["denominator"])) == 1 and a != b and a != 1
                else f"How {short} fared in the league"
            )
            if f["kind"] == "transformation" and facts.get("Finals", {}).get(
                "numerator"
            ):
                title = (
                    f"From {plural(a, 'win')} to the title"
                    if years[-1] in facts["Finals"]["winning_years"]
                    else title
                )

            if primary["kind"] == "drought":
                title = "The route to the final"
            if primary["kind"] == "rebuild" and (f["difference"] or 0) < 0:
                title = "Wins were getting harder to find"
            note = (
                f"{abs(f['difference']):g} percentage points {'up' if f['difference'] > 0 else 'down'} across the period."
                if f["difference"]
                else "The first and last seasons finished level."
            )
            if len(years) == 1:
                note = (
                    f"{plural(b, 'win')} in {plural(n, 'league match')} in {years[0]}."
                )
            elif len(set(f["denominator"])) == 1:
                note += f" Each season had {n} league games per side."
            yield slide(
                f,
                title,
                "League matches won (%)",
                note,
                context=f"{short} finished the latest league stage with "
                + ", ".join(
                    plural(
                        c,
                        {
                            "wins": "win",
                            "losses": "loss",
                            "ties": "tie",
                            "no_results": "no result",
                        }[k],
                    )
                    for k, c in f["counts"][-1].items()
                )
                + ".",
            )
        elif m == "Squad":
            yield slide(
                f,
                (
                    f"{short} brought in {plural(vals[0], 'player')}"
                    if primary == f
                    else f"How many stayed with {short}?"
                ),
                "Post-auction squad",
                f"The {sum(vals)}-player squad is a post-auction snapshot. Selections can change.",
                context="Squad membership comes from the league’s post-auction list.",
            )
        elif "aggregate" in f:
            title = {
                "identity": f"{short} {('moved ahead' if vals[-1] > 0 else 'fell behind')} in the {m.lower()}"
                + (" overs" if m != "Powerplay" else ""),
                "advantage": f"Where {short} got ahead",
                "weakness": f"Where {short} fell behind",
                "level": f"{short} broke even",
            }[f["kind"]]
            sign = "ahead" if vals[-1] > 0 else "behind" if vals[-1] < 0 else "level"
            yield slide(
                f,
                title,
                m + (" overs" if m != "Powerplay" else "") + " · net runs per over",
                f"The league-stage average was {f['aggregate']:+.2f}. In {years[-1]} {short} finished {sign} here.",
                context="Net rate subtracts runs conceded per over from runs scored per over in the same phase.",
            )
        else:
            yield slide(
                f,
                f"Who carried {short}?",
                "Mean share of team runs (%)",
                f"{m} per innings, including extras in the team total. The names can change each match.",
                context="This measures how concentrated the scoring was.",
            )


def make(rows, reg, fixtures, deck):
    aliases = wr.TEAM_SHORT
    first = fixtures[0]
    year = first["date"][:4]
    comp = reg["provider"]
    if deck.startswith("profile_"):
        (team,) = [t for t, s in wr.TEAM_SLUGS.items() if deck == "profile_" + s]
        pool = list(sf.profile(rows, team, reg["squads"].get(team)))
        return pool, list(team_story(list(sf.ranked(pool)), aliases[team])), team
    if deck == "intro":
        pool = list(sf.honours(rows, aliases))
        f = next(x for x in pool if x["metric"] == "Titles")
        winners = f["winners"]
        n = len(winners)
        alternate = f["kind"] == "alternation"
        title = (
            "The title kept changing hands"
            if alternate
            else f"{plural(len(set(winners)), 'champion')} in {plural(n, 'season')}"
        )
        note = (
            " and ".join(f["comparison_group"]) + " took turns lifting the trophy."
            if alternate
            else f"{n} finals across the recorded seasons."
        )
        cards = [
            slide(
                f,
                title,
                "Champions by season",
                note,
                timeline=[[y, w] for y, w in zip(f["years"], winners)],
                context=f"The {len(fixtures)}-match campaign opens on {first['date']} at {first['venue']}.",
            )
        ]
        other = next((x for x in sf.ranked(pool) if x["kind"] == "drought"), None)
        if other:
            team = other["subject"]
            cards.append(
                slide(
                    other,
                    f"{team} kept finishing second",
                    "finals without a title",
                    f"{team} lost to "
                    + " and ".join(
                        f"{t} ({v})"
                        for t, v in Counter(
                            w for w, r in zip(winners, f["runners"]) if r == team
                        ).items()
                    )
                    + ".",
                    hero=str(other["sample"]),
                    context="Finals count once per edition.",
                )
            )
            # A recurring finalist can carry the story when winners have no repeating pattern.
            if not alternate and other["score"] > f["score"]:
                cards.reverse()
        return pool, cards, "The title race"
    if deck == "evolution":
        pool = list(sf.evolution(rows))
        cards = []
        for f in sf.ranked(pool):
            unit = f["unit"]
            f["metric"]
            v = f["values"]
            up = v[-1] > v[0]
            label = {
                "runs": "Mean first-innings total",
                "RPO": "Overs 16–20 · runs per over",
                "%": "Dot balls per 100 legal balls",
            }[unit]
            title = {
                "runs": "First innings",
                "RPO": "The last five overs",
                "%": "Dot balls",
            }[unit]
            title += {
                "reversal": " changed course",
                "rise": " on the rise",
                "decline": " in decline",
                "flat": " held steady",
            }[f["kind"]]
            if unit == "RPO":
                title = "The finish got faster" if up else "The pace at the finish"
            if unit == "runs":
                title = (
                    "A higher first-innings average" if up else "First-innings scores"
                )
            change = abs(f["difference"])
            size = (
                f"{change:.{2 if unit == 'RPO' else 1}f} "
                + {"%": "percentage points", "RPO": "runs per over", "runs": "runs"}[
                    unit
                ]
            )
            note = f"From {f['scope'][0]} to {f['scope'][-1]}, " + (
                ("up " if up else "down ") + size + "." if change else "unchanged."
            )
            if f["kind"] == "reversal":
                note += f" The {'low' if up else 'high'} came in {f['scope'][v.index(min(v) if up else max(v))]}."
            context = {
                "%": "A dot means zero team runs on a legal ball.",
                "RPO": "Only overs actually played count. Successful chases can end early.",
                "runs": "Each first innings carries equal weight.",
            }[unit]
            cards.append(slide(f, title, label, note, context=context))
        return pool, cards, "Scoring trends"
    if deck == "venues":
        venues = sf.group(fixtures, "venue")
        samples = {
            v: [r for r in rows if r["venue"] == v and r["innings"] == 2]
            for v in venues
        }
        short = [v.split(",")[0].removesuffix(" Stadium") for v in venues]
        f = sf.finding(
            rows,
            "Venues",
            "Archive",
            "coverage",
            short,
            list(map(len, samples.values())),
            "matches",
            relationship="categories",
            direction=0,
            effect=1,
        )
        empty = [s for s, g in zip(short, samples.values()) if not g]
        title = (
            f"No {comp} history at {empty[0]}" if empty else "How much ground history?"
        )
        cards = [
            slide(
                f,
                title,
                f"Previous {comp} matches",
                " · ".join(
                    f"{s} hosts {len(g)}" for s, g in zip(short, venues.values())
                )
                + f" in {year}.",
                context="Grounds in the same city are kept separate. A missing sample gives no scoring benchmark.",
            )
        ]
        pool = [f]
        for name, g in zip(short, samples.values()):
            if len(g) < 5:
                continue
            chase = sum(r["runs_for"] > r["runs_against"] for r in g)
            defended = [
                r["runs_against"] for r in g if r["runs_for"] < r["runs_against"]
            ]
            f = sf.finding(
                g,
                name,
                "Chases",
                "outcomes",
                ["Chases", "Defences", "Ties"],
                [
                    chase,
                    len(defended),
                    sum(r["runs_for"] == r["runs_against"] for r in g),
                ],
                "games",
                effect=abs(chase / len(g) - 0.5) * 2,
                relationship="categories",
                minimum=5,
                numerator=chase,
                denominator=len(g),
            )
            pool.append(f)
            cards.append(
                slide(
                    f,
                    f"Chasing at {name}",
                    "successful chases",
                    "Regulation results only. This sample cannot isolate the effect of the toss.",
                    hero=f"{chase} / {len(g)}",
                    context=f"Teams defending successfully averaged {sum(defended) / len(defended):.1f} runs in {plural(len(defended), 'win')}. That describes past wins only."
                    if defended
                    else "No successful defences in this sample.",
                )
            )
        if len(cards) > 1 and not empty:
            priority = {x["id"]: i for i, x in enumerate(sf.ranked(pool))}
            cards.sort(key=lambda c: priority[c["finding"]])
        return pool, cards, "Ground history"
    cards = []
    if deck == "champions":
        pool = list(sf.championship(rows, aliases))
        f = pool[0]
        n = f["denominator"]
        cards.append(
            slide(
                f,
                "Did league leaders win the title?",
                "league leaders who won the title",
                f"Just {n} seasons. League leaders in order — {', '.join(f['leaders'])}.",
                hero=f"{f['numerator']} / {n}",
                context=f"Only {plural(n, 'season')} are available. The comparison describes these editions alone.",
            )
        )
        cards.append(
            slide(
                f,
                "Where champions finished",
                "League position before the playoffs",
                f"The champions came from {len(set(f['values']))} distinct league positions.",
                timeline=[[y, "#" + str(v)] for y, v in zip(f["scope"], f["values"])],
                context="League positions count Super Over wins and full allocations for all-out innings.",
            )
        )
        topic = "The route to the title"
    else:
        ta, tb = first["teams"]
        a, b = aliases[ta], aliases[tb]
        topic = f"{a} v {b} · {first['date']}"
        pool = list(
            sf.contrasts(*([r for r in rows if r["team"] == t] for t in (ta, tb)), a, b)
        )
        games = [r for r in rows if r["team"] == ta and r["opponent"] == tb]
        if games:
            c = sf.results(games)
            pool.append(
                sf.finding(
                    games,
                    topic,
                    "Head to head",
                    "rivalry",
                    [a, b],
                    [c["wins"], c["losses"]],
                    "wins",
                    effect=1 - abs(c["wins"] - c["losses"]) / len(games),
                    relationship="categories",
                    counts=c,
                )
            )
    phases = [x for x in pool if "bat" in x]
    if len(phases) != len(sf.PHASES):
        raise ValueError("Incomplete phase contrasts")
    gap = max(abs(x["difference"]) for x in phases)
    best = [x for x in phases if abs(x["difference"]) == gap]
    f = best[0]
    a, b = f["comparison_group"]
    label = f["metric"]
    title = (
        (
            "Where champions pulled ahead"
            if deck == "champions" and f["values"][0] > f["values"][1]
            else f"The biggest gap came in the {label.lower()} overs"
        )
        if len(best) == 1
        else "The widest gaps are tied"
    )
    context = "Net runs per over compares scoring and conceding rates. Short chases can change the death-over sample."
    if deck == "champions":
        context += " Only league matches count. Eliminated teams missed the playoffs."
    cards.append(
        slide(
            f,
            title,
            label + " overs · net runs per over",
            f"{gap:.2f} runs per over separated them. "
            + (
                "League games only."
                if deck == "champions"
                else "All opponents included."
            ),
            context=context,
        )
    )
    if deck != "champions":
        cards.append(
            slide(
                f,
                "How the gap formed",
                label + " overs · team runs per over",
                "Scoring rate first, then runs conceded per over.",
                pairs=[f["bat"], f["against"]],
                context=f"{first['date']} at {first['venue']}. Rates cover {a} and {b} against all teams.",
            )
        )
        other = [x for x in phases if x != f]
        x = min(other, key=lambda x: abs(x["difference"]))
        if abs(x["difference"]) < gap:
            cards.append(
                slide(
                    x,
                    "Where they were closest",
                    x["metric"] + " overs · net runs per over",
                    f"Only {abs(x['difference']):.2f} runs per over separated {a} and {b} here.",
                    context="Recorded rates include both league games and playoffs.",
                )
            )
        rivalry = next((x for x in pool if x["kind"] == "rivalry"), None)
        if rivalry:
            cards.append(
                slide(
                    rivalry,
                    "When they met",
                    "Head-to-head wins",
                    f"{plural(rivalry['sample'], 'meeting')} before the opener at {first['venue'].split(',')[0]}.",
                    context="Head-to-head results cover only meetings between these sides.",
                )
            )
        for c in cards:
            if c["chart"] == "diverging":
                c["scale"] = max(abs(v) for p in phases for v in p["values"])
        # In a close phase comparison, a well-sampled rivalry can lead instead.
        if (
            rivalry
            and rivalry["sample"] >= 5
            and rivalry["score"] > f["score"]
            and gap < 0.5
        ):
            cards.insert(0, cards.pop())
        if gap == 0:
            cards = [c for c in cards if c["chart"] != "pairs"]
    elif len(set(pool[0]["values"])) == 1:
        # Constant league positions add nothing to a second timeline.
        cards.pop(1)
        if f["score"] > pool[0]["score"]:
            cards.reverse()
    return pool, cards, topic


def compose(deck_id, root=Path("data"), *, as_of=None, engine=4):
    if deck_id not in DECK_SLUGS:
        raise ValueError(deck_id)
    rows, reg, fixtures, digest = load(root)
    day = as_of or india_today().isoformat()
    first, last = rows[0]["date"], rows[-1]["date"]
    if not last < day < fixtures[0]["date"] or reg["retrieved"][:10] > day:
        raise ValueError("Outside preseason evidence window")
    pool, cards, topic = make(rows, reg, fixtures, deck_id)
    if not cards:
        raise ValueError("No eligible angles")
    comp = reg["provider"]
    campaign = f"{comp} {fixtures[0]['date'][:4]}"
    period = f"{first[:4]}–{last[:4]}"
    aliases_topic = wr.TEAM_SHORT.get(topic, topic)
    posts = []
    for i, c in enumerate(cards, 1):
        c.update(page=i)
        post = f"{i}/{len(cards)}  {aliases_topic} · {comp} {period}\n{c['title']}. {c['copy']}\nCricsheet.org · ODC-By 1.0"
        post = post.replace("?.", "?")
        if c["chart"] == "stack" or deck_id == "venues":
            post += f" + {comp} registry"
        if sum(1 + (ord(ch) > 127) for ch in post) > 280:
            raise ValueError(post)
        posts.append(post)
    cfg = {
        "deck_id": deck_id,
        "as_of": day,
        "first_date": first,
        "last_date": last,
        "engine": 4,
        "registry_sha256": digest,
        "retrieved": reg["retrieved"],
        "sources": [reg["source"], *reg["sources"]],
    }
    intro = (
        cards[0]["copy"]
        if cards[0]["chart"] in ("hero", "bars", "diverging")
        else cards[0]["detail"]
    )
    instagram = (
        f"{campaign}  /  {topic}\n\n"
        + cards[0]["title"].rstrip("?")
        + ("?" if cards[0]["title"].endswith("?") else ".")
        + " "
        + intro
        + "\n\n"
        + " ".join(dict.fromkeys(c["context"] for c in cards))
        + f"\n\n{first} to {last} · Cricsheet.org (ODC-By 1.0). Fixtures and squads from {comp}, checked {reg['retrieved'][:10]}."
    )
    data = {
        "name": cards[0]["title"],
        "campaign": campaign,
        "competition": comp,
        "period": period,
        "topic": topic,
        "date": last,
        "slides": cards,
        "posts": posts,
        "instagram": instagram,
        "wpl_draft": cfg,
        "selection": {
            "automatic": True,
            "format": "thread" if len(cards) > 1 else "graphic",
            "reason": topic,
            "ranked": [x["id"] for x in sf.ranked(pool)],
        },
        "findings": pool,
        "revisions": {r["match_id"]: r["sha256"] for r in rows},
        "evidence": [
            {
                "story": {
                    "id": f"wpl2027-v2-{deck_id.replace('_', '-')}",
                    "deck": deck_id,
                }
            }
        ],
    }
    if engine in (5, "5.1"):
        from .story_v5 import revise
        data=revise(data,rows,root)
    if engine == "5.1":
        from .story_refinement import refine
        refine(data, rows)
    validate_slides(data)
    if len(data["instagram"]) > 2200:
        raise ValueError("Instagram length")
    return data


def export_decks(
    deck_ids=DECK_SLUGS,
    *,
    root=Path("data"),
    social_dir=None,
    channel="msedge",
    brand_dir=None,
    prefix=PREFIX,
    as_of=None,
):
    if not brand.local_theme(brand_dir):
        raise ValueError("A2.2 brand pack required")
    folders = []
    for deck in deck_ids:
        data = compose(deck, root, as_of=as_of)
        out = (
            social_dir or root / "social"
        ) / f"{prefix}-{DECK_SLUGS.index(deck) + 1:02}-{deck.replace('_', '-')}"
        export(data, out, channel, brand_dir=brand_dir)
        folders.append(out)
    return folders


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--social-dir", type=Path)
    parser.add_argument("--decks", nargs="+", default=DECK_SLUGS, choices=DECK_SLUGS)
    parser.add_argument("--channel", default="msedge")
    parser.add_argument("--prefix", default=PREFIX)
    brand.option(parser)
    args = parser.parse_args()
    print(
        export_decks(
            args.decks,
            root=args.data_root,
            social_dir=args.social_dir,
            channel=args.channel,
            brand_dir=args.brand_dir,
            prefix=args.prefix,
        )
    )


if __name__ == "__main__":
    main()
