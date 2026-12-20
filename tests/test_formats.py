"""Published score checkpoints plus source-specific edge cases. See FORMAT_TESTS.md."""
import json
import os
import unittest
from pathlib import Path
from zipfile import ZipFile

from cricsheet_lakehouse.scorecards import cards, innings_card

# Runs, wickets and legal balls. None preserves the position of a forfeiture.
EXPECTED = {
    "1384439": [[240, 10, 300], [241, 4, 258]],
    "1152848": [[179, 10, 313], [67, 10, 167], [246, 10, 452], [362, 9, 754]],
    "1252666": [[145, 8, 100], [136, 7, 100]],
    "1338040": [[129, 4, 120], [126, 9, 120]],
    "1082625": [[153, 9, 120], [153, 10, 120]],
    "1160280": [[352, 7, 615], None, None, [207, 10, 528]],
    "1554537": [[139, 5, 120], [73, 10, 112]],
    "1530205": [[271, 8, 300], [272, 9, 299]],
    "1525657": [[322, 9, 300], [145, 4, 168]],
}


class FormatTests(unittest.TestCase):
    def test_invalid_forfeit(self):
        with self.assertRaisesRegex(ValueError, "Forfeited"):
            innings_card({}, {"forfeited": True, "overs": [{"deliveries": []}]})

    def test_tie_break_isolation(self):
        ball = dict(batter="A", non_striker="B", bowler="C",
                    runs={"total": 4, "batter": 4, "extras": 0})
        doc = {"info": {"registry": {"people": {"A": "a", "B": "b", "C": "c"}},
                        "players": {"X": ["A", "B"], "Y": ["C"]}},
               "innings": [{"team": "X", "super_over": True,
                            "overs": [{"deliveries": [ball]}]}]}
        self.assertEqual(cards(doc, super_overs=True)[0]["score"], [4, 0, 1])
        self.assertEqual(cards(doc), [])

    def check_formats(self, docs):
        self.assertEqual(set(docs), set(EXPECTED))
        for key, doc in docs.items():
            with self.subTest(match=key):
                c = cards(doc)
                self.assertEqual([x["score"] for x in c], EXPECTED[key])
                if key != "1082625":
                    self.assertEqual(cards(doc, super_overs=True), [])
                getattr(self, "fixture_" + key)(doc, c)

    def fixture_1384439(self, doc, c):
        self.assertEqual(c[1]["bat"]["TM Head"], [137, 120, 15, 4])
        self.assertEqual(c[0]["bowl"]["MA Starc"], [60, 55, 3])
        self.assertEqual(c[1]["score"][0], doc["innings"][1]["target"]["runs"])
        self.assertEqual(10 - c[1]["score"][1], 6)

    def fixture_1152848(self, doc, c):
        self.assertEqual([x["team"] for x in c], ["Australia", "England"] * 2)
        target = c[0]["score"][0] + c[2]["score"][0] - c[1]["score"][0] + 1
        self.assertEqual(target, 359)
        last = doc["innings"][3]["overs"][-1]["deliveries"][-1]
        self.assertLess(c[3]["score"][0] - last["runs"]["total"], target)
        self.assertGreaterEqual(c[3]["score"][0], target)
        self.assertEqual(c[3]["bat"]["BA Stokes"][0], 135)
        self.assertNotIn("BA Stokes", [name for name, _ in c[3]["fall"]])

    def fixture_1252666(self, doc, c):
        self.assertEqual(doc["info"]["balls_per_over"], 5)
        self.assertEqual(c[0]["bat"]["SW Billings"][0], 49)
        self.assertEqual(doc["innings"][1]["target"]["overs"] * 5, 100)

    def fixture_1338040(self, doc, c):
        self.assertEqual(doc["info"]["gender"], "female")
        self.assertEqual(c[0]["bat"]["AC Jayangani"], [68, 50, 12, 0])
        self.assertEqual(c[1]["bowl"]["I Ranaweera"], [24, 18, 3])

    def fixture_1082625(self, doc, c):
        tie = cards(doc, super_overs=True)
        self.assertEqual([x["score"] for x in tie], [[11, 2, 5], [6, 0, 6]])
        self.assertEqual(tie[0]["team"], doc["info"]["outcome"]["eliminator"])
        self.assertEqual(c[0]["bowl"]["JJ Bumrah"], [24, 32, 2])
        self.assertEqual(tie[1]["bowl"]["JJ Bumrah"], [6, 4, 0])
        self.assertEqual(cards(doc), c)

    def fixture_1160280(self, doc, c):
        for inn in c[1:3]:
            self.assertTrue(inn["forfeited"])
            self.assertFalse(inn["bat"] or inn["bowl"] or inn["fall"])
        self.assertEqual(c[0]["score"][0] - c[-1]["score"][0], 145)

    def fixture_1554537(self, doc, c):
        self.assertEqual(c[0]["fall"][-2:], [["Imran Anwar", 122], ["Junaid Aziz", 122]])
        self.assertEqual(sum(b[2] for b in c[0]["bowl"].values()), 4)

    def fixture_1530205(self, doc, c):
        self.assertEqual(c[0]["bat"]["I Kaia"][:2], [55, 66])
        self.assertNotIn("I Kaia", [name for name, _ in c[0]["fall"]])

    def fixture_1525657(self, doc, c):
        target = doc["innings"][1]["target"]
        self.assertEqual(target, {"overs": 28, "runs": 191})
        self.assertEqual(target["runs"] - 1 - c[1]["score"][0], 45)
        self.assertEqual(doc["info"]["outcome"]["method"], "D/L")

    @unittest.skipUnless(os.getenv("IPL_RUN"), "Requires full archive")
    def test_archive_formats(self):
        with ZipFile(Path(os.environ["IPL_RUN"]) / "source.zip") as z:
            self.check_formats({k: json.loads(z.read(k + ".json")) for k in EXPECTED})

    @unittest.skipUnless(os.getenv("IPL_DELTA"), "Requires historical Bronze")
    def test_delta_formats(self):
        from cricsheet_lakehouse.spark import session
        spark = session()
        self.addCleanup(spark.stop)
        df = spark.read.format("delta").load(Path(os.environ["IPL_DELTA"]).resolve().as_uri())
        rows = df.where(df.match_id.isin(list(EXPECTED))).select("match_id", "raw_json").collect()
        self.assertEqual(len(rows), len(EXPECTED))
        self.check_formats({r.match_id: json.loads(r.raw_json) for r in rows})

    @unittest.skipUnless(os.getenv("IPL_RUN"), "Requires full archive")
    def test_special_snapshot(self):
        markers = (b'"super_over"', b'"forfeited"', b'"penalty_runs"', b'"retired hurt"')
        matches = regulation = forfeits = tie_breaks = 0
        with ZipFile(Path(os.environ["IPL_RUN"]) / "source.zip") as z:
            for name in z.namelist():
                if not name.endswith(".json"):
                    continue
                raw = z.read(name)
                if not any(marker in raw for marker in markers):
                    continue
                with self.subTest(match=name):
                    doc = json.loads(raw)
                    regular = cards(doc)
                    tie = cards(doc, super_overs=True)
                    self.assertEqual(len(regular) + len(tie), len(doc["innings"]))
                    matches += 1
                    regulation += len(regular)
                    forfeits += sum(bool(c.get("forfeited")) for c in regular)
                    tie_breaks += len(tie)
        self.assertEqual((matches, regulation, forfeits, tie_breaks), (620, 1462, 14, 234))
