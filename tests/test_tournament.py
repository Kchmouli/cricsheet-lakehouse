import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse.catalog import SCHEMA
from cricsheet_lakehouse.editorial import queue
from cricsheet_lakehouse.social import story
from cricsheet_lakehouse.tournament import IPL, identify, resolve


class Tournament(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)
        for i, (event, gender, bpo, fmt) in enumerate(
            [
                (IPL, "male", 6, "T20"),
                ("Cup", "male", 6, "T20"),
                ("Cup", "female", 6, "T20"),
                ("Cup", "female", 6, "T20"),
                ("Hundred", "female", 5, "T20"),
                ("Cup", "female", 6, "ODM"),
            ]
        ):
            self.db.execute(
                "INSERT INTO matches VALUES(?,?,?,?,?,'club',?,?,?,'v','a','b','a','win','hash')",
                (
                    str(i),
                    f"202{i}-01-01",
                    2020 + i,
                    str(2020 + i),
                    event,
                    fmt,
                    gender,
                    bpo,
                ),
            )

    def test_separate(self):
        for name in ["Cup", "Hundred", "' OR 1=1 --"]:
            with self.assertRaises(ValueError):
                resolve(self.db, name)
        s = resolve(self.db, "cup", "female", last_seasons=1)
        self.assertEqual(s["info"]["seasons"], ["2023"])
        self.assertEqual(
            self.db.execute(
                "select match_id from matches where " + s["sql"], s["params"]
            ).fetchall(),
            [("3",)],
        )
        with self.assertRaises(ValueError):
            resolve(self.db, "Cup", "female", last_seasons=3)

    def test_review_ids(self):
        def key(*args, **kwargs):
            return identify(
                {"candidates": [{"id": "ipl-dots-one"}]},
                resolve(self.db, *args, **kwargs),
            )["candidates"][0]["id"]

        self.assertEqual(key(), "ipl-dots-one")
        self.assertNotEqual(key("Cup", "female"), key("Cup", "male"))
        self.assertNotEqual(key("Cup", "female"), key("Cup", "female", last_seasons=1))

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"),
        "requires historical catalog and archive",
    )
    def test_history(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db, TemporaryDirectory() as tmp:
            for name in (
                "Women's Premier League",
                "Big Bash League",
                "ICC Women's T20 World Cup",
                "ICC Men's T20 World Cup",
            ):
                s = resolve(db, name)
                ids = {
                    r[0]
                    for r in db.execute(
                        "select match_id from matches where " + s["sql"], s["params"]
                    )
                }
                report = queue(
                    db,
                    [Path(os.environ["IPL_RUN"]) / "source.zip"],
                    Path(tmp) / "history.sqlite",
                    8,
                    s,
                )
                self.assertEqual(len(report["topics"]), 8)
                self.assertTrue(report["candidates"])
                for c in report["candidates"]:
                    self.assertTrue({r["match_id"] for r in c["evidence"]} <= ids)
                    caption = story(c, report["label"])[-1]
                    self.assertIn(name, caption)
                    self.assertNotIn("IPL", caption)
