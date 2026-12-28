import unittest

from cricsheet_lakehouse.turning_point import draft


class Reversal(unittest.TestCase):
    def setUp(self):
        def innings(team, early, late):
            return {
                "team": team,
                "overs": [
                    {
                        "deliveries": [
                            {"runs": {"total": early if n < 15 else late}}
                            for _ in range(6)
                        ]
                    }
                    for n in range(20)
                ],
            }

        self.doc = {
            "info": {
                "match_type": "T20",
                "balls_per_over": 6,
                "overs": 20,
                "outcome": {"winner": "A", "by": {"runs": 30}},
                "gender": "female",
                "dates": ["2025-01-01"],
                "venue": "Ground",
            },
            "innings": [innings("A", 0, 4), innings("B", 1, 0)],
        }

    def test_reversal(self):
        result = draft("1", "hash", self.doc)
        self.assertEqual(result["swing"], 120)
        self.assertEqual(result["sides"][1]["after15"], 90)
        self.assertLessEqual(len(result["posts"][0]), 280)

    def test_target_revision_without_method(self):
        for target in ({"overs": 19, "runs": 121}, {"overs": 20, "runs": 112}, {}):
            self.doc["innings"][1]["target"] = target
            with self.assertRaisesRegex(ValueError, "target"):
                draft("1", "hash", self.doc)
        self.doc["innings"][1]["target"] = {"overs": 20, "runs": 121}
        self.assertEqual(draft("1", "hash", self.doc)["swing"], 120)

    def test_invalid(self):
        self.doc["info"]["outcome"]["method"] = "D/L"
        with self.assertRaises(ValueError):
            draft("1", "hash", self.doc)
        self.doc["innings"][0]["overs"][0]["deliveries"].pop()
        with self.assertRaisesRegex(ValueError, "legal balls"):
            draft("1", "hash", self.doc)
