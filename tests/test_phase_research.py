import json
import os
import sqlite3
import unittest
from collections import Counter
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.phase_research import compare, research
from cricsheet_lakehouse.phase_stories import choose, compose, league_cards


class Relationships(unittest.TestCase):
    def data(self, latest, initial=None, balls=180, teams=5):
        keys = ["early", "late"]
        rows = []
        table = []
        for year, v in enumerate([initial or latest, latest]):
            for key, value in zip([*keys, "overall"], v):
                peers = [value] + [1 - 2 * i / (teams - 2) for i in range(teams - 1)]
                for i, net in enumerate(peers):
                    table.append(
                        dict(
                            team=str(i),
                            season=str(year),
                            phase=key,
                            Net=net,
                            Bat=9 + net * 0.5,
                            against=9 - net * 0.5,
                            rank={
                                "Net": 1 + sum(x > net for x in peers),
                                "Bat": 1 + sum(x > net for x in peers),
                            },
                            faced=balls,
                            bowled=balls,
                            **{"Win %": 60 - 20 * year},
                        )
                    )
                    rows.extend(
                        {
                            "mid": f"{year}-{j}",
                            "team": str(i),
                            "opp": "opp",
                            "season": str(year),
                            "league": True,
                            "phase": key,
                        }
                        for j in range(5)
                    )
        return table, rows

    def find(self, *args, **kwargs):
        t, r = self.data(*args, **kwargs)
        return research(t, r, {}, "Sample", ["early", "late"], "1")["0"]

    def test_cross(self):
        for size in (3, 5, 10):
            d = self.find([2, -2, 0.1], teams=size)
            self.assertTrue(
                {"start_finish", "extremes", "spread"}
                <= {x["kind"] for x in d["choices"]}
            )
            idea = choose(d, Counter())
            self.assertEqual(idea["kind"], "extremes")
            reverse = self.find([-2, 2, 0.1], teams=size)
            self.assertNotEqual(idea["phases"], choose(reverse, Counter())["phases"])
            self.assertNotEqual(
                compose(d, idea)[0]["title"],
                compose(reverse, reverse["choices"][0])[0]["title"],
            )
        consistent = self.find([0.9, 0.9, 1.3])
        self.assertEqual(
            {x["kind"] for x in consistent["choices"]}, {"overall", "consistent"}
        )
        self.assertEqual(choose(consistent, Counter())["kind"], "overall")

    def test_guards(self):
        self.assertFalse(self.find([0.02, -0.02, 0])["choices"])
        self.assertFalse(self.find([3, -3, 0], balls=10)["choices"])
        self.assertEqual(self.find([1, -1, 0])["evidence"]["early"]["ties"]["Net"], 2)
        t, r = self.data([2, -2, 0])
        t[0]["Net"] = None
        prior = research(t, r, {}, "Sample", ["early", "late"], "0")["0"]
        self.assertNotIn("early", prior["evidence"])
        self.assertFalse(prior["choices"])
        self.assertEqual(len(league_cards(t, ["early", "late"], "1")), 1)

    def test_change(self):
        t, r = self.data([2, -2, 0], [-2, -2, 0])

        def kinds():
            return {
                x["kind"]
                for x in research(t, r, {}, "Sample", ["early", "late"], "1")["0"][
                    "choices"
                ]
            }

        self.assertTrue({"change", "joint", "conflict", "reversal"} <= kinds())
        row = next(
            x
            for x in t
            if x["season"] == "1" and x["phase"] == "early" and x["team"] == "0"
        )
        row.update(Bat=8, against=6)
        self.assertIn("concentration", kinds())
        row.update(Bat=12, against=13, Net=-1)
        self.assertIn("offset", kinds())
        for x in t[len(t) // 2 :]:
            t.append(dict(x, season="2", Net=x["Net"] + 2, Bat=x["Bat"] + 2))
        r.extend(dict(x, season="2") for x in r[:25])
        self.assertIn(
            "sustained",
            [
                x["kind"]
                for x in research(t, r, {}, "Sample", ["early", "late"], "2")["0"][
                    "choices"
                ]
            ],
        )

    def test_opportunity(self):
        def player(pid, i, n, runs):
            return {
                "id": pid,
                "name": pid,
                "mid": str(i),
                "position": 1,
                "balls": n,
                "runs": runs,
                "dots": 0,
                "boundaries": 0,
                "wickets": 0,
            }

        a = [player(pid, i, 10, 12) for pid in "AB" for i in range(3)]
        b = [
            player(pid, i, 20 if pid == "A" else 10, 30)
            for pid in "AC"
            for i in range(3)
        ]
        p, q, s = compare(a, b)
        self.assertAlmostEqual(
            p["opportunity"] + p["effectiveness"], 9 * 2 / 3 - 7.2 / 2
        )
        self.assertEqual(q["status"], "first only")
        self.assertEqual(s["status"], "last only")
        self.assertFalse(compare([], b[:1])[0]["last"]["eligible"])

    @unittest.skipUnless(
        os.getenv("CRICKET_RESEARCH_ROOT"), "Private generated reports"
    )
    def test_archive_reports(self):
        root = Path(os.environ["CRICKET_RESEARCH_ROOT"])
        for folder, file in [
            ("wpl", "wpl-2027/wpl.sqlite"),
            ("ipl", "strategic/research_mart.sqlite"),
        ]:
            out = root / "phase-strategy" / folder
            data = json.loads((out / "evidence.json").read_text())
            research = json.loads((out / "research.json").read_text())
            ids = set(data["meta"]["revisions"])
            expected = {
                f"{i:02}-{j + 1}.png"
                for i, d in enumerate(data["selections"], 1)
                for j in range(len(d["cards"]))
            }
            self.assertEqual(expected, {p.name for p in out.glob("??-?.png")})
            with closing(
                sqlite3.connect((root / file).resolve().as_uri() + "?mode=ro", uri=True)
            ) as db:
                db.row_factory = sqlite3.Row
                rows = [
                    r
                    for r in db.execute(
                        "select * from gold_team_match_outcome where stage_group='group'"
                    )
                    if r["match_id"] in ids
                ]
            for t, re in research.items():
                for p, e in re["evidence"].items():
                    prefix = {"powerplay": "pp", "middle": "mid", "death": "death"}.get(
                        p
                    )

                    def rates(team, season, prefix=prefix, rows=rows):
                        g = [
                            r
                            for r in rows
                            if r["team"] == team and r["date"][:4] == season
                        ]

                        def total(k):
                            return sum(r[k] or 0 for r in g)

                        if not prefix:
                            return 6 * total("runs_for") / total(
                                "legal_balls_faced"
                            ), 6 * total("runs_against") / total("legal_balls_bowled")
                        return tuple(
                            6
                            * total(f"{prefix}_{role}_runs")
                            / total(f"{prefix}_{role}_balls")
                            for role in ("bat", "bowl")
                        )

                    for year in e["history"]:
                        bat, allowed = rates(t, year["season"])
                        self.assertAlmostEqual(year["Bat"], bat)
                        self.assertAlmostEqual(year["against"], allowed)
                        peers = [rates(other, year["season"]) for other in research]
                        self.assertEqual(
                            year["rank"]["Net"],
                            1 + sum(x - y > bat - allowed for x, y in peers),
                        )
                        self.assertEqual(
                            year["rank"]["Bat"], 1 + sum(x > bat for x, y in peers)
                        )
                    for records in e["players"].values():
                        for which in ("first", "last"):
                            self.assertAlmostEqual(
                                sum(r[which]["share"] for r in records if r[which]), 1
                            )
                        for player in records:
                            if "opportunity" in player:
                                x, y = player["first"], player["last"]
                                self.assertAlmostEqual(
                                    player["opportunity"] + player["effectiveness"],
                                    y["share"] * y["rate"] - x["share"] * x["rate"],
                                )
                self.assertTrue(re["choices"])
                self.assertEqual(re["selected"], re["choices"][0])
