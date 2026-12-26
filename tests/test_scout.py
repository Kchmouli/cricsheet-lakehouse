import unittest

from cricsheet_lakehouse.scout import performances, rank


class ScoutTest(unittest.TestCase):
    def test_ties_and_player_filter(self):
        pool = [("bat", str(i), i // 2, str(i)) for i in range(20)]
        self.assertEqual(rank(pool, "19")[0][-2:], (2, 20))
        self.assertEqual(rank(pool[1:], "19"), [])
        self.assertEqual(rank(pool, "17"), [])
        self.assertEqual(rank([("dots", "A", 0, "1")] * 20), [])

    def test_independent_pools(self):
        entries = [("bat", "A", 1, "1"), ("dots", "B", 8, "2")]
        entries += [("bat", "C", -1, str(i)) for i in range(19)]
        entries += [("dots", "D", 1, str(i)) for i in range(9)]
        self.assertEqual([x[2] for x in rank(entries)], ["bat", "dots"])
        self.assertEqual(rank(entries), rank(entries[::-1]))

    def test_regulation_windows(self):
        zero = {"batter": "A", "bowler": "B", "runs": {"batter": 0, "total": 0}}
        wide = {**zero, "extras": {"wides": 1}, "runs": {"batter": 0, "total": 1}}
        four = {**zero, "runs": {"batter": 4, "total": 4}}
        inn = {"overs": [{"deliveries": [zero] * 10 + [wide] + [four] * 10}]}
        doc = {
            "info": {"match_type": "T20"},
            "innings": [inn, {**inn, "super_over": True}],
        }
        self.assertEqual(
            list(performances(doc)),
            [("bat", "A", 40), ("running", "A", 0), ("dots", "B", 10)],
        )
        doc["info"]["match_type"] = "ODI"
        self.assertEqual(
            list(performances(doc)), [("running", "A", 0), ("dots", "B", 10)]
        )
