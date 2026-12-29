import sqlite3
import unittest
from datetime import date

from cricsheet_lakehouse.catalog import SCHEMA
from cricsheet_lakehouse.locations import report


class Locations(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)
        self.refs = []
        for mid, host in enumerate(["A", "B", "neutral", "B"], 1):
            self.db.execute("""INSERT INTO matches(match_id,date,level,format,sha256)
                VALUES (?,?,'international','Test','abc')""", (str(mid), f"2020-01-0{mid}"))
            for num in range(1, 3):
                self.db.execute("""INSERT INTO figures VALUES
                    (?,?,'A','B','id','Player',1,?,20,?,12,10,?,0,0,0)""",
                                (str(mid), num, 30 * mid, int(num == 1), int(mid == 1)))
            if mid < 4:
                self.refs.append(dict(match_id=str(mid), sha256="abc", home_team=host,
                                      source="https://example.org/series"))

    def research(self):
        return report(self.db, "id", "Test", date(2020, 1, 1), date(2020, 1, 4), self.refs)

    def test_schedules(self):
        self.db.execute("UPDATE matches SET gender='female',venue='Ground'")
        rule = dict(teams=["B", "A"], venues=["Ground"], home_team="A", gender="female",
                    format="Test", start="2020-01-01", before="2020-01-03",
                    source="https://example.org/tour")
        def run(rules, refs=None):
            return report(self.db, "id", "Test", date(2020, 1, 1), date(2020, 1, 4),
                          refs or [], rules)
        result = run([rule], [self.refs[1]])
        self.assertEqual([r["method"] for r in result["evidence"]], ["schedule", "match", "unknown"])
        self.assertEqual(result["groups"]["away"]["matches"], 1)
        self.assertFalse(result["home_minus_away"])
        for change in (dict(teams=["A", "C"]), dict(venues=["Elsewhere"]),
                       dict(gender="male"), dict(format="ODI")):
            self.assertEqual(run([dict(rule, **change)])["groups"]["unknown"]["matches"], 3)
        neutral = dict(rule, home_team="neutral")
        self.assertEqual(run([neutral])["groups"]["neutral"]["matches"], 2)
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            run([rule, neutral])
        with self.assertRaisesRegex(ValueError, "revision"):
            run([rule], [dict(self.refs[0], sha256="stale")])
        for change in (dict(home_team="C"), dict(venues=[]), dict(source=""),
                       dict(before=rule["start"])):
            with self.assertRaises(ValueError):
                run([dict(rule, **change)])

    def test_splits(self):
        result = self.research()
        self.assertEqual(result["matches"], 3)
        groups = result["groups"]
        self.assertEqual(groups["neutral"]["runs"], 180)
        self.assertEqual(groups["home"]["bowling_average"], 10)
        self.assertIsNone(groups["away"]["bowling_average"])
        self.assertEqual(result["home_minus_away"], {"batting_average": -60})

    def test_missing(self):
        self.refs.pop()
        result = self.research()
        self.assertEqual(result["groups"]["unknown"]["matches"], 1)
        self.assertEqual(result["groups"]["away"]["matches"], 1)
        self.assertEqual(result["home_minus_away"], {})

    def test_revision_and_conflicts(self):
        for changes in (dict(sha256="old"), dict(home_team="C"), dict(source="")):
            self.refs[0] = dict(self.refs[0], **changes)
            with self.assertRaises(ValueError):
                self.research()
            self.refs[0].update(sha256="abc", home_team="A", source="https://example.org")
        self.refs.append(self.refs[0])
        with self.assertRaises(ValueError):
            self.research()
