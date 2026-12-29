import hashlib
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse import catalog, win_model as wm


def _seed_t20(db, mid, day, venue, runs1, runs2, *, wkts1=5, wkts2=7, level="club", fmt="T20"):
    winner = "Alpha" if runs1 > runs2 else "Beta"
    digest = hashlib.sha256(mid.encode()).hexdigest()
    db.execute(
        "INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (mid, day, int(day[:4]), day[:4], "League", level, fmt, "male", 6, venue,
         "Alpha", "Beta", winner, "win", digest),
    )
    db.execute(
        "INSERT INTO match_context VALUES (?,?,?,?,?,?,?,?)",
        (mid, venue, "City", "Alpha", "bat", 0, None, "IT20" if level == "international" else fmt),
    )
    db.execute("INSERT INTO chase_targets VALUES (?,?,?,?,?)", (mid, 20, 20, runs1 + 1, None))
    db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", (mid, 1, "Alpha", "Beta", runs1, wkts1, 120, 0))
    db.execute("INSERT INTO innings VALUES (?,?,?,?,?,?,?,?)", (mid, 2, "Beta", "Alpha", runs2, wkts2, 120, 0))
    prog1 = []
    prog2 = []
    for ov in range(1, 21):
        s1 = round(runs1 * ov / 20)
        f1 = min(wkts1, int(wkts1 * ov / 20))
        s2 = round(runs2 * ov / 20)
        f2 = min(wkts2, int(wkts2 * ov / 20))
        prog1.append((mid, 1, ov, s1, f1, ov * 6))
        prog2.append((mid, 2, ov, s2, f2, ov * 6))
    db.executemany("INSERT INTO progression VALUES (?,?,?,?,?,?)", prog1)
    db.executemany("INSERT INTO progression VALUES (?,?,?,?,?,?)", prog2)


class WinModelTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(catalog.SCHEMA)
        # Seed 30 synthetic training T20s (2023-2024) with strong signal: high-scoring venue vs low-scoring venue.
        for i in range(30):
            day = f"2024-{(i % 12) + 1:02d}-{(i % 25) + 1:02d}"
            venue = "HighGround" if i % 2 == 0 else "LowGround"
            base = 185 if venue == "HighGround" else 140
            if i % 3 == 0:
                runs1, runs2, w1, w2 = base + 25, base - 10, 4, 8
            elif i % 3 == 1:
                runs1, runs2, w1, w2 = base - 20, base - 15, 8, 4
            else:
                runs1, runs2, w1, w2 = base + 5, base + 10, 6, 5
            _seed_t20(self.db, f"tr-{i}", day, venue, runs1, runs2, wkts1=w1, wkts2=w2)
        # Seed 6 held-out matches in 2025.
        for i in range(6):
            day = f"2025-02-0{i + 1}"
            venue = "HighGround" if i % 2 == 0 else "LowGround"
            base = 185 if venue == "HighGround" else 140
            runs1, runs2 = (base + 20, base - 5) if i % 2 == 0 else (base - 15, base - 10)
            _seed_t20(self.db, f"te-{i}", day, venue, runs1, runs2)

    def test_fit_no_future_leakage_and_venue_par(self):
        # Add an extreme future match that must never leak into training before 2025-01-01.
        _seed_t20(self.db, "future-huge", "2026-06-01", "LowGround", 400, 100)
        model = wm.fit(self.db, "T20", "male", "2025-01-01", train_years=5)
        self.assertEqual(model.train_matches, 30)
        self.assertGreater(model.venue_par("HighGround"), model.venue_par("LowGround"))

    def test_win_prob_boundaries_and_monotonicity(self):
        model = wm.fit(self.db, "T20", "male", "2025-01-01")
        # Exact chase boundary conditions
        self.assertEqual(model.win_prob(2, 18, 170, 4, "HighGround", target=170), 0.0)
        self.assertEqual(model.win_prob(2, 18, 150, 10, "HighGround", target=170), 1.0)
        self.assertEqual(model.win_prob(2, 20, 165, 6, "HighGround", target=170), 1.0)

        # Innings 1 monotonicity: higher score -> higher Bat1 WP
        p_low = model.win_prob(1, 15, 100, 5, "HighGround")
        p_high = model.win_prob(1, 15, 160, 2, "HighGround")
        self.assertGreater(p_high, p_low)

        # Innings 2 monotonicity: needing fewer runs -> lower Bat1 WP (higher chase WP)
        c_hard = model.win_prob(2, 15, 100, 6, "HighGround", target=180)
        c_easy = model.win_prob(2, 15, 160, 2, "HighGround", target=180)
        self.assertGreater(c_hard, c_easy)

    def test_trace_match_and_backtest(self):
        model = wm.fit(self.db, "T20", "male", "2025-01-01")
        trace = model.trace_match(self.db, "te-0")
        self.assertIsNotNone(trace["turning_point"])
        self.assertEqual(len(trace["overs"]), 40)
        for ov in trace["overs"]:
            self.assertAlmostEqual(ov["wp_bat1_after"] - ov["wp_bat1_before"], ov["wpa_bat1"], places=3)

        report = wm.backtest(self.db, "T20", "male", "2025-01-01")
        self.assertEqual(report["train_matches"], 30)
        self.assertEqual(report["test_matches"], 6)
        self.assertIsNotNone(report["xruns_rmse"])
        self.assertLess(report["overall"]["brier"], report["constant_baseline_brier"])
        self.assertGreaterEqual(len(report["calibration_bins"]), 2)


if __name__ == "__main__":
    unittest.main()
