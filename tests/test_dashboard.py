import json
import os
import unittest
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from cricsheet_lakehouse.dashboard import champions, render


class Dashboard(unittest.TestCase):
    def test_champions(self):
        self.assertEqual(champions([]), {})
        self.assertEqual(champions([(2023, "CSK")]), {2023: "CSK"})
        with self.assertRaises(ValueError):
            champions([(2023, "CSK"), (2023, "GT")])

    def test_template(self):
        data = {"name": "</script><script>alert(1)</script>"}
        html = render(data)
        self.assertNotIn(data["name"], html)
        self.assertEqual(
            json.JSONDecoder().raw_decode(html.split("const D=", 1)[1])[0], data
        )
        self.assertIn("default-src 'none'", html)

    @unittest.skipUnless(
        os.getenv("DASHBOARD_FILE") and os.getenv("IPL_RUN"),
        "requires a historical export and archive",
    )
    def test_kohli_splits(self):
        html = Path(os.environ["DASHBOARD_FILE"]).read_text(encoding="utf-8")
        data = json.JSONDecoder().raw_decode(html.split("const D=", 1)[1])[0]
        actual = Counter()
        for _, venue, opponent, role, _, mid, pid, runs, *rest in data["batting"]:
            if pid == "ba607b88":
                actual[mid, venue, opponent, role] += runs
        expected = Counter()
        with ZipFile(Path(os.environ["IPL_RUN"]) / "source.zip") as z:
            for mid in {r[5] for r in data["batting"]}:
                doc = json.loads(z.read(mid + ".json"))
                info = doc["info"]
                venue = info["registry"]["venues"][info["venue"]]
                for i, inn in enumerate(doc["innings"][:2]):
                    if inn.get("super_over"):
                        continue
                    other = next(t for t in info["teams"] if t != inn["team"])
                    other = {
                        "Delhi Daredevils": "Delhi Capitals",
                        "Kings XI Punjab": "Punjab Kings",
                        "Rising Pune Supergiants": "Rising Pune Supergiant",
                    }.get(other, other)
                    for over in inn["overs"]:
                        for b in over["deliveries"]:
                            if info["registry"]["people"][b["batter"]] == "ba607b88":
                                expected[
                                    mid, venue, other, "chase" if i else "first"
                                ] += b["runs"]["batter"]
        self.assertEqual(actual, expected)
        self.assertEqual(sum(actual.values()), 9336)
        self.assertEqual(
            sum(
                v
                for (_, vid, _, _), v in actual.items()
                if "Chinnaswamy" in data["venues"][vid]
            ),
            3448,
        )
        self.assertEqual(
            sum(
                v
                for (_, _, opp, role), v in actual.items()
                if opp == "Mumbai Indians" and role == "chase"
            ),
            497,
        )
