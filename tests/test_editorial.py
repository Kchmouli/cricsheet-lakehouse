import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse.discover import shortlist
from cricsheet_lakehouse.editorial import MINIMUM, queue, rank_topic, select


def story(key, topic, points, **fields):
    return {
        "id": key,
        "topic": topic,
        "priority": points,
        "topic_rank": 1,
        "evidence": [{"match_id": "1", "sha256": "abc"}],
        **fields,
    }


class Editorial(unittest.TestCase):
    def test_diversity_ties_and_backfill(self):
        rows = [
            story("b", "share", 100, team="A", player_id="X"),
            story("a", "collapse", 100, team="A"),
            story("c", "collapse", 95, team="B"),
            story("d", "share", 90, team="C", player_id="X"),
            story("e", "dots", 85, player_id="X"),
            story("f", "dots", 70, player_id="Y"),
        ]
        for ordered in (rows, rows[::-1]):
            self.assertEqual(
                [c["id"] for c in select(ordered, 10)], ["a", "d", "f", "c"]
            )
        self.assertEqual(select([], 8), [])

    def test_review_before_selection(self):
        rows = [
            story("one", "dots", 100, player_id="A"),
            story("two", "dots", 80, player_id="B"),
        ]
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.sqlite"
            report = {"candidates": rows}
            shortlist(report, path, 2)
            shortlist(report, path, 2, reviewed=rows[0]["review_key"])
            shortlist(report, path, 2, fresh=True)
            self.assertEqual(select(report["candidates"], 1)[0]["id"], "two")

    def test_scoring_and_pressure_filter(self):
        items = [{"assessed": n, "recovered": 5} for n in (10, 20, 30)]
        self.assertEqual(
            [r["priority"] for r in rank_topic("collapse", items)], [90, 60, 20]
        )
        weak = [
            {"matched": None},
            {"matched": {"stable_direction": False}},
            {"matched": {"stable_direction": True, "meets_minimum_weight": False}},
        ]
        self.assertFalse(list(rank_topic("pressure", weak)))

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"),
        "requires historical catalog and source",
    )
    def test_history(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db, TemporaryDirectory() as tmp:
            history = Path(tmp) / "history.sqlite"
            report = queue(db, [Path(os.environ["IPL_RUN"]) / "source.zip"], history, 8)
            self.assertFalse(history.exists())
        self.assertEqual(report["available"], 616)
        self.assertEqual(report["topics"]["pressure"]["eligible"], 11)
        picks = report["candidates"]
        self.assertEqual({c["topic"] for c in picks}, set(MINIMUM))
        for field in ("team", "player_id", "review_key"):
            values = [c[field] for c in picks if field in c]
            self.assertEqual(len(values), len(set(values)))
        self.assertTrue(all(c["evidence"] and c["preview"] for c in picks))
