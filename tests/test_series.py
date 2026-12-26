import json
import os
import sqlite3
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse.series import choose, compose, slide


class Series(unittest.TestCase):
    def setUp(self):
        self.rows = json.loads(
            (
                Path(__file__).resolve().parents[1] / "examples/advanced-replay.json"
            ).read_text()
        )
        self.today = date(2025, 3, 22)

    def test_opt_in(self):
        with self.assertRaises(ValueError):
            compose(None, self.rows, self.today, None, None, False)
        with self.assertRaises(ValueError):
            compose(None, self.rows[:1], self.today, None, None, True)

    def test_auto_support(self):
        def entry(topic, ids):
            return {
                "story": {"topic": topic, "evidence": [{"match_id": i} for i in ids]}
            }

        weak = entry("runs", [1, 1, 2])
        strong = entry("wickets", [1, 2, 3])
        best = entry("runs", [1, 2, 3, 4])
        self.assertEqual(choose([weak, strong])[0], [strong])
        self.assertEqual(choose([weak, best])[0], [best])
        self.assertEqual(choose([weak, strong, best])[0], [best, strong])

    def test_escape(self):
        html = slide(
            {"slides": [1], "name": "A", "competition": "Cup"},
            {"title": "<script>", "detail": "B", "value": "10", "unit": "runs"},
            1,
        )
        self.assertIn("&lt;script&gt;", html)

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"), "needs historical archive"
    )
    def test_thread(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        archives = [Path(os.environ["IPL_RUN"]) / "source.zip"]
        with closing(sqlite3.connect(uri, uri=True)) as db, TemporaryDirectory() as tmp:
            history = Path(tmp) / "history"
            story = compose(db, self.rows, self.today, archives, history, True)
            auto = compose(
                db, self.rows[:1], self.today, archives, history, False, auto=True
            )
            self.assertEqual(auto["selection"]["format"], "thread")
            self.assertEqual(auto["posts"], story["posts"])
            with closing(sqlite3.connect(history)) as reviews, reviews:
                reviews.execute("CREATE TABLE story_reviews(story TEXT PRIMARY KEY)")
                reviews.execute(
                    "INSERT INTO story_reviews VALUES(?)",
                    (auto["evidence"][1]["story"]["id"],),
                )
            fallback = compose(
                db, self.rows[:1], self.today, archives, history, False, auto=True
            )
            self.assertEqual(fallback["selection"]["format"], "single")
            self.assertEqual(len(fallback["posts"]), 1)
            self.assertEqual(len(fallback["selection"]["unavailable"]), 1)
            self.assertEqual(len(story["slides"]), 5)
            for i, text in enumerate(story["posts"], 1):
                self.assertTrue(text.endswith(f"{i}/5"))
                self.assertLessEqual(len(text), 280)
            self.assertEqual(sum(n for _, n in story["slides"][1]["bars"]), 2592)
            self.assertIn("53.70%", story["instagram"])
            self.assertIn("25.29%", story["instagram"])
            single = compose(db, self.rows[:1], self.today, archives, history, False)
            self.assertEqual(len(single["posts"]), 1)
            self.assertIn("Cricsheet", single["posts"][0])
            with self.assertRaisesRegex(ValueError, "same player"):
                compose(
                    db,
                    [
                        self.rows[0],
                        {
                            **self.rows[1],
                            "player": "DA Warner",
                            "profile": "dependency",
                            "last_seasons": 5,
                        },
                    ],
                    self.today,
                    archives,
                    history,
                    True,
                )
