import hashlib
import json
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import urlopen
from zipfile import ZipFile

from cricsheet_lakehouse import api, bowling_spells, catalog


class Explorer(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.executescript(catalog.SCHEMA)
        for mid, year, runs, opponent in [
            ("a", 2023, 20, "B"),
            ("b", 2024, 30, "B"),
            ("c", 2024, 10, "C"),
        ]:
            self.db.execute(
                "INSERT INTO matches(match_id, date, year, level,format,gender,balls_per_over,team1,team2,winner,result) VALUES (?,?,?,'international','ODI','female',6,'A',?,'A','win')",
                (mid, str(year) + "-01-01", year, opponent),
            )
            self.db.execute(
                "INSERT INTO figures VALUES (?,1,'A',?,'p','Test Player',1,?,10,0,0,0,0,0,0,0)",
                (mid, opponent, runs),
            )

    def rows(self, route, **filters):
        return api.query(self.db, "/v1/" + route, filters)

    def test_trends_and_form(self):
        trend = self.rows("trends", player_id="p")
        self.assertEqual(
            [(r["year"], r["runs"]) for r in trend], [(2024, 40), (2023, 20)]
        )
        self.assertEqual(self.rows("form", player_id="p", limit=1)[0]["match_id"], "c")
        self.assertEqual(self.rows("players", q="pLaYeR")[0]["runs"], 60)
        self.assertEqual(self.rows("players", q="%"), [])
        self.assertEqual(self.rows("scopes")[0]["matches"], 3)

    def test_bowling_spells_verify_archive_and_innings(self):
        ball = {"bowler": "Ace", "batter": "Striker", "non_striker": "Partner",
                "runs": {"batter": 1, "total": 1}}
        raw = json.dumps({
            "info": {"teams": ["A", "B"], "match_type": "ODI", "overs": 50,
                     "balls_per_over": 6, "outcome": {"method": "D/L"}},
            "innings": [{"team": "A", "overs": [{"over": 0, "deliveries": [ball] * 6}]}],
        }).encode()
        self.db.execute("UPDATE matches SET sha256=? WHERE match_id='a'", (hashlib.sha256(raw).hexdigest(),))
        self.db.execute("INSERT INTO innings VALUES ('a',1,'A','B',6,0,6,0)")
        with TemporaryDirectory() as folder:
            landing = Path(folder)
            run = landing / "fixture"
            run.mkdir()

            def spells(**filters):
                return api.query(self.db, "/v1/bowling-spells", {"match_id": "a", **filters}, landing=landing)

            with self.assertRaises(bowling_spells.SpellSourceUnavailable):
                spells()
            with ZipFile(run / "source.zip", "w") as archive:
                archive.writestr("a.json", raw + b" ")
            with self.assertRaises(bowling_spells.SpellSourceUnavailable):
                spells()
            with ZipFile(run / "source.zip", "w") as archive:
                archive.writestr("a.json", raw)
            innings, = spells()
            self.assertTrue(innings["shortened"])
            self.assertEqual(innings["comparisons"], [])
            self.assertEqual(innings["spells"][0]["charged_runs"], 6)
            self.assertEqual(spells(offset=1), [])
            self.assertEqual(spells(match_id="missing"), [])
            with self.assertRaises(ValueError):
                spells(landing="other")
            self.db.execute("UPDATE innings SET runs=7")
            with self.assertRaises(bowling_spells.SpellSourceUnavailable):
                spells()

    def test_knockout_editions_and_subject_filters(self):
        scope = dict(format="ODI", level="international", gender="female", balls_per_over=6)
        self.db.execute("UPDATE matches SET competition='Cup',season='2023/24'")
        self.db.executemany(
            "INSERT INTO match_context(match_id,canonical_format,stage) VALUES (?,'ODI',?)",
            [("a", None), ("b", "Final"), ("c", "3rd Place Play-Off")],
        )
        player, = self.rows("knockout", **scope, player_id="p")
        self.assertEqual(player["knockout"]["runs"], 30)
        self.assertEqual(player["group"]["runs"], 20)
        self.assertEqual(player["excluded_stage_counts"]["placement"], 1)
        self.assertFalse(player["eligible"])
        self.assertEqual(player["knockout_minus_group"], {})
        team, = self.rows("knockout", **scope, team="A", opponent="B", year=2023)
        self.assertEqual(team["group"]["wins"], 1)
        self.assertEqual(team["group"]["win_rate_ci95"], [0.2065, 1])
        self.assertIsNone(team["knockout"]["win_rate_ci95"])
        self.assertEqual(team["knockout"]["matches"], 0)
        self.assertIsNone(team["knockout_minus_group_win_rate"])
        versus_c, = self.rows("knockout", **scope, team="A", opponent="C")
        self.assertEqual(versus_c["knockout"]["matches"], 0)
        self.assertEqual(versus_c["group"]["matches"], 0)
        self.db.execute("UPDATE matches SET level='club' WHERE match_id='b'")
        team, = self.rows("knockout", **scope, team="A")
        self.assertEqual(team["group"]["matches"], 0)
        self.assertEqual(self.rows("knockout", **scope, team="A", offset=1), [])
        for invalid in ({}, dict(team="A", player_id="p"), dict(player_id="p", opponent="B"),
                        dict(team="A", opponent="A"), dict(team="A", unknown=1)):
            with self.assertRaises(ValueError):
                self.rows("knockout", **scope, **invalid)

    def test_toss_scope_thresholds_and_pagination(self):
        scope = dict(format="T20", level="international", gender="female",
                     balls_per_over=6, year=2024, competition="Cup")
        for i in range(25):
            mid = f"toss-{i}"
            self.db.execute(
                "INSERT INTO matches(match_id,year,competition,level,format,gender,balls_per_over,winner,result) "
                "VALUES (?,?,'Cup',?,?,'female',6,?,'win')",
                (mid, 2023 if i == 20 else 2024, "club" if i == 21 else "international",
                 "IT20" if i == 22 else "T20", "A" if i < 15 else "B"),
            )
            self.db.execute("INSERT INTO match_context VALUES (?,?, 'City','A','bat',?,NULL,'IT20')",
                            (mid, "North" if i < 15 else "South", int(i == 23)))
            self.db.execute("INSERT INTO innings VALUES (?,1,'A','B',150,5,120,0)", (mid,))
            self.db.execute("INSERT INTO chase_targets VALUES (?,20,?,151,NULL)",
                            (mid, 15 if i == 24 else 20))
        total, north = self.rows("toss", **scope)
        self.assertIsNone(total["venue"])
        self.assertEqual((total["matches"], total["toss_win_rate"]), (20, 0.75))
        self.assertEqual((north["venue"], north["toss_win_vs_scope"]), ("North", 0.25))
        self.assertIsNone(north["chose_field_win_rate"])
        self.assertIsNone(north["chose_field_win_rate_ci95"])
        self.assertEqual(north["chose_bat_win_rate_ci95"], [0.7961, 1])
        self.assertEqual(north["chase_win_rate_ci95"], [0, 0.2039])
        self.assertEqual(self.rows("toss", **scope, minimum=20), [total])
        south, = self.rows("toss", **scope, minimum=5, offset=2, limit=1)
        self.assertEqual((south["venue"], south["chase_win_rate"]), ("South", 1.0))
        self.assertEqual(self.rows("toss", **(scope | {"year": 2023})), [])
        for invalid in (dict(minimum=0), dict(format="Test"), dict(balls_per_over=5), dict(team="A")):
            with self.assertRaises(ValueError):
                self.rows("toss", **(scope | invalid))

    def test_form_cycles(self):
        scope = dict(player_id="p", format="ODI", gender="female",
                     level="international", balls_per_over=6, window=5)
        for i in range(12):
            mid = f"form-{i}"
            day = f"2024-03-{i+1:02d}"
            self.db.execute(
                "INSERT INTO matches(match_id,date,gender,format,level,balls_per_over) "
                "VALUES (?,?,'female','ODI',?,6)",
                (mid, day, "club" if i == 0 else "international"),
            )
            for pid, runs in (("p", 40), ("peer", 20)):
                self.db.execute(
                    "INSERT INTO figures(match_id,number,player_id,batted,runs,balls,outs,"
                    "legal_balls,conceded,wickets) VALUES (?,1,?,1,?,20,1,12,?,1)",
                    (mid, pid, runs, runs),
                )
        self.db.execute("INSERT INTO match_dates SELECT match_id,date FROM matches")
        self.db.execute("UPDATE match_dates SET end_date='2024-03-14' WHERE match_id='form-11'")
        self.db.execute("INSERT INTO match_context(match_id,canonical_format) "
                        "SELECT match_id,format FROM matches WHERE match_id LIKE 'form-%'")
        rows = self.rows("form-cycles", **scope, as_of="2024-03-14", limit=2)
        self.assertEqual([r["end_date"] for r in rows], ["2024-03-11", "2024-03-10"])
        self.assertEqual(rows[0]["prior_peer_baseline"]["innings"], 5)
        self.assertEqual(rows[0]["prior_self_innings"], 5)
        self.assertEqual(rows[1]["prior_self_innings"], 4)
        self.assertEqual(rows[0]["delta_vs_prior_peers"], 20)
        self.assertEqual(self.rows("form-cycles", **scope, as_of="2024-03-11"), [])
        bowling = self.rows("form-cycles", **scope, role="bowling", offset=1, limit=1)
        self.assertEqual(bowling[0]["delta_vs_prior_peers"], 10)
        for invalid in (dict(window=0), dict(as_of="yesterday"), dict(year=2024), dict(player_id="")):
            with self.assertRaises(ValueError):
                self.rows("form-cycles", **(scope | invalid))

    def test_acceleration(self):
        self.db.executemany(
            "INSERT INTO acceleration VALUES (?,1,'p',?,?,?,?)",
            [
                ("a", 1, 5, 5, 5),
                ("b", 1, 3, 5, 31),
                ("b", 6, 5, 5, 31),
                ("b", 11, 12, 10, 31),
                ("b", 21, 10, 10, 31),
                ("b", 31, 4, 1, 31),
            ],
        )
        rows = self.rows("acceleration", player_id="p")
        self.assertEqual((rows[0]["innings"], rows[0]["strike_rate"]), (2, 80))
        longer = self.rows("acceleration", player_id="p", minimum=31)
        self.assertEqual([r["strike_rate"] for r in longer], [60, 100, 120, 100, 400])
        with self.assertRaises(ValueError):
            self.rows("acceleration", player_id="p", minimum=0)

    def test_tempo(self):
        self.db.executemany(
            "INSERT INTO phases VALUES (?,?,?,?,?,?,0,0,0)",
            [
                ("a", 1, 1, "p", 12, 10),
                ("a", 1, 1, "q", 6, 6),
                ("a", 2, 1, "z", 100, 10),
                ("a", 1, 2, "x", 99, 12),
                ("b", 1, 1, "p", 6, 2),
                ("b", 1, 1, "q", 12, 6),
                ("b", 1, 1, "r", 12, 6),
                ("c", 1, 1, "p", 9, 4),
                ("c", 1, 2, "p", 4, 1),
            ],
        )
        first, second = self.rows("tempo", player_id="p")
        self.assertEqual(
            (first["balls"], first["total_balls"], first["innings"]), (12, 16, 2)
        )
        self.assertEqual(
            (first["player_sr"], first["peer_sr"], first["difference"]),
            (150, 116.67, 33.33),
        )
        self.assertIsNone(second["difference"])
        strict = self.rows("tempo", player_id="p", min_peer_balls=12, year=2024)[0]
        self.assertEqual((strict["balls"], strict["difference"]), (2, 100))
        with self.assertRaises(ValueError):
            self.rows("tempo", player_id="p", min_peer_balls=0)

    def test_recovery(self):
        params = {
            "level": "international",
            "gender": "female",
            "format": "ODI",
            "balls_per_over": 6,
        }
        for i in range(6):
            mid = "sample" + str(i)
            self.db.execute(
                """INSERT INTO matches(match_id,year,level,gender,format,balls_per_over)
                VALUES (?,?,'international','female','ODI',6)""",
                (mid, 2023 if i == 5 else 2024),
            )
            self.db.execute(
                "INSERT INTO innings VALUES (?,1,?,'Z',30,2,24,0)",
                (mid, "A" if not i else "B"),
            )
            self.db.executemany(
                "INSERT INTO progression VALUES (?,1,?,?,?,?)",
                [
                    (mid, 1, 5, int(i > 0), 6),
                    (mid, 2, 10, 1, 12),
                    (mid, 3, 15, 1, 18),
                    (mid, 4, 20 + i * 2, 1 if i else 2, 23 if i == 4 else 24),
                ],
            )
        (row,) = self.rows("recovery", team="A", **params)
        self.assertEqual(
            (row["runs"], row["baseline"], row["another"], row["risk"]), (10, 14, 1, 0)
        )
        (event,) = self.rows("recovery", team="A", view="evidence", **params)
        self.assertEqual((event["controls"], event["over_number"]), (3, 2))
        self.assertEqual(
            self.rows("recovery", team="A", minimum=5, **params)[0]["used"], 0
        )
        with self.assertRaises(ValueError):
            self.rows("recovery", minimum=1, **params)

    def test_recovery_all_out(self):
        from cricsheet_lakehouse.recovery import windows

        points = [
            {"over_number": 1, "legal": 6, "score": 3, "fallen": 1},
            {"over_number": 2, "legal": 12, "score": 6, "fallen": 8},
            {"over_number": 3, "legal": 16, "score": 8, "fallen": 10},
        ]
        self.assertEqual(
            [(lost, runs, again) for _, lost, runs, again in windows(points, 20)],
            [(1, 5, 1), (7, 2, 1)],
        )
        self.assertEqual(list(windows(points[:2], 20)), [])

    def test_team_pair(self):
        rows = self.rows("teams", team="B", opponent="A")
        self.assertEqual({r["team"]: r["wins"] for r in rows}, {"A": 2, "B": 0})
        self.assertEqual(len(self.rows("matches", team="A", opponent="B")), 2)
        self.assertEqual(self.rows("figures", match_id="a")[0]["runs"], 20)
        for route, params in [
            ("teams", {"opponent": "A"}),
            ("teams", {"team": "A", "opponent": "A"}),
            ("figures", {}),
            ("form", {}),
            ("trends", {}),
        ]:
            with self.assertRaises(ValueError):
                self.rows(route, **params)

    def test_home(self):
        with api.server(Path("unused"), 0) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with urlopen(
                    f"http://127.0.0.1:{server.server_port}/", timeout=5
                ) as page:
                    self.assertIn("Cricket Explorer", page.read().decode())
                    self.assertIn(
                        "connect-src 'self'", page.headers["Content-Security-Policy"]
                    )
            finally:
                server.shutdown()
                worker.join()
