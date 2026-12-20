import json
import os
import unittest
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile

from cricsheet_lakehouse.fielding import contributions, totals, validate
from cricsheet_lakehouse.incremental import current, read_table


def reference(doc):
    people = doc["info"]["registry"]["people"]
    for number, inn in enumerate(doc["innings"], 1):
        if inn.get("super_over"):
            continue
        for over in inn.get("overs", []):
            for ball in over["deliveries"]:
                for w in ball.get("wickets", []):
                    kind = w["kind"]
                    if kind == "caught and bowled":
                        yield number, people[ball["bowler"]], Counter(catches=1, caught_and_bowled=1)
                        continue
                    fielders = w.get("fielders", [])
                    for f in fielders:
                        if not f.get("name"):
                            continue
                        stats = Counter()
                        stats[{"caught": "catches", "stumped": "stumpings",
                               "run out": "run_out_contributions"}[kind]] += 1
                        if kind == "run out" and len(fielders) > 1:
                            stats["shared_run_outs"] += 1
                        if f.get("substitute"):
                            stats["substitute_contributions"] += 1
                            if kind == "caught":
                                stats["substitute_catches"] += 1
                        yield number, people[f["name"]], stats


@unittest.skipUnless(os.getenv("TEST_SPARK"), "requires Spark")
class GoldFielding(unittest.TestCase):
    def test_fielding(self):
        from cricsheet_lakehouse.spark import session
        spark = session()
        self.addCleanup(spark.stop)
        w = spark.sql("""SELECT '1' match_id, 1 innings_number, 1 over_position,
            seq ball_seq, 1 wicket_seq, kind, n fielder_count, 'a' bowler_id, so is_super_over
            FROM VALUES (1,'caught and bowled',0,false),(2,'run out',2,false),
            (3,'caught',1,false),(4,'stumped',1,true),(5,'run out',0,false)
            AS t(seq,kind,n,so)""")
        f = spark.sql("""SELECT '1' match_id, 1 innings_number, 1 over_position,
            seq ball_seq, 1 wicket_seq, idx fielder_seq, pid fielder_id,
            sub is_substitute, 'resolved' fielder_status
            FROM VALUES (2,1,'a',false),(2,2,'b',false),(3,1,'b',true),(4,1,'a',false)
            AS t(seq,idx,pid,sub)""")
        events = contributions(w, f)
        self.assertEqual(events.where("person_id is null").count(), 1)
        result = {r.person_id: r for r in totals(events, ["person_id"]).collect()}
        self.assertEqual(set(result), {"a", "b"})
        self.assertEqual((result["a"].caught_and_bowled, result["a"].stumpings), (1, 0))
        self.assertEqual(result["b"].substitute_catches, 1)
        for row in result.values():
            self.assertEqual((row.catches, row.shared_run_outs), (1, 1))
        if os.getenv("FIELDING_RUN"):
            dest = Path(os.environ["FIELDING_RUN"]).resolve()
            report = validate(spark, dest)
            self.assertEqual((report["checked"], report["differences"]), (38, []))
            self.compare_archive(spark, dest)

    def compare_archive(self, spark, dest):
        manifest = json.loads((dest / "manifest.json").read_text())
        state = current(Path(manifest["root"]))
        self.assertEqual(state["version"], manifest["version"])
        matches = read_table(spark, state, "dim_match").where(
            "event_name='Indian Premier League' and match_id!='1473495'").select("match_id")
        expected = [defaultdict(Counter) for _ in range(3)]
        with ZipFile(Path(os.environ["IPL_RUN"]) / "source.zip") as z:
            for row in matches.collect():
                doc = json.loads(z.read(row.match_id + ".json"))
                year = int(doc["info"]["dates"][0][:4])
                for number, pid, counts in reference(doc):
                    expected[0][row.match_id, number, pid].update(counts)
                    expected[1][year, pid].update(counts)
                    expected[2][pid,].update(counts)
        for i, suffix in enumerate(("innings", "season", "career")):
            frame = spark.read.format("delta").load((dest / ("ipl_fielding_" + suffix)).as_uri())
            for row in frame.collect():
                fields = row.asDict()
                key = tuple(fields.pop(k) for k in ("match_id", "innings_number", "year", "person_id")
                            if k in fields)
                self.assertEqual(Counter(fields), expected[i].pop(key), key)
            self.assertFalse(expected[i], suffix)

