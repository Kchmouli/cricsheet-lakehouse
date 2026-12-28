import hashlib
import json
import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cricsheet_lakehouse.catalog import SCHEMA
from cricsheet_lakehouse.recap_draft import compose
from cricsheet_lakehouse.recap_insights import bowling_history, recovery, share_history
from cricsheet_lakehouse.recaps import build, refresh


class Recaps(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = sqlite3.connect(self.root / "analytics.sqlite")
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)
        self.rows = [
            {
                "date": f"2025-01-0{i}",
                "team": "A",
                "opponent": "B",
                "competition": "Cup",
                "gender": "female",
                "level": "club",
                "format": "T20",
            }
            for i in (1, 2)
        ]
        self.series = [{"id": "cup", "complete": True, "fixtures": self.rows}]

    def add(self, i):
        self.db.execute(
            "INSERT INTO matches VALUES(?,?,2025,'2025','Cup','club','T20','female',6,'Ground','B','A','A','win','v1')",
            (str(i), f"2025-01-0{i}"),
        )
        for n, t, r in [(1, "A", 150), (2, "B", 141)]:
            self.db.execute(
                "INSERT INTO innings VALUES(?,?,?,?,?,5,120,0)",
                (str(i), n, t, "B" if t == "A" else "A", r),
            )

    def run_queue(self, old=None):
        return build(self.db, self.series, date(2025, 2, 20), old)

    def test_repeated_finishes(self):
        from cricsheet_lakehouse.insight_rank import score
        from cricsheet_lakehouse.recap_draft import panel
        from cricsheet_lakehouse.tournament_watch import (
            repeated_finishes,
            repeated_leads,
        )

        games = {}
        for n in range(5):
            games[str(n)] = {
                "team": "A",
                "opponent": "B",
                "players": {
                    "batting": [
                        {
                            "id": "a",
                            "name": "Same",
                            "balls": 6,
                            "runs": 6 if n == 3 else 12,
                        },
                        {
                            "id": "b",
                            "name": "Same",
                            "balls": 5 if n == 4 else 24,
                            "runs": 24,
                        },
                    ],
                    "bowling": [
                        {"id": "c", "name": "C", "balls": 6, "conceded": 3},
                        {"id": "d", "name": "D", "balls": 24, "conceded": 24},
                    ],
                },
            }
        games["5"] = {**games["0"], "team": "Other", "opponent": "Other2"}
        games["6"] = {"players": None}
        rows = repeated_finishes(games)
        sample = {"repeated": rows}
        bat, bowl = list(repeated_leads(sample))
        self.assertEqual(bat["record"]["id"], "a")
        self.assertEqual(panel(bat, "2025")["value"], "3 of 4")
        self.assertEqual(panel(bowl, "2025")["value"], "5 of 5")
        self.assertEqual(score(bowl, 1)["context"], 10)
        self.assertFalse(bat["record"]["matches"]["3"]["better"])
        self.assertNotIn("4", bat["record"]["matches"])
        del games["0"]
        self.assertFalse(any(r["id"] == "a" for r in repeated_finishes(games)))

    def test_chase_players(self):
        from cricsheet_lakehouse.daily import chase_table
        from cricsheet_lakehouse.insight_rank import score
        from cricsheet_lakehouse.recap_draft import panel
        from cricsheet_lakehouse.tournament_watch import (
            chase_figures,
            chase_player_leads,
        )

        self.add(1)
        for pid, side, other in [("p1", "B", "A"), ("p2", "A", "B")]:
            self.db.execute(
                "INSERT INTO figures VALUES('1',2,?,?,?,?,0,0,0,0,0,0,0,0,0,0)",
                (side, other, pid, "<shared>"),
            )
        for phase in (2, 3):
            self.db.execute(
                "INSERT INTO phases VALUES('1',2,?,'p1',16,7,0,0,0)", (phase,)
            )
            self.db.execute(
                "INSERT INTO phases VALUES('1',2,?,'p2',0,0,6,18,2)", (phase,)
            )
        self.assertIsNone(chase_figures(self.db, "1", "B", "A", 7))
        players = chase_figures(self.db, "1", "B", "A", 6)
        game = {
            "team": "B",
            "opponent": "A",
            "need": 50,
            "left": 5,
            "state": "won",
            "players": players,
            "unused": 0,
            "target": 151,
        }
        games = {"1": game, "2": {**game, "state": "lost"}}
        bat, bowl = chase_player_leads(games)
        self.assertEqual((bat["player"]["id"], bowl["player"]["id"]), ("p1", "p2"))
        self.assertEqual(panel(bat, "2025")["value"], "16 off 7")
        self.assertEqual(panel(bowl, "2025")["value"], "2 for 18")
        self.assertEqual(score(bowl, 1)["context"], 6)
        self.assertIn("&lt;shared&gt;", "".join(chase_table(games)))
        self.assertFalse(
            chase_player_leads(
                {"1": {**game, "state": "tie"}, "2": {**game, "need": 49}}
            )
        )
        self.db.execute("DELETE FROM figures WHERE player_id='p1'")
        self.assertIsNone(chase_figures(self.db, "1", "B", "A", 6))

    def test_chase_pressure(self):
        from cricsheet_lakehouse.daily import chase_table
        from cricsheet_lakehouse.insight_rank import score
        from cricsheet_lakehouse.recap_draft import panel
        from cricsheet_lakehouse.tournament_watch import chase_lead, chase_sample

        entry = {"state": "ready", "fixtures": []}
        for i in range(1, 10):
            self.add(i)
            entry["fixtures"].append({"match_id": str(i)})
            self.db.execute(
                "INSERT INTO chase_targets VALUES(?,20,20,151,?)",
                (str(i), "D/L" if i == 6 else None),
            )
            for over in range(1, 16):
                self.db.execute(
                    "INSERT INTO progression VALUES(?,?,?,?,?,?)",
                    (
                        str(i),
                        2,
                        over,
                        151 if i == 7 else 102 if i == 5 else 101,
                        4 if i == 1 else 5,
                        6 * over - int(i == 8 and over == 14),
                    ),
                )
        self.db.execute(
            "UPDATE innings SET runs=152,legal_balls=116 WHERE number=2 AND match_id IN ('1','7')"
        )
        self.db.execute("UPDATE matches SET winner='B' WHERE match_id IN ('1','7','9')")
        self.db.execute("UPDATE innings SET runs=150 WHERE number=2 AND match_id='2'")
        self.db.execute("UPDATE matches SET result='tie',winner='B' WHERE match_id='2'")
        games = chase_sample(self.db, entry)
        self.assertEqual(sorted(games), list("12345"))
        self.assertEqual(games["1"]["unused"], 4)
        self.assertEqual(games["2"]["state"], "tie")
        self.assertIn("Below 10", "".join(chase_table(games)))
        lead = chase_lead(games)
        self.assertIn("1/4", lead["summary"])
        self.assertEqual(panel(lead, "2025")["value"], "50 off 30")
        self.assertEqual(score(lead, 1)["context"], 4)
        del games["4"]
        self.assertIsNone(chase_lead(games))
        entry["state"] = "hold"
        self.assertIsNone(chase_sample(self.db, entry))

    def test_finishing_sample(self):
        from cricsheet_lakehouse.daily import finishing_table
        from cricsheet_lakehouse.insight_rank import score
        from cricsheet_lakehouse.recap_draft import panel
        from cricsheet_lakehouse.tournament_watch import (
            finishing_lead,
            finishing_sample,
        )

        entry = {"state": "ready", "fixtures": []}
        for i in range(1, 9):
            self.add(i)
            entry["fixtures"].append({"match_id": str(i)})
            self.db.execute(
                "INSERT INTO chase_targets VALUES(?,20,?,151,NULL)",
                (str(i), 16 if i == 7 else 20),
            )
            for over in range(1, 21):
                self.db.execute(
                    "INSERT INTO progression VALUES(?,?,?,?,?,?)",
                    (
                        str(i),
                        1,
                        over,
                        over * 6 + max(0, over - 15) * i,
                        2 if i == 6 else 3,
                        6 * over - int(i == 8 and over == 18),
                    ),
                )
        result = finishing_sample(self.db, entry)
        self.assertEqual(len(result["games"]), 6)
        self.assertEqual(len(result["ranked"]), 5)
        top = result["ranked"][0]
        self.assertEqual((top["id"], top["median"], top["gap"]), ("5", 42.5, 12.5))
        self.assertEqual(top["peers"], ["1", "2", "3", "4"])
        self.assertIn("5 of 6", "".join(finishing_table(result)))
        lead = finishing_lead(result)
        self.assertEqual(panel(lead, "2025")["value"], "+12.5")
        self.assertEqual(score(lead, 1)["context"], 4)
        self.db.execute("UPDATE chase_targets SET method='D/L' WHERE match_id='1'")
        self.assertIsNone(finishing_lead(finishing_sample(self.db, entry)))
        entry["state"] = "hold"
        self.assertIsNone(finishing_sample(self.db, entry))

    def test_five_over_response(self):
        from cricsheet_lakehouse.daily import recovery_table
        from cricsheet_lakehouse.insight_rank import score
        from cricsheet_lakehouse.recap_draft import panel
        from cricsheet_lakehouse.tournament_watch import recovery_lead, recovery_sample

        matches = {}
        for i in range(1, 6):
            self.add(i)
            lead = {
                "team": "A",
                "innings": 1,
                "first_over": 1,
                "last_over": 2,
                "topic": "wicket_cluster",
                "runs": 12,
                "wickets": 3,
            }
            matches[str(i)] = {"format": "T20", "insights": [lead]}
            for over in range(2, 7 if i == 4 else 8):
                self.db.execute(
                    "INSERT INTO progression VALUES(?,?,?,?,?,?)",
                    (
                        str(i),
                        1,
                        over,
                        12 + (over - 2) * i,
                        3 + int(i == 2 and over == 7),
                        6 * over - int(i == 5 and over == 7),
                    ),
                )
        entry = {"state": "ready", "fixtures": [{"match_id": m} for m in matches]}
        result = recovery_sample(self.db, entry, matches)
        self.assertEqual((result["eligible"], result["clean"]), (3, 2))
        self.assertIn("2 excluded", "".join(recovery_table(result)))
        lead = recovery_lead(result)
        self.assertIn("15/0", lead["summary"])
        self.assertEqual(panel(lead, "2025")["value"], "2 of 3")
        self.assertEqual(score(lead, 2)["context"], 3)
        entry["state"] = "hold"
        self.assertIsNone(recovery_sample(self.db, entry, matches))

    def test_champion_windows(self):
        from cricsheet_lakehouse.daily import window_table
        from cricsheet_lakehouse.tournament_watch import champion_windows

        matches = {}
        for i in range(1, 5):
            self.add(i)
            matches[str(i)] = {
                "teams": ["A", "B"],
                "winner": "A",
                "date": "2025-01-01",
                "format": "T20",
                "result": "win",
            }
            self.db.execute(
                "INSERT INTO chase_targets VALUES(?,20,?,151,NULL)",
                (str(i), 16 if i == 4 else 20),
            )
            for n in (1, 2):
                for over in range(1, 13):
                    self.db.execute(
                        "INSERT INTO progression VALUES(?,?,?,?,0,?)",
                        (str(i), n, over, over * (n + 4), over * 6),
                    )
        entry = {
            "tournament": {"champion": "A"},
            "state": "ready",
            "fixtures": [{"match_id": m} for m in matches],
        }

        def sample():
            return champion_windows(self.db, entry, matches)

        result = sample()
        from cricsheet_lakehouse.insight_rank import score
        from cricsheet_lakehouse.recap_draft import panel
        from cricsheet_lakehouse.tournament_watch import champion_lead

        lead = champion_lead(result)
        self.assertEqual(panel(lead, "2025")["value"], "-18")
        self.assertEqual(panel(lead, "2025")["windows"], result["periods"])
        self.assertEqual(score(lead, 5)["context"], 3)
        self.assertEqual(result["total"], 4)
        self.assertEqual(len(result["games"]), 3)
        self.assertEqual(
            result["periods"],
            [{"runs": 90, "conceded": 108, "margin": -18, "ahead": 0}] * 2,
        )
        self.assertIn("-12 / W", "".join(window_table(result)))
        entry["state"] = "hold"
        self.assertIsNone(sample())
        entry["state"] = "ready"
        self.db.execute("UPDATE chase_targets SET method='D/L' WHERE match_id='1'")
        self.assertIsNone(sample())
        self.db.execute("UPDATE chase_targets SET method=NULL")
        self.db.execute(
            "UPDATE progression SET legal=5 WHERE match_id='1' AND over_number=1"
        )
        self.assertIsNone(sample())

    def test_recovery_boundaries(self):
        points = [(i, 10 + (i - 2) * 6, 3, 6 * i) for i in range(2, 8)]
        self.assertEqual(
            recovery(points, 1, 10),
            {"first_over": 3, "last_over": 7, "runs": 30, "wickets": 0},
        )
        self.assertIsNone(recovery(points, 1, 12))
        self.assertIsNone(recovery(points[:-1], 1, 10))
        self.assertIsNone(recovery(points[:2] + points[3:], 1, 10))
        for last in [(7, 39, 3, 42), (7, 40, 4, 42), (7, 40, 3, 41)]:
            self.assertIsNone(recovery([*points[:-1], last], 1, 10))

    def test_recovery_keeps_one_cluster(self):
        self.add(1)
        self.db.executemany(
            "INSERT INTO progression VALUES('1',1,?,?,?,?)",
            [(1, 5, 1, 6)] + [(i, 10 + (i - 2) * 7, 3, 6 * i) for i in range(2, 8)],
        )
        leads = self.run_queue()["matches"]["1"]["insights"]
        self.assertEqual(len(leads), 1)
        self.assertEqual(leads[0]["topic"], "wicket_cluster")
        self.assertEqual(leads[0]["recovery"]["runs"], 35)
        self.assertIn("35 without loss", leads[0]["summary"])

    def test_tournament_final_and_completeness(self):
        self.add(1)
        self.add(2)
        watch = {
            "competition": "Cup",
            "season": "2025",
            "gender": "female",
            "format": "T20",
            "scheduled": 2,
            "schedule_url": "https://example.org/schedule",
        }
        self.series = [{"id": "cup", "complete": True, "watch": watch}]

        def entry():
            return self.run_queue()["series"]["cup"]

        self.assertIsNone(entry()["tournament"]["champion"])
        self.assertEqual(entry()["state"], "hold")
        watch["final"] = {
            **self.rows[1],
            "expected_winner": "A",
            "result_url": "https://example.org/final",
            "scorecard": [
                {"team": t, "runs": r, "wickets": 5, "legal_balls": 120}
                for t, r in [("A", 150), ("B", 141)]
            ],
        }
        self.assertEqual(entry()["tournament"]["champion"], "A")
        self.assertEqual(entry()["state"], "hold")
        watch["verified_ids"] = ["1", "2"]
        self.assertEqual(entry()["state"], "ready")
        watch["verified_hashes"] = {"1": "v1", "2": "v1"}
        self.assertEqual(entry()["state"], "ready")
        watch["verified_hashes"]["1"] = "changed"
        self.assertTrue(entry()["tournament"]["revised"])
        self.assertEqual(entry()["state"], "hold")
        del watch["verified_hashes"]
        check = {k: self.rows[0][k] for k in ("date", "team", "opponent")}
        check.update(
            status="abandoned_without_play", result_url="https://example.org/result"
        )
        watch["fixture_checks"] = [check]

        def state():
            return entry()["tournament"]["fixture_checks"][0]["state"]

        self.assertEqual(state(), "conflict")
        self.assertEqual(entry()["state"], "hold")
        check["status"] = "played"
        self.assertEqual(state(), "recorded")
        check["team"] = "Other"
        self.assertEqual(state(), "missing")
        self.assertEqual(entry()["state"], "hold")
        check["status"] = "abandoned_without_play"
        self.assertEqual(state(), "unplayed")
        watch["fixture_checks"].append(dict(check))
        with self.assertRaises(ValueError):
            entry()
        del watch["fixture_checks"]
        self.db.execute("UPDATE innings SET runs=151 WHERE match_id='2' AND number=1")
        self.assertIsNone(entry()["tournament"]["champion"])
        self.assertEqual(entry()["state"], "hold")
        self.assertEqual(self.run_queue()["matches"]["2"]["state"], "conflict")
        self.db.execute("DELETE FROM matches WHERE match_id='2'")
        self.assertEqual(entry()["tournament"]["final_state"], "missing")

    def test_tournament_divisions(self):
        self.add(1)
        self.add(2)
        self.db.execute("UPDATE matches SET team1='C',team2='D' WHERE match_id='2'")
        watch = {
            "competition": "Cup",
            "season": "2025",
            "gender": "female",
            "format": "T20",
            "scheduled": 1,
            "schedule_url": "https://example.org/schedule",
        }
        self.series = [
            {"id": f, "complete": False, "watch": {**watch, f: ["A", "B"]}}
            for f in ("include", "exclude")
        ]
        q = self.run_queue()
        self.assertEqual(
            [v["fixtures"][0]["match_id"] for v in q["series"].values()], ["1", "2"]
        )
        self.series[1]["watch"].pop("exclude")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.run_queue()

    def test_partnership_keeps_separate_stands(self):
        self.add(1)
        self.db.executemany(
            "INSERT INTO partnerships VALUES('1',1,?,?,?,?,?)",
            [(1, "a", "b", 30, 22), (2, "b", "c", 60, 31), (3, "a", "b", 40, 22)],
        )
        lead = self.run_queue()["matches"]["1"]["insights"][0]
        self.assertEqual(lead["topic"], "partnership")
        self.assertEqual(lead["batters"], ["b", "c"])
        self.assertEqual(lead["runs"], 60)
        self.assertEqual(lead["legal_balls"], 31)
        self.db.execute("UPDATE partnerships SET runs=59 WHERE stand=2")
        self.assertFalse(self.run_queue()["matches"]["1"]["insights"])

    def standard_targets(self):
        self.db.execute("""
            INSERT OR IGNORE INTO chase_targets
            SELECT match_id,20,20,runs+1,NULL FROM innings WHERE number=1
        """)

    def test_partnership_history_counts_innings_once(self):
        self.add(1)
        lead = {"topic": "partnership", "innings": 1, "runs": 60}
        for i in range(20):
            mid = f"p{i:02}"
            self.db.execute(
                "INSERT INTO matches VALUES(?, '2024-12-01',2024,'2024','Cup','club','T20','female',6,'Ground','A','B','A','win','digest')",
                (mid,),
            )
            self.db.execute(
                "INSERT INTO innings VALUES(?,1,'A','B',150,5,120,0)", (mid,)
            )
            self.db.execute(
                "INSERT INTO partnerships VALUES(?,1,1,'a','b',?,36)",
                (mid, 60 if i == 0 else 59),
            )
        self.db.execute("INSERT INTO partnerships VALUES('p00',1,2,'b','c',65,37)")
        self.db.execute("INSERT INTO partnerships VALUES('p01',1,2,'b','c',60,37)")
        self.standard_targets()
        history = share_history(self.db, "1", lead)
        self.assertEqual(len(history["sample"]), 20)
        self.assertEqual(history["hits"], 2)
        for change in ("method='D/L'", "method='DLS'", "target_overs=18",
                       "scheduled=15,target_overs=15", "target_runs=149", "target_runs=NULL"):
            for mid in ("1", "p02"):
                with self.subTest(change=change, mid=mid):
                    self.db.execute(f"UPDATE chase_targets SET {change} WHERE match_id=?", (mid,))
                    self.assertIsNone(share_history(self.db, "1", lead))
                    self.db.execute("DELETE FROM chase_targets WHERE match_id=?", (mid,))
                    self.standard_targets()
        self.db.execute("UPDATE matches SET result='no result' WHERE match_id='p02'")
        self.assertIsNone(share_history(self.db, "1", lead))
        self.db.execute("UPDATE matches SET result='tie' WHERE match_id='p02'")
        self.assertIsNotNone(share_history(self.db, "1", lead))
        for fmt in ("ODI", "ODM"):
            self.db.execute("UPDATE matches SET format=?", (fmt,))
            self.assertIsNone(share_history(self.db, "1", lead))
            self.db.execute("UPDATE chase_targets SET scheduled=50,target_overs=50")
            self.assertIsNotNone(share_history(self.db, "1", lead))
            self.db.execute("UPDATE chase_targets SET scheduled=20,target_overs=20")
        self.db.execute("UPDATE matches SET format='T20'")
        self.db.execute("DELETE FROM partnerships WHERE match_id='p02'")
        self.assertIsNone(share_history(self.db, "1", lead))

    def test_bowling_workload_and_ties(self):
        self.add(1)
        lead = {"innings": 1, "legal_balls": 24, "conceded": 19}
        for i in range(24):
            mid = f"b{i:02}"
            self.db.execute(
                "INSERT INTO matches VALUES(?, '2024-12-01',2024,'2024','Cup','club','T20','female',6,'Ground','A','B','A','win','digest')",
                (mid,),
            )
            self.db.execute(
                "INSERT INTO innings VALUES(?,1,'A','B',150,5,120,0)", (mid,)
            )
            self.db.execute(
                "INSERT INTO figures VALUES(?,1,'B','A','x','Bowler',0,0,0,0,24,?,0,0,0,0)",
                (mid, 19 if i == 0 else 20),
            )
            if i == 18:
                self.assertIsNone(bowling_history(self.db, "1", lead))
        self.db.execute("UPDATE figures SET wickets=1 WHERE match_id='b23'")
        self.db.execute("UPDATE figures SET legal_balls=23 WHERE match_id='b22'")
        self.db.execute("UPDATE innings SET legal_balls=59 WHERE match_id='b21'")
        self.db.execute("UPDATE matches SET date='2025-01-01' WHERE match_id='b20'")
        self.db.execute(
            "INSERT INTO figures VALUES('b00',1,'B','A','y','Second',0,0,0,0,24,18,0,0,0,0)"
        )
        self.standard_targets()
        history = bowling_history(self.db, "1", lead)
        self.assertEqual(len(history["sample"]), 21)
        self.assertEqual(history["hits"], 2)
        self.assertEqual(len({r["id"] for r in history["sample"]}), 20)
        self.db.execute("UPDATE chase_targets SET method='DLS' WHERE match_id='b00'")
        self.assertIsNone(bowling_history(self.db, "1", lead))
        self.db.execute("UPDATE chase_targets SET method=NULL")
        self.db.execute("DELETE FROM chase_targets WHERE match_id='1'")
        self.assertIsNone(bowling_history(self.db, "1", lead))
        self.standard_targets()
        self.db.execute("UPDATE matches SET gender='male' WHERE match_id='1'")
        self.assertIsNone(bowling_history(self.db, "1", lead))

    def test_history_requires_comparable_innings(self):
        self.add(1)
        lead = {"topic": "batting_share", "innings": 1, "runs": 60, "team_runs": 150}
        for i in range(56):
            mid = f"p{i:02}"
            self.db.execute(
                "INSERT INTO matches VALUES(?, '2024-12-01',2024,'2024','Cup','club','T20','female',6,'Ground','A','B','A','win','digest')",
                (mid,),
            )
            self.db.execute(
                "INSERT INTO innings VALUES(?,1,'A','B',100,5,120,0)", (mid,)
            )
            self.db.execute(
                "INSERT INTO figures VALUES(?,1,'A','B','a','Alice',1,?,40,0,0,0,0,0,0,0)",
                (mid, 40 if i == 10 else 39),
            )
            if i == 18:
                self.assertIsNone(share_history(self.db, "1", lead))
        for field, value, mid in [
            ("date", "2025-01-01", "p55"),
            ("gender", "male", "p54"),
            ("competition", "Other", "p53"),
            ("balls_per_over", 5, "p52"),
        ]:
            self.db.execute(
                f"UPDATE matches SET {field}=? WHERE match_id=?", (value, mid)
            )
        self.db.execute("UPDATE innings SET runs=99 WHERE match_id='p51'")
        self.standard_targets()
        result = share_history(self.db, "1", lead)
        self.assertEqual(result["hits"], 1)
        self.assertEqual(len(result["sample"]), 50)
        self.assertEqual(result["sample"][0]["id"], "p50")
        self.db.execute("UPDATE matches SET format='Test'")
        self.assertIsNone(share_history(self.db, "1", lead))

    def test_recap_draft(self):
        archive = self.root / "source.zip"
        raw = b'{"info":{"dates":["2025-01-01"]}}'
        with ZipFile(archive, "w") as z:
            z.writestr("1.json", raw)
        self.add(1)
        self.db.execute(
            "UPDATE matches SET sha256=?", (hashlib.sha256(raw).hexdigest(),)
        )
        self.db.execute(
            "INSERT INTO figures VALUES('1',1,'A','B','a','Alice',1,60,40,0,0,0,0,0,0,0)"
        )
        self.db.executemany(
            "INSERT INTO progression VALUES('1',1,?,?,?,?)",
            [(1, 4, 1, 6), (2, 10, 3, 12)],
        )
        (self.root / "recap-series.json").write_text(json.dumps(self.series))
        (self.root / "recap-queue.json").write_text(json.dumps(self.run_queue()))

        def draft(ranks, archives=None, kind="matches", key="1"):
            return compose(
                self.db,
                self.root,
                {"kind": kind, "id": key, "ranks": ranks},
                date(2025, 2, 20),
                [archive] if archives is None else archives,
            )

        self.assertIn("40.0%", draft([2])["posts"][0])
        thread = draft([1, 2])
        self.assertEqual(len(thread["slides"]), 2)
        self.assertTrue(thread["posts"][1].endswith("2/2"))
        self.assertIn("2025-01-01", thread["instagram"])
        self.assertIn("1", thread["evidence"]["sources"])
        for ranks in ([], [1, 1], [0], [3]):
            with self.assertRaises(ValueError):
                draft(ranks)
        with self.assertRaisesRegex(ValueError, "ready"):
            draft([1], kind="series", key="cup")
        with self.assertRaisesRegex(ValueError, "Missing matching"):
            draft([1], [])
        self.db.execute("UPDATE innings SET runs=130 WHERE number=1")
        with self.assertRaisesRegex(ValueError, "changed"):
            draft([1])

    def test_ranked_leads_and_series(self):
        self.rows.append({**self.rows[0], "date": "2025-01-03"})
        for i in (1, 2, 3):
            self.add(i)
            self.db.executemany(
                "INSERT INTO progression VALUES(?,1,?,?,?,?)",
                [(str(i), 1, 4, 1, 6), (str(i), 2, 10, 3 if i < 3 else 2, 12)],
            )
        self.db.executescript("""
        INSERT INTO figures VALUES('1',1,'A','B','a','Alice',1,60,40,0,0,0,0,0,0,0);
        INSERT INTO figures VALUES('1',1,'B','A','b','Bea',0,0,0,0,24,16,0,0,0,0);
        INSERT INTO figures VALUES('1',1,'B','A','c','Cat',0,0,0,0,96,128,3,0,0,0);
        """)
        q = self.run_queue()
        leads = q["matches"]["1"]["insights"]
        self.assertEqual(
            [x["topic"] for x in leads],
            ["wicket_cluster", "wicketless_control", "batting_share"],
        )
        self.assertEqual(leads[1]["other_conceded"], 128)
        self.assertEqual(leads[1]["other_balls"], 96)
        self.assertIn("40.0%", leads[2]["summary"])
        trend = q["series"]["cup"]["insights"][0]
        self.assertEqual(trend["matches"], ["1", "2"])
        self.assertEqual(trend["eligible_matches"], ["1", "2", "3"])
        self.db.execute(
            "UPDATE progression SET legal=11 WHERE match_id='1' AND over_number=2"
        )
        self.db.execute("UPDATE figures SET conceded=17 WHERE player_id='b'")
        revised = self.run_queue(q)
        self.assertEqual(
            [x["topic"] for x in revised["matches"]["1"]["insights"]], ["batting_share"]
        )
        self.assertEqual(revised["series"]["cup"]["insights"], [])
        self.assertEqual(revised["changed_series"], ["cup"])
        self.series[0]["complete"] = False
        self.assertEqual(self.run_queue()["series"]["cup"]["insights"], [])

    def test_delayed_final_first(self):
        q = self.run_queue()
        self.assertEqual(q["series"]["cup"]["fixtures"][0]["state"], "pending")
        self.add(2)
        q = self.run_queue(q)
        self.assertEqual(q["series"]["cup"]["state"], "hold")
        self.assertEqual(q["matches"]["2"]["state"], "ready")
        self.add(1)
        q = self.run_queue(q)
        self.assertEqual(q["series"]["cup"]["state"], "ready")
        self.assertEqual(q["changed_matches"], ["1"])
        repeat = self.run_queue(q)
        self.assertEqual(repeat["changed_matches"], [])
        self.assertEqual(repeat["changed_series"], [])
        self.db.execute("UPDATE matches SET sha256='v2' WHERE match_id='2'")
        self.db.execute("UPDATE innings SET runs=142 WHERE match_id='2' AND number=2")
        q = self.run_queue(repeat)
        self.assertEqual(q["changed_matches"], ["2"])
        self.assertEqual(q["changed_series"], ["cup"])
        self.assertEqual(q["matches"]["2"]["innings"][1]["runs"], 142)

    def test_completion_and_conflict(self):
        self.add(1)
        self.rows[1]["status"] = "postponed"
        self.assertEqual(self.run_queue()["series"]["cup"]["state"], "hold")
        self.rows[1]["status"] = "cancelled"
        self.assertEqual(self.run_queue()["series"]["cup"]["state"], "ready")
        self.series[0]["complete"] = False
        self.assertEqual(self.run_queue()["series"]["cup"]["state"], "hold")
        self.series[0]["complete"] = True
        self.rows[0].update(expected_winner="B", result_url="https://example.org/game")
        q = self.run_queue()
        self.assertEqual(q["matches"]["1"]["state"], "conflict")
        self.assertEqual(q["series"]["cup"]["state"], "hold")

    def test_persistent_changes(self):
        config = self.root / "recap-series.json"
        config.write_text("[]")
        self.add(1)
        self.db.commit()
        self.assertEqual(refresh(self.root)["changed_matches"], 0)
        self.add(2)
        self.db.commit()
        self.assertEqual(refresh(self.root)["changed_matches"], 1)
        self.assertEqual(refresh(self.root)["changed_matches"], 0)
        path = self.root / "recap-queue.json"
        prior = path.read_bytes()
        self.assertEqual(list(json.loads(prior)["matches"]), ["2"])
        config.write_text("invalid")
        with self.assertRaises(ValueError):
            refresh(self.root)
        self.assertEqual(path.read_bytes(), prior)

    def test_no_data_and_ambiguous(self):
        self.add(1)
        self.db.execute("DELETE FROM innings")
        self.assertEqual(self.run_queue()["matches"]["1"]["state"], "hold")
        self.add(3)
        self.db.execute("UPDATE matches SET date='2025-01-01'")
        self.assertEqual(self.run_queue()["matches"]["1"]["state"], "ambiguous")
