import hashlib
import json
import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import urlopen
from zipfile import ZipFile

from cricsheet_lakehouse import api, catalog
from cricsheet_lakehouse.incremental import publish


class Catalog(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "catalog.sqlite"
        self.base = {"ball_phase": str(self.root / "phase")}
        (self.root / "manifest.json").write_text(
            json.dumps({"landing": str(self.root)})
        )
        self.input(0, 4)

    def input(self, version, runs, dates=None):
        run = self.root / str(version) if version else self.root
        run.mkdir(exist_ok=True)
        if version:
            (run / "manifest.json").write_text(json.dumps({"source": str(run)}))
        info = {
            "teams": ["A", "B"],
            "dates": dates or ["2024-01-01"],
            "team_type": "international",
            "match_type": "ODI",
            "season": "2024",
            "gender": "female",
            "venue": "Test",
            "players": {"A": ["x", "y"], "B": ["z"]},
            "player_of_match": ["x", "z"],
            "registry": {"people": {"x": "1", "y": "2", "z": "3"}},
            "balls_per_over": 6,
            "outcome": {"winner": "A"},
        }
        ball = {
            "batter": "x",
            "non_striker": "y",
            "bowler": "z",
            "runs": {"total": runs, "batter": runs},
        }
        inn = {"team": "A", "overs": [{"deliveries": [ball]}]}
        raw = json.dumps(
            {"info": info, "innings": [inn, dict(inn, super_over=True)]}
        ).encode()
        with ZipFile(run / "source.zip", "w") as z:
            z.writestr("1.json", raw)
        state = {
            "version": version,
            "base": self.base,
            "matches": {"1": {"sha256": hashlib.sha256(raw).hexdigest()}},
            "batches": [
                {"ids": ["1"], "path": str(self.root / str(i))}
                for i in range(1, version + 1)
            ],
        }
        publish(self.root, state)

    def test_schema9_date_backfill_and_revision(self):
        catalog.refresh(self.root, self.db)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("DROP TABLE match_dates")
            db.execute("PRAGMA user_version=8")
        self.assertEqual(catalog.refresh(self.root, self.db), 1)
        self.assertEqual(catalog.refresh(self.root, self.db), 0)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT * FROM match_dates").fetchall(), [("1", "2024-01-01")])
        self.input(1, 4, ["2024-01-01", "2024-01-03"])
        catalog.refresh(self.root, self.db)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT * FROM match_dates").fetchall(), [("1", "2024-01-03")])

    def test_conflicting_player_isolated_and_correctable(self):
        from cricsheet_lakehouse.daily import figure_appearances
        catalog.refresh(self.root, self.db)
        with ZipFile(self.root / "source.zip") as archive:
            doc = json.loads(archive.read("1.json"))
        with closing(sqlite3.connect(self.db)) as db:
            doc["info"]["players"]["B"].append("x")
            catalog.save_lineups(db, "1", doc)
            self.assertEqual(db.execute("SELECT * FROM lineup_conflicts").fetchall(), [("1", "1")])
            self.assertEqual(db.execute("SELECT count(*) FROM lineups").fetchone(), (2,))
            self.assertFalse(db.execute("SELECT * FROM boundaries").fetchall())
            scope = (*db.execute("SELECT competition,gender,level,format,balls_per_over FROM matches").fetchone(), "2025-01-01")
            db.execute("UPDATE matches SET competition='Cup'")
            rows = db.execute(figure_appearances(db), ("Cup", *scope[1:])).fetchall()
            self.assertTrue(rows)
            self.assertNotIn("1", {row[0] for row in rows})
            doc["info"]["players"]["B"].remove("x")
            catalog.save_boundaries(db, "1", doc)
            catalog.save_lineups(db, "1", doc)
            self.assertFalse(db.execute("SELECT * FROM lineup_conflicts").fetchall())
            self.assertEqual(db.execute("SELECT count(*) FROM lineups").fetchone(), (3,))
            self.assertEqual(db.execute("SELECT fours FROM boundaries").fetchone(), (1,))

    def test_lineup_upgrade(self):
        catalog.refresh(self.root, self.db)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("DROP TABLE lineups")
            db.execute("PRAGMA user_version=6")
        self.assertEqual(catalog.refresh(self.root, self.db), 1)
        self.assertEqual(catalog.refresh(self.root, self.db), 0)
        with closing(sqlite3.connect(self.db)) as db:
            query = "SELECT player, award FROM lineups ORDER BY player"
            self.assertEqual(db.execute(query).fetchall(), [("x", 1), ("y", 0), ("z", 1)])
            with ZipFile(self.root / "source.zip") as archive:
                doc = json.loads(archive.read("1.json"))
            del doc["info"]["player_of_match"]
            doc["info"]["players"]["A"].append("x")
            catalog.save_lineups(db, "1", doc)
            self.assertEqual(db.execute(query).fetchall(), [("x", None), ("y", None), ("z", None)])
            del doc["info"]["players"]
            catalog.save_lineups(db, "1", doc)
            self.assertFalse(db.execute(query).fetchall())

    def test_boundary_upgrade_and_correction(self):
        catalog.refresh(self.root, self.db)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("DROP TABLE boundaries")
            db.execute("PRAGMA user_version=5")
        self.assertEqual(catalog.refresh(self.root, self.db), 1)
        self.assertEqual(catalog.refresh(self.root, self.db), 0)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (9,))
            self.assertEqual(db.execute("SELECT * FROM boundaries").fetchall(), [("1", "1", 1, 0)])
        self.input(1, 6)
        catalog.refresh(self.root, self.db)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT * FROM boundaries").fetchall(), [("1", "1", 0, 1)])
            with ZipFile(self.root / "source.zip") as archive:
                doc = json.loads(archive.read("1.json"))
            balls = doc["innings"][0]["overs"][0]["deliveries"]
            balls[0]["runs"]["non_boundary"] = True
            balls.append({"batter": "x", "runs": {"total": 6, "batter": 0}})
            balls.append({"batter": "x", "runs": {"total": 7, "batter": 6}})
            catalog.save_boundaries(db, "1", doc)
            self.assertEqual(db.execute("SELECT * FROM boundaries").fetchall(), [("1", "1", 0, 1)])

    def test_schema8_context_and_team_phases_upgrade(self):
        from cricsheet_lakehouse.eligibility import canonical_format, canonical_venue

        self.assertEqual(
            canonical_venue("M Chinnaswamy Stadium, Bangalore"),
            "M Chinnaswamy Stadium, Bengaluru",
        )
        self.assertNotEqual(
            canonical_venue("The County Ground, Hove"),
            canonical_venue("The County Ground, Taunton"),
        )
        self.assertEqual(canonical_format("T20", "international"), "IT20")
        self.assertEqual(canonical_format("T20", "club"), "T20")

        # Upgrade an existing schema 7 database in place.
        catalog.refresh(self.root, self.db)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("DROP TABLE match_context")
            db.execute("DROP TABLE team_phases")
            db.execute("PRAGMA user_version=7")
        self.assertEqual(catalog.refresh(self.root, self.db), 1)
        self.assertEqual(catalog.refresh(self.root, self.db), 0)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (9,))
            ctx = db.execute("SELECT venue_key, canonical_format FROM match_context WHERE match_id='1'").fetchone()
            self.assertEqual(ctx, ("Test", "ODI"))

        # Verify toss, stage, canonical venue/format, and all 4 T20 sub-phases.
        overs = []
        for idx in range(20):
            if idx == 6:
                # Over 7 (post_powerplay): 1 dot, 1 non-boundary 4, 1 six, 1 bowled, 1 retired hurt, 1 wide, 1 single
                deliveries = [
                    {"batter": "x", "non_striker": "y", "bowler": "z", "runs": {"batter": 0, "total": 0}},
                    {"batter": "x", "non_striker": "y", "bowler": "z", "runs": {"batter": 4, "total": 4, "non_boundary": True}},
                    {"batter": "x", "non_striker": "y", "bowler": "z", "runs": {"batter": 6, "total": 6}},
                    {"batter": "x", "non_striker": "y", "bowler": "z", "runs": {"batter": 0, "total": 0},
                     "wickets": [{"player_out": "x", "kind": "bowled"}]},
                    {"batter": "y", "non_striker": "w", "bowler": "z", "runs": {"batter": 0, "total": 0},
                     "wickets": [{"player_out": "y", "kind": "retired hurt"}]},
                    {"batter": "w", "non_striker": "u", "bowler": "z", "extras": {"wides": 1}, "runs": {"batter": 0, "total": 1}},
                    {"batter": "w", "non_striker": "u", "bowler": "z", "runs": {"batter": 1, "total": 1}},
                ]
            else:
                deliveries = [
                    {"batter": "x", "non_striker": "y", "bowler": "z", "runs": {"batter": 4 if b == 0 else 1, "total": 4 if b == 0 else 1}}
                    for b in range(6)
                ]
            overs.append({"over": idx, "deliveries": deliveries})
        doc = {
            "info": {
                "teams": ["Alpha", "Beta"],
                "dates": ["2025-05-01"],
                "team_type": "international",
                "match_type": "T20",
                "season": "2025",
                "gender": "male",
                "city": "Bangalore",
                "venue": "M Chinnaswamy Stadium, Bangalore",
                "event": {"name": "Tri Series", "stage": "Final"},
                "toss": {"winner": "Alpha", "decision": "bat"},
                "balls_per_over": 6,
                "outcome": {"winner": "Alpha"},
                "players": {"Alpha": ["x", "y", "w", "u"], "Beta": ["z"]},
                "registry": {"people": {"x": "1", "y": "2", "w": "4", "u": "5", "z": "3"}},
            },
            "innings": [
                {"team": "Alpha", "overs": overs},
                {"team": "Alpha", "overs": overs[:1], "super_over": True},
            ],
        }
        raw = json.dumps(doc).encode()
        with closing(sqlite3.connect(self.db)) as db:
            catalog.insert(db, "99", raw, hashlib.sha256(raw).hexdigest())
            ctx = db.execute(
                "SELECT venue_key, city, toss_winner, toss_decision, toss_uncontested, stage, canonical_format "
                "FROM match_context WHERE match_id='99'"
            ).fetchone()
            self.assertEqual(
                ctx,
                ("M Chinnaswamy Stadium, Bengaluru", "Bangalore", "Alpha", "bat", 0, "Final", "IT20"),
            )
            phases = {
                r[0]: r[1:]
                for r in db.execute(
                    "SELECT phase, start_over, end_over, start_score, start_wickets, "
                    "runs, wickets, legal_balls, dots, fours, sixes, complete "
                    "FROM team_phases WHERE match_id='99' AND number=1"
                )
            }
            self.assertEqual(set(phases), {"powerplay", "post_powerplay", "middle_late", "death"})
            # Overs 1-6: 6 overs * 9 runs = 54, 0 wickets, 36 legal, 0 dots, 6 fours, 0 sixes, complete=1
            self.assertEqual(phases["powerplay"], (1, 6, 0, 0, 54, 0, 36, 0, 6, 0, 1))
            # Overs 7-9: starts at 54/0; over 7 has 12 runs, 1 real wicket (retired hurt ignored), 3 dots, 0 genuine fours, 1 six;
            # overs 8 & 9 have 9 runs each, 2 fours -> total 30 runs, 1 wicket, 18 legal, 3 dots, 2 fours, 1 six, complete=1
            self.assertEqual(phases["post_powerplay"], (7, 9, 54, 0, 30, 1, 18, 3, 2, 1, 1))
            self.assertEqual(phases["middle_late"][:4], (10, 15, 84, 1))
            self.assertEqual(phases["death"][:4], (16, 20, 138, 1))

    def test_replace(self):
        self.assertEqual(catalog.refresh(self.root, self.db), 1)
        self.assertEqual(catalog.refresh(self.root, self.db), 0)
        self.input(1, 6)
        catalog.refresh(self.root, self.db)
        self.input(2, 1)
        with ZipFile(self.root / "2/source.zip", "w") as z:
            z.writestr("1.json", "bad")
        with self.assertRaises(ValueError):
            catalog.refresh(self.root, self.db)
        data = api.fetch(self.db, "/v1/players", {"player_id": "1"})
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["rows"][0]["runs"], 6)

        rows = api.fetch(self.db, "/v1/matchups", {"batter_id": "1"})["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            (rows[0]["bowler"], rows[0]["balls"], rows[0]["runs"]), ("z", 1, 6)
        )
        points = api.fetch(self.db, "/v1/progression", {"match_id": "1"})["rows"]
        self.assertEqual([(r["over_number"], r["score"]) for r in points], [(1, 6)])

    def test_duel_extras_and_penalties(self):
        with ZipFile(self.root / "source.zip") as archive:
            doc = json.loads(archive.read("1.json"))
        inn = doc["innings"][0]
        inn["penalty_runs"] = {"pre": 5, "post": 5}
        balls = inn["overs"][0]["deliveries"]
        balls.extend(
            [
                dict(
                    balls[0],
                    extras={"wides": 1},
                    runs={"total": 1, "batter": 0},
                    wickets=[{"kind": "run out", "player_out": "y"}],
                ),
                dict(balls[0], extras={"noballs": 1}, runs={"total": 3, "batter": 2}),
                dict(
                    balls[0],
                    runs={"total": 0, "batter": 0},
                    wickets=[{"kind": "bowled", "player_out": "x"}],
                ),
            ]
        )
        raw = json.dumps(doc).encode()
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            db.executescript(catalog.SCHEMA)
            catalog.insert(db, "1", raw, hashlib.sha256(raw).hexdigest())
            (row,) = api.query(db, "/v1/matchups", {"batter_id": "1"})
            self.assertEqual((row["runs"], row["balls"], row["dismissals"]), (6, 3, 1))
            (band,) = api.query(db, "/v1/acceleration", {"player_id": "1"})
            self.assertEqual(
                (band["runs"], band["balls"], band["strike_rate"]), (6, 3, 200)
            )
            self.assertEqual(
                api.query(db, "/v1/acceleration", {"player_id": "1", "minimum": 31}), []
            )
            (point,) = api.query(db, "/v1/progression", {"match_id": "1"})
            self.assertEqual(
                (point["score"], point["fallen"], point["legal"]), (13, 2, 2)
            )
            self.assertEqual(api.query(db, "/v1/innings", {})[0]["runs"], 18)

            (stand,) = api.query(db, "/v1/partnerships", {"match_id": "1"})
            self.assertEqual((stand["runs"], stand["legal_balls"]), (8, 2))
            for route in ("/v1/phases", "/v1/venues"):
                (row,) = api.query(db, route, {"player_id": "3"})
                self.assertEqual(
                    (row["wickets"], row["conceded"], row["economy"]), (1, 8, 24)
                )
            for fmt, bounds in [("T20", [5, 6, 14, 15]), ("ODI", [9, 10, 39, 40])]:
                doc["info"]["match_type"] = fmt
                inn["overs"] = [{"over": n, "deliveries": [balls[0]]} for n in bounds]
                raw = json.dumps(doc).encode()
                catalog.insert(db, fmt, raw, hashlib.sha256(raw).hexdigest())
                rows = api.query(db, "/v1/phases", {"player_id": "1", "match_id": fmt})
                self.assertEqual(
                    [(x["phase"], x["runs"]) for x in rows], [(1, 4), (2, 8), (3, 4)]
                )

    def test_http(self):
        catalog.refresh(self.root, self.db)
        with api.server(self.db, 0) as http:
            worker = Thread(target=http.serve_forever, daemon=True)
            worker.start()
            try:
                base = f"http://127.0.0.1:{http.server_port}/v1/"
                for route in (
                    "players?sort=wickets",
                    "matches?gender=female",
                    "innings",
                    "competitions",
                ):
                    with urlopen(base + route, timeout=5) as response:
                        self.assertTrue(json.load(response)["rows"])
                for route, status in [
                    ("bad", 404),
                    ("players?sort=x", 400),
                    ("matches?limit=501", 400),
                    ("matches?x=1", 400),
                    ("players?year=1&year=2", 400),
                ]:
                    with self.assertRaises(HTTPError) as error:
                        urlopen(base + route, timeout=5)
                    self.assertEqual(error.exception.code, status)
            finally:
                http.shutdown()
                worker.join()

    def test_batter_pressure(self):
        def ball(runs, extras, who=None, kind="run out"):
            return {
                "batter": "A",
                "runs": {"batter": runs, "total": runs + sum(extras.values())},
                "extras": extras,
                "wickets": [{"player_out": who, "kind": kind}] if who else [],
            }

        chase = {
            "penalty_runs": {"pre": 1},
            "overs": [
                {
                    "over": 0,
                    "deliveries": [
                        ball(0, {"wides": 1}, "B"),
                        ball(1, {"noballs": 1}),
                        ball(0, {}, "A", "retired hurt"),
                        ball(0, {"wides": 1}, "A", "stumped"),
                    ],
                }
            ],
        }
        self.assertEqual(
            catalog.pressure_rows(chase, 13, 1),
            {("A", 12): [0, 0, 0], ("A", 10): [1, 1, 1], ("A", 8): [0, 1, 0]},
        )
        chase["overs"].append({"over": 1, "deliveries": []})
        self.assertEqual(catalog.pressure_rows(chase, 13, 1), {})

    def test_pressure(self):
        catalog.refresh(self.root, self.db)
        with closing(sqlite3.connect(self.db)) as db:
            db.row_factory = sqlite3.Row
            db.execute("UPDATE matches SET format='T20',winner='B'")
            db.execute("UPDATE innings SET runs=159")
            db.execute("INSERT INTO innings VALUES ('1',2,'B','A',160,5,118,0)")
            db.execute("INSERT INTO progression VALUES ('1',2,15,100,4,90)")
            db.execute(
                "UPDATE chase_targets SET scheduled=20,target_overs=20,target_runs=160"
            )

            def result():
                (row,) = api.query(
                    db, "/v1/pressure", {"format": "T20", "remaining": 5}
                )
                return row

            row = result()
            self.assertEqual(
                (row["needed"], row["required_rate"], row["won"]), (60, 12, True)
            )
            db.execute("UPDATE chase_targets SET method='D/L',target_overs=9.2")
            self.assertEqual(result()["exclusion"], "Special result method")
            db.execute("UPDATE chase_targets SET method=NULL")
            self.assertEqual(result()["exclusion"], "Nonstandard overs")
            db.execute("UPDATE chase_targets SET target_overs=20,target_runs=155")
            self.assertEqual(result()["exclusion"], "Target or result mismatch")
            db.execute("UPDATE chase_targets SET target_runs=NULL")
            self.assertEqual(result()["exclusion"], "Missing target or innings")
            db.execute("UPDATE matches SET result='tie'")
            self.assertEqual(result()["exclusion"], "Tie or no result")
            with self.assertRaises(ValueError):
                api.query(db, "/v1/pressure", {"format": "T20", "remaining": 0})

    def test_target_upgrade(self):
        catalog.refresh(self.root, self.db)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("DROP TABLE chase_targets")
            db.execute("PRAGMA user_version=3")
            db.commit()
        self.assertEqual(catalog.refresh(self.root, self.db), 1)
        self.assertEqual(catalog.refresh(self.root, self.db), 0)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM chase_targets").fetchone()[0], 1
            )
            self.assertEqual(
                db.execute("SELECT sum(runs) FROM figures").fetchone()[0], 4
            )

    def test_analysis(self):
        catalog.refresh(self.root, self.db)
        with closing(sqlite3.connect(self.db)) as db:
            db.row_factory = sqlite3.Row

            def rows(name, **kw):
                return api.query(db, "/v1/" + name, kw)

            self.assertEqual(rows("chases"), [])
            db.execute("INSERT INTO innings VALUES ('1',2,'B','A',5,0,1,0)")
            self.assertEqual(rows("chases", team="A", opponent="B")[0]["wins"], 0)
            db.execute("UPDATE matches SET result='tie'")
            self.assertEqual(rows("chases"), [])
            self.assertEqual(rows("consistency", player_id="1")[0]["innings"], 1)
            self.assertEqual(rows("opponents", player_id="1")[0]["opponent"], "B")
            self.assertEqual(rows("records")[0]["runs"], 4)
            with self.assertRaises(ValueError):
                rows("records", kind="unknown")

    @unittest.skipUnless(os.getenv("CATALOG_DB"), "requires historical catalog")
    def test_reconciliation(self):
        with closing(
            sqlite3.connect(
                Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro", uri=True
            )
        ) as db:

            def totals(sql):
                return tuple(db.execute(sql))

            self.assertEqual(
                totals(
                    "SELECT player_id,sum(runs),sum(balls) FROM figures WHERE balls>0 GROUP BY player_id ORDER BY player_id"
                ),
                totals(
                    "SELECT player_id,sum(runs),sum(balls) FROM acceleration GROUP BY player_id ORDER BY player_id"
                ),
            )
            fields = "sum(runs),sum(balls),sum(legal_balls),sum(conceded),sum(wickets)"
            scope = """ JOIN matches USING(match_id)
              WHERE balls_per_over=6 AND format IN ('T20','IT20','ODM','ODI')
              GROUP BY player_id HAVING sum(runs)+sum(balls)+sum(legal_balls)+sum(conceded)+sum(wickets)>0
              ORDER BY player_id"""
            self.assertEqual(
                totals("SELECT player_id," + fields + " FROM figures" + scope),
                totals("SELECT player_id," + fields + " FROM phases" + scope),
            )
            self.assertEqual(
                totals("SELECT sum(runs),sum(balls),sum(wickets) FROM figures"),
                totals("SELECT sum(runs),sum(balls),sum(dismissals) FROM duels"),
            )
            self.assertEqual(
                totals("""SELECT count(*) FROM innings i WHERE legal_balls <>
                (SELECT coalesce(sum(p.legal_balls),0) FROM partnerships p
                WHERE p.match_id=i.match_id AND p.number=i.number)"""),
                ((0,),),
            )

    def test_history(self):
        if not os.getenv("CATALOG_DB"):
            self.skipTest("requires historical catalog")

        def rows(route, **params):
            return api.fetch(Path(os.environ["CATALOG_DB"]), "/v1/" + route, params)[
                "rows"
            ]

        # Both teams list J Butler with the same registry ID.
        butler = rows(
            "batter-pressure", format="T20", match_id="1229824", player_id="efcb778e"
        )
        self.assertEqual(sum(r["runs"] for r in butler), 37)
        self.assertEqual(sum(r["balls"] for r in butler), 27)
        self.assertTrue(butler and all(r["innings"] == 1 for r in butler))
        kohli = {
            "format": "T20",
            "competition": "Indian Premier League",
            "player_id": "ba607b88",
        }
        self.assertEqual(
            [
                (r["band"], r["runs"], r["balls"], r["dismissals"])
                for r in rows("batter-pressure", **kohli)
            ],
            [
                (0, 555, 410, 9),
                (6, 861, 666, 20),
                (8, 1412, 1040, 21),
                (10, 871, 624, 26),
                (12, 498, 337, 20),
            ],
        )
        self.assertEqual(rows("batter-pressure", **kohli, band=12, minimum=338), [])
        for mid, scores in [
            ("1384439", [240, 241]),
            ("1152848", [179, 67, 246, 362]),
            ("1252666", [145, 136]),
            ("1160280", [352, None, None, 207]),
            ("1338040", [129, 126]),
        ]:
            self.assertEqual([r["runs"] for r in rows("innings", match_id=mid)], scores)
        self.assertEqual(rows("players", match_id="1384439")[0]["runs"], 137)
        self.assertEqual(
            rows("players", competition="Indian Premier League", player_id="ba607b88")[
                0
            ]["runs"],
            9336,
        )
        self.assertEqual(
            rows("competitions", competition="Big Bash League")[0]["matches"], 668
        )
        self.assertEqual(
            rows("competitions", competition="Women's Big Bash League")[0]["matches"],
            562,
        )
        for minimum, expected in [
            (6, [(223, 2682, -4.55), (190, 3396, -12.65), (89, 797, 10.30)]),
            (12, [(220, 2607, -4.85), (189, 3389, -12.85), (75, 619, 8.94)]),
        ]:
            tempo = rows(
                "tempo",
                competition="Indian Premier League",
                player_id="ba607b88",
                min_peer_balls=minimum,
            )
            self.assertEqual(
                [(r["innings"], r["balls"], r["difference"]) for r in tempo], expected
            )
        for minimum, expected in [
            (
                1,
                [
                    (275, 1429, 1305),
                    (243, 1528, 1142),
                    (209, 2305, 1765),
                    (144, 1636, 1278),
                    (100, 2438, 1436),
                ],
            ),
            (
                31,
                [
                    (100, 582, 500),
                    (100, 709, 500),
                    (100, 1321, 1000),
                    (100, 1264, 1000),
                    (100, 2438, 1436),
                ],
            ),
        ]:
            bands = rows(
                "acceleration",
                competition="Indian Premier League",
                player_id="ba607b88",
                minimum=minimum,
            )
            self.assertEqual(
                [(x["innings"], x["runs"], x["balls"]) for x in bands], expected
            )
        for remaining, count, high, wins in [
            (2, 912, 484, 59),
            (5, 1103, 421, 52),
            (10, 1173, 193, 18),
        ]:
            chases = [
                r
                for offset in range(0, 1500, 500)
                for r in rows(
                    "pressure",
                    format="T20",
                    competition="Indian Premier League",
                    remaining=remaining,
                    offset=offset,
                    limit=500,
                )
            ]
            self.assertEqual(len(chases), 1242)
            eligible = [r for r in chases if not r["exclusion"]]
            difficult = [r for r in eligible if r["needed"] >= 12 * remaining]
            self.assertEqual(
                (len(eligible), len(difficult), sum(r["won"] for r in difficult)),
                (count, high, wins),
            )
        for minimum, expected in [(3, 4312), (5, 3780)]:
            recovery = rows(
                "recovery",
                competition="Indian Premier League",
                format="T20",
                gender="male",
                level="club",
                balls_per_over=6,
                minimum=minimum,
            )
            self.assertEqual(sum(r["eligible"] for r in recovery), 5426)
            self.assertEqual(sum(r["used"] for r in recovery), expected)
            if minimum == 3:
                csk = next(r for r in recovery if r["team"] == "Chennai Super Kings")
                self.assertEqual(csk["matches"], 141)
                self.assertAlmostEqual(csk["gap"], -1.221435, places=5)
                self.assertAlmostEqual(
                    csk["another"] - csk["risk"], -0.092767, places=5
                )
        self.assertEqual(rows("matches", match_id="1473495"), [])
