import io
import json
import sqlite3
import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cricsheet_lakehouse.approval import (
    check, insight_keys, ledger, main, record, similar_publications, snapshot, status,
)


class Approval(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for suffix in (".txt", ".json", "-square.png", "-portrait.png"):
            (self.folder / ("01-runs" + suffix)).write_bytes(b"draft")
        (self.folder / "01-runs.json").write_text(json.dumps({
            "story": {"topic": "runs", "player": "A", "runs": 50, "evidence": [{"match_id": "1"}]}
        }))
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        ledger(self.db)
        self.version = snapshot(self.folder, "x")[0]
        gate = patch("cricsheet_lakehouse.approval.preflight")
        self.gate = gate.start()
        self.addCleanup(gate.stop)

    def test_failed_replay(self):
        self.gate.side_effect = ValueError("Stale evidence")
        with self.assertRaisesRegex(ValueError, "Stale evidence"):
            self.decide("approve")
        self.assertEqual(self.state(), "pending")
        self.decide("defer")
        self.assertEqual(self.state(), "defer")

    def state(self, platform="x"):
        return status(
            self.db, self.folder, platform, snapshot(self.folder, platform)[0]
        )

    def decide(self, action, note=""):
        record(self.db, self.folder, "x", self.version, action, note)

    def test_separate_and_revocable(self):
        self.assertEqual(self.state(), "pending")
        self.decide("approve")
        self.assertEqual(self.state("instagram"), "pending")
        self.decide("revoke")
        with self.assertRaises(ValueError):
            self.decide("published", "ref")
        for action in ("changes", "reject", "defer", "approve"):
            self.decide(action)
        with self.assertRaises(ValueError):
            self.decide("published")
        self.decide("published", "ref")
        with self.assertRaises(ValueError):
            self.decide("approve")
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM decisions").fetchone()[0], 7
        )

    def test_copied_export(self):
        copy = self.folder / "copy"
        copy.mkdir()
        for path in self.folder.glob("01-*"):
            (copy / path.name).write_bytes(path.read_bytes())
        version = snapshot(copy, "x")[0]
        self.decide("approve")
        self.assertEqual(status(self.db, copy, "x", version), "pending")
        record(self.db, copy, "x", version, "approve")
        self.decide("published", "ref")
        self.assertEqual(status(self.db, copy, "x", version), "published")
        self.assertEqual(status(self.db, copy, "instagram", version), "pending")
        for action in ("approve", "published"):
            with self.assertRaisesRegex(ValueError, "Already recorded"):
                record(self.db, copy, "x", version, action, "ref2")

    def test_restored_publication(self):
        self.decide("approve")
        self.decide("published", "ref")
        caption = self.folder / "01-runs.txt"
        caption.write_bytes(b"revision")
        self.assertEqual(self.state(), "changed")
        record(self.db, self.folder, "x", snapshot(self.folder, "x")[0], "defer")
        caption.write_bytes(b"draft")
        self.assertEqual(self.state(), "published")

    def test_similar_publication_is_advisory(self):
        self.decide("approve")
        self.decide("published", "ref")
        path = self.folder / "history.sqlite"
        db = sqlite3.connect(path)
        self.db.backup(db)
        db.close()
        copy = self.folder / "revision"
        copy.mkdir()
        for file in self.folder.glob("01-*"):
            (copy / file.name).write_bytes(file.read_bytes())
        (copy / "01-runs.txt").write_text("Different caption")
        (copy / "01-runs-square.png").write_bytes(b"new graphic")
        self.gate.side_effect = lambda *args: {"warnings": ["Review wording"]}
        result = check(copy, "x", path)
        self.assertEqual(result["decision"], "pending")
        self.assertEqual(result["blockers"], [])
        self.assertIn("Matching cricket evidence", result["warnings"][1])
        self.assertEqual(check(copy, "instagram", path)["warnings"], ["Review wording"])
        file = copy / "01-runs.json"
        data = json.loads(file.read_text())
        data["story"]["evidence"][0]["match_id"] = "2"
        file.write_text(json.dumps(data))
        self.assertEqual(check(copy, "x", path)["warnings"], ["Review wording"])

    def test_series_overlap_counts_publications(self):
        folder = self.folder / "thread"
        folder.mkdir()
        cards = [{"story": {"topic": "runs", "player": p}} for p in ("A", "B")]
        story = {"slides": [1, 2], "posts": ["one", "two"], "evidence": cards}
        file = folder / "story.json"
        file.write_text(json.dumps(story))
        for name in ("01.png", "02.png", "instagram.txt", "x-01.txt", "x-02.txt"):
            (folder / name).write_bytes(b"fixture")
        version = snapshot(folder, "x")[0]
        record(self.db, folder, "x", version, "approve")
        record(self.db, folder, "x", version, "published", "ref")
        cards.reverse()
        file.write_text(json.dumps(story))
        keys = insight_keys(folder)
        self.assertEqual(len(keys), 2)
        self.assertEqual(similar_publications(self.db, "x", "new", keys), (1, 0))
        self.assertEqual(similar_publications(self.db, "x", "new", {keys.pop()}), (1, 0))

    def test_legacy_publication_without_index(self):
        self.db.execute(
            "INSERT INTO decisions(platform,version,action) VALUES ('x','old','published')"
        )
        self.assertEqual(similar_publications(self.db, "x", "new", set()), (0, 1))

    def test_check_cli_blocks_stale_evidence(self):
        self.gate.side_effect = ValueError("Stale evidence")
        argv = ["approval", str(self.folder), "x", "check"]
        with (
            patch("sys.argv", argv),
            patch("sys.stdout", new_callable=io.StringIO) as output,
            chdir(self.folder),
            self.assertRaises(SystemExit) as error,
        ):
            main()
        self.assertEqual(error.exception.code, 2)
        self.assertIn("Stale evidence", json.loads(output.getvalue())["blockers"][0])

    def test_check_without_log(self):
        path = self.folder / "absent.sqlite"
        self.gate.return_value = {"warnings": ["Review wording"]}
        result = check(self.folder, "x", path)
        self.assertEqual(result["decision"], "pending")
        self.assertEqual(result["warnings"], ["Review wording"])
        self.assertEqual(result["blockers"], [])
        self.assertFalse(path.exists())

    def test_check_published_and_stale(self):
        self.decide("approve")
        self.decide("published", "ref")
        path = self.folder / "test.sqlite"
        db = sqlite3.connect(path)
        self.db.backup(db)
        db.close()
        self.gate.side_effect = ValueError("Stale evidence")
        result = check(self.folder, "x", path)
        self.assertEqual(result["decision"], "published")
        self.assertIn("Stale evidence", result["blockers"][0])
        self.assertIn("Already recorded", result["blockers"][1])
        self.assertEqual(len(check(self.folder, "instagram", path)["blockers"]), 1)
        self.gate.side_effect = None
        self.gate.return_value = {}
        (self.folder / "01-runs.txt").write_bytes(b"edited")
        result = check(self.folder, "x", path)
        self.assertEqual(result["decision"], "changed")
        self.assertIn("Draft changed", result["blockers"][0])

    def test_change(self):
        self.decide("approve")
        (self.folder / "01-runs-square.png").write_bytes(b"edited")
        self.assertEqual(self.state(), "changed")
        with self.assertRaises(ValueError):
            self.decide("published", "ref")
        self.version = snapshot(self.folder, "x")[0]
        with self.assertRaises(ValueError):
            self.decide("published", "ref")

    def test_series(self):
        folder = self.folder / "series"
        folder.mkdir()
        (folder / "story.json").write_text('{"slides":[1],"posts":["caption"]}')
        for name in ("x-01.txt", "instagram.txt"):
            (folder / name).write_text("caption")
        with self.assertRaises(ValueError):
            snapshot(folder, "instagram")
        (folder / "01.png").write_bytes(b"image")
        self.assertEqual(snapshot(folder, "instagram")[1], ["instagram.txt"])
        self.assertEqual(snapshot(folder, "x")[1], ["x-01.txt"])
