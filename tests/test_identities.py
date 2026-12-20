import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cricsheet_lakehouse.registers import capture, read_snapshot
from cricsheet_lakehouse.silver import entities, match_rows


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.csv = {
            "people.csv": "identifier,name,unique_name,key_cricinfo\naaaa0000,P Smith,P Smith (1),0012\nbbbb0000,P Smith,P Smith (2),125\n",
            "names.csv": "identifier,name\naaaa0000,Pat Smith\n",
            "venues.csv": "identifier,name,unique_name\ncccc0000,Oval,Oval\n",
            "venue_names.csv": "identifier,name\ncccc0000, Old Oval\n",
        }
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        fake = patch("cricsheet_lakehouse.registers.download",
                     side_effect=lambda url, path: path.write_text(self.csv[path.name], encoding="utf-8"))
        fake.start()
        self.addCleanup(fake.stop)

    def test_same_display_name_distinct_people(self):
        tables = read_snapshot(capture(self.root))
        people = entities(tables, "people", "person_id")
        self.assertEqual(len(people), 2)
        self.assertEqual(people["aaaa0000"]["external_ids"]["key_cricinfo"], "0012")
        self.assertEqual(people["aaaa0000"]["aliases"], ["Pat Smith"])
        self.assertEqual(people["bbbb0000"]["aliases"], [])
        self.assertEqual(entities(tables, "venues", "venue_id")["cccc0000"]["aliases"], ["Old Oval"])

    def test_modified_snapshot_rejected(self):
        folder = capture(self.root)
        (folder / "people.csv").write_text("changed")
        with self.assertRaisesRegex(ValueError, "Checksum"):
            read_snapshot(folder)

    def test_orphan_alias_not_published(self):
        self.csv["names.csv"] += "eeee0000,Unknown\n"
        with self.assertRaisesRegex(ValueError, "missing master"):
            capture(self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_duplicate_master_rejected(self):
        self.csv["people.csv"] += "aaaa0000,P Smith,Other,0023\n"
        with self.assertRaisesRegex(ValueError, "master identity"):
            capture(self.root)

    def test_opposing_teams(self):
        info = dict(teams=["A","B"], players={"A":["P"],"B":["P"]},
                    dates=["2024-04-01"], season=2024, venue="Oval",
                    registry={"people":{"P":"aaaa0000"}, "venues":{"Oval":"cccc0000"}},
                    match_type="T20", gender="female", balls_per_over=6, toss={}, outcome={})
        row = dict(match_id="wi_201706", info=json.dumps(info), revision=1,
                   data_version="1.3.0", run_id="r")
        rows = list(match_rows(row, {"aaaa0000"}, {"cccc0000"}))
        self.assertEqual([r["team"] for t,r in rows if t == "match_player"], ["A","B"])
        for t, r in rows[1:]:
            self.assertIsNone(r["person_id"])
            self.assertEqual(r["source_person_id"], "aaaa0000")
        with self.assertRaisesRegex(ValueError, "Unregistered"):
            list(match_rows(row, set(), {"cccc0000"}))


@unittest.skipUnless(os.getenv("SILVER_RUN"), "Requires a completed historical Silver snapshot")
class SilverTests(unittest.TestCase):
    def test_historical_identities(self):
        from cricsheet_lakehouse.spark import session
        from pyspark.sql import functions as F

        spark = session()
        self.addCleanup(spark.stop)
        root = Path(os.environ["SILVER_RUN"])
        manifest = json.loads((root / "manifest.json").read_text())
        tables = {name: spark.read.format("delta").load((root/name).resolve().as_uri())
                  for name in manifest["counts"]}
        for name, cols in {
            "dim_match": ["match_id"], "dim_team": ["team_name"],
            "dim_person": ["person_id"], "dim_player": ["person_id"],
            "dim_venue": ["venue_id"], "match_registry": ["match_id","source_name"],
            "match_player": ["match_id","team","squad_position"],
        }.items():
            row = tables[name].agg(F.count("*"), F.countDistinct(*cols)).first()
            self.assertEqual(tuple(row), (manifest["counts"][name],)*2, name)
        matches, squads = tables["dim_match"], tables["match_player"]
        registry = tables["match_registry"]
        self.assertEqual(matches.count(), 23646)
        self.assertEqual(matches.where("start_date IS NULL OR end_date < start_date OR end_date IS NULL").count(), 0)
        for child, parent, key in [
            (matches, tables["dim_venue"], "venue_id"),
            (squads, matches, "match_id"),
            (registry, matches, "match_id"),
            (matches, squads, "match_id"),
            (registry, tables["dim_person"].withColumnRenamed("person_id", "source_person_id"), "source_person_id"),
            (squads.where("person_id IS NOT NULL"), tables["dim_player"], "person_id"),
            (squads, registry, ["match_id","source_name","source_person_id","status"]),
        ]:
            self.assertEqual(child.join(parent, key, "left_anti").count(), 0, key)
        conflicts = squads.where("person_id IS NULL").select("match_id","source_person_id").collect()
        self.assertCountEqual([tuple(r) for r in conflicts],
                              [("1130677","119678fd"), ("1229824","efcb778e")] * 2)
        self.assertEqual(matches.where("match_id LIKE 'wi_%'").count(), 25)
        self.assertEqual(tables["dim_team"].agg(F.sum("matches")).first()[0], 47292)
        kohli = squads.where("person_id = 'ba607b88'").join(matches, "match_id")
        self.assertEqual(kohli.where("event_name = 'Indian Premier League'").count(), 282)
