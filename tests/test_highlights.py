import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.context import context
from cricsheet_lakehouse.social import scoped_story


class Highlights(unittest.TestCase):
    def test_filters(self):
        with self.assertRaises(ValueError):
            context(None, match_id="1234", last_seasons=2, competition="Cup")
        with self.assertRaises(ValueError):
            context(None, highlights=True, metric="runs")

    @unittest.skipUnless(os.getenv("CATALOG_DB"), "requires historical catalog")
    def test_single(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            report = context(db, match_id="1146789")
            rows = report["candidates"]
            self.assertEqual(rows[0]["headline"], "32 runs and 2/16 with the ball")
            self.assertEqual(len(rows[0]["evidence"]), 2)
            self.assertEqual(
                rows[1]["headline"], "47 partnership runs in 34 legal balls"
            )
            self.assertIn("Single match", scoped_story(rows[0], report["scope"])[-1])
            self.assertEqual(len(rows), len({r["id"] for r in rows}))
            filtered = context(
                db, match_id="1146789", player="Bates", team="Trailblazers"
            )
            self.assertTrue(all("Bates" in r["player"] for r in filtered["candidates"]))
            self.assertEqual(filtered["candidates"][0]["id"], rows[0]["id"])
            short = context(db, competition="Women's T20 Blaze", highlights=True)
            self.assertIn("Small sample", short["scope"]["sample_note"])
            self.assertEqual(
                {r["topic"] for r in short["candidates"]},
                {"batting", "bowling", "allround", "partnership"},
            )
