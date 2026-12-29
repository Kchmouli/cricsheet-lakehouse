import unittest

from cricsheet_lakehouse import bowling_spells as bs


def _ball(
    batter_runs=0,
    *,
    batter="Bat1",
    non_striker="Bat2",
    bowler="Bowl1",
    extras=None,
    wickets=None,
):
    ex = extras or {}
    ex_total = sum(ex.values())
    d = {
        "batter": batter,
        "non_striker": non_striker,
        "bowler": bowler,
        "runs": {"batter": batter_runs, "extras": ex_total, "total": batter_runs + ex_total},
    }
    if ex:
        d["extras"] = ex
    if wickets:
        d["wickets"] = wickets
    return d


class BowlingSpellsTests(unittest.TestCase):
    def test_charged_runs_excludes_byes_legbyes_and_credits_only_bowler_wickets(self):
        doc = {
            "info": {
                "teams": ["Alpha", "Beta"],
                "match_type": "T20",
                "overs": 20,
                "balls_per_over": 6,
                "outcome": {"winner": "Alpha"},
            },
            "innings": [
                {
                    "team": "Beta",
                    "target": {"runs": 160, "overs": 20},
                    "overs": [
                        {
                            "over": 0,
                            "deliveries": [
                                _ball(0, bowler="Ace", extras={"byes": 4}),          # legal, 0 charged (dot!), 4 team
                                _ball(0, bowler="Ace", extras={"legbyes": 1}),       # legal, 0 charged (dot!), 1 team
                                _ball(0, bowler="Ace", extras={"wides": 2}),         # illegal, 2 charged, 2 team
                                _ball(4, bowler="Ace", extras={"noballs": 1}),       # illegal, 5 charged, 5 team
                                _ball(0, bowler="Ace", wickets=[{"player_out": "Bat1", "kind": "bowled"}]),
                                _ball(1, bowler="Ace", wickets=[{"player_out": "Bat2", "kind": "run out"}]),
                                _ball(0, bowler="Ace", wickets=[{"player_out": "Bat3", "kind": "retired hurt"}]),
                                _ball(2, bowler="Ace"),
                            ],
                        }
                    ],
                }
            ],
        }
        rep = bs.replay_innings(doc, 1, expected=(15, 2, 6))
        self.assertIsNotNone(rep)
        self.assertEqual(rep["total_runs"], 15)
        self.assertEqual(rep["total_charged_runs"], 10)  # 2w + (4+1nb) + 1 + 2 = 10; excludes 4b + 1lb
        self.assertEqual(rep["total_wickets"], 2)        # bowled + run out; excludes retired hurt
        self.assertEqual(rep["total_bowler_wickets"], 1) # bowled only
        self.assertEqual(rep["total_legal_balls"], 6)

        spells = bs.split_spells(rep)
        self.assertEqual(len(spells), 1)
        sp = spells[0]
        self.assertEqual(sp["charged_runs"], 10)
        self.assertEqual(sp["byes_legbyes"], 5)
        self.assertEqual(sp["wickets"], 1)
        self.assertEqual(sp["dots"], 4)  # 4b, 1lb, bowled(0), retired_hurt(0) are 4 legal 0-charged balls
        self.assertEqual(sp["entry_wickets_in_hand"], 10)
        self.assertEqual(sp["exit_wickets_in_hand"], 8)
        self.assertAlmostEqual(sp["entry_rrr"], 8.0, places=2)

    def test_mid_over_injury_replacement_and_return_spell_break(self):
        # Over 1: Ace bowls 6 balls; Over 2: Support; Over 3: Ace injured after 2 balls, Sub finishes 4 balls;
        # Over 4: Support; Over 5: Ace returns -> must start Spell #2 (because Ace left mid-over 3)!
        overs = [
            {"over": 0, "deliveries": [_ball(1, bowler="Ace") for _ in range(6)]},
            {"over": 1, "deliveries": [_ball(2, bowler="Support") for _ in range(6)]},
            {
                "over": 2,
                "deliveries": [
                    _ball(0, bowler="Ace"),
                    _ball(1, bowler="Ace"),
                    _ball(1, bowler="Sub"),
                    _ball(0, bowler="Sub"),
                    _ball(2, bowler="Sub"),
                    _ball(0, bowler="Sub"),
                ],
            },
            {"over": 3, "deliveries": [_ball(1, bowler="Support") for _ in range(6)]},
            {"over": 4, "deliveries": [_ball(0, bowler="Ace") for _ in range(6)]},
        ]
        doc = {
            "info": {"teams": ["A", "B"], "match_type": "T20", "overs": 20, "balls_per_over": 6, "outcome": {"winner": "A"}},
            "innings": [{"team": "B", "overs": overs}],
        }
        rep = bs.replay_innings(doc, 1)
        self.assertEqual(rep["partial_overs"], [3])
        spells = bs.split_spells(rep)
        ace_spells = [s for s in spells if s["bowler"] == "Ace"]
        self.assertEqual(len(ace_spells), 2)
        self.assertEqual(ace_spells[0]["overs"], [1, 3])
        self.assertEqual(ace_spells[0]["legal_balls"], 8)
        self.assertEqual(ace_spells[0]["partial_overs"], [3])
        self.assertFalse(ace_spells[0]["is_return"])
        self.assertEqual(ace_spells[1]["spell_number"], 2)
        self.assertTrue(ace_spells[1]["is_return"])
        self.assertEqual(ace_spells[1]["overs"], [5])
        self.assertEqual(ace_spells[1]["overs_gap"], 1)
        # Invariant: spell totals sum cleanly to innings totals
        self.assertEqual(sum(s["legal_balls"] for s in spells), rep["total_legal_balls"])
        self.assertEqual(sum(s["charged_runs"] for s in spells), rep["total_charged_runs"])

    def test_shortened_dls_chase_and_fractional_quota_isolation(self):
        # DLS revised chase: target 96 off 12.3 overs (75 legal balls), method='D/L'
        self.assertEqual(bs.quota_to_balls(12.3, 6), 75)
        overs = []
        for idx in range(6):
            bowler = "DLS_Ace" if idx in (0, 2, 5) else "DLS_Other"
            overs.append({"over": idx, "deliveries": [_ball(1 if bowler == "DLS_Ace" else 2, bowler=bowler) for _ in range(6)]})
        doc = {
            "info": {
                "teams": ["A", "B"], "match_type": "T20", "overs": 20, "balls_per_over": 6,
                "outcome": {"winner": "A", "method": "D/L"},
            },
            "innings": [{"team": "B", "target": {"runs": 96, "overs": 12.3}, "overs": overs}],
        }
        rep = bs.replay_innings(doc, 1)
        self.assertTrue(rep["shortened"])
        self.assertTrue(rep["interrupted"])
        self.assertTrue(rep["stopped_short"])
        self.assertEqual(rep["method"], "D/L")
        self.assertEqual(rep["quota_balls"], 75)
        spells = bs.split_spells(rep)
        first = spells[0]
        # 96 needed off 75 balls -> 7.68 rpo (NOT 4.80 from 120 balls!)
        self.assertEqual(first["entry_balls_remaining"], 75)
        self.assertAlmostEqual(first["entry_rrr"], 7.68, places=2)
        self.assertEqual(first["entry_rrr_band"], "6-9")
        # Return spell check: over 6 after over 3 (gap = 2 intervening overs -> overs 4, 5 -> 6 - 3 = 3 > 2 -> Spell #2!)
        ace_spells = [s for s in spells if s["bowler"] == "DLS_Ace"]
        self.assertEqual(len(ace_spells), 2)
        self.assertEqual(ace_spells[1]["overs"], [6])
        self.assertEqual(ace_spells[1]["overs_gap"], 2)

        # Shortened spells must be excluded by default, and isolated when allowed.
        self.assertEqual(bs.compare_state_matched_spells(spells, min_legal_balls=6, min_peer_balls=6), [])
        allowed = bs.compare_state_matched_spells(spells, min_legal_balls=6, min_peer_balls=6, allow_shortened=True)
        self.assertTrue(allowed)
        self.assertTrue(all(r["shortened"] for r in allowed))

    def test_rain_interrupted_mid_innings_truncated_over_and_super_over_skipped(self):
        # Rain stops over 2 after 4 legal balls, then match resumes at over 3 and ends with no result
        doc = {
            "info": {
                "teams": ["A", "B"], "match_type": "T20", "overs": 20, "balls_per_over": 6,
                "outcome": {"result": "no result"},
            },
            "innings": [
                {
                    "team": "A",
                    "overs": [
                        {"over": 0, "deliveries": [_ball(1, bowler="B1") for _ in range(6)]},
                        {"over": 1, "deliveries": [_ball(2, bowler="B2") for _ in range(4)]},
                        {"over": 2, "deliveries": [_ball(1, bowler="B1") for _ in range(6)]},
                    ],
                },
                {"team": "B", "super_over": True, "overs": [{"over": 0, "deliveries": [_ball(1, bowler="B1") for _ in range(6)]}]},
            ],
        }
        rep = bs.replay_innings(doc, 1)
        self.assertTrue(rep["interrupted"])
        self.assertTrue(rep["stopped_short"])
        self.assertEqual(rep["partial_overs"], [2])
        self.assertEqual(rep["total_legal_balls"], 16)
        self.assertIsNone(bs.replay_innings(doc, 2))  # super over skipped

    def test_state_matched_comparison_separates_pressure_buckets(self):
        # Build a standard T20 chase where:
        # - Overs 1-10: 70/4 (60 balls left, 91 needed -> RRR 9.10, WIH 6 -> bucket chase:rrr=9-12|wih=4-6)
        # - Overs 11-16: Tight bowls overs 11, 13 (12 balls, 8 runs, 1 wkt -> 4.0 rpo)
        #                Loose bowls overs 12, 14, 15, 16 (24 balls, 44 runs, 0 wkts -> 11.0 rpo)
        # - Overs 17-20: Tail cleanup (WIH=2, RRR 12+ -> separate bucket, must NOT contaminate Tight vs Loose!)
        overs = []
        for idx in range(10):
            balls = [_ball(1, bowler="Early") for _ in range(6)]
            balls[0] = _ball(2, bowler="Early")  # 7 runs/over -> 70 after 10
            if idx in (1, 3, 6, 8):
                balls[5] = _ball(0, bowler="Early", wickets=[{"player_out": f"B{idx}", "kind": "caught"}])
                balls[1] = _ball(2, bowler="Early")  # keep 7/over
            overs.append({"over": idx, "deliveries": balls})
        # Over 11 (Tight: 4/1), Over 12 (Loose: 12/0), Over 13 (Tight: 4/0), Over 14-16 (Loose: 12/0 each)
        # After over 10: 70/4, need 91 off 60 -> RRR 9.10, WIH 6 (in 9-12 | 4-6)
        overs.append({"over": 10, "deliveries": [
            _ball(1, bowler="Tight"), _ball(0, bowler="Tight", wickets=[{"player_out": "M1", "kind": "bowled"}]),
            _ball(1, bowler="Tight"), _ball(0, bowler="Tight"), _ball(1, bowler="Tight"), _ball(1, bowler="Tight"),
        ]})
        # Score 74/5, need 87 off 54 -> RRR 9.67, WIH 5 (still 9-12 | 4-6!)
        overs.append({"over": 11, "deliveries": [_ball(2, bowler="Loose") for _ in range(6)]})
        # Score 86/5, need 75 off 48 -> RRR 9.38, WIH 5 (still 9-12 | 4-6!)
        overs.append({"over": 12, "deliveries": [
            _ball(1, bowler="Tight"), _ball(1, bowler="Tight"), _ball(0, bowler="Tight"),
            _ball(1, bowler="Tight"), _ball(0, bowler="Tight"), _ball(1, bowler="Tight"),
        ]})
        # Score 90/5, need 71 off 42 -> RRR 10.14, WIH 5 (still 9-12 | 4-6!)
        for idx in (13, 14):
            overs.append({"over": idx, "deliveries": [_ball(2, bowler="Loose") for _ in range(6)]})
        # Drop 2 more wickets in over 16 so over 17 enters tail bucket (WIH=3, RRR 12+)
        overs.append({"over": 15, "deliveries": [
            _ball(0, bowler="Clean", wickets=[{"player_out": "M2", "kind": "lbw"}]),
            _ball(0, bowler="Clean", wickets=[{"player_out": "M3", "kind": "bowled"}]),
            _ball(0, bowler="Clean"), _ball(0, bowler="Clean"), _ball(0, bowler="Clean"), _ball(0, bowler="Clean"),
        ]})
        overs.append({"over": 16, "deliveries": [_ball(0, bowler="MopUp") for _ in range(6)]})
        overs.append({"over": 17, "deliveries": [_ball(0, bowler="MopUp") for _ in range(6)]})

        doc = {
            "info": {"teams": ["A", "B"], "match_type": "T20", "overs": 20, "balls_per_over": 6, "outcome": {"winner": "A"}},
            "innings": [{"team": "B", "target": {"runs": 161, "overs": 20}, "overs": overs}],
        }
        rep = bs.replay_innings(doc, 1)
        spells = bs.split_spells(rep)
        ranked = bs.compare_state_matched_spells(spells, min_legal_balls=12, min_peer_balls=12)
        tight = next(r for r in ranked if r["bowler"] == "Tight")
        self.assertEqual(tight["state_bucket"], "chase:rrr=9-12|wih=4-6")
        self.assertEqual(tight["economy"], 4.0)
        # Peers in chase:rrr=9-12|wih=4-6 are Loose (36 off 18) + Clean (0 off 6) = 36 off 24 -> 9.0 rpo;
        # MopUp (12 balls in wih=1-3) is isolated in its own bucket and never contaminates peer_legal_balls!
        self.assertEqual(tight["peer_legal_balls"], 24)
        self.assertEqual(tight["peer_economy"], 9.0)
        self.assertEqual(tight["economy_saved"], 5.0)
        self.assertEqual(tight["wickets"], 1)
        self.assertGreater(tight["mean_rrr_delta"], 0.0)
        self.assertFalse(any(r["bowler"] == "MopUp" for r in ranked))


if __name__ == "__main__":
    unittest.main()
