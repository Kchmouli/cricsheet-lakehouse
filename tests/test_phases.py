import json
import os
import unittest
from pathlib import Path
from zipfile import ZipFile

from cricsheet_lakehouse.phases import contexts, position


class BoundaryTests(unittest.TestCase):
    def test_delivery_ten(self):
        raw = b'{"info":{},"innings":[{"powerplays":[{"type":"mandatory","from":0.1,"to":5.10}]}]}'
        interval = next(contexts("example", raw))["ranges"][0]
        self.assertEqual((interval["end_over"], interval["end_ball"]), (5, 10))
        self.assertGreater(position("5.10"), position("5.9"))
        self.assertLess(position("5.19"), position("6.1"))
        with self.assertRaises(ValueError):
            position(5.1)

    def test_overlap(self):
        raw = b'{"info":{},"innings":[{"powerplays":[{"type":"mandatory","from":0.1,"to":5.6},{"type":"batting","from":5.6,"to":9.6}]}]}'
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            list(contexts("example", raw))

    def test_partial(self):
        raw = b'{"info":{"missing":["umpires",{"powerplays":{"2":["batting"]}}]},"innings":[{},{}]}'
        self.assertEqual([r["missing_types"] for r in contexts("example", raw)], [[], ["batting"]])


@unittest.skipUnless(os.getenv("PHASE_RUN"), "Requires published phase tables")
class PhaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cricsheet_lakehouse.spark import session
        root = Path(os.environ["PHASE_RUN"])
        meta = json.loads((root / "manifest.json").read_text())
        spark = session()
        cls.addClassCleanup(spark.stop)
        cls.archive = Path(meta["landing"]) / "source.zip"

        def read(path):
            return spark.read.format("delta").load(path.resolve().as_uri())

        cls.phase = read(root / "ball_phase")
        cls.ranges = read(root / "innings_powerplay")
        cls.policy = read(root / "innings_phase")
        cls.balls = read(Path(meta["balls_run"]) / "deliveries")

    def test_source_ranges(self):
        # Compare first and last positions and the number of tagged deliveries
        # in every interval, independently enumerating the original over arrays.
        from pyspark.sql import functions as F
        key = ["match_id", "innings_number", "powerplay_seq", "powerplay_type"]
        pos = F.struct("over_position", "ball_seq")
        actual = self.phase.where("powerplay_seq is not null").groupBy(*key).agg(
            F.count("*"), F.min(pos), F.max(pos))
        tagged = {tuple(r[:4]): (r[4], tuple(r[5]), tuple(r[6])) for r in actual.toLocalIterator()}
        intervals = {(r.match_id, r.innings_number, r.seq, r.kind):
                     ((r.start_over, r.start_ball), (r.end_over, r.end_ball))
                     for r in self.ranges.toLocalIterator()}
        self.assertEqual(len(intervals), 54142)
        with ZipFile(self.archive) as z:
            for file in z.namelist():
                if not file.endswith(".json"):
                    continue
                doc = json.loads(z.read(file), parse_float=str)
                for num, inn in enumerate(doc["innings"], 1):
                    for seq, pp in enumerate(inn.get("powerplays", []), 1):
                        k = (file[:-5], num, seq, pp["type"])
                        start, end = (tuple(map(int, pp[field].split("."))) for field in ("from","to"))
                        self.assertEqual(intervals.pop(k), (start, end), k)
                        positions = [(op, b) for op, over in enumerate(inn["overs"], 1)
                                     if start[0] <= over["over"] <= end[0]
                                     for b in range(1, len(over["deliveries"]) + 1)
                                     if start <= (over["over"], b) <= end]
                        if positions:
                            self.assertEqual(tagged.pop(k), (len(positions), positions[0], positions[-1]), k)
        self.assertFalse(intervals or tagged)

    def test_fixtures(self):
        ids = ["1558571","1496588","1528302","1033707","1252666","1082625","1152848","1415755"]
        keys = ["match_id","innings_number","over_position","ball_seq"]
        rows = self.phase.where(self.phase.match_id.isin(ids)).join(
            self.balls.where(self.balls.match_id.isin(ids)).select(*keys, "runs_total"), keys).collect()
        by_key = {(r.match_id,r.innings_number,r.over_position,r.ball_seq):r for r in rows}
        self.assertEqual(by_key["1558571",1,6,10].over_phase, "powerplay")
        self.assertEqual(by_key["1558571",1,7,1].over_phase, "middle")
        self.assertEqual(by_key["1496588",1,11,1].powerplay_seq, 2)
        overlap = by_key["1496588",1,41,1]
        self.assertEqual((overlap.powerplay_seq, overlap.over_phase), (3, "death"))
        self.assertEqual(by_key["1528302",2,7,1].over_phase, "death")
        self.assertEqual(by_key["1033707",1,1,1].over_phase, "powerplay")
        self.assertEqual(by_key["1033707",1,11,1].over_phase, "unknown")
        self.assertEqual(by_key["1252666",1,5,5].over_phase, "powerplay")
        self.assertEqual(by_key["1252666",1,6,1].over_phase, "middle")
        self.assertEqual(by_key["1082625",3,1,1].over_phase, "N/A")
        self.assertEqual(by_key["1152848",4,1,1].over_phase, "N/A")
        for num, expected in [(1,45),(2,42)]:
            self.assertEqual(sum(r.runs_total for r in rows if r.match_id == "1415755"
                                 and r.innings_number == num and r.over_phase == "powerplay"), expected)

    def test_coverage(self):
        missing = self.policy.where("size(missing_types)>0").select("match_id").distinct().count()
        self.assertEqual(missing, 719)
        self.assertEqual(self.phase.where("coverage in ('partial','absent') and over_phase='middle'").count(), 0)
        self.assertEqual(self.phase.count(), 11894730)

    def test_kohli_ipl_powerplays(self):
        from collections import Counter
        from pyspark.sql import functions as F

        expected = Counter()
        years = {}
        with ZipFile(self.archive) as z:
            for name in z.namelist():
                if not name.endswith(".json") or name == "1473495.json":
                    continue
                raw = z.read(name)
                if b"ba607b88" not in raw:
                    continue
                doc = json.loads(raw, parse_float=str)
                info = doc["info"]
                if info.get("event", {}).get("name") != "Indian Premier League":
                    continue
                year = info["dates"][0][:4]
                if not "2008" <= year <= "2026":
                    continue
                years[name[:-5]] = year
                for inn in doc["innings"]:
                    if inn.get("super_over"):
                        continue
                    for interval in inn.get("powerplays", []):
                        lo, hi = [tuple(map(int, interval[k].split("."))) for k in ("from","to")]
                        for over in inn["overs"]:
                            for n, delivery in enumerate(over["deliveries"], 1):
                                if not lo <= (over["over"], n) <= hi:
                                    continue
                                if info["registry"]["people"][delivery["batter"]] == "ba607b88":
                                    expected[year, "runs"] += delivery["runs"]["batter"]
                                    expected[year, "balls"] += "wides" not in delivery.get("extras", {})
        keys = ["match_id","innings_number","over_position","ball_seq"]
        kohli = self.balls.where("batter_id='ba607b88' and not is_super_over")
        rows = (self.phase.where("powerplay_seq is not null")
                .join(F.broadcast(kohli.select(*keys, "runs_batter", "is_ball_faced")), keys)
                .groupBy("match_id").agg(F.sum("runs_batter").alias("runs"),
                                         F.count_if("is_ball_faced").alias("balls")))
        actual = Counter()
        for row in rows.collect():
            if row.match_id in years:
                actual[years[row.match_id], "runs"] += row.runs
                actual[years[row.match_id], "balls"] += row.balls
        self.assertEqual(len(set(years.values())), 19)
        self.assertEqual(actual, expected)
