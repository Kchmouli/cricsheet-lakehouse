import unittest

from cricsheet_lakehouse.moments import moment, running_window


def ball(n, bowler="B", **extras):
    return {
        "batter": "A",
        "bowler": bowler,
        "runs": {"batter": n, "total": n + sum(extras.values())},
        "extras": extras,
    }


def build(balls, pick="bat:A"):
    inn = {"team": "Home", "overs": [{"over": 0, "deliveries": balls}]}
    info = {
        "match_type": "T20",
        "dates": ["2026-01-01"],
        "venue": "Ground",
        "teams": ["Home", "Away"],
        "gender": "female",
    }
    return moment(
        "1", "hash", {"info": info, "innings": [inn, dict(inn, super_over=True)]}, pick
    )


class MomentsTest(unittest.TestCase):
    def test_running(self):
        self.assertIsNone(running_window([1] * 9 + [4] + [2] * 9))
        self.assertEqual(running_window([0] + [2] * 11), (1, 20))
        self.assertEqual(running_window([1] * 10 + [5] + [3] * 10), (11, 30))
        data = build(
            [ball(6), ball(1, noballs=1), ball(0, wides=1), ball(0, byes=4)]
            + [ball(2)] * 8,
            "running:A",
        )
        self.assertEqual(data["rows"][0]["runs"], [1, 0] + [2] * 8)
        self.assertIn("17 off 10", data["posts"][0])
        self.assertEqual(data["rows"][0]["positions"][:2], [[1, 2], [1, 4]])
        with self.assertRaises(ValueError):
            build([ball(0)] * 10, "running:A")

    def test_windows(self):
        data = build(
            [ball(0, wides=1), ball(2, noballs=1)]
            + [ball(0)] * 9
            + [ball(4)]
            + [ball(1)] * 10
        )
        self.assertEqual([sum(r["runs"]) for r in data["rows"]], [2, 10])
        self.assertEqual(data["detail"], "16 runs off 21 balls")
        self.assertEqual(data["rows"][0]["positions"][0], [1, 2])
        with self.assertRaises(ValueError):
            build([ball(1)] * 19)

    def test_bowler(self):
        data = build(
            [ball(0), ball(0, byes=1), ball(0), ball(6, "C")] + [ball(0)] * 10, "dots:B"
        )
        self.assertEqual([len(r["runs"]) for r in data["rows"]], [10, 1])
        self.assertEqual(data["rows"][0]["positions"][:2], [[1, 3], [1, 5]])
        with self.assertRaises(ValueError):
            build([ball(1)], "dots:B")
        with self.assertRaises(ValueError):
            build([ball(0)], "dots:Unknown")
