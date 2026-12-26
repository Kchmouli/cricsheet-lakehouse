import unittest

from cricsheet_lakehouse.moments import moment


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
