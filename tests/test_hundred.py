import os
import sqlite3
import unittest
from contextlib import closing as close_db
from pathlib import Path

from cricsheet_lakehouse.context import context
from cricsheet_lakehouse.hundred import closing
from cricsheet_lakehouse.social import scoped_story


class Hundred(unittest.TestCase):
    def test_boundary_and_extras(self):
        def ball(runs, **extras):
            return {
                "batter": "X",
                "bowler": "Y",
                "runs": {"batter": runs},
                "extras": extras,
            }

        deliveries = [ball(6)] * 79 + [
            ball(0, wides=1),
            ball(1),
            ball(0, wides=2),
            ball(4, noballs=2),
            ball(0, byes=2),
            ball(6),
        ]
        innings = {"overs": [{"deliveries": deliveries}]}
        bat, bowl = closing(innings)
        self.assertEqual(bat["X"], {"balls": 3, "runs": 10})
        self.assertEqual(bowl["Y"], {"balls": 2, "runs": 14})
        deliveries.extend([ball(0)] * 19)
        self.assertIsNone(closing(innings))

    def test_scope(self):
        for args in (
            {"competition": None},
            {"balls_per_over": 6},
            {"archives": None},
            {"odi": "control"},
            {"test_recovery": True},
        ):
            with self.assertRaises(ValueError):
                context(
                    None,
                    **{
                        "competition": "A",
                        "hundred": "finish",
                        "archives": ["a"],
                        **args,
                    },
                )
        for args in (
            {"level": "club"},
            {"domestic_one_day": "chase"},
            {"format": "ODI"},
        ):
            with self.assertRaises(ValueError):
                context(None, competition="A", international_one_day="control", **args)

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"), "needs historical archive"
    )
    def test_archive(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with close_db(sqlite3.connect(uri, uri=True)) as db:
            for mid, event, name, mode, runs in [
                ("1299157", "Women", "DJS Dottin", "finish", "46"),
                ("1417804", "Men", "SM Curran", "control", "2"),
            ]:
                r = context(
                    db,
                    competition=f"The Hundred {event}'s Competition",
                    match_id=mid,
                    hundred=mode,
                    player=name,
                    archives=[Path(os.environ["IPL_RUN"]) / "source.zip"],
                )
                c = r["candidates"][0]
                self.assertEqual(c["value"], runs)
                self.assertIn("Balls 81-100", scoped_story(c, r["scope"])[-1])
            r = context(
                db,
                competition="ICC World Cricket League Division Four",
                international_one_day="control",
            )
            self.assertEqual(r["candidates"][0]["value"], "3.90")
            self.assertIn("International ODM", r["scope"]["sample_note"])
            r = context(
                db,
                competition="ICC Women's World Cup Qualifier",
                international_one_day="finish",
            )
            c = r["candidates"][0]
            self.assertEqual((c["player"], c["value"]), ("KJ Garth", "48"))
            self.assertIn("Overs 41-50", scoped_story(c, r["scope"])[-1])
