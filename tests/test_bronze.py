import os
import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from cricsheet_lakehouse.bronze import classify, load, verify
from cricsheet_lakehouse.landing import land


class BronzeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.target = self.root / "raw_matches"

    def snapshot(self, revision, city="A", count=1):
        source = self.root / "sample.zip"
        with ZipFile(source, "w") as zipfile:
            for i in range(count):
                doc = {"meta": {"data_version": "1.3.0", "revision": revision},
                       "info": {"city": city}, "innings": []}
                zipfile.writestr(f"{i}.json", json.dumps(doc))
        return land(self.root / "landing", source=source)

    def test_schema(self):
        self.assertEqual(classify(None, {"data_version": "9.0.0"}), "unsupported")
        self.assertEqual(classify({"data_version": "1.2.0"},
                                  {"data_version": "1.3.0"}), "schema_change")

    def test_tamper(self):
        run = self.snapshot(1)
        (run / "source.zip").write_bytes(b"bad data")
        with self.assertRaisesRegex(ValueError, "checksum"):
            verify(run)

    def test_inconsistent_manifest(self):
        run = self.snapshot(1)
        path = run / "manifest.json"
        meta = json.loads(path.read_text())
        meta["matches"]["0"]["revision"] = 99
        path.write_text(json.dumps(meta))
        with self.assertRaisesRegex(ValueError, "Manifest"):
            verify(run)

    @unittest.skipUnless(os.getenv("TEST_SPARK") == "1", "Set TEST_SPARK=1")
    def test_delta_merge(self):
        from delta.tables import DeltaTable
        from cricsheet_lakehouse.spark import session

        spark = session()
        self.addCleanup(spark.stop)
        path = self.target.resolve().as_uri()

        def apply(run):
            return load(run, self.target, spark)

        first = self.snapshot(1, count=65)
        self.assertEqual(apply(first), {"inserted": 65})
        self.assertEqual(apply(first), {"unchanged": 65})
        dt = DeltaTable.forPath(spark, path)
        self.assertEqual(dt.history(1).first().version, 0)
        self.assertEqual(apply(self.snapshot(2, "B")), {"updated": 1})
        self.assertEqual(apply(first), {"unchanged": 64, "stale": 1})
        with self.assertRaisesRegex(ValueError, "conflict"):
            apply(self.snapshot(2, "C", 66))
        self.assertEqual(dt.history(1).first().version, 1)
        rows = dt.toDF().collect()
        self.assertEqual(len(rows), 65)
        row = next(r for r in rows if r["match_id"] == "0")
        self.assertEqual(json.loads(row["raw_json"])["info"]["city"], "B")
