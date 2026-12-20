import json
import os
import unittest
from pathlib import Path
from zipfile import ZipFile

from cricsheet_lakehouse.scorecards import cards

EXPECTED = json.loads(Path(__file__).with_name("scorecards.json").read_text())


class ScorecardTests(unittest.TestCase):
    def check_cards(self, matches):
        self.assertEqual(set(matches), set(EXPECTED))
        for key, doc in matches.items():
            actual = cards(doc)
            self.assertEqual(len(actual), 2)
            for i, expected in enumerate(EXPECTED[key]):
                for field, value in expected.items():
                    with self.subTest(match=key, innings=i + 1, field=field):
                        self.assertEqual(actual[i][field], value)
            margin = actual[0]["score"][0] - actual[1]["score"][0]
            self.assertEqual(doc["info"]["outcome"]["by"]["runs"], margin)
            self.assertEqual(doc["info"]["outcome"]["winner"], actual[0]["team"])

    @unittest.skipUnless(os.getenv("IPL_RUN"), "Requires full archive")
    def test_archive(self):
        with ZipFile(Path(os.environ["IPL_RUN"]) / "source.zip") as z:
            self.check_cards({key: json.loads(z.read(key + ".json")) for key in EXPECTED})

    @unittest.skipUnless(os.getenv("IPL_DELTA"), "Requires historical Delta")
    def test_delta(self):
        from cricsheet_lakehouse.spark import session
        spark = session()
        self.addCleanup(spark.stop)
        table = spark.read.format("delta").load(Path(os.environ["IPL_DELTA"]).resolve().as_uri())
        rows = table.where(table.match_id.isin(list(EXPECTED))).select("match_id", "raw_json").collect()
        self.assertEqual(len(rows), len(EXPECTED))
        self.check_cards({r.match_id: json.loads(r.raw_json) for r in rows})

    def test_penalties_and_run_out(self):
        ball = {"batter": "A", "non_striker": "B", "bowler": "C",
                "runs": {"total": 2, "batter": 1, "extras": 1}, "extras": {"noballs": 1},
                "wickets": [{"kind": "run out", "player_out": "B"}]}
        doc = {"info": {"registry": {"people": {"A": "a", "B": "b", "C": "c"}},
                        "players": {"X": ["A", "B"], "Y": ["C"]}},
               "innings": [{"team": "X", "penalty_runs": {"pre": 5, "post": 5},
                            "overs": [{"deliveries": [ball]}]}]}
        card = cards(doc)[0]
        self.assertEqual(card["score"], [12, 1, 0])
        self.assertEqual(card["fall"], [["B", 7]])
        self.assertEqual(card["bowl"]["C"], [0, 2, 0])
        self.assertEqual(card["bat"]["B"], [0, 0, 0, 0])
        ball["runs"]["total"] = 3
        with self.assertRaisesRegex(ValueError, "Unbalanced delivery"):
            cards(doc)

    @unittest.skipUnless(os.getenv("IPL_RUN"), "Requires full archive")
    def test_snapshot_arithmetic(self):
        ipl = "Indian Premier League"
        world = "ICC Men's T20 World Cup"
        counts = {ipl: [0, 0], world: [0, 0]}
        with ZipFile(Path(os.environ["IPL_RUN"]) / "source.zip") as z:
            for name in z.namelist():
                if not name.endswith(".json") or name == "1473495.json":
                    continue
                raw = z.read(name)
                if ipl.encode() not in raw and world.encode() not in raw:
                    continue
                doc = json.loads(raw)
                info = doc["info"]
                event = info.get("event", {}).get("name")
                year = info["dates"][0][:4]
                if not ((event == ipl and "2008" <= year <= "2026") or
                        (event == world and year == "2024" and info["gender"] == "male")):
                    continue
                with self.subTest(match=name):
                    counts[event][1] += len(cards(doc))
                    counts[event][0] += 1
        self.assertEqual(counts, {ipl: [1242, 2479], world: [44, 87]})
