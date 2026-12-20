import json
import os
import unittest
from collections import defaultdict
from pathlib import Path
from zipfile import ZipFile

from cricsheet_lakehouse.incremental import current, read_table
from cricsheet_lakehouse.matchups import innings, totals, PAIR, METRICS


def reference(archive, matches):
    result = defaultdict(lambda: [0]*6)
    with ZipFile(archive) as z:
        for mid in matches:
            doc = json.loads(z.read(mid + ".json"))
            ids = doc["info"]["registry"]["people"]
            year = int(doc["info"]["dates"][0][:4])
            for i, inn in enumerate(doc["innings"], 1):
                if inn.get("super_over"):
                    continue
                for over in inn["overs"]:
                    for b in over["deliveries"]:
                        row = result[year, mid, i, ids[b["batter"]], ids[b["bowler"]]]
                        runs = b["runs"]
                        row[0] += runs["batter"]
                        row[1] += "wides" not in b.get("extras", {})
                        for w in b.get("wickets", []):
                            row[2] += w["player_out"] == b["batter"] and w["kind"] in {
                                "bowled","caught","caught and bowled","lbw","hit wicket","stumped"}
                        row[3] += runs["total"] == 0
                        if not runs.get("non_boundary"):
                            row[4] += runs["batter"] == 4
                            row[5] += runs["batter"] == 6
    return result


@unittest.skipUnless(os.getenv("TEST_SPARK"), "requires Spark")
class Matchups(unittest.TestCase):
    def test_matchups(self):
        from cricsheet_lakehouse.spark import session
        spark = session()
        self.addCleanup(spark.stop)
        balls = spark.sql("""select 2025 year, '1' match_id, 1 innings_number,
            'a' batter_id, 'b' bowler_id, 'A' batter_name, so is_super_over,
            faced is_ball_faced, nb non_boundary, r runs_batter, t runs_total,
            array(named_struct('player_out',p,'kind',k)) wickets from values
            (false,false,false,0,1,'A','stumped'),
            (false,true,true,4,4,null,null),
            (false,true,false,6,7,null,null),
            (false,true,false,0,0,'A','run out'),
            (false,true,false,0,1,'B','run out'),
            (true,true,false,4,4,null,null) as t(so,faced,nb,r,t,p,k)""")
        row = totals(innings(balls), PAIR).first()
        self.assertEqual([row[k] for k in METRICS], [10,4,1,1,0,1])
        self.assertEqual((row.average,row.strike_rate),(10,250))
        if os.getenv("MATCHUP_RUN"):
            self.archive(spark, Path(os.environ["MATCHUP_RUN"]).resolve())

    def archive(self, spark, path):
        manifest = json.loads((path/"manifest.json").read_text())
        state = current(Path(manifest["root"]))
        self.assertEqual((manifest["version"], state["version"]), (0,0))
        matches = read_table(spark,state,"dim_match").where(
            "event_name='Indian Premier League' and match_id!='1473495'").select("match_id")
        ids = [r.match_id for r in matches.collect()]
        self.assertEqual(len(ids),1242)
        raw = reference(Path(os.environ["IPL_RUN"])/"source.zip",ids)
        for level, keys in [("innings",["year","match_id","innings_number"]),
                            ("season",["year"]),("career",[])]:
            expected = defaultdict(lambda: [0]*7)
            for key, stats in raw.items():
                out = expected[key[:len(keys)]+key[-2:]]
                for i,v in enumerate(stats):
                    out[i] += v
                out[6] += 1
            df = spark.read.format("delta").load((path/("ipl_matchup_"+level)).as_uri())
            for row in df.toLocalIterator():
                key = tuple(row[k] for k in keys+PAIR)
                actual = [row[k] for k in METRICS]
                if keys != ["year","match_id","innings_number"]:
                    if key == ("ba607b88","462411b3"):
                        self.assertEqual((row.runs,row.balls,row.dismissals,row.fours,row.sixes,
                                          row.strike_rate),(159,108,5,16,6,147.22))
                    actual.append(row.innings)
                else:
                    actual.append(1)
                self.assertEqual(actual,expected.pop(key),key)
            self.assertFalse(expected,level)
