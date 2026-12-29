import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path

from cricsheet_lakehouse import catalog, descriptive_analytics as da


def _ball(batter_runs=0, *, batter="B1", non_striker="B2", bowler="Bowl1", extras=None, wickets=None):
    ex = extras or {}
    ex_tot = sum(ex.values())
    d = {
        "batter": batter,
        "non_striker": non_striker,
        "bowler": bowler,
        "runs": {"batter": batter_runs, "extras": ex_tot, "total": batter_runs + ex_tot},
    }
    if ex:
        d["extras"] = ex
    if wickets:
        d["wickets"] = wickets
    return d


class DescriptiveAnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(catalog.SCHEMA)

    def test_row22_batting_order_retired_hurt_return_and_dnb(self):
        # Opener B1 retires hurt on ball 2, B3 enters at #3, B2 falls on ball 4,
        # B1 RETURNS to bat (must keep position #1, NOT become #4!), B4 enters at #4, B5 is DNB.
        doc = {
            "info": {
                "teams": ["Alpha", "Beta"],
                "overs": 20,
                "balls_per_over": 6,
                "players": {"Alpha": ["B1", "B2", "B3", "B4", "B5"]},
            },
            "innings": [
                {
                    "team": "Alpha",
                    "overs": [
                        {
                            "over": 0,
                            "deliveries": [
                                _ball(4, batter="B1", non_striker="B2"),
                                _ball(0, batter="B1", non_striker="B2",
                                      wickets=[{"player_out": "B1", "kind": "retired hurt"}]),
                                _ball(1, batter="B3", non_striker="B2"),
                                _ball(0, batter="B2", non_striker="B3",
                                      wickets=[{"player_out": "B2", "kind": "bowled"}]),
                                _ball(6, batter="B1", non_striker="B3"),  # B1 returns!
                                _ball(0, batter="B1", non_striker="B3",
                                      wickets=[{"player_out": "B1", "kind": "caught"}]),
                            ],
                        },
                        {
                            "over": 1,
                            "deliveries": [
                                _ball(2, batter="B4", non_striker="B3"),
                            ],
                        },
                    ],
                }
            ],
        }
        inns = da.reconstruct_batting_order(doc)
        self.assertEqual(len(inns), 1)
        batters = {b["player"]: b for b in inns[0]["batters"]}
        self.assertEqual(batters["B1"]["position"], 1)
        self.assertTrue(batters["B1"]["retired_hurt"])
        self.assertTrue(batters["B1"]["returned_after_retirement"])
        self.assertEqual(batters["B1"]["runs"], 10)
        self.assertEqual(batters["B1"]["balls_faced"], 4)
        self.assertEqual(batters["B1"]["balls_available_at_entry"], 120)
        self.assertEqual(batters["B3"]["position"], 3)
        self.assertEqual(batters["B4"]["position"], 4)
        self.assertEqual(batters["B4"]["entry_over"], 2)
        self.assertEqual(batters["B4"]["balls_available_at_entry"], 114)
        self.assertEqual(inns[0]["did_not_bat"], ["B5"])

        splits = da.batting_order_splits([doc, doc, doc], player="B1", min_innings=3)
        self.assertEqual(splits["matches_listed"], 3)
        self.assertEqual(splits["did_not_bat"], 0)
        self.assertEqual(splits["positions"][0]["opportunity"]["retired_hurts"], 3)
        self.assertEqual(splits["positions"][0]["performance"]["runs"], 30)

        dnb_splits = da.batting_order_splits([doc], player="B5", min_innings=1)
        self.assertEqual(dnb_splits["matches_listed"], 1)
        self.assertEqual(dnb_splits["did_not_bat"], 1)
        self.assertEqual(dnb_splits["positions"], [])

    def test_wilson_intervals(self):
        self.assertIsNone(da.wilson95(0, 0))
        self.assertEqual(da.wilson95(0, 10), [0, 0.2775])
        self.assertEqual(da.wilson95(10, 10), [0.7225, 1])
        self.assertEqual(da.wilson95(5, 10), [0.2366, 0.7634])
        self.assertEqual(da.wilson95(50, 100), [0.4038, 0.5962])
        with self.assertRaises(ValueError):
            da.wilson95(2, 1)

    def test_row24_toss_advantage_excludes_uncontested_and_revised(self):
        # 12 games at ChasePark (chase wins 10/12), 10 at BatPark (bat-first wins 8/10),
        # plus 1 uncontested toss and 1 D/L match (both must be excluded!).
        idx = 0
        for vkey, n, chase_wins in (("ChasePark", 12, 10), ("BatPark", 10, 2)):
            for i in range(n):
                idx += 1
                mid = f"t-{idx}"
                t_dec = "field" if vkey == "ChasePark" else "bat"
                tw = "T2" if t_dec == "field" else "T1"
                winner = "T2" if i < chase_wins else "T1"
                self.db.execute(
                    "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (mid, f"2024-05-{(idx % 25) + 1:02d}", 2024, "2024", "League", "club", "T20", "male", 6,
                     vkey, "T1", "T2", winner, "win", hashlib.sha256(mid.encode()).hexdigest()),
                )
                self.db.execute(
                    "INSERT INTO match_context VALUES (?,?,?,?,?,?,?,?)",
                    (mid, vkey, "City", tw, t_dec, 0, None, "T20"),
                )
                self.db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", (mid, 1, "T1", "T2", 160, 5, 120, 0))
                self.db.execute("INSERT INTO chase_targets VALUES (?,?,?,?,?)", (mid, 20, 20, 161, None))

        # Uncontested toss & D/L revised match (must be excluded!)
        for mid, uncontested, method in (("t-unc", 1, None), ("t-dl", 0, "D/L")):
            self.db.execute(
                "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, "2024-06-01", 2024, "2024", "League", "club", "T20", "male", 6,
                 "ChasePark", "T1", "T2", "T1", "win", hashlib.sha256(mid.encode()).hexdigest()),
            )
            self.db.execute(
                "INSERT INTO match_context VALUES (?,?,?,?,?,?,?,?)",
                (mid, "ChasePark", "City", "T2", "field", uncontested, None, "T20"),
            )
            self.db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", (mid, 1, "T1", "T2", 160, 5, 120, 0))
            self.db.execute("INSERT INTO chase_targets VALUES (?,?,?,?,?)", (mid, 20, 15 if method else 20, 120, method))

        res = da.toss_advantage(self.db, "T20", "male", min_matches=20, min_venue_matches=10)
        self.assertEqual(res["overall"]["matches"], 22)
        by_v = {v["venue"]: v for v in res["by_venue"]}
        self.assertAlmostEqual(by_v["ChasePark"]["chase_win_rate"], 10 / 12, places=3)
        self.assertAlmostEqual(by_v["BatPark"]["bat_first_win_rate"], 8 / 10, places=3)
        self.assertGreater(by_v["ChasePark"]["chase_rate_vs_scope"], 0.25)

        self.db.execute("UPDATE chase_targets SET target_overs=12.3 WHERE match_id='t-1'")
        self.db.execute("UPDATE chase_targets SET target_runs=150 WHERE match_id='t-2'")
        self.db.execute("UPDATE chase_targets SET scheduled=15, target_overs=15 WHERE match_id='t-3'")
        self.db.execute("DELETE FROM chase_targets WHERE match_id='t-4'")
        for strict, expected in ((True, 18), (False, 23)):
            result = da.toss_advantage(self.db, "T20", "male", min_matches=1, exclude_revised=strict)
            self.assertEqual(result["overall"]["matches"], expected)

    def test_placement_and_knockout_labels(self):
        for label in ("3rd Place Play-Off", "3rd Place Play-off", "5th place playoff",
                      "5th Place Play-Off Semi Final", "Trophy 3rd Place Play-Off"):
            self.assertEqual(da.classify_stage(label), "placement")
        self.assertEqual(da.classify_stage("Quarter-final"), "knockout")
        self.assertEqual(da.classify_stage("Race to the Final"), "other")

    def test_row26_knockout_vs_group_restricts_to_ko_editions(self):
        # Seed Tournament Cup 2024 (has 5 Finals/Semis + 10 Group games) AND Bilateral 2024 (no knockouts -> must be excluded!)
        for i in range(10):
            mid = f"grp-{i}"
            self.db.execute(
                "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, f"2024-03-{i + 1:02d}", 2024, "2024", "Cup", "club", "T20", "male", 6,
                 "Park", "Alpha", "Beta", "Alpha" if i < 6 else "Beta", "win", hashlib.sha256(mid.encode()).hexdigest()),
            )
            self.db.execute("INSERT INTO match_context VALUES (?,?,?,?,?,?,?,?)", (mid, "Park", "C", "Alpha", "bat", 0, None, "T20"))
            self.db.execute("INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (mid, 1, "Alpha", "Beta", "p1", "Clutch", 1, 25, 25, 1, 0, 0, 0, 0, 0, 0))
        for i in range(5):
            mid = f"ko-{i}"
            stage = "Final" if i == 4 else "Semi Final"
            self.db.execute(
                "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, f"2024-03-{20 + i:02d}", 2024, "2024", "Cup", "club", "T20", "male", 6,
                 "Park", "Alpha", "Beta", "Alpha" if i < 4 else "Beta", "win", hashlib.sha256(mid.encode()).hexdigest()),
            )
            self.db.execute("INSERT INTO match_context VALUES (?,?,?,?,?,?,?,?)", (mid, "Park", "C", "Alpha", "bat", 0, stage, "T20"))
            self.db.execute("INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (mid, 1, "Alpha", "Beta", "p1", "Clutch", 1, 60, 40, 1, 0, 0, 0, 0, 0, 0))
        # Bilateral match with stage=NULL in a different competition with NO knockouts -> excluded from group baseline!
        self.db.execute(
            "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("bil-1", "2024-04-01", 2024, "2024", "Bilateral", "club", "T20", "male", 6,
             "Park", "Alpha", "Beta", "Beta", "win", hashlib.sha256(b"bil-1").hexdigest()),
        )
        self.db.execute("INSERT INTO match_context VALUES (?,?,?,?,?,?,?,?)", ("bil-1", "Park", "C", "Alpha", "bat", 0, None, "T20"))
        self.db.execute("INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        ("bil-1", 1, "Alpha", "Beta", "p1", "Clutch", 1, 150, 50, 1, 0, 0, 0, 0, 0, 0))

        p_res = da.knockout_performance(self.db, canonical_fmt="T20", gender="male", player_id="p1", min_ko_matches=5, min_group_matches=10)
        self.assertTrue(p_res["eligible"])
        self.assertEqual(p_res["group"]["matches"], 10)  # bil-1 excluded!
        self.assertEqual(p_res["knockout"]["matches"], 5)
        self.assertEqual(p_res["knockout_minus_group"]["batting_average"], 35.0)
        self.assertEqual(p_res["knockout_minus_group"]["strike_rate"], 50.0)

        t_res = da.knockout_performance(self.db, canonical_fmt="T20", gender="male", team="Alpha", min_ko_matches=5, min_group_matches=10)
        self.assertTrue(t_res["eligible"])
        self.assertAlmostEqual(t_res["knockout_minus_group_win_rate"], 0.2, places=4)

        self.db.execute("UPDATE match_context SET stage='3rd Place Play-Off' WHERE stage IS NOT NULL")
        self.db.execute("UPDATE match_context SET stage='Semi-final' WHERE match_id='grp-0'")
        result = da.knockout_performance(self.db, canonical_fmt="T20", gender="male",
                                         team="Alpha", min_ko_matches=1, min_group_matches=1)
        self.assertEqual(result["knockout"]["matches"], 1)
        self.assertEqual(result["excluded_stage_counts"]["placement"], 5)

    def test_row27_form_cycles_rolling_windows_peak_trough_and_cutoff(self):
        # 25 batting innings: first 10 moderate (30), next 5 slump (10), last 10 hot streak (60) + 1 future excluded
        runs_seq = [30] * 10 + [10] * 5 + [60] * 10
        for i, runs in enumerate(runs_seq):
            mid = f"fc-{i}"
            day = f"2024-{(i // 20) + 1:02d}-{(i % 20) + 1:02d}"
            self.db.execute(
                "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, day, 2024, "2024", "League", "club", "T20", "male", 6,
                 "Park", "A", "B", "A", "win", hashlib.sha256(mid.encode()).hexdigest()),
            )
            self.db.execute("INSERT INTO match_context VALUES (?,?,?,?,?,?,?,?)", (mid, "Park", "C", "A", "bat", 0, None, "T20"))
            self.db.execute("INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (mid, 1, "A", "B", "p1", "Streaky", 1, runs, 25, 1, 0, 0, 0, 0, 0, 0))
            self.db.execute("INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (mid, 1, "A", "B", "p2", "Peer", 1, 20, 20, 1, 0, 0, 0, 0, 0, 0))
        # Future match after as_of must be excluded
        self.db.execute(
            "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("fc-fut", "2025-05-01", 2025, "2025", "League", "club", "T20", "male", 6,
             "Park", "A", "B", "A", "win", hashlib.sha256(b"fc-fut").hexdigest()),
        )
        self.db.execute("INSERT INTO match_context VALUES (?,?,?,?,?,?,?,?)", ("fc-fut", "Park", "C", "A", "bat", 0, None, "T20"))
        self.db.execute("INSERT INTO figures VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        ("fc-fut", 1, "A", "B", "p1", "Streaky", 1, 0, 1, 1, 0, 0, 0, 0, 0, 0))

        self.db.execute("INSERT INTO match_dates SELECT match_id,date FROM matches")
        fc = da.form_cycles(self.db, "p1", "T20", gender="male", as_of=date(2025, 1, 1), window=5, min_career_innings=25)
        self.assertEqual(fc["career_innings"], 25)
        self.assertEqual(fc["latest_window"]["runs_per_innings"], 60.0)
        self.assertEqual(fc["peak_window"]["runs_per_innings"], 60.0)
        self.assertEqual(fc["trough_window"]["runs_per_innings"], 10.0)
        self.assertGreater(fc["latest_window"]["delta_vs_prior_rpi"], 20.0)
        peer = fc["peer_baseline"]
        self.assertEqual(peer["period"], "full_selected_span")
        self.assertEqual((peer["start_date"], peer["end_date"]), ("2024-01-01", "2024-02-05"))
        self.assertTrue(peer["includes_player"])
        self.assertEqual(peer["innings"], 50)
        self.assertEqual(peer["runs_per_innings"], (38.0 + 20.0) / 2)
        self.assertEqual(fc["series"][0]["prior_peer_baseline"]["innings"], 0)
        self.assertIsNone(fc["series"][0]["delta_vs_prior_peers"])
        self.assertEqual(fc["latest_window"]["delta_vs_prior_peers"], 40.0)

        # A change on the opening date must only affect subsequent windows.
        self.db.execute("UPDATE figures SET runs=100 WHERE player_id='p2' AND match_id='fc-5'")
        updated = da.form_cycles(self.db, "p1", "T20", as_of="2025-01-01", window=5)
        self.assertEqual(updated["series"][:6], fc["series"][:6])
        self.assertEqual(updated["series"][6]["prior_peer_baseline"]["runs_per_innings"], 33.33)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.sqlite"
            self.db.commit()
            disk = sqlite3.connect(path)
            try:
                self.db.backup(disk)
            finally:
                disk.close()
            with redirect_stdout(io.StringIO()) as output:
                da.main(["--catalog", str(path), "form", "p1", "T20", "--as-of", "2024-01-16",
                         "--window", "5", "--min-innings", "10"])
            report = json.loads(output.getvalue())
            self.assertEqual(report["scope"]["as_of"], "2024-01-16")
            self.assertEqual(report["career_innings"], 15)
            self.assertEqual(report["peer_baseline"]["end_date"], "2024-01-15")
            self.assertEqual(report["series"], updated["series"][:11])

        self.db.execute("UPDATE match_dates SET end_date='2024-01-06' WHERE match_id='fc-4'")
        self.db.execute("UPDATE match_dates SET end_date='2024-01-16' WHERE match_id='fc-14'")
        historical = da.form_cycles(self.db, "p1", "T20", as_of="2024-01-16",
                                    window=5, min_career_innings=10)
        self.assertEqual(historical["career_innings"], 14)
        self.assertEqual(historical["peer_baseline"]["innings"], 28)
        opening = historical["series"][5]
        self.assertEqual(opening["prior_peer_baseline"]["innings"], 4)
        self.assertNotIn("prior_runs_per_innings", opening)
        self.assertIn("prior_runs_per_innings", historical["series"][6])

    def test_bowling_peers_use_prior_dates_and_weight_by_legal_balls(self):
        for i in range(7):
            mid = str(i)
            day = f"2024-01-{max(1, i):02d}"
            self.db.execute(
                "INSERT INTO matches(match_id,date,gender,competition) VALUES (?,?,?,?)",
                (mid, day, "male", "League"),
            )
            self.db.execute("INSERT INTO match_context(match_id,canonical_format) VALUES (?, 'T20')", (mid,))
            for player, balls, runs in (("p1", 6, 8), ("p2", 6 if i else 18, 6)):
                self.db.execute(
                    "INSERT INTO figures(match_id,number,player_id,legal_balls,conceded,wickets) "
                    "VALUES (?,1,?,?,?,0)", (mid, player, balls, runs),
                )
        self.db.execute("INSERT INTO match_dates SELECT match_id,date FROM matches")
        result = da.form_cycles(self.db, "p1", "T20", role="bowling", competition="League",
                                window=3, min_career_innings=6, as_of="2025-01-01")
        windows = result["series"]
        self.assertIsNone(windows[1]["delta_vs_prior_peers"])
        peers = windows[2]["prior_peer_baseline"]
        self.assertEqual(peers["innings"], 2)
        self.assertEqual(peers["economy"], 3.0)
        self.assertIsNone(peers["bowling_average"])
        self.assertEqual(windows[2]["delta_vs_prior_peers"], 5.0)


if __name__ == "__main__":
    unittest.main()
