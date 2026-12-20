import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import BadZipFile, ZipFile

from cricsheet_lakehouse.landing import land


class LandingTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "landing"
        self.source = Path(temp.name) / "test.zip"

    def make_zip(self, name="12.json"):
        with ZipFile(self.source, "w") as z:
            z.writestr("LICENSE.txt", "test")
            if name:
                z.writestr(name, json.dumps({
                    "meta": {"data_version": "1.3.0", "revision": 2},
                    "info": {}, "innings": [],
                }))

    def test_replay(self):
        self.make_zip()
        first, second = [land(self.root, source=self.source) for _ in range(2)]
        self.assertNotEqual(first, second)
        a, b = [json.loads((p / "manifest.json").read_text()) for p in (first, second)]
        self.assertEqual(a["sha256"], b["sha256"])
        self.assertEqual(a["matches"]["12"]["revision"], 2)
        self.assertEqual(a["notices"], ["LICENSE.txt"])
        self.assertEqual((first / "source.zip").read_bytes(), self.source.read_bytes())

    def test_invalid_path(self):
        self.make_zip("../12.json")
        with self.assertRaises(ValueError):
            land(self.root, source=self.source)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_corruption_preserves_prior_run(self):
        self.make_zip()
        prior = land(self.root, source=self.source)
        self.source.write_bytes(b"broken")
        with self.assertRaises(BadZipFile):
            land(self.root, source=self.source)
        self.assertEqual(list(self.root.iterdir()), [prior])

    @patch("cricsheet_lakehouse.landing.download")
    def test_empty_window(self, fetch):
        self.make_zip(None)
        fetch.side_effect = lambda url, dest: dest.write_bytes(self.source.read_bytes())
        path = land(self.root)
        self.assertTrue(fetch.call_args.args[0].endswith("recently_added_7_json.zip"))
        self.assertEqual(json.loads((path / "manifest.json").read_text())["match_count"], 0)
        with self.assertRaises(ValueError):
            land(self.root, "full")

    def test_prefixed_id(self):
        self.make_zip("wi_201706.json")
        run = land(self.root, source=self.source)
        manifest = json.loads((run / "manifest.json").read_text())
        self.assertEqual(list(manifest["matches"]), ["wi_201706"])
