import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.discover import SCOPE
from cricsheet_lakehouse.team_share import leaders, team_share


def innings(mid, total, **scores):
    return {
        "match_id": mid,
        "sha256": mid,
        "team_runs": total,
        "batters": {p: (p, n) for p, n in scores.items()},
    }


class TeamShare(unittest.TestCase):
    def test_missed_innings_and_extras(self):
        rows = [innings("1", 100, A=60, B=35), innings("2", 100, B=20, C=55)]
        result = list(leaders("Team", "2020", rows, 2))
        self.assertEqual(len(result), 1)
        c = result[0]
        self.assertEqual(
            (c["share_pct"], c["batter_innings"], c["team_innings"]), (30, 1, 2)
        )
        self.assertEqual(c["leave_one_out_pct"], [0, 60])
        self.assertFalse(c["evidence"][1]["batted"])
        self.assertFalse(list(leaders("Team", "2020", rows, 3)))

    def test_joint_leaders_and_zero_denominator(self):
        rows = [innings("1", 100, A=60, B=40), innings("2", 100, A=40, B=60)]
        self.assertEqual(
            {r["player"] for r in leaders("Team", "2020", rows, 2)}, {"A", "B"}
        )
        rows[1] = innings("2", 0, A=0)
        self.assertFalse(list(leaders("Team", "2020", rows, 2)))

    @unittest.skipUnless(os.getenv("CATALOG_DB"), "requires historical catalog")
    def test_history(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            report = team_share(db, 10, SCOPE)
        self.assertEqual((report["team_seasons"], report["qualified"]), (166, 167))
        first, second = report["candidates"][:2]
        self.assertEqual(
            (first["player"], first["season"], first["runs"], first["team_runs"]),
            ("V Kohli", "2016", 973, 2981),
        )
        self.assertEqual(first["leave_one_out_pct"], [31.05, 34.48])
        self.assertEqual((second["runs"], second["team_runs"]), (848, 2673))
        self.assertEqual(
            {
                c["player"]
                for c in report["candidates"]
                if c["team"] == "Rajasthan Royals" and c["season"] == "2014"
            },
            {"AM Rahane", "SV Samson"},
        )
        for c in report["candidates"]:
            self.assertEqual(sum(r["runs"] for r in c["evidence"]), c["runs"])
            self.assertEqual(sum(r["team_runs"] for r in c["evidence"]), c["team_runs"])
