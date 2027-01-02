"""Portable story tests, with optional local replay of the real campaign."""

import json
import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse import story_findings as sf
from cricsheet_lakehouse import story_graphics as sg
from cricsheet_lakehouse import wpl_cards as w
from cricsheet_lakehouse.strategic_projects import BBL, IPL


def season(team, year, wins):
    for i in range(8):
        row = {
            "year": year,
            "team": team,
            "winner": team if i < wins else "Visitors",
            "stage_group": "group",
            "stage": None,
            "match_id": f"{team}-{year}-{i}",
            "competition": "Cup",
            "result": "win",
            "top1_bat_share": 30,
            "top2_bat_share": 50,
        }
        for p in sf.PHASES:
            for side in ("bat", "bowl"):
                row[f"{p}_{side}_runs"] = 40
                row[f"{p}_{side}_balls"] = 30
        yield row


class StoryTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            r for i, n in enumerate([2, 3, 7]) for r in season("Stars", 2000 + i, n)
        ]

    def fact(self, v, **kwargs):
        return sf.finding(
            self.rows,
            "Stars",
            "Rate",
            "trend",
            range(len(v)),
            v,
            "%",
            effect=0.5,
            **kwargs,
        )

    def test_direction_ties_coverage_and_duplicates(self):
        f = self.fact([7, 7, 4], direction=-1)
        self.assertEqual(f["rank"], [2, 2, 1])
        self.assertEqual(f["percentage_points"], -3)
        self.assertEqual(
            len(
                list(
                    sf.ranked([f, f, self.fact([None]), self.fact([2], complete=False)])
                )
            ),
            1,
        )
        self.assertEqual(self.fact([7, 7, 4])["rank"], [1, 1, 3])
        with self.assertRaises(ValueError):
            sg.choose(self.fact([None]))
        self.assertEqual(sf.trend([3, 1, 2]), "reversal")

    def test_relationships_and_render(self):
        for v, expected in [
            ([0], "hero"),
            ([0, 0], "bars"),
            ([-2, 0, 1], "diverging"),
            ([1, 2, 3, 4, 5], "line"),
            (list(range(9)), "summary"),
        ]:
            item = sg.slide(self.fact(v), "title", "measure", "note", context="source")
            self.assertEqual(item["chart"], expected)
            self.assertEqual(sg.graphic(item), sg.graphic(item))
            if expected == "line":
                self.assertIn("white-space:nowrap", sg.graphic(item))
            if expected == "diverging":
                self.assertIn("Behind", sg.graphic(item))
        long = self.fact([1, 2])
        long["comparison_group"] = ["The very long name of a cricket player", "B"]
        self.assertEqual(sg.choose(long), "summary")
        self.assertEqual(
            sg.choose(self.fact([3, 4], relationship="composition")), "stack"
        )

    def test_outcomes(self):
        data = [
            dict(self.rows[0], winner=w, result=t)
            for w, t in [
                ("Stars", "tie"),
                ("Opponent", "win"),
                (None, "tie"),
                (None, "no result"),
            ]
        ]
        self.assertEqual(
            sf.results(data), {"wins": 1, "losses": 1, "ties": 1, "no_results": 1}
        )

    def test_reselection(self):
        def discover(rows, team, squad=()):
            return list(sf.ranked(sf.profile(rows, team, squad)))

        self.assertEqual(discover(self.rows, "Stars")[0]["kind"], "transformation")
        changed = [
            dict(r, team="Waves", winner="Waves" if r["year"] == 2000 else "Other")
            for r in self.rows
        ]
        self.assertEqual(discover(changed, "Waves")[0]["kind"], "decline")
        for row in changed:
            row["winner"] = "Waves"
            row["pp_bat_runs"] = 20 if row["year"] < 2002 else 55
        first = discover(changed, "Waves")[0]
        self.assertEqual(first["kind"], "identity")
        self.assertFalse(first["persistent"])
        squad = [{"status": "addition"}] * 9 + [{"status": "retained"}]
        self.assertEqual(
            next(
                x for x in discover(changed, "Waves", squad) if x["metric"] == "Squad"
            )["values"],
            [9, 1],
        )
        self.assertEqual(
            next(iter(w.team_story(discover(changed, "Waves"), "WV")))["finding"],
            first["id"],
        )

    def test_alternation_and_contrast(self):
        games = [
            dict(r, year=i, stage="Final", team=t, winner=t, opponent="C")
            for i, (r, t) in enumerate(zip(self.rows, "ABAB"))
        ]
        aliases = {t: t for t in "ABC"}
        self.assertEqual(next(sf.honours(games, aliases))["kind"], "alternation")
        games[0].update(team="B", winner="B")
        self.assertEqual(next(sf.honours(games, aliases))["kind"], "dominance")
        for p, label in sf.PHASES.items():
            side = [dict(r, **{f"{p}_bat_runs": 70}) for r in self.rows]
            self.assertEqual(
                max(
                    sf.contrasts(side, self.rows, "A", "B"),
                    key=lambda f: f["absolute_difference"],
                )["metric"],
                label,
            )


