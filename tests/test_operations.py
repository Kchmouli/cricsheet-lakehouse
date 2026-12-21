import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from cricsheet_lakehouse import operations as ops


class Operations(unittest.TestCase):
    def test_window(self):
        at = datetime.now(UTC)
        for hours, expected in [
            (24, "added-2"),
            (42, "added-7"),
            (162, "added-30"),
            (714, "full"),
        ]:
            self.assertEqual(
                ops.window((at - timedelta(hours=hours)).isoformat(), at), expected
            )
        with self.assertRaises(ValueError):
            ops.window((at + timedelta(days=1)).isoformat(), at)

    def test_writer(self):
        with TemporaryDirectory() as folder:
            lock = Path(folder) / "writer.lock"
            with ops.writer(lock), self.assertRaises(OSError), ops.writer(lock):
                self.fail("Concurrent writers")
            with ops.writer(lock):
                pass

    def test_checkpoint(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "incremental"
            target = root / "gold/live"
            base = {"ball_phase": str(root / "ball_phase")}
            ops.save(
                root / "manifest.json",
                {"landing": str(root), "started_at": ops.now().isoformat()},
            )
            ops.incremental.publish(
                source, {"base": base, "version": 0, "matches": {}, "batches": []}
            )
            for name in ops.live.FACTS:
                (root / name / "_delta_log").mkdir(parents=True)
            layer = {"path": str(root), "counts": dict.fromkeys(ops.live.FACTS, 1)}
            ops.incremental.publish(
                target,
                {
                    "version": 0,
                    "source": str(source.resolve()),
                    "base": base,
                    "history": [],
                    "layers": [layer],
                },
            )
            file = root / "report.html"
            file.write_text("published")

            def empty(url, path):
                with ZipFile(path, "w") as z:
                    z.writestr("README.txt", "test")

            with (
                patch.object(ops.landing, "download", empty),
                patch.object(ops.dashboard, "export", return_value=file) as export,
                patch("cricsheet_lakehouse.spark.session") as start,
            ):
                ops.refresh(root)
                second = ops.refresh(root)
                self.assertEqual(export.call_count, 1)
                self.assertEqual(start.call_count, 1)
                self.assertTrue(second["warnings"])
                self.assertEqual(ops.health(root, ops.now()), second)
                with self.assertRaises(ValueError):
                    ops.health(root, ops.now() + timedelta(days=2))
                with self.assertRaisesRegex(ValueError, "Empty historical"):
                    ops.refresh(root, True)
                self.assertEqual(ops.load(root / "operations/success.json"), second)
                with self.assertRaisesRegex(ValueError, "failed"):
                    ops.health(root, ops.now())
                self.assertIn(
                    "last_attempt_success 0",
                    (root / "operations/cricsheet.prom").read_text(),
                )
                self.assertTrue(list((root / "operations").glob("alert-*.json")))
                ops.refresh(root)
                file.write_text("")
                with self.assertRaisesRegex(ValueError, "truncated"):
                    ops.health(root, ops.now())
