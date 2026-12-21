import sqlite3
import unittest
from pathlib import Path
from threading import Thread
from urllib.request import urlopen

from cricsheet_lakehouse import api, catalog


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
