"""Reconcile excluded-player views independently against source deliveries."""

import json
import os
import unittest
from collections import Counter, defaultdict
from pathlib import Path

from cricsheet_lakehouse.discover import sources
from cricsheet_lakehouse.phase_research import compare, excluded
from cricsheet_lakehouse.phase_stories import league_cards, support_for


def row(pid, mid, runs, balls):
    return {
        "id": pid,
        "mid": mid,
        "name": pid,
        "position": 1,
        "runs": runs,
        "balls": balls,
        "dots": 0,
        "boundaries": 0,
        "wickets": 0,
        "appearances": [0, 1, 2, 3],
    }


class Editorial(unittest.TestCase):
    def test_scopes(self):
        g = (
            [row("A", i, 20, 10) for i in range(3)]
            + [row("B", i, 10, 10) for i in range(4)]
            + [row("B", 4, 40, 10)]
        )
        self.assertEqual(excluded(g, "A", "bat")["rest"]["rate"], 160)
        v = excluded(g, "A", "bat", True)
        self.assertEqual(v["differences"]["rate"], 100)
        self.assertEqual(v["matches"], [0, 1, 2, 3])
        self.assertEqual(excluded(g, "B", "bowl")["player"]["rate"], 9.6)
        self.assertIsNone(v["share"]["wickets"])
        self.assertTrue(v["eligible"])
        self.assertFalse(excluded(g[1:], "A", "bat")["eligible"])
        self.assertIsNone(excluded(g, "C", "bat"))
        self.assertIsNone(excluded(g[:3], "A", "bat")["differences"]["rate"])
        self.assertIsNone(excluded([row("A", 0, 0, 0)], "A", "bowl")["player"]["rate"])

    def test_discipline(self):
        players = {
            role: compare(
                [],
                [
                    row(pid, i, n, 10)
                    for pid, n in [("A", 20), ("B", 8)]
                    for i in range(3)
                ],
                role,
            )
            for role in ("bat", "bowl")
        }
        a = {"history": [{"Net": 2, "Bat": 10, "against": 8}], "players": players}
        b = {"history": [{"Net": -1, "Bat": 7, "against": 8}], "players": players}
        idea = {"historical": False, "phases": ["b", "a"], "kind": "spread"}
        data = {"evidence": {"a": a, "b": b}}
        self.assertEqual(support_for(data, idea)[0][1:3], ("a", "bat"))
        b["history"][0].update(Bat=10, against=11)
        self.assertEqual(support_for(data, idea)[0][1:3], ("a", "bowl"))
        idea["historical"] = True
        self.assertFalse(support_for(data, idea))

    def test_heatmap(self):
        rows = [
            {
                "team": str(i),
                "season": "now",
                "phase": p,
                "Net": (i - 2) / 3,
                "rank": {"Net": i + 1},
                "faced": 90,
                "bowled": 95,
            }
            for p in ("a", "b", "overall")
            for i in range(7)
        ]

        def cards():
            return league_cards(rows, ["a", "b"], "now")

        pages = cards()
        self.assertEqual(pages[0]["peak"], pages[1]["peak"])
        for x in rows:
            x["Net"] = 0
            x["rank"]["Net"] = 1
        self.assertNotEqual(pages[0]["title"], cards()[0]["title"])
        self.assertFalse(cards()[0]["angles"])

    @unittest.skipUnless(os.getenv("CRICKET_RESEARCH_ROOT"), "Generated reports")
    def test_replay(self):
        root = Path(os.environ["CRICKET_RESEARCH_ROOT"])
        archives = sorted(
            (root / "landing").glob("*/source.zip"), key=lambda p: -p.stat().st_size
        )
        for league in ("wpl", "ipl"):
            path = root / "editorial-reports" / league
            research = json.loads((path / "research.json").read_text())
            doc = json.loads((path / "evidence.json").read_text())
            old = json.loads(
                (root / "phase-strategy" / league / "evidence.json").read_text()
            )
            self.assertEqual(old["matrix"], doc["matrix"])
            self.assertEqual(old["meta"]["revisions"], doc["meta"]["revisions"])
            for selection in doc["selections"]:
                if selection["topic"] not in research:
                    continue
                data = research[selection["topic"]]
                self.assertLessEqual(len(data["alternatives"]), 3)
                for c in selection["cards"]:
                    if c.get("comparison") and data["selected"]["kind"] != "player":
                        self.assertIn(
                            c["comparison"]["player"],
                            [
                                p["id"]
                                for _, _, _, p in support_for(data, data["selected"])
                            ],
                        )
            # Use the archive's team lists to identify each player's matched games.
            stats = defaultdict(Counter)
            lineups = defaultdict(set)
            for mid, game in sources(doc["meta"]["revisions"], archives):
                info = game["info"]
                ids = info["registry"]["people"]
                for team, names in info["players"].items():
                    for name in names:
                        lineups[ids[name]].add(mid)
                for inn in game["innings"][:2]:
                    for over in inn["overs"]:
                        phase = (
                            "powerplay"
                            if over["over"] < 6
                            else "middle"
                            if over["over"] < 15
                            else "death"
                        )
                        for d in over["deliveries"]:
                            ex = d.get("extras", {})
                            runs = d["runs"]["batter"]
                            charged = runs + ex.get("wides", 0) + ex.get("noballs", 0)
                            boundary = runs in (4, 6) and not d["runs"].get(
                                "non_boundary"
                            )
                            for role, who, n, legal in [
                                ("bat", "batter", runs, "wides" not in ex),
                                (
                                    "bowl",
                                    "bowler",
                                    charged,
                                    "wides" not in ex and "noballs" not in ex,
                                ),
                            ]:
                                for key in (phase, "overall"):
                                    stats[mid, key, role, ids[d[who]]].update(
                                        runs=n,
                                        balls=int(legal),
                                        boundaries=int(boundary),
                                        dots=int(legal and n == 0),
                                    )
                            for w in d.get("wickets", []):
                                if w["kind"] in (
                                    "bowled",
                                    "caught",
                                    "lbw",
                                    "caught and bowled",
                                    "stumped",
                                    "hit wicket",
                                ):
                                    for key in (phase, "overall"):
                                        stats[mid, key, "bowl", ids[d["bowler"]]][
                                            "wickets"
                                        ] += 1
            for team, data in research.items():
                for phase, e in data["evidence"].items():
                    for role, items in e["players"].items():
                        for when, i in [("first", 0), ("last", -1)]:
                            season = e["history"][i]["season"]
                            matches = set(
                                data["evidence"]["overall"]["matches"][season]
                            )
                            roster = {p["id"] for p in items if p[when]}
                            totals = {
                                m: sum(
                                    (stats[m, phase, role, pid] for pid in roster),
                                    Counter(),
                                )
                                for m in matches
                            }
                            for item in items:
                                p = item[when]
                                if not p:
                                    continue
                                pid = item["id"]
                                for scope, v in p["comparisons"].items():
                                    games = (
                                        matches
                                        if scope == "season"
                                        else matches & lineups[pid]
                                    )
                                    self.assertEqual(set(v["matches"]), games)
                                    own = sum(
                                        (stats[m, phase, role, pid] for m in games),
                                        Counter(),
                                    )
                                    rest = (
                                        sum((totals[m] for m in games), Counter()) - own
                                    )
                                    for label, g in [("player", own), ("rest", rest)]:
                                        for key in (
                                            "runs",
                                            "balls",
                                            "dots",
                                            "boundaries",
                                        ):
                                            self.assertEqual(
                                                g[key],
                                                v[label][key],
                                                (team, phase, role, pid, scope, key),
                                            )
                                        if role == "bowl":
                                            self.assertEqual(
                                                g["wickets"], v[label]["wickets"]
                                            )
                                        if g["balls"]:
                                            self.assertAlmostEqual(
                                                g["runs"]
                                                * (100 if role == "bat" else 6)
                                                / g["balls"],
                                                v[label]["rate"],
                                            )
                                    if own["balls"] and rest["balls"]:
                                        self.assertAlmostEqual(
                                            v["differences"]["rate"],
                                            v["player"]["rate"] - v["rest"]["rate"],
                                        )
