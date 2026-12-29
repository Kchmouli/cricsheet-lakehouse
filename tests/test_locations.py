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

    def test_opponent_filter_and_verified_country_labels_womens_t20i(self):
        # Seed women's T20Is against two opponents across verified countries (including neutral host country)
        rows = [
            ("w1", "2024-06-01", "Chepauk", "India", "South Africa", 50, 1),
            ("w2", "2024-10-05", "Dubai", "India", "South Africa", 70, 1),
            ("w3", "2024-07-01", "Sydney", "India", "Australia", 90, 1),
        ]
        for mid, day, venue, team, opp, runs, outs in rows:
            self.db.execute(
                "INSERT INTO matches(match_id,date,level,format,gender,venue,sha256) VALUES (?,?,'international','T20','female',?,'h1')",
                (mid, day, venue),
            )
            self.db.execute(
                "INSERT INTO figures VALUES (?,1,?,?,'w_id','Batter',1,?,40,?,0,0,0,0,0,0)",
                (mid, team, opp, runs, outs),
            )
        rules = [
            dict(teams=["India", "South Africa"], venues=["Chepauk"], home_team="India",
                 country="India", gender="female", format="T20I",
                 start="2024-05-01", before="2024-07-01", source="https://example.org/ind-sa"),
            dict(teams=["India", "South Africa", "Australia"], venues=["Dubai"], home_team="neutral",
                 country="United Arab Emirates", gender="female", format="T20I",
                 start="2024-10-01", before="2024-11-01", source="https://example.org/wt20wc"),
            dict(teams=["India", "Australia"], venues=["Sydney"], home_team="Australia",
                 country="Australia", gender="female", format="T20I",
                 start="2024-06-15", before="2024-08-01", source="https://example.org/aus-ind"),
        ]
        # Filtered to South Africa only -> excludes Australia match w3 without widening coverage!
        sa_only = report(
            self.db, "w_id", "T20I", date(2024, 1, 1), date(2024, 12, 31), [], rules,
            opponent="South Africa", gender="female",
        )
        self.assertEqual(sa_only["matches"], 2)
        self.assertEqual(sa_only["opponent"], "South Africa")
        self.assertEqual(sa_only["groups"]["home"]["runs"], 50)
        self.assertEqual(sa_only["groups"]["neutral"]["runs"], 70)
        self.assertEqual(sa_only["by_country"]["India"]["runs"], 50)
        self.assertEqual(sa_only["by_country"]["United Arab Emirates"]["runs"], 70)
        self.assertNotIn("Australia", sa_only["by_country"])
        self.assertEqual(sa_only["home_minus_away"], {})  # no away matches vs SA

        # Missing country label stays "unknown" (never guessed from home_team)
        no_country_rule = dict(rules[0])
        del no_country_rule["country"]
        res_unknown_country = report(
            self.db, "w_id", "T20I", date(2024, 1, 1), date(2024, 7, 1), [], [no_country_rule],
            opponent="South Africa",
        )
        self.assertEqual(res_unknown_country["groups"]["home"]["matches"], 1)
        self.assertIn("unknown", res_unknown_country["by_country"])
        self.assertEqual(res_unknown_country["evidence"][0]["country"], "unknown")

        # Invalid country name rejected
        with self.assertRaises(ValueError):
            report(self.db, "w_id", "T20I", date(2024, 1, 1), date(2024, 7, 1), [],
                   [dict(rules[0], country="unknown")])

    def test_domestic_club_competition_isolation_and_multi_team_home_rules(self):
        # Seed BBL and WBBL matches at MCG; separate eligibility per competition, format, gender & period!
        for mid, comp, gender, day, team, opp, runs in (
            ("bbl1", "Big Bash League", "male", "2024-12-20", "Stars", "Heat", 60),
            ("bbl2", "Big Bash League", "male", "2025-01-05", "Stars", "Sixers", 40),
            ("bbl3", "Big Bash League", "male", "2025-01-10", "Stars", "Heat", 20),
            ("other", "Other League", "male", "2024-12-22", "Stars", "Heat", 99),
        ):
            venue = "Gabba" if mid == "bbl3" else "MCG"
            self.db.execute(
                "INSERT INTO matches(match_id,date,competition,level,format,gender,venue,sha256) VALUES (?,?,?,'club','T20',?,?,'c1')",
                (mid, day, comp, gender, venue),
            )
            self.db.execute(
                "INSERT INTO figures VALUES (?,1,?,?,'c_id','ClubStar',1,?,30,1,0,0,0,0,0,0)",
                (mid, team, opp, runs),
            )
        rules = [
            dict(level="club", competition="Big Bash League", format="T20", gender="male",
                 teams=["Stars", "Heat", "Sixers"], venues=["MCG"], home_team="Stars",
                 country="Australia", start="2024-12-01", before="2025-02-01",
                 source="https://example.org/bbl"),
            dict(level="club", competition="Big Bash League", format="T20", gender="male",
                 teams=["Stars", "Heat"], venues=["Gabba"], home_team="Heat",
                 country="Australia", start="2024-12-01", before="2025-02-01",
                 source="https://example.org/bbl"),
        ]
        # Club level requires explicit competition; never pools Other League into BBL!
        with self.assertRaises(ValueError):
            report(self.db, "c_id", "T20", date(2024, 12, 1), date(2025, 2, 1), [], rules, level="club")

        bbl = report(
            self.db, "c_id", "T20", date(2024, 12, 1), date(2025, 2, 1), [], rules,
            level="club", competition="Big Bash League",
        )
        self.assertEqual(bbl["matches"], 3)  # excludes 'other' league's 99
        self.assertEqual(bbl["groups"]["home"]["runs"], 100)
        self.assertEqual(bbl["groups"]["away"]["runs"], 20)
        self.assertEqual(bbl["home_minus_away"]["batting_average"], 30.0)
        self.assertEqual(bbl["by_country"]["Australia"]["matches"], 3)

        # Opponent filter within BBL: Stars vs Heat only (60 home at MCG, 20 away at Gabba -> +40 diff)
        vs_heat = report(
            self.db, "c_id", "T20", date(2024, 12, 1), date(2025, 2, 1), [], rules,
            level="club", competition="Big Bash League", opponent="Heat",
        )
        self.assertEqual(vs_heat["matches"], 2)
        self.assertEqual(vs_heat["home_minus_away"]["batting_average"], 40.0)

        # International rule cannot mix with competition filter
        with self.assertRaises(ValueError):
            report(self.db, "c_id", "T20I", date(2024, 12, 1), date(2025, 2, 1), [], [],
                   level="international", competition="Big Bash League")
