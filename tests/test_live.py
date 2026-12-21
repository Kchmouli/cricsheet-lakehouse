import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cricsheet_lakehouse import live
from cricsheet_lakehouse.incremental import current, delta, publish


class Plans(unittest.TestCase):
    def test_catchup(self):
        root = Path("silver")
        old = {
            "source": str(root.resolve()),
            "version": 1,
            "history": [{"ids": ["0"]}],
            "base": {},
        }
        state = {
            "base": {},
            "version": 4,
            "batches": old["history"]
            + [{"ids": ["1", "2"]}, {"ids": []}, {"ids": ["1"]}],
        }
        self.assertEqual(live.plan(old, root, state), ["1", "2"])
        with self.assertRaises(ValueError):
            live.plan(old, Path("other"), state)
        state["batches"][0] = {"ids": ["x"]}
        with self.assertRaises(ValueError):
            live.plan(old, root, state)

    def test_failed_batch_and_register_only(self):
        with TemporaryDirectory() as tmp:
            source, root = Path(tmp) / "src", Path(tmp) / "out"
            publish(source, {"base": {}, "version": 0, "batches": []})
            with patch.object(live, "build_layer", return_value={}):
                first = live.update(None, source, root)
            publish(source, {"base": {}, "version": 1, "batches": [{"ids": []}]})
            self.assertEqual(live.update(None, source, root)["layers"], first["layers"])
            publish(
                source,
                {"base": {}, "version": 2, "batches": [{"ids": []}, {"ids": ["1"]}]},
            )
            with (
                self.assertRaises(ValueError),
                patch.object(live, "build_layer", side_effect=ValueError("invalid")),
            ):
                live.update(None, source, root)
            self.assertEqual(current(root)["version"], 1)


@unittest.skipUnless(
    os.getenv("LIVE_RUN") and os.getenv("TEST_SPARK"), "requires Gold snapshots"
)
class LiveGold(unittest.TestCase):
    def test_baseline(self):
        from cricsheet_lakehouse.spark import session

        spark = session()
        self.addCleanup(spark.stop)
        snap = current(Path(os.environ["LIVE_RUN"]))
        self.assertEqual(snap["version"], 0)
        for role, env, table in [
            ("batting", "GOLD_RUN", "ipl_career"),
            ("bowling", "BOWLING_RUN", "ipl_bowling_career"),
            ("fielding", "FIELDING_RUN", "ipl_fielding_career"),
            ("pairs", "MATCHUP_RUN", "ipl_matchup_career"),
            ("league", "NRR_RUN", "ipl_standings"),
        ]:
            expected = delta(spark, Path(os.environ[env]) / table)
            if role == "league":
                actual = live.standings(spark, snap)
            elif role == "pairs":
                actual = live.pairs(spark, snap)
            else:
                actual = live.players(spark, snap, role)
            self.assertCountEqual(
                expected.collect(), actual.select(*expected.columns).collect(), role
            )
        splits = live.players(
            spark, snap, "batting", ["venue_id", "opponent", "innings_role"]
        )
        kohli = splits.where("person_id='ba607b88'").collect()
        self.assertEqual(sum(r.runs for r in kohli), 9336)
        self.assertEqual({r.innings_role for r in kohli}, {"first", "chase"})
        self.assertTrue(all(r.venue_id and r.opponent for r in kohli))

    def test_revision(self):
        from cricsheet_lakehouse.spark import session

        spark = session()
        self.addCleanup(spark.stop)
        baseline = current(Path(os.environ["LIVE_RUN"]))
        from zipfile import ZipFile

        from cricsheet_lakehouse.incremental import apply_run
        from cricsheet_lakehouse.landing import land

        original = current(Path(baseline["source"]))
        with TemporaryDirectory() as tmp:
            source, root = Path(tmp) / "silver", Path(tmp) / "gold"
            publish(root, dict(baseline, source=str(source.resolve())))
            publish(source, original)
            old, new = "335982", "99000001"
            with ZipFile(Path(os.environ["IPL_RUN"]) / "source.zip") as z:
                payload = z.read(old + ".json")
            match = json.loads(payload)
            match["meta"]["revision"] += 1
            match["info"]["outcome"] = {"result": "no result"}
            first = match["innings"][0]
            first.pop("powerplays", None)
            first["overs"] = first["overs"][:1]
            first["overs"][0]["deliveries"] = first["overs"][0]["deliveries"][:2]
            for ball in first["overs"][0]["deliveries"]:
                ball.pop("wickets", None)
            match["innings"] = [first]
            archive = Path(tmp) / "fixture.zip"
            with ZipFile(archive, "w") as z:
                z.writestr(old + ".json", json.dumps(match))
                z.writestr(new + ".json", payload)
            apply_run(spark, source, land(Path(tmp) / "landing", source=archive))
            after = live.update(spark, source, root)
            self.assertEqual(live.update(None, source, root), after)
            self.assertEqual(set(after["layers"][-1]["ids"]), {old, new})
            for name in live.FACTS:
                before = live.read(spark, baseline, name).where(f"match_id='{old}'")
                frame = live.read(spark, after, name)
                copy = frame.where(f"match_id='{new}'")
                self.assertCountEqual(
                    before.drop("match_id").collect(),
                    copy.drop("match_id").collect(),
                    name,
                )
                if name in ("fielding", "credits"):
                    self.assertTrue(frame.where(f"match_id='{old}'").isEmpty())
            pair = live.read(spark, after, "matchups").where(f"match_id='{old}'")
            self.assertEqual(pair.selectExpr("sum(balls)").first()[0], 2)
