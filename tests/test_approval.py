import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cricsheet_lakehouse.approval import ledger, record, snapshot, status


class Approval(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for suffix in (".txt", ".json", "-square.png", "-portrait.png"):
            (self.folder / ("01-runs" + suffix)).write_bytes(b"draft")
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
