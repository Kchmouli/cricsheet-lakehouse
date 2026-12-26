import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse.approval import ledger, snapshot
from cricsheet_lakehouse.review import build, readiness


class Review(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "test.sqlite"
        self.folder = self.root / "Folder & one"
        self.folder.mkdir()
        (self.folder / "story.json").write_text('{"slides":[1],"posts":["test"]}')
        (self.folder / "01.png").write_bytes(b"image")
        (self.folder / "x-01.txt").write_text("<script>caption</script>")
        (self.folder / "instagram.txt").write_text("IG draft")

    def page(self):
        return build(self.root, self.db).read_text(encoding="utf-8")

    def test_absent_log(self):
        page = self.page()
        self.assertFalse(self.db.exists())
        self.assertIn('data-x="pending" data-instagram="pending"', page)
        self.assertIn("&lt;script&gt;caption", page)
        self.assertIn("Folder%20%26%20one/01.png", page)
        self.assertIn("IG draft", page)

    def test_decision_and_revision(self):
        version = snapshot(self.folder, "x")[0]
        with closing(sqlite3.connect(self.db)) as db, db:
            ledger(db)
            db.execute(
                "INSERT INTO decisions(folder,platform,version,action,note) VALUES (?,'x',?,'approve','private note')",
                (str(self.folder.resolve()), version),
            )
        before = self.db.read_bytes()
        page = self.page()
        self.assertIn('data-x="approve" data-instagram="pending"', page)
        self.assertNotIn("private note", page)
        (self.folder / "01.png").write_bytes(b"changed")
        self.assertIn('data-x="changed"', self.page())
        self.assertEqual(before, self.db.read_bytes())

    def test_incomplete(self):
        (self.folder / "01.png").write_bytes(b"")
        self.assertIn('data-x="missing"', self.page())
        (self.root / "review.html").write_text("user page")
        with self.assertRaises(ValueError):
            self.page()

    def test_readiness(self):
        approved = {"x": "approve", "instagram": "changed"}
        rows = {
            "day": ({"s"}, approved, "2027-01-03"),
            "copy": ({"s"}, approved, ""),
            "backup": ({"b"}, approved, ""),
            "wrong": ({"w"}, approved, "2027-01-07"),
        }
        plan = {
            "start": "2027-01-03",
            "days": {"2027-01-03": "day", "2027-01-04": "wrong"},
            "reserves": ["copy", "backup", "backup"],
        }
        html = readiness(plan, rows)
        self.assertIn("1/7 days approved", html)
        self.assertIn("1/3 backups approved", html)
        self.assertIn("0/7 days approved", html)
        self.assertIn("Wrong date", html)
        self.assertIn("Duplicate", html)
        self.assertIn("Edited since decision", html)
