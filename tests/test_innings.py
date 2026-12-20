import json
import os
import unittest
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile


@unittest.skipUnless(os.getenv("SILVER_RUN") and os.getenv("IPL_RUN"),
                     "Requires full landing and Silver snapshots")
class InningsTests(unittest.TestCase):
    def test_every_innings_against_source(self):
        from cricsheet_lakehouse.spark import session

        spark = session()
        self.addCleanup(spark.stop)
        path = (Path(os.environ["SILVER_RUN"]) / "dim_innings").resolve().as_uri()
        table = spark.read.format("delta").load(path)
        rows = {(r.match_id, r.innings_number): r.asDict(recursive=True)
                for r in table.toLocalIterator()}
        self.assertEqual(len(rows), table.count())
        self.assertEqual(sum(r["delivery_entries"] for r in rows.values()), 11894730)
        with ZipFile(Path(os.environ["IPL_RUN"]) / "source.zip") as z:
            for name in z.namelist():
                if not name.endswith(".json"):
                    continue
                doc = json.loads(z.read(name), parse_float=Decimal)
                for num, inn in enumerate(doc["innings"], 1):
                    key = name[:-5], num
                    slot = rows.pop(key)
                    target = inn.get("target", {})
                    penalties = inn.get("penalty_runs", {})
                    expected = dict(
                        match_id=key[0], innings_number=num, batting_team=inn["team"],
                        is_declared=inn.get("declared", False),
                        is_forfeited=inn.get("forfeited", False),
                        is_super_over=inn.get("super_over", False),
                        target_overs=target.get("overs"), target_runs=target.get("runs"),
                        penalty_pre=penalties.get("pre", 0), penalty_post=penalties.get("post", 0),
                        powerplays=inn.get("powerplays"),
                        delivery_entries=sum(len(o["deliveries"]) for o in inn.get("overs", [])),
                    )
                    self.assertEqual(slot, expected, key)
        self.assertEqual(len(rows), 0)
