import unittest

from cricsheet_lakehouse.league_strategy import discover, matrix, metrics, phase_counts
from cricsheet_lakehouse.strategy_views import chart, story


class Strategy(unittest.TestCase):
    def test_extras(self):
        counts = phase_counts(
            [
                {
                    "deliveries": [
                        {"runs": {"total": 5, "batter": 4}, "extras": {"noballs": 1}},
                        {"runs": {"total": 1, "batter": 0}, "extras": {"wides": 1}},
                        {"runs": {"total": 2, "batter": 0}, "extras": {"byes": 2}},
                        {
                            "runs": {"total": 0, "batter": 0},
                            "wickets": [{"kind": "retired hurt"}],
                        },
                        {"runs": {"total": 4, "batter": 4, "non_boundary": True}},
                    ]
                }
            ]
        )
        counts["phase"] = "death"
        data = metrics([counts], [counts])
        self.assertEqual(data["Econ"], 20)
        self.assertEqual(data["Bat"], 24)
        self.assertEqual(data["Boundary %"], 25)
        self.assertAlmostEqual(data["Dot %"], 100 / 3)
        self.assertEqual(data["Lost"], 0)
        self.assertIsNone(metrics([], [])["Net"])

    def test_transfer(self):
        rows = []
        for i in range(4):
            for team, other, score in [("A", "B", 12 * i), ("B", "A", 18)]:
                rows.append(
                    {
                        "team": team,
                        "opp": other,
                        "season": str(i),
                        "stage": "Group",
                        "league": True,
                        "won": team == "A",
                        "phase": "powerplay",
                        "runs": score,
                        "legal_balls": 180,
                        "bowler_charged_runs": score,
                        "bowlers": [],
                        "first": True,
                    }
                )
        table = matrix(rows)
        ideas = discover(table, rows)
        self.assertEqual({x["team"] for x in ideas}, {"A", "B"})
        for x in ideas:
            self.assertTrue(x["cross"])
            self.assertTrue(x["steady"])
            self.assertAlmostEqual(x["change"], x["bat"] + x["defence"])
            self.assertEqual(story(x)[0]["layout"], "signed")
        self.assertIn(
            "—", chart("league", [x for x in table if x["phase"] == "middle"])
        )
        for kind in ("scatter", "bump"):
            self.assertIn(
                "<svg", chart(kind, [x for x in table if x["phase"] == "overall"])
            )
        self.assertTrue(
            all(x["rank"]["Econ"] is None for x in table if x["phase"] == "middle")
        )
        for row in rows:
            row["runs"] = 18
        self.assertTrue(
            all(x["rank"]["Net"] == 1 for x in matrix(rows) if x["phase"] == "overall")
        )
        self.assertFalse(any(x["steady"] for x in discover(matrix(rows), rows)))
