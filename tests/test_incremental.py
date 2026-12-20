import json
import os
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cricsheet_lakehouse import incremental as inc
from cricsheet_lakehouse.landing import land


class Publication(unittest.TestCase):
    def test_atomic(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            inc.publish(root, {"version": 0})
            with self.assertRaises(FileExistsError):
                inc.publish(root, {"version": 0, "bad": True})
            self.assertEqual(inc.current(root), {"version": 0})


@unittest.skipUnless(os.getenv("TEST_SPARK") and os.getenv("DIMENSIONS_RUN"), "needs accepted snapshots")
class Incremental(unittest.TestCase):
    def test_replace_and_insert(self):
        from cricsheet_lakehouse.spark import session
        spark = session()
        self.addCleanup(spark.stop)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            inc.initialize(spark, root, *(Path(os.environ[k]) for k in
                           ("EVENTS_RUN", "PHASE_RUN", "DIMENSIONS_RUN")))
            before = inc.current(root)
            old, new = "335982", "99000001"
            with ZipFile(Path(os.environ["IPL_RUN"]) / "source.zip") as z:
                original = z.read(old + ".json")
            match = json.loads(original)
            match["meta"]["revision"] += 1
            first = match["innings"][0]
            match["innings"] = [first]
            first.pop("powerplays", None)
            first["overs"] = first["overs"][:1]
            first["overs"][0]["deliveries"] = first["overs"][0]["deliveries"][:2]
            for ball in first["overs"][0]["deliveries"]:
                ball.pop("wickets", None)
            archive = root / "fixture.zip"
            with ZipFile(archive, "w") as z:
                z.writestr(old + ".json", json.dumps(match))
                z.writestr(new + ".json", original)
            run = land(root / "landing", source=archive)
            result = inc.apply_run(spark, root, run)
            self.assertEqual(result["actions"], {"inserted": 1, "updated": 1})
            after = inc.current(root)
            self.assertEqual(len(after["matches"]), len(before["matches"]) + 1)
            self.assertEqual(inc.apply_run(None, root, run), {"version": 1, "actions": {"unchanged": 2}})

            def rows(state, table, mid):
                frame = inc.read_table(spark, state, table).where(f"match_id = '{mid}'")
                return sorted(json.dumps(r.asDict(True), sort_keys=True, default=str)
                              for r in frame.drop("match_id", "source_run", "run_id").collect())

            for table in inc.LOCAL:
                with self.subTest(table=table):
                    self.assertEqual(rows(before, table, old), rows(after, table, new))
            for table, n in {"deliveries": 2, "ball_phase": 2, "wicket": 0,
                             "wicket_fielder": 0, "dim_innings": 1}.items():
                self.assertEqual(len(rows(after, table, old)), n, table)
            self.assertEqual(inc.read_table(spark, after, "dim_match").count(), len(after["matches"]))
            self.assertEqual(inc.read_table(spark, after, "dim_team").selectExpr(
                "sum(matches)").first()[0], 2 * len(after["matches"]))
            refs = root / "registers"
            shutil.copytree(after["registers"], refs)
            self.assertEqual(inc.apply_run(spark, root, run, refs)["version"], 2)
            refreshed = inc.current(root)
            self.assertEqual(rows(after, "deliveries", old), rows(refreshed, "deliveries", old))
            for name in inc.SHARED:
                self.assertEqual(inc.read_table(spark, before, name).dtypes,
                                 inc.read_table(spark, refreshed, name).dtypes, name)
            match["info"]["season"] = "conflict"
            with ZipFile(archive, "w") as z:
                z.writestr(old + ".json", json.dumps(match))
            with self.assertRaisesRegex(ValueError, "conflict"):
                inc.apply_run(None, root, land(root / "landing", source=archive))
            self.assertEqual(inc.current(root)["version"], 2)