@unittest.skipUnless(os.getenv("CRICKET_RESEARCH_ROOT"), "Local archives required")
class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(os.environ["CRICKET_RESEARCH_ROOT"])

    def test_ipl_bbl(self):
        path = self.root / "strategic" / "research_mart.sqlite"
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.row_factory = sqlite3.Row
            for comp in (IPL, BBL):
                rows = [
                    dict(r)
                    for r in db.execute(
                        """select t.*, m.winner, m.year from gold_team_match_outcome t join mart_matches m using(match_id)
     where t.competition=? and m.is_standard=1 and m.winner is not null and t.stage_group='group' order by t.date""",
                        [comp],
                    )
                ]
                team, subset = max(
                    sf.group(rows, "team").items(), key=lambda kv: len(kv[1])
                )
                opts = list(sf.ranked(sf.profile(subset, team, [])))
                self.assertEqual(opts[0]["competition"], comp)
                cards = list(w.team_story(opts, "Club"))
                self.assertTrue(all(sg.graphic(c) for c in cards))

    def test_archive_inputs(self):
        from cricsheet_lakehouse.discover import sources

        rows, _, _, _ = w.load(self.root)
        by_id = sf.group(rows, "match_id")
        archives = sorted(
            (self.root / "landing").glob("*/source.zip"),
            key=lambda p: -p.stat().st_size,
        )
        needed = {r["match_id"]: r["sha256"] for r in rows}
        for mid, doc in sources(needed, archives):
            a, b = by_id[mid]
            raw = doc["info"]["outcome"]
            names = {doc["innings"][i]["team"]: r["team"] for i, r in enumerate((a, b))}
            self.assertEqual(
                names[raw.get("winner") or raw.get("eliminator")], a["winner"]
            )
            for inn, side, opp in zip(doc["innings"][:2], (a, b), (b, a), strict=True):
                dots = 0
                for phase, lo, hi in (("pp", 0, 6), ("mid", 6, 15), ("death", 15, 20)):
                    deliveries = [
                        d
                        for o in inn["overs"]
                        if lo <= o["over"] < hi
                        for d in o["deliveries"]
                    ]
                    runs = sum(d["runs"]["total"] for d in deliveries)
                    balls = sum(
                        not ({"wides", "noballs"} & d.get("extras", {}).keys())
                        for d in deliveries
                    )
                    dots += sum(d["runs"]["total"] == 0 for d in deliveries)
                    for team, role in ((side, "bat"), (opp, "bowl")):
                        self.assertEqual(team[f"{phase}_{role}_runs"] or 0, runs)
                        self.assertEqual(team[f"{phase}_{role}_balls"] or 0, balls)
                self.assertEqual(dots, side["dots"])

    @unittest.skipUnless(os.getenv("STORY_BROWSER"), "Requires A2.2 and Edge")
    def test_png_reproduction(self):
        import base64

        from playwright.sync_api import sync_playwright

        from cricsheet_lakehouse import brand

        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1080, "height": 1350})
            theme = brand.local_theme()
            for folder in (self.root / "social").glob(w.PREFIX + "-*"):
                story = json.loads((folder / "story.json").read_text(encoding="utf8"))
                for i, slide in enumerate(story["slides"], 1):
                    brand.show(page, theme.slide(story, slide, i))
                    actual = page.screenshot()
                    expected = (folder / f"{i:02}.png").read_bytes()
                    if actual != expected:
                        # Allow sparse subpixel antialiasing noise across Edge processes.
                        diff = page.evaluate(
                            """async input=>{
                            const layers=await Promise.all(input.map(async data=>{
                                const image=new Image();
                                image.src='data:image/png;base64,'+data;
                                await image.decode();
                                const ctx=new OffscreenCanvas(1080,1350).getContext('2d');
                                ctx.drawImage(image,0,0);
                                return ctx.getImageData(0,0,1080,1350).data;
                            }));
                            let count=0, peak=0;
                            for(let i=0;i<layers[0].length;i++){
                                const d=Math.abs(layers[0][i]-layers[1][i]);
                                if(d){count++;peak=Math.max(peak,d)}
                            }
                            return [count,peak];
                        }""",
                            [base64.b64encode(b).decode() for b in (actual, expected)],
                        )
                        self.assertLessEqual(diff[0], 100, (slide["title"], diff))
                        self.assertLessEqual(diff[1], 3, (slide["title"], diff))
                    self.assertTrue(actual == page.screenshot(), slide["title"])
                    self.assertTrue(
                        page.evaluate("""[...document.querySelectorAll('.plot b,.plot span')].every(e=>{
                    const r=e.getBoundingClientRect();
                    return r.height<64 && r.left>0 && r.right<=1080 && getComputedStyle(e).whiteSpace==='nowrap'
                    })""")
                    )
            browser.close()

    def test_replay(self):
        for deck in w.DECK_SLUGS:
            folder = (
                self.root
                / "social"
                / f"{w.PREFIX}-{w.DECK_SLUGS.index(deck) + 1:02}-{deck.replace('_', '-')}"
            )
            data = json.loads((folder / "story.json").read_text(encoding="utf8"))
            self.assertEqual(
                w.compose(deck, self.root, as_of=data["wpl_draft"]["as_of"]), data
            )
            self.assertEqual(len(data["slides"]), len(list(folder.glob("*.png"))))
            self.assertNotIn("blueprint", data["instagram"].lower())
            self.assertTrue(all(c["alt"] and c["finding"] for c in data["slides"]))
        rows, reg, fixtures, _ = w.load(self.root)
        first = fixtures[0]
        swapped = [dict(first, teams=first["teams"][::-1]), *fixtures[1:]]
        a = w.make(rows, reg, fixtures, "opener_rcb_mi")[1][0]
        b = w.make(rows, reg, swapped, "opener_rcb_mi")[1][0]
        self.assertEqual(a["values"], b["values"][::-1])
        changed = [dict(m, venue="New ground") for m in fixtures]
        self.assertEqual(len(w.make(rows, reg, changed, "venues")[1]), 1)
        self.assertEqual(
            sum(r["winner"] == r["team"] for r in rows if r["stage_group"] == "group"),
            80,
        )
