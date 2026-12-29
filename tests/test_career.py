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
