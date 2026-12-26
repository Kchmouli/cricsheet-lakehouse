import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.context import context
from cricsheet_lakehouse.social import scoped_story


class MultiDay(unittest.TestCase):
    def test_scope(self):
        for extra in (
            {"competition": None},
            {"format": "Test"},
            {"level": "international"},
            {"test_recovery": True},
            {"metric": "runs"},
            {"odi": "control"},
            {"archives": ["a"]},
        ):
            filters = {"competition": "County Championship", **extra}
            with self.assertRaises(ValueError):
                context(None, domestic_multi_day="fourth-runs", **filters)
        with self.assertRaisesRegex(ValueError, "archive"):
            context(
                None, competition="County Championship", domestic_multi_day="pressure"
            )

    def test_international_scope(self):
        for args in (
            {"level": "club"},
            {"domestic_multi_day": "pressure"},
            {"format": "Test"},
        ):
            with self.assertRaises(ValueError):
                context(
                    None,
                    competition="ICC Intercontinental Cup",
                    international_multi_day="fourth-runs",
                    **args,
                )

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"), "needs historical archive"
    )
    def test_intercontinental(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            cup = "ICC Intercontinental Cup"
            r = context(db, competition=cup, international_multi_day="fourth-runs")
            c = r["candidates"][0]
            self.assertEqual((c["player"], c["value"]), ("BN Cooper", "173*"))
            self.assertEqual(r["scope"]["fixtures"], 15)
            self.assertIn(cup, scoped_story(c, r["scope"])[-1])
            shield = context(
                db,
                competition="ICC Intercontinental Shield",
                international_multi_day="recovery",
                archives=[Path(os.environ["IPL_RUN"]) / "source.zip"],
            )
            self.assertEqual(shield["scope"]["fixtures"], 2)
            self.assertFalse(shield["candidates"])

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"), "needs historical archive"
    )
    def test_bob_willis_including_forfeitures(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            for mode, value in [
                ("fourth-runs", "105"),
                ("fourth-balls", "215"),
                ("pressure", "39"),
                ("workload", "264"),
                ("recovery", "150"),
            ]:
                archives = (
                    None
                    if mode.startswith("fourth")
                    else [Path(os.environ["IPL_RUN"]) / "source.zip"]
                )
                r = context(
                    db,
                    competition="Bob Willis Trophy",
                    domestic_multi_day=mode,
                    archives=archives,
                )
                c = r["candidates"][0]
                self.assertEqual(c["value"], value)
                self.assertEqual(r["scope"]["format"], "MDM")
                caption = scoped_story(c, r["scope"])[-1]
                self.assertIn("Bob Willis Trophy", caption)
                self.assertNotIn("Test /", caption)
