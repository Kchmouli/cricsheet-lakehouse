import csv
import json
import os
import unittest
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from cricsheet_lakehouse.wickets import WICKET, FIELDER, NOT_OUT, CREDIT


def source_events(doc):
    people = doc["info"]["registry"]["people"]
    counts = Counter(people[name] for team in doc["info"]["players"].values() for name in team)

    def resolve(name):
        if not name:
            return None
        return None if counts[people[name]] > 1 else people[name]

    for i, inn in enumerate(doc["innings"], 1):
        for o, over in enumerate(inn.get("overs", []), 1):
            for b, ball in enumerate(over["deliveries"], 1):
                for w, event in enumerate(ball.get("wickets", []), 1):
                    key = (i, o, b, w)
                    name = event["player_out"]
                    yield key, (event["kind"], name, resolve(name), ball["bowler"],
                                resolve(ball["bowler"]), inn.get("super_over", False))
                    for f, person in enumerate(event.get("fielders", []), 1):
                        name = person.get("name")
                        yield key + (f,), (name, resolve(name), person.get("substitute", False))


class EventRules(unittest.TestCase):
    def test_retirements_and_run_outs(self):
        self.assertEqual(NOT_OUT, {"retired hurt", "retired not out"})
        self.assertFalse(CREDIT & {"retired hurt", "retired out", "run out", "timed out"})
        self.assertTrue({"caught and bowled", "stumped"}.issubset(CREDIT))


@unittest.skipUnless(os.getenv("EVENTS_RUN"), "Requires Silver event tables")
class EventTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cricsheet_lakehouse.spark import session

        root = Path(os.environ["EVENTS_RUN"])
        balls = Path(json.loads((root / "manifest.json").read_text())["balls_run"])
        silver = Path(json.loads((balls / "manifest.json").read_text())["silver_run"])
        spark = session()
        cls.addClassCleanup(spark.stop)

        def read(path):
            return spark.read.format("delta").load(path.resolve().as_uri())

        cls.w = read(root / "wicket")
        cls.f = read(root / "wicket_fielder")
        cls.ipl = read(silver / "dim_match").where(
            "event_name='Indian Premier League' AND match_id <> '1473495' "
            "AND year(start_date) BETWEEN 2008 AND 2026"
        ).selectExpr("match_id", "year(start_date) as yr")
        cls.reg = cls.w.where("not is_super_over").join(cls.ipl, "match_id")

    @unittest.skipUnless(os.getenv("IPL_RUN"), "Requires original historical ZIP")
    def test_original_events(self):
        # Keep a single match's source records in memory at a time.
        from pyspark.sql import functions as F

        def stream(df, keys, fields):
            grouped = df.groupBy("match_id").agg(
                F.collect_list(F.struct(*keys[1:], *fields)).alias("items"))
            return grouped.orderBy("match_id").toLocalIterator()

        ws = stream(self.w, WICKET, ["kind", "player_out_name", "player_out_id",
                                     "bowler_name", "bowler_id", "is_super_over"])
        fs = stream(self.f, FIELDER, ["fielder_name", "fielder_id", "is_substitute"])
        groups = [next(ws, None), next(fs, None)]
        with ZipFile(Path(os.environ["IPL_RUN"]) / "source.zip") as z:
            for key in sorted(n[:-5] for n in z.namelist() if n.endswith(".json")):
                doc = json.loads(z.read(key + ".json"))
                expected = dict(source_events(doc))
                for i, iterator in enumerate((ws, fs)):
                    group = groups[i]
                    if group is None or group.match_id != key:
                        continue
                    for item in group["items"]:
                        pos = tuple(item[:4+i])
                        self.assertEqual(expected.pop(pos), tuple(item[4+i:]), (key, pos))
                    groups[i] = next(iterator, None)
                self.assertFalse(expected, key)
        self.assertEqual(groups, [None, None])

    def test_dismissal_counts(self):
        row = self.w.selectExpr("count(*)", "count_if(is_dismissal)", "count_if(is_bowler_wicket)",
                                "count_if(is_super_over)", "count_if(player_out_id is null)").first()
        self.assertEqual(tuple(row), (364896, 364377, 340618, 179, 2))
        row = self.f.selectExpr("count(*)", "count_if(is_substitute)",
                                "count_if(fielder_name is null)", "count_if(fielder_id is null)").first()
        self.assertEqual(tuple(row), (245779, 3981, 499, 500))

    def test_ipl_bowling(self):
        actual = Counter()
        for row in self.reg.where("is_bowler_wicket").groupBy("yr", "bowler_id").count().collect():
            actual[row.bowler_id, str(row.yr)] += row["count"]
            actual[row.bowler_id, "Career"] += row["count"]
        with Path(__file__).with_name("ipl_panel.csv").open() as src:
            for r in csv.DictReader(src):
                key = r["person_id"], r["year"]
                self.assertEqual(actual[key], int(r["wickets"]), key)

    def test_dhoni_fielding(self):
        events = self.f.where("fielder_id='4a8a2e3b'").join(self.reg, WICKET)
        actual = Counter()
        for row in events.groupBy("yr", "kind").count().collect():
            actual[str(row.yr), row.kind] += row["count"]
            actual["Career", row.kind] += row["count"]
        with Path(__file__).with_name("dhoni_fielding.csv").open() as src:
            for r in csv.DictReader(src):
                for kind in ("caught", "stumped"):
                    with self.subTest(year=r["year"], kind=kind):
                        self.assertEqual(actual[r["year"], kind], int(r[kind]))
