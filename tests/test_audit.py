import unittest
from cricsheet_lakehouse.audit import reconcile


class AuditTests(unittest.TestCase):
    def test_equal_counts_do_not_hide_errors(self):
        meta = dict(data_version="1.3.0", revision=1, sha256="abc")
        row = dict(meta, match_id="wi_201706", source_file="wi_201706.json",
                   run_id="r", feed="full", ingested_at="now", actual="abc")
        self.assertFalse(reconcile([row], {"wi_201706": meta})["errors"])
        bad = dict(row, actual="bad", revision=2, run_id=None)
        result = reconcile([row, bad], {"wi_201706": meta, "99": meta})
        self.assertEqual(result["errors"], dict(duplicate=1, missing=1,
                         payload=1, metadata=1, lineage=1))

    def test_profile_counts_events_and_matches(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile
        from cricsheet_lakehouse.profile import profile

        ball = {"batter": "A", "runs": {"batter": 1, "extras": 0, "total": 1}}
        match = {"info": {"dates": ["2026-01-01"], "missing": [{"powerplays": {}}]},
                 "meta": {"data_version": "1.3.0", "revision": 1},
                 "innings": [{"overs": [{"deliveries": [ball, ball]}]}]}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "source.zip"
            with ZipFile(path, "w") as z:
                z.writestr("wi_201706.json", json.dumps(match))
            result = profile(path)
        self.assertEqual(result["totals"]["delivery_runs"], 2)
        self.assertEqual(result["flags"]["source_missing_powerplays"], 1)
        self.assertEqual(result["examples"]["source_missing_powerplays"], ["wi_201706"])
