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

    def test_pace(self):
        request = "post A vs B Test run milestone pace"
        with self.assertRaisesRegex(ValueError, "three checkpoints"):
            compose(request, self.data)
        middle = dict(runs=12000, innings=[261, 247], source="https://example.org/c")
        self.data["landmarks"].insert(1, middle)
        result = compose(request, self.data)
        self.assertEqual(result["pace"]["innings_by_segment"], [[21.5, 26], [18, 19]])
        self.assertIn("per 1,000 runs", result["posts"][0])
        self.assertIn("B improved more", result["posts"][0])
        middle["innings"][0] = 218
        with self.assertRaisesRegex(ValueError, "separate crossing"):
            compose(request, self.data)

    def test_wicket_pace(self):
        self.data["landmarks"] = [
            dict(wickets=w, bowling_innings=counts, source="https://example.org/w")
            for w, counts in [(50, [20, 15]), (150, [60, 45]), (200, [82, 60]), (250, [99, 80])]]
        request = "B vs A Test wicket milestone pace"
        result = compose("thread " + request, self.data)
        self.assertEqual(result["pace"], dict(per=50, innings_by_segment=[[15, 20], [15, 22], [20, 17]]))
        self.assertEqual(len(result["posts"]), 2)
        self.assertIn("Neither", result["posts"][0])
        self.assertIn("Only A", result["posts"][1])
        self.assertEqual(result["posts"][-1][4:], compose("post " + request, self.data)["posts"][0])

    def test_lead_change(self):
        self.data["landmarks"].insert(1, dict(runs=12000, innings=[245, 247],
                                             source="https://example.org/c"))
        result = compose("thread A vs B Test milestones", self.data)
        self.assertNotIn("made up", result["posts"][-1])

    def test_reverse(self):
        result = compose("post B versus A Test run milestones", self.data)
        self.assertEqual(result["interval_innings"], [71, 61])
        self.assertEqual(len(result["posts"]), 1)
        self.assertIn("10,000 to 13,000 Test runs", result["posts"][0])

    def test_bowling(self):
        self.data["landmarks"] = [
            dict(wickets=w, bowling_innings=counts, source="https://example.org/w")
            for w, counts in [(50, [20, 15]), (100, [36, 34]), (150, [54, 53])]]
        result = compose("X thread on B vs A Test wicket milestones", self.data)
        self.assertEqual(result["interval_innings"], [38, 34])
        self.assertEqual(result["segments"][0]["innings"], [19, 16])
        self.assertIn("50 Test wickets in 15 bowling innings", result["posts"][1])
        self.assertIn("A made up 4 innings", result["posts"][-1])
        post = compose("post A vs B Test bowling milestones", self.data)
        self.assertIn("150 Test wickets", post["posts"][0])
        with self.assertRaises(ValueError):
            compose("post A vs B Test run milestones", self.data)

    def test_bowling_evidence(self):
        request = "post A vs B ODI wicket milestones"
        row = dict(wickets=50, bowling_innings=[30, 35], source="https://example.org/w")
        for wrong in (dict(matches=[60, 65]), dict(innings=[60, 65]),
                      dict(bowling_innings=[29, 70]), dict(bowling_innings=[60, 65], runs=100)):
            data = dict(self.data, format="ODI", landmarks=[row, dict(wickets=100, **wrong)])
            with self.assertRaises(ValueError):
                compose(request, data)
        with self.assertRaisesRegex(ValueError, "runs only"):
            compose(request, dict(self.data, snapshot={}))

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
