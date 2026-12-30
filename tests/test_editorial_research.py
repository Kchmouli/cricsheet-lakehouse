import json
import sqlite3
import unittest
from collections import Counter
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse import catalog, flagship_insights, review, storycraft
from cricsheet_lakehouse import editorial_rank as ed
from cricsheet_lakehouse import record_research as rr

TODAY = date(2026, 12, 29)


def ball(n, ex=None, wicket=None):
    return {
        "batter": "A",
        "non_striker": "B",
        "bowler": "C",
        "extras": ex or {},
        "runs": {"total": n + sum((ex or {}).values()), "batter": n},
        "wickets": [{"kind": wicket}] if wicket else [],
    }


class ArchiveRules(unittest.TestCase):
    def test_model_record_label_requires_100_and_has_no_lookahead(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(catalog.SCHEMA)
        meta = {
            "competition": "Cup",
            "level": "club",
            "gender": "female",
            "format": "T20",
            "date": "2026-01-02",
            "match_id": "focus",
        }

        def put(mid, dt, end, runs):
            db.execute(
                """INSERT INTO matches(match_id,competition,level,gender,format,balls_per_over,date)
                          VALUES (?,'Cup','club','female','T20',6,?)""",
                (mid, dt),
            )
            db.execute("INSERT INTO match_dates VALUES (?,?)", (mid, end))
            db.execute(
                """INSERT INTO figures(match_id,number,player_id,batted,runs)
                          VALUES (?,1,'p',1,?)""",
                (mid, runs),
            )

        put("focus", meta["date"], meta["date"], 130)
        put("same", meta["date"], meta["date"], 150)
        put("after", "2026-01-03", "2026-01-03", 200)
        put("overlap", "2026-01-01", "2026-01-03", 170)
        for i in range(98):
            put(str(i), "2025-10-01", "2025-10-01", 40)
        self.assertIsNone(flagship_insights._competition_high_score(db, meta))
        put("other", "2025-12-01", "2025-12-01", 130)
        best, count, proof = flagship_insights._competition_high_score(db, meta)
        self.assertEqual(
            (best, count, proof["leaders"]), (130, 100, ["other/1/p", "focus/1/p"])
        )

    def test_legal_balls_extras_and_recovery(self):
        raw = {
            "overs": [
                {"over": 5, "deliveries": [ball(6)]},
                {
                    "over": 6,
                    "deliveries": [
                        ball(0, {"wides": 2}),
                        ball(4, {"noballs": 1}),
                        ball(0, {"byes": 1}),
                        ball(0, wicket="run out"),
                        ball(0, wicket="bowled"),
                    ],
                },
            ]
        }
        self.assertEqual(
            rr.recovery_stand(raw),
            {"pair": ["A", "B"], "runs_after_six": 8, "legal_balls": 3},
        )
        detail = rr.batting_detail(raw, "A")
        self.assertEqual(
            (detail["runs"], detail["balls"], detail["fours"], detail["sixes"]),
            (10, 5, 1, 1),
        )
        count = rr.passage(raw, 7, 7)
        self.assertEqual(
            (count["runs"], count["wickets"], count["longest_dot_sequence"]), (8, 2, 2)
        )
        self.assertEqual(count["bowlers"]["C"], {"runs": 7, "wickets": 1})
        self.assertEqual(count["most_wickets_within_12_balls"], 2)

    def test_windows_and_result_filters(self):
        cuts = {n: (n, 0, n * 6) for n in range(1, 7)}
        self.assertTrue(rr.complete(cuts, 1, 6))
        cuts[2] = (2, 0, 11)
        self.assertFalse(rr.complete(cuts, 1, 6))
        del cuts[2]
        self.assertFalse(rr.complete(cuts, 1, 6))
        game = {
            "canonical_format": "T20",
            "balls_per_over": 6,
            "result": "win",
            "winner": "A",
            "first_team": "A",
            "second_team": "B",
            "first_runs": 120,
            "second_runs": 90,
            "target_runs": 121,
            "method": None,
            "scheduled": 20,
            "target_overs": 20,
        }
        self.assertTrue(rr.standard(game))
        for change in (
            {"method": "D/L"},
            {"target_runs": 117},
            {"target_overs": 18},
            {"scheduled": 18},
            {"result": "tie"},
            {"second_runs": 120},
            {"winner": "B"},
            {"canonical_format": "Test"},
            {"balls_per_over": 5},
        ):
            self.assertFalse(rr.standard({**game, **change}))

    def test_history_excludes_same_day_overlap_and_later_results(self):
        history = rr.History(None, [], True)
        m = {
            "date": "2025-02-02",
            "competition": "X",
            "season": "2025",
            "level": "club",
            "venue_key": "A",
        }
        inn = {"team": "Red", "opponent": "Blue"}

        def obs(end, key, value):
            return dict(m, date="2025-01-30", end_date=end), inn, value, key

        pool = [
            obs("2025-02-01", "1", 100),
            obs("2025-02-02", "2", 110),
            obs("2025-02-04", "3", 130),
            obs("2025-02-01", "4", 102),
            obs("2025-02-01", "5", 99),
        ]
        r = history.compare(m, inn, 100, pool)["format"]
        self.assertEqual(
            (r["prior"], r["rank"], r["prior_ties"], r["denominator"]), (3, 2, 1, 4)
        )
        self.assertEqual(r["evidence_ids"], ["1", "4", "5"])
        self.assertIsNone(rr.rank(500, []))
        self.assertEqual(rr.rank(1, [(0, "2024-01-01", "A")], low=True)["rank"], 2)
        self.assertEqual(
            rr.positions([("A", "B"), ("A", "C"), ("X", "Y")]),
            {"A": "opener", "B": "opener", "C": 3, "X": None, "Y": None},
        )

    def test_bowling_team_and_scope(self):
        m = {
            "date": "2026-02-02",
            "competition": "X",
            "season": "2025",
            "level": "club",
            "venue_key": "A",
        }
        inn = {"team": "Red", "opponent": "Blue"}
        p = dict(m, date="2025-01-01", end_date="2025-01-01")
        pool = [
            (p, dict(inn, team="Yellow"), 5, "a"),
            (dict(p, competition="Z"), inn, 7, "b"),
        ]
        ranks = rr.History(None, [], False).compare(m, inn, 6, pool, bowling=True)
        self.assertNotIn("opposition", ranks)
        self.assertEqual((ranks["team"]["rank"], ranks["format"]["rank"]), (1, 2))


class EditorialRules(unittest.TestCase):
    def test_calendar_checks_each_revision(self):
        c = dict(
            self.candidate(),
            kind="fixture",
            story_id="s",
            source_revisions={"m": "abc"},
            evidence_matches=1,
        )
        self.assertTrue(ed.validate(c, {"m": "abc"}, TODAY))
        self.assertFalse(ed.validate(c, {"m": "old"}, TODAY))
        c["evidence_matches"] = 2
        self.assertFalse(ed.validate(c, {"m": "abc"}, TODAY))

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = ed.settings(self.root)

    def candidate(self, mid="m", topic="close_finish"):
        return {
            "subject": mid,
            "topic": topic,
            "kind": "archive",
            "rank": 1,
            "gender": "female",
            "format": "T20",
            "team": "Red",
            "competition": "Cup",
            "date": "2026-12-27",
            "matches": [mid],
            "category": "Archive",
            "summary": "Red needed 12 from 5 balls.",
            "headline": "Red won by one wicket",
            "angle": "Red reached 145 on the last ball.",
            "fixture_link": False,
            "competition_link": False,
            "evidence": [
                {
                    "sha256": "abc",
                    "match_id": mid,
                    "innings": 2,
                    "location": "A",
                    "level": "club",
                    "format": "T20",
                    "balls_per_over": 6,
                    "outcome": "Red won",
                }
            ],
            "history": {},
            "strength": 2,
        }

    def test_config_floor_no_model_or_thread_bonus(self):
        self.assertEqual(sum(self.config["weights"].values()), 100)
        for spec in (
            {"shares": {"simple": 100}},
            {"floor": True},
            {"weights": dict(ed.WEIGHTS, visual=-3)},
        ):
            (self.root / "editorial-ranking.json").write_text(json.dumps(spec))
            with self.assertRaises(ValueError):
                ed.settings(self.root)
        a, b = self.candidate(), self.candidate()
        b.update(deep_thread={"eligible": True, "card_count": 8}, critical_score=100)
        self.assertEqual(
            ed.assess(a, TODAY, self.config), ed.assess(b, TODAY, self.config)
        )
        self.assertEqual(a["points"], b["points"])
        self.assertLessEqual(a["score"], 100)
        self.assertEqual(
            ed.prepare(
                [self.candidate()],
                TODAY,
                {"m": "abc"},
                dict(self.config, floor=100),
                Counter(),
                Counter(),
            ),
            [],
        )

    def test_gate_scope_ties_and_missing_evidence(self):
        c = self.candidate()
        self.assertFalse(ed.validate(c, {}, TODAY))
        self.assertFalse(ed.validate(c, {"m": "other"}, TODAY))
        r = rr.rank(30, [(30, "2026-01-01", "a")])
        c["history"]["format"] = r
        valid = {"m": "abc"}
        self.assertFalse(ed.validate(c, valid, TODAY))
        r["qualification"] = "runs"
        self.assertTrue(ed.validate(c, valid, TODAY))
        r["prior_ties"] = 3
        self.assertFalse(ed.validate(c, valid, TODAY))
        r["prior_ties"] = 1
        r["last"] = c["date"]
        self.assertFalse(ed.validate(c, valid, TODAY))
        self.assertFalse(
            ed.validate(dict(self.candidate(), date="2026-12-29"), valid, TODAY)
        )
        self.assertFalse(
            ed.validate(
                dict(self.candidate(), comparison={"hits": 1, "sample": 5}),
                valid,
                TODAY,
            )
        )

    def test_route_diagnostics_follow_the_correct_candidate(self):
        first = self.candidate("m", topic="checkpoint_reversal")
        other = self.candidate("n", topic="return_spell_impact")
        diag = {}
        pool = ed.prepare(
            [first, other],
            TODAY,
            {"m": "abc", "n": "abc"},
            self.config,
            Counter(),
            Counter(),
            diag,
        )
        self.assertEqual(
            [c["route"] for c in pool], ["checkpoint_reversal", "return_spell_impact"]
        )
        self.assertEqual(diag["routes"][first["topic"]]["qualified"], 1)

    def test_variant_of_same_story_stays_in_library(self):
        config = {**self.config, "floor": 1}
        holds = Counter()
        candidates = [
            self.candidate("m", "big_stand"),
            self.candidate("n", "partnership"),
        ]
        candidates[0].update(
            headline="A and B added 122", summary="The two batters added 122 for Red."
        )
        candidates[1].update(
            headline="C and D added 130",
            summary="Blue scored 150, including this 130-run stand.",
            team="Blue",
        )
        pool = ed.prepare(
            candidates, TODAY, {"m": "abc", "n": "abc"}, config, Counter(), holds
        )
        diag = {"routes": {}}
        picks, library = ed.choose(
            pool,
            TODAY,
            config,
            {},
            holds,
            lambda c: c["subject"],
            lambda c: c["angle"],
            5,
            diag,
        )
        self.assertEqual((len(picks), len(library)), (1, 1))
        self.assertTrue(library[0]["outside_picks"]["repeated_story"])
        self.assertTrue(diag["only_repeated_stories"])
        self.assertEqual(
            ed.story_family("bowling_pair"), ed.story_family("opposing_spells")
        )

    def test_rejection_deduplication_and_interface(self):
        a, b = self.candidate(), self.candidate("x")
        extra = self.candidate(topic="team_streak")
        extra["summary"] = "Red won four straight."
        holds = Counter()
        pool = ed.prepare(
            [a, b, extra],
            TODAY,
            {"m": "abc", "x": "abc"},
            self.config,
            Counter(),
            holds,
        )
        picks, library = ed.choose(
            pool,
            TODAY,
            self.config,
            {storycraft.fingerprint(b): {"mark": "incorrect"}},
            holds,
            lambda x: x["subject"],
            lambda x: x["angle"],
            5,
        )
        self.assertEqual([p["subject"] for p in picks], ["m"])
        self.assertEqual(len(picks[0]["related"]), 1)
        self.assertFalse(library)
        self.assertTrue(holds)
        key = storycraft.fingerprint(a)
        a["display"] = {"headline": "<Red> won"}
        markup = review.ideas_panel(
            {
                "picks": picks,
                "posting_day": str(TODAY),
                "latest_catalog_date": a["date"],
                "queue_available": False,
            }
        )
        for text in (
            key,
            "researchView",
            "&lt;Red&gt;",
            'data-action="save"',
            'data-action="feedback"',
            'data-action="alternative"',
            "Other angles",
            "Advanced analytics",
            "On this day",
        ):
            self.assertIn(text, markup)
        self.assertNotIn("<Red>", markup)
        self.assertEqual(storycraft.fingerprint(a), key)


class StoryVariety(unittest.TestCase):
    def test_cross_generator_cost_is_capped(self):
        dims = ed.dimensions({"topic": "batting_share", "kind": "match", "summary": "A"})
        c = {"_dimensions": dims, "_costs": {}, "analysis_level": "comparison"}
        counts = Counter({("narrative", "individual batting"): 1})
        config = {"shares": ed.SHARES}
        self.assertEqual(ed.adjustments(c, counts, 1, config)["repeated narrative"], -6)
        counts["topic", "batting_share"] = 1
        self.assertNotIn("repeated narrative", ed.adjustments(c, counts, 1, config))
        counts["narrative", "individual batting"] = 4
        self.assertEqual(ed.adjustments(c, counts, 4, config)["repeated narrative"], -6)

    def test_context_respects_scope_ties_and_minimum(self):
        from cricsheet_lakehouse.daily import batting_context
        r = dict(rank=3, prior=4521, prior_ties=0, denominator=4522, order="highest")
        c = dict(topic="individual_score", history={"successful chase": r})
        self.assertIn("Third-highest score among 4,522", batting_context(c))
        r.update(rank=1, prior_ties=1)
        self.assertIn("Joint highest", batting_context(c))
        r.update(prior=49, denominator=50)
        self.assertEqual(batting_context(c), "")
        r.update(prior=5795, denominator=5796, prior_ties=0)
        c.update(topic="losing_score", competition="BBL", history={"competition losing scores": r})
        self.assertIn("5,796 recorded individual BBL innings in defeat", batting_context(c))

    def test_preview_only_trims_exact_opening(self):
        from cricsheet_lakehouse.daily import preview_text
        self.assertEqual(preview_text("A won", "A won. B fell short."), "B fell short.")
        self.assertEqual(preview_text("A won", "A won by ten."), "A won by ten.")

    def test_multi_century_detection_and_bilateral_tour_guard(self):
        from cricsheet_lakehouse import daily, insight_rank, record_research

        self.assertFalse(record_research._is_tournament("India Women tour of South Africa"))
        self.assertTrue(record_research._is_tournament("Big Bash League"))
        r_tour = dict(rank=1, prior=57, prior_ties=0, denominator=58, order="highest")
        self.assertEqual(
            daily.batting_context(
                {
                    "topic": "losing_score",
                    "competition": "India Women tour of South Africa",
                    "history": {"competition losing scores": r_tour},
                }
            ),
            "",
        )
        r_chase = dict(rank=3, prior=4521, prior_ties=0, denominator=4522, order="highest")
        ctx = daily.batting_context(
            {
                "topic": "individual_score",
                "gender": "female",
                "format": "T20",
                "evidence": [{"level": "international"}],
                "history": {"successful chase": r_chase},
            }
        )
        self.assertIn("women's T20I innings in successful chases", ctx)

        # High-share winning chase leads with percentage contribution
        data = {
            "teams": ["Uganda", "United Arab Emirates"],
            "result": "win",
            "winner": "United Arab Emirates",
            "innings": [
                {"team": "Uganda", "runs": 96, "wickets": 10, "balls": 169},
                {"team": "United Arab Emirates", "runs": 101, "wickets": 1, "balls": 81},
            ],
        }
        story_text, _ = insight_rank.daily_story(
            data,
            {
                "topic": "batting_share",
                "team": "United Arab Emirates",
                "summary": "T Suri scored 75 off 48",
                "runs": 75,
                "balls_faced": 48,
                "team_runs": 101,
            },
        )
        self.assertIn("74.3% of United Arab Emirates’ 101", story_text)
        self.assertIn("Everyone else, including extras, added 26.", story_text)

        # Multi-century editorial validation and rendering without "innings None"
        mc = {
            "kind": "archive",
            "topic": "multi_century",
            "category": "Archive research",
            "rank": 1,
            "subject": "m1",
            "gender": "female",
            "format": "ODI",
            "competition": "Series",
            "date": "2026-12-20",
            "team": "Australia",
            "headline": "Three centuries in one match as Australia beat Sri Lanka",
            "summary": "Ellyse Perry (115* off 117), Phoebe Litchfield (110 off 97) and Harshitha Madavi (109 off 109) all hit centuries. Australia 332/5; Sri Lanka 281/9.",
            "angle": "Only 5 of 626 earlier recorded women's ODI matches had 3 or more centuries.",
            "why_selected": "Only 5 of 626 earlier recorded women's ODI matches had 3 or more centuries.",
            "visual": "Compare each centurion's score alongside both innings totals.",
            "history": {
                "format": {
                    "value": 3, "order": "highest", "rank": 2, "prior": 626,
                    "denominator": 627, "prior_ties": 4, "first": "2005-03-22",
                    "last": "2026-12-18", "coverage": "available archive",
                    "membership": "abc", "qualification": record_research.QUALIFICATIONS["multi_century"],
                }
            },
            "evidence": [
                {
                    "match_id": "m1", "sha256": "h1", "innings": None,
                    "location": "Ground", "level": "international", "format": "ODI",
                    "balls_per_over": 6, "outcome": "Australia won",
                    "centuries": [
                        {"team": "Australia", "display_name": "Ellyse Perry", "runs": 115, "balls": 117, "not_out": True, "fours": 10, "sixes": 1},
                        {"team": "Australia", "display_name": "Phoebe Litchfield", "runs": 110, "balls": 97, "not_out": False, "fours": 15, "sixes": 1},
                        {"team": "Sri Lanka", "display_name": "Harshitha Madavi", "runs": 109, "balls": 109, "not_out": False, "fours": 12, "sixes": 0},
                    ],
                }
            ],
            "matches": ["m1"],
            "fixture_link": False,
            "competition_link": False,
            "strength": 3,
            "points": {},
            "adjustments": {},
            "selection_score": 90,
        }
        self.assertTrue(ed.validate(mc, {"m1": "h1"}, date(2026, 12, 29)))
        ed.assess(mc, date(2026, 12, 29), {"weights": ed.WEIGHTS, "shares": ed.SHARES, "floor": 52})
        self.assertEqual(mc["analysis_level"], "simple")
        self.assertEqual(mc["points"]["significance"], 15)
        html = daily.pick_html(1, mc, compact=True)
        self.assertIn("Centuries in this match", html)
        self.assertNotIn("innings None", html)
        # Plain-English rank description (replaces terse 'Rank 2 of 627, 4 ties')
        self.assertIn("Rank 2 of 627. 1 earlier result was higher. 4 earlier ties", html)
        # Milestone priority tiers & lag warning
        self.assertEqual(daily.milestone_priority("runs", 1000), "high")
        self.assertEqual(daily.milestone_priority("wickets", 50), "high")
        self.assertEqual(daily.milestone_priority("catches", 50), "medium")
        self.assertEqual(daily.milestone_priority("Player of the Match awards", 5), "low")
        lag_html = review.ideas_panel(
            {
                "picks": [],
                "posting_day": "2026-12-30",
                "latest_catalog_date": "2026-12-21",
                "queue_available": True,
                "milestones": [
                    {
                        "player": "Daniel Sams", "team": "Sydney Thunder",
                        "priority": "high", "gap": 1, "target": 1000, "metric": "runs",
                        "competition": "Big Bash League", "matches": 102,
                        "first": "2018-12-21", "last": "2026-12-20",
                        "double_context": "Would become the first player in recorded Big Bash League matches to reach 1,000 runs and 100 wickets.",
                    }
                ],
            }
        )
        self.assertIn("9 days behind", lag_html)
        self.assertIn("HIGH · Daniel Sams", lag_html)
        self.assertIn("Hold these leads", lag_html)
        self.assertNotIn("first player in recorded Big Bash League matches", lag_html)

    def test_fixture_matchups_active_gate_baseline_and_views(self):
        from cricsheet_lakehouse import daily, insight_rank

        db = sqlite3.connect(":memory:")
        db.executescript(
            """
            CREATE TABLE matches(match_id TEXT, date TEXT, competition TEXT, level TEXT, format TEXT, gender TEXT, sha256 TEXT);
            CREATE TABLE innings(match_id TEXT, number INTEGER, forfeited INTEGER);
            CREATE TABLE figures(match_id TEXT, number INTEGER, team TEXT, opponent TEXT, player_id TEXT, player TEXT);
            CREATE TABLE duels(match_id TEXT, number INTEGER, batter_id TEXT, bowler_id TEXT, bowler TEXT, runs INTEGER, balls INTEGER, dismissals INTEGER);
            CREATE TABLE lineup_conflicts(match_id TEXT, player_id TEXT);
            """
        )
        pair = ("female", "T20", "international", 6, None, ("india", "south africa"))
        pairs = {}
        valid = {}
        # 4 meetings between SA and IND (2025-2026) where Batter B1 faces Bowler W1 (4 outs in 24 balls)
        # and Bowler W2 (60 runs off 30 balls, 0 outs), plus inactive W_OLD (last played 2023) and thin W_THIN (12 balls).
        for idx, day in enumerate(("2025-05-01", "2025-08-10", "2026-04-20", "2026-06-15"), 1):
            mid = f"m{idx}"
            pairs[mid] = pair
            valid[mid] = f"h{idx}"
            db.execute("INSERT INTO matches VALUES (?,?,?,?,?,?,?)", (mid, day, "Series", "international", "T20", "female", f"h{idx}"))
            db.execute("INSERT INTO innings VALUES (?,1,0)", (mid,))
            db.execute("INSERT INTO figures VALUES (?,1,'South Africa','India','b1','L Wolvaardt')", (mid,))
            db.execute("INSERT INTO figures VALUES (?,1,'India','South Africa','w1','SR Patil')", (mid,))
            db.execute("INSERT INTO figures VALUES (?,1,'India','South Africa','w2','R Singh')", (mid,))
            db.execute("INSERT INTO figures VALUES (?,1,'India','South Africa','wthin','Thin Bowler')", (mid,))
            db.execute("INSERT INTO duels VALUES (?,1,'b1','w1','SR Patil',6,6,1)", (mid,))
            db.execute("INSERT INTO duels VALUES (?,1,'b1','w2','R Singh',15,8,0)", (mid,))
            db.execute("INSERT INTO duels VALUES (?,1,'b1','wthin','Thin Bowler',2,3,1)", (mid,))
        # Extra 5th meeting where B1 did NOT face W1 (must NOT pollute W1's 'in those games' baseline!)
        pairs["m5"] = pair
        valid["m5"] = "h5"
        db.execute("INSERT INTO matches VALUES ('m5','2026-07-01','Series','international','T20','female','h5')")
        db.execute("INSERT INTO innings VALUES ('m5',1,0)")
        db.execute("INSERT INTO figures VALUES ('m5',1,'South Africa','India','b1','L Wolvaardt')")
        db.execute("INSERT INTO figures VALUES ('m5',1,'India','South Africa','w2','R Singh')")
        db.execute("INSERT INTO duels VALUES ('m5',1,'b1','w2','R Singh',40,20,0)")
        # Inactive bowler W_OLD played 4 games in 2023 only (outside 540-day active window).
        for idx, day in enumerate(("2023-01-01", "2023-02-01", "2023-03-01", "2023-04-01"), 6):
            mid = f"m{idx}"
            pairs[mid] = pair
            valid[mid] = f"h{idx}"
            db.execute("INSERT INTO matches VALUES (?,?,?,?,?,?,?)", (mid, day, "Series", "international", "T20", "female", f"h{idx}"))
            db.execute("INSERT INTO innings VALUES (?,1,0)", (mid,))
            db.execute("INSERT INTO figures VALUES (?,1,'South Africa','India','b1','L Wolvaardt')", (mid,))
            db.execute("INSERT INTO figures VALUES (?,1,'India','South Africa','wold','Old Bowler')", (mid,))
            db.execute("INSERT INTO duels VALUES (?,1,'b1','wold','Old Bowler',4,7,1)", (mid,))

        found = list(insight_rank.fixture_matchups(db, pairs, date(2026, 12, 29)))
        self.assertEqual(len(found), 2)
        by_edge = {m["evidence"][0]["edge"]: m for m in found}
        self.assertIn("bowler", by_edge)
        self.assertIn("batter", by_edge)
        bowler_m = by_edge["bowler"]
        # Exact same-games baseline: only m1..m4 (W2 60/32 + WTHIN 8/12 = 68 off 44, NOT m5's 40/20!).
        self.assertEqual(bowler_m["evidence"][0]["other_runs"], 68)
        self.assertEqual(bowler_m["evidence"][0]["other_balls"], 44)
        self.assertNotIn("Old Bowler", " ".join(m["headline"] for m in found))
        self.assertNotIn("Thin Bowler", " ".join(m["headline"] for m in found))
        cfg = {"weights": ed.WEIGHTS, "shares": ed.SHARES, "floor": 52}
        for m in found:
            self.assertTrue(ed.validate(m, valid, date(2026, 12, 29)))
            ed.assess(m, date(2026, 12, 29), cfg)
            v = ed.views(m)
            self.assertIn("Upcoming fixtures", v)
            self.assertIn("Player matchups", v)
            m["why_selected"] = m["angle"]
            m["adjustments"] = {}
            m["selection_score"] = m["score"]
            html = daily.pick_html(1, m, compact=True)
            self.assertIn("Active players (last 18 months)", html)

    def test_drought_comeback_validation_and_rendering(self):
        from cricsheet_lakehouse import daily, record_research

        item = {
            "kind": "archive",
            "topic": "drought_comeback",
            "category": "Archive research",
            "rank": 1,
            "subject": "m1513739",
            "gender": "female",
            "format": "T20",
            "competition": "Sri Lanka Women tour of India",
            "date": "2025-12-30",
            "team": "Sri Lanka",
            "player_id": "53068b45",
            "headline": "Hasini Perera hit a maiden recorded women's T20I fifty (65 off 42) in innings 70",
            "summary": "Hasini Perera made 65 off 42 as an opener against India after 69 consecutive recorded women's T20I innings below 50 since 2014-04-01.",
            "angle": "Only 3 of 294 earlier recorded women's T20I fifties ending a 10+ innings wait followed a longer drought.",
            "why_selected": "Only 3 of 294 earlier recorded women's T20I fifties ending a 10+ innings wait followed a longer drought.",
            "visual": "Plot innings scores across the drought up to this breakthrough fifty.",
            "history": {
                "format": {
                    "value": 69, "order": "highest", "rank": 4, "prior": 294,
                    "denominator": 295, "prior_ties": 0, "first": "2012-09-26",
                    "last": "2025-11-30", "coverage": "available archive",
                    "membership": "xyz", "qualification": record_research.QUALIFICATIONS["drought_comeback"],
                }
            },
            "evidence": [
                {
                    "match_id": "m1513739", "sha256": "h1", "innings": 2,
                    "location": "Ground", "level": "international", "format": "IT20",
                    "balls_per_over": 6, "outcome": "India won",
                    "drought_length": 69, "maiden_fifty": True,
                    "higher_droughts": [
                        {"player": "Maddy Green", "drought": 80, "maiden": True, "runs": 62, "team": "New Zealand", "opponent": "Australia", "date": "2025-03-26", "match_id": "1443576"},
                    ],
                }
            ],
            "matches": ["m1513739"],
            "fixture_link": False,
            "competition_link": False,
            "anniversary": True,
            "strength": 3,
            "points": {},
            "adjustments": {},
            "selection_score": 89,
        }
        self.assertTrue(ed.validate(item, {"m1513739": "h1"}, date(2026, 12, 29)))
        ed.assess(item, date(2026, 12, 29), {"weights": ed.WEIGHTS, "shares": ed.SHARES, "floor": 52})
        self.assertEqual(item["analysis_level"], "simple")
        self.assertEqual(item["series"], "Did You Know?")
        self.assertIn("Series: Did You Know?", ed.views(item))
        self.assertGreaterEqual(item["score"], 85)
        html = daily.pick_html(1, item, compact=True)
        self.assertIn("Did You Know?", html)
        self.assertIn("Longest comparable droughts", html)
        self.assertIn("Maddy Green", html)

    def test_editorial_series_mapping_and_panel_summary(self):
        self.assertEqual(ed.series({"topic": "multi_century", "kind": "archive"}), "Did You Know?")
        self.assertEqual(ed.series({"topic": "player_matchup", "kind": "matchup"}), "Behind the Numbers")
        self.assertEqual(ed.series({"topic": "turning_point_wpa", "kind": "critical"}), "Beyond the Scorecard")
        panel = review.ideas_panel(
            {
                "picks": [
                    {
                        "kind": "archive", "topic": "multi_century", "category": "Archive research",
                        "subject": "m1", "date": "2026-12-20", "competition": "Series",
                        "gender": "female", "format": "ODI", "headline": "H", "summary": "S",
                        "why_selected": "W", "points": {}, "adjustments": {}, "selection_score": 90,
                        "score": 90, "analysis_level": "simple", "series": "Did You Know?",
                        "history": {}, "evidence": [{"location": "G", "level": "international", "format": "ODI", "balls_per_over": 6, "outcome": "A won"}],
                        "views": ["Series: Did You Know?"],
                    }
                ],
                "posting_day": "2026-12-30",
                "latest_catalog_date": "2026-12-21",
                "queue_available": True,
            }
        )
        self.assertIn("Series mix (picks): Did You Know? 1", panel)
        self.assertIn("Series: Beyond the Scorecard", panel)
