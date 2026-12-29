import unittest

from cricsheet_lakehouse.career import compose


class Career(unittest.TestCase):
    def setUp(self):
        self.data = dict(format="Test", players=["A", "B"], landmarks=[
            dict(runs=10000, innings=[218, 195], source="https://example.org/a"),
            dict(runs=13000, innings=[279, 266], source="https://example.org/b")])

    def test_thread(self):
        result = compose("X thread on A vs B Test milestones", self.data)
        self.assertEqual(result["interval_innings"], [61, 71])
        self.assertEqual(len(result["posts"]), 4)
        self.assertIn("A needed 10 fewer", result["posts"][-1])

    def test_segments(self):
        self.data["landmarks"].insert(1, dict(runs=12000, innings=[261, 247],
                                             source="https://example.org/c"))
        for pair, expected in [("A vs B", [[43, 52], [18, 19]]),
                               ("B vs A", [[52, 43], [19, 18]])]:
            result = compose(f"thread {pair} Test milestones", self.data)
            self.assertEqual([s["innings"] for s in result["segments"]], expected)
            self.assertIn("A made up 10 innings on B", result["posts"][-1])
            self.assertIn("9 of those came between 10,000 and 12,000", result["posts"][-1])

    def test_lead_change(self):
        self.data["landmarks"].insert(1, dict(runs=12000, innings=[245, 247],
                                             source="https://example.org/c"))
        result = compose("thread A vs B Test milestones", self.data)
        self.assertNotIn("made up", result["posts"][-1])

    def test_reverse(self):
        result = compose("post B versus A Test run milestones", self.data)
        self.assertEqual(result["interval_innings"], [71, 61])
        self.assertEqual(len(result["posts"]), 1)

    def test_invalid(self):
        for what in ("A vs A Test", "A vs B ODI", "A vs C Test"):
            with self.assertRaises(ValueError):
                compose("post " + what + " milestones", self.data)
        for changes in (dict(innings=[1, 2]), dict(source=""), dict(runs=10000)):
            with self.assertRaises(ValueError):
                compose("post A vs B Test milestones", dict(self.data, landmarks=[
                    self.data["landmarks"][0], dict(self.data["landmarks"][1], **changes)]))

    def test_snapshot(self):
        import sqlite3
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from contextlib import closing
        from cricsheet_lakehouse.catalog import SCHEMA
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"catalog"
            with closing(sqlite3.connect(path)) as db, db:
                db.executescript(SCHEMA)
                for mid, day in (("a","2020-01-01"),("b","2020-01-10")):
                    db.execute("INSERT INTO matches(match_id,date,format,level) VALUES(?,?,'Test','international')",(mid,day))
                    db.execute("INSERT INTO figures(match_id,player_id,runs) VALUES(?,'p',14000)",(mid,))
            snap = dict(players=["A","B"], format="Test", before="2020-01-10", totals=[14000,15000],
                        player_id="p",source="https://a.org",record_source="https://b.org")
            request = "thread A vs B Test milestones"
            result = compose(request, dict(self.data, snapshot=snap), path)
            self.assertEqual(result["snapshot"]["to_tie"],1000)
            self.assertIn("1,001",result["posts"][-1])
            for change in (dict(totals=[14001,15000]),dict(before="2099-01-01"),dict(source="https://b.org")):
                with self.assertRaises(ValueError):
                    compose(request,dict(self.data,snapshot=dict(snap,**change)),path)
