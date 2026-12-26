import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse.context import context
from cricsheet_lakehouse.discover import shortlist
from cricsheet_lakehouse.fourth import target
from cricsheet_lakehouse.social import scoped_story


class Fourth(unittest.TestCase):
    def test_target(self):
        self.assertEqual(target([("A", 430), ("B", 259), ("A", 223)], "B"), 395)
        self.assertEqual(target([("A", 400), ("B", 100), ("B", 320)], "A"), 21)
        self.assertIsNone(target([("A", 400), ("B", 100), ("B", None)], "A"))
        self.assertIsNone(target([("A", 400), ("B", 100)], "A"))

    def test_filters(self):
        with self.assertRaises(ValueError):
            context(None, result="win")
        for args in [
            {"format": "ODI"},
            {"level": "club"},
            {"odi": "control"},
            {"highlights": True},
        ]:
            with self.assertRaises(ValueError):
                context(None, fourth_innings="runs", **args)

    @unittest.skipUnless(os.getenv("CATALOG_DB"), "requires historical snapshot")
    def test_history(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db, TemporaryDirectory() as tmp:
            r = context(db, match_id="1244025", fourth_innings="runs", result="win")
            top = r["candidates"][0]
            self.assertEqual((top["player"], top["value"]), ("KR Mayers", "210*"))
            self.assertEqual(top["evidence"][0]["target"], 395)
            self.assertIn("Fourth innings", scoped_story(top, r["scope"])[0])
            history = Path(tmp) / "reviews.sqlite"
            shortlist(r, history, 1)
            balls = context(db, match_id="1244025", fourth_innings="balls")
            shortlist(balls, history, 10, fresh=True, reviewed=top["review_key"])
            self.assertNotIn(top["id"], {c["id"] for c in balls["candidates"]})
            draw = context(
                db,
                match_id="1288311",
                fourth_innings="balls",
                result="draw",
                player="Babar Azam",
            )
            self.assertEqual(draw["candidates"][0]["value"], "425")
            women = context(
                db, match_id="474625", fourth_innings="balls", team="Australia"
            )
            self.assertEqual(women["candidates"][0]["value"], "262")
            one = context(db, match_id="514034", fourth_innings="balls")["candidates"]
            self.assertEqual(
                [(c["player"], c["value"]) for c in one], [("AN Petersen", "1")]
            )
