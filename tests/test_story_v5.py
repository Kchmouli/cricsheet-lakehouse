import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse import story_findings as sf
from cricsheet_lakehouse import story_graphics as sg
from cricsheet_lakehouse import story_refinement as sr
from cricsheet_lakehouse import story_v5 as v
from cricsheet_lakehouse import wpl_cards as w
from cricsheet_lakehouse.series import validate_slides
from cricsheet_lakehouse.story_layout import visual
from cricsheet_lakehouse.strategic_projects import BBL, IPL
from tests.test_story_engine import season


class Interpretation(unittest.TestCase):
    def test_layouts(self):
        for values, expected in [
            ([3, 1, -1], "signed"),
            ([-2, 0, 1, 3], "signed"),
            ([-2, -1, -1, 2], "change"),
            ([0, 0, 0], "diverging"),
        ]:
            c = {
                "chart": "diverging",
                "values": values,
                "labels": [str(i) for i in range(len(values))],
            }
            self.assertEqual(sr.layout(c), expected)
        with self.assertRaises(ValueError):
            sr.layout(dict(c, values=[1, None, 0]))
        self.assertEqual(
            sr.layout(
                dict(
                    c,
                    values=[-9999, 9999],
                    labels=["Very long franchise name", "Other"],
                )
            ),
            "diverging",
        )
        self.assertIsNone(sr.dominant([2, -1.99]))
        self.assertIsNone(sr.dominant([0, 0]))
        self.assertEqual(sr.dominant([-0.01, 0.16, 0.30]), (2, 67))

    def test_media(self):
        data = {
            "slides": [{"page": 1}, {"page": 2}],
            "posts": ["One"],
            "wpl_draft": {"engine": "5.1"},
            "x_media": [[1, 2]],
        }
        validate_slides(data)
        for groups in ([[1]], [[2, 1]], [[1, 1]], [[True, 2]], [[1], [2]]):
            with self.assertRaises(ValueError):
                validate_slides(dict(data, x_media=groups))

    def test_components(self):
        for a, b in [
            ((7, 9), (8, 10)),
            ((8, 10), (7, 9)),
            ((0, 0), (0, 0)),
            ((8, 5), (7, 12)),
        ]:
            self.assertEqual(sum(v.parts(a, b)), (b[0] - b[1]) - (a[0] - a[1]))
        r = list(season("First", 2000, 6))
        r[0].update(pp_bat_balls=3, pp_bat_runs=7)
        self.assertAlmostEqual(sf.rate(r, "pp", "bat"), 6 * 287 / 213)

    def test_shapes(self):
        for vals, kind in [
            ([4, 2, -1], "decline"),
            ([-1, 2, 4], "rise"),
            ([3, 1, 2], "recovery"),
            ([1, 1], "flat"),
            ([None, 2], "insufficient"),
        ]:
            self.assertEqual(v.pattern(vals), kind)

    def test_switch(self):
        for team in ["Stars", "Comets"]:
            rows = [r for year in range(4) for r in season(team, year, 4)]
            for r in rows:
                r["death_bat_runs"] = 60 - 12 * r["year"]

            def generate(rows=rows, team=team):
                return v.profile(list(sf.profile(rows, team, [])), rows, team, team)

            self.assertIn("lost ground", generate()[0]["title"])
            for r in rows:
                r["death_bat_runs"] = 24 + 12 * r["year"]
            self.assertIn("gained ground", generate()[0]["title"])
            for r in rows:
                r["death_bat_runs"] = 40
            self.assertEqual(generate()[0]["chart"], "line")
            for year in [1, 3]:
                rows.append(
                    dict(
                        rows[0],
                        year=year,
                        stage="Final",
                        stage_group="knockout",
                        winner=team,
                        match_id=str(year),
                    )
                )
            for r in rows:
                r["mid_bat_runs"] = 41 if r["year"] % 2 else 39
            self.assertIn("title seasons", generate()[0]["title"])
            rows[-1]["winner"] = "Other"
            self.assertNotIn("title seasons", generate()[0]["title"])

    @unittest.skipUnless(os.environ.get("CRICKET_RESEARCH_ROOT"), "Private archive")
    def test_replay(self):
        import json

        root = Path(os.environ["CRICKET_RESEARCH_ROOT"])
        for i, d in enumerate(w.DECK_SLUGS, 1):
            path = (
                root
                / "social"
                / f"a2-wpl2027-v5-{i:02}-{d.replace('_', '-')}"
                / "story.json"
            )
            s = json.loads(path.read_text())
            self.assertEqual(
                w.compose(d, root, engine=5, as_of=s["wpl_draft"]["as_of"]), s
            )
            refined = w.compose(d, root, engine="5.1", as_of=s["wpl_draft"]["as_of"])
            self.assertEqual(
                refined, json.loads(Path(str(path).replace("v5-", "v5.1-")).read_text())
            )
        with closing(
            sqlite3.connect(
                (root / "strategic/research_mart.sqlite").resolve().as_uri()
                + "?mode=ro",
                uri=True,
            )
        ) as db:
            db.row_factory = sqlite3.Row
            for comp in [IPL, BBL]:
                rows = [
                    dict(r)
                    for r in db.execute(
                        "select t.*,m.winner,m.year from gold_team_match_outcome t join mart_matches m using(match_id) where t.competition=? and m.is_standard=1 and m.winner is not null order by m.date",
                        [comp],
                    )
                ]
                team, g = max(sf.group(rows, "team").items(), key=lambda x: len(x[1]))
                cards = v.profile(list(sf.profile(g, team, [])), g, team, team)
                self.assertTrue(all(sg.graphic(c) for c in cards))
                draft = {
                    "slides": cards,
                    "topic": team,
                    "wpl_draft": {
                        "first_date": g[0]["date"],
                        "last_date": g[-1]["date"],
                        "retrieved": g[-1]["date"],
                    },
                    "campaign": comp,
                    "competition": comp,
                    "period": "archive",
                    "selection": {},
                }
                sr.refine(draft, g)
                validate_slides(draft)
                self.assertTrue(all(visual(c) for c in cards))
