import tempfile
import unittest
from pathlib import Path

from cricsheet_lakehouse.replay import run, single


class TestReplay(unittest.TestCase):
    def test_protect_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "source.zip"
            archive.touch()
            with self.assertRaises(FileExistsError):
                run(archive, root, root)
            self.assertFalse((root / "logs").exists())

    def test_unpinned_archive_stops_before_spark(self):
        from zipfile import ZipFile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "source.zip"
            with ZipFile(archive, "w"):
                pass
            with self.assertRaisesRegex(ValueError, "regression archive"):
                run(archive, root, root / "replay")
            self.assertFalse((root / "replay/bronze").exists())

    def test_ambiguous_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                single(root, "balls-*")
            (root / "balls-a").mkdir()
            self.assertEqual(single(root, "balls-*").name, "balls-a")
            (root / "balls-b").mkdir()
            with self.assertRaises(ValueError):
                single(root, "balls-*")
