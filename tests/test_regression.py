import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cricsheet_lakehouse import catalog, regression


class HistoricalRegression(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "analytics.sqlite"
        self.state = {"base": {}, "matches": {"1": {"sha256": "abc"}, "1473495": {}}}
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(catalog.SCHEMA)
            db.executescript("""
                PRAGMA user_version=9;
                INSERT INTO checkpoint VALUES (0,'{}','[]');
                INSERT INTO matches(match_id,sha256,date) VALUES ('1','abc','2024-01-01');
                INSERT INTO match_dates VALUES ('1','2024-01-02');
            """)

    def test_rejects_daily_catalog_and_changed_digest(self):
        regression.verify_catalog(self.path, self.state)
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("UPDATE checkpoint SET version=1;")
            with self.assertRaisesRegex(ValueError, "version-zero"):
                regression.verify_catalog(self.path, self.state)
            db.executescript("UPDATE checkpoint SET version=0; UPDATE matches SET sha256='changed';")
            with self.assertRaisesRegex(ValueError, "identities"):
                regression.verify_catalog(self.path, self.state)

    def test_missing_completion_dates(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("DELETE FROM match_dates;")
        with self.assertRaisesRegex(ValueError, "completion"):
            regression.verify_catalog(self.path, self.state)

    def test_gold_copies_preserve_originals_and_use_linked_dependencies(self):
        source = self.root / "incremental"
        gold = self.root / "gold"
        isolated = self.root / "isolated"
        for name in ("a"*32, "bowling-a", "fielding-a", "nrr-a", "phase-matchups-a",
                     "matchups-a", "teams-a", "matchups-newer"):
            path = gold / name
            path.mkdir(parents=True)
            data = dict(version=0, root=str(source), teams=str(gold / "teams-a"),
                        matchups=str(gold / "matchups-a"))
            (path / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
        paths = regression.gold_inputs(self.root, source, self.root, isolated)
        for key, name in (("FIELDING_RUN", "fielding-a"), ("MATCHUP_RUN", "matchups-a")):
            self.assertEqual(regression.manifest(paths[key])["root"], str(isolated))
            self.assertEqual(regression.manifest(gold / name)["root"], str(source))
        self.assertEqual(paths["TEAM_RUN"], gold / "teams-a")

    def test_skips_fail_full_run(self):
        suite = unittest.TestSuite([unittest.FunctionTestCase(lambda: None)])
        with (
            patch.object(regression, "prepare", return_value={}),
            patch.object(unittest.TestLoader, "discover", return_value=suite),
            patch.object(unittest.TextTestRunner, "run") as run,
        ):
            run.return_value.testsRun = 1
            run.return_value.wasSuccessful.return_value = True
            run.return_value.skipped = [("fixture", "missing input")]
            self.assertEqual(regression.main([]), 1)
            run.return_value.skipped = []
            self.assertEqual(regression.main([]), 0)
