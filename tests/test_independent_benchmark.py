import hashlib
import json
import sqlite3
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from cricsheet_lakehouse import editorial_rank, insight_rank
from cricsheet_lakehouse import flagship_insights as flagship
from cricsheet_lakehouse.flagship_insights import _dismissed_batters, _innings_hero
from cricsheet_lakehouse.research_cutoff import restrict
from cricsheet_lakehouse.situations import phase_angles
from examples.audit_pools import source_ids, verify_rank
from examples.benchmark_plan import STRATA, choose, write_once
from examples.benchmark_results import distribution, maxima
from examples.blind_review import RATINGS, build
from examples.check_recommendations import check_claim, check_scope
from examples.validate_deliveries import score


class ReplayTests(unittest.TestCase):
    def test_completed_matches_only(self):
        with (
            closing(sqlite3.connect(":memory:")) as db,
            closing(sqlite3.connect(":memory:")) as store,
        ):
            db.executescript("""
            CREATE TABLE matches(match_id TEXT, date TEXT,competition TEXT,season TEXT);
            CREATE TABLE match_dates(match_id TEXT, end_date TEXT);
            CREATE TABLE figures(match_id TEXT);
            INSERT INTO match_dates VALUES ('a','2020-02-01'),('b','2020-02-02'),
             ('c','2020-02-04'),('d',NULL),('e','2019-12-31');
            INSERT INTO matches SELECT match_id,'2020-01-30',NULL,NULL FROM match_dates;
            INSERT INTO matches VALUES ('unknown','2020-01-30',NULL,NULL);
            INSERT INTO figures SELECT match_id FROM matches;
            """)
            store.executescript("""
            CREATE TABLE latest(kind TEXT, subject TEXT);
            INSERT INTO latest VALUES ('match','a'),('match','b'),('match','c'),('career','a');
            """)
            restrict(db, store, "2020-02-02")
            for name in ("matches", "figures", "match_dates"):
                self.assertEqual(
                    db.execute(f"SELECT match_id FROM {name}").fetchall(), [("a",)]
                )
            self.assertEqual(
                store.execute("SELECT * FROM latest").fetchall(), [("match", "a")]
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM main.figures").fetchone()[0], 6
            )

    def test_unverified_calendar_and_milestones_rejected(self):
        for kwargs in (
            dict(achievements=[{}]),
            dict(scheduled=[{}]),
            dict(review_day=date(2020, 1, 2)),
        ):
            with self.assertRaisesRegex(ValueError, "Historical replay"):
                insight_rank.shortlist(Path(), replay_day=date(2020, 1, 1), **kwargs)

    def test_stratified_and_frozen_without_story_inputs(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute(
                "CREATE TABLE matches(date,match_id,team1,team2,gender,level,format,competition,balls_per_over)"
            )
            cases = [
                ("Test", "male"),
                ("ODI", "female"),
                ("ODI", "male"),
                ("IT20", "male"),
                ("IT20", "female"),
                ("IT20", "male"),
                ("MDM", "male"),
                ("T20", "female"),
                ("T20", "male"),
                ("Test", "female"),
                ("Test", "male"),
            ]
            for year in range(2021, 2025):
                for i, (fmt, gender) in enumerate(cases, 1):
                    dt = f"{year}-01-{i:02d}"
                    db.execute(
                        "INSERT INTO matches VALUES(?,?,?,?,?,?,?,?,?)",
                        (
                            dt,
                            dt,
                            "Scotland" if i == 4 else "A",
                            "B",
                            gender,
                            "club" if i in (7, 8, 9) else "international",
                            fmt,
                            "League",
                            6,
                        ),
                    )
            planned = choose(db, {"2021-01-01"})
            self.assertEqual(planned, choose(db, {"2021-01-01"}))
            self.assertEqual(len({f["date"] for f in planned}), 40)
            self.assertNotIn("2021-01-01", {f["date"] for f in planned})
            self.assertEqual(
                [f["date"].startswith("2024") for f in planned],
                [False] * 30 + [True] * 10,
            )
            self.assertEqual({f["stratum"] for f in planned[-10:]}, set(STRATA))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            write_once(path, planned)
            write_once(path, planned)
            with self.assertRaises(ValueError):
                write_once(path, planned[:-1])

    def test_nested_future_reference_and_rank_tampering(self):
        card = dict(
            date="2020-01-04",
            summary="A",
            score=1,
            points={"a": 1},
            matches=["a"],
            history={
                "format": {
                    "last": "2020-01-02",
                    "higher_ids": [[8, "2020-01-01", "b/1"]],
                }
            },
        )
        self.assertEqual(source_ids(card), {"a", "b"})
        self.assertIn(
            "cutoff",
            check_scope(card, "2020-01-05", {"a": "2020-01-04", "b": "2020-01-05"}),
        )
        rows = [(4, "2020-01-01", "a"), (5, "2020-01-02", "b")]
        record = dict(
            value=5,
            rank=2,
            prior=2,
            denominator=3,
            prior_ties=1,
            order="lowest",
            membership=hashlib.sha256(b"a\nb").hexdigest(),
            first=rows[0][1],
            last=rows[-1][1],
        )
        self.assertEqual(verify_rank(record, rows, True), [])
        self.assertEqual(verify_rank(record, rows[::-1], True), ["membership"])
        self.assertEqual(
            check_claim({"summary": "Best ever result"}, {}), "unqualified absolute"
        )


class CricketTests(unittest.TestCase):
    def test_bowling_percentile_cache_uses_venue_wicket_value(self):
        meta = dict(format="T20", level="club", gender="male", date="2019-01-01")
        model = Mock(
            quota=20, scope_par=162, canonical_format="T20", gender="male", tier="all"
        )
        model.venue_par.return_value = 160
        model.wicket_run_value.side_effect = [4.2, 5.5, 4.2]
        doc = {"info": {"match_type": "T20", "registry": {"people": {}}}, "innings": []}
        cache = {}
        with (
            patch.object(flagship, "windows", return_value=(6, 15, 20)),
            patch.object(flagship, "_competition_high_score"),
            patch.object(flagship, "_historical_batting_rae_dist") as bat,
            patch.object(flagship, "_historical_bowling_impact_dist") as bowl,
        ):
            for venue in ("Ground A", "Ground B", "Ground A"):
                doc["info"]["venue"] = venue
                flagship.detect_impact_above_expected(
                    None, meta, model, doc, dist_cache=cache
                )
            self.assertEqual(bat.call_count, 1)
            self.assertEqual([call.args[5] for call in bowl.call_args_list], [4.2, 5.5])

    def test_rotation_with_no_boundaries(self):
        over = {
            "deliveries": [
                dict(batter="AB"[i % 2], non_striker="BA"[i % 2], runs={"batter": 1})
                for i in range(6)
            ]
        }
        fact = next(
            phase_angles({"overs": [{}, over]}, [dict(over=2, valid=1)] * 6, (1, 2, 3))
        )
        self.assertEqual(
            (fact["topic"], fact["rotations"], fact["boundary_runs"]),
            ("rotation", 5, 0),
        )

    def test_dismissal_and_accounting(self):
        def ball(hit, **extras):
            return dict(
                batter="A",
                non_striker="B",
                bowler="W",
                extras=extras,
                runs=dict(batter=hit, total=hit + sum(extras.values())),
            )

        deliveries = [ball(0, wides=2), ball(4, noballs=1), ball(0, byes=2)]
        deliveries[-1]["wickets"] = [
            dict(kind="run out", player_out="B"),
            dict(kind="retired hurt", player_out="A"),
        ]
        inn = {"overs": [{"over": 0, "deliveries": deliveries}]}
        self.assertEqual(_dismissed_batters(inn), {"B"})
        self.assertEqual(
            _innings_hero({"innings": [inn]}, 1),
            dict(player="A", runs=4, balls=2, not_out=True),
        )
        totals, bat, bowl, duels, _, _ = score(inn)
        self.assertEqual(totals, (9, 1, 1))
        self.assertEqual((bat["A"]["balls"], bat["B"]["out"]), (2, 1))
        self.assertEqual((bowl["W"]["charge"], duels["A", "W"]["wickets"]), (7, 0))
        deliveries[0]["runs"]["total"] = 1
        with self.assertRaises(ValueError):
            score(inn)

    def test_scoring_requires_evidence(self):
        def points(topic, **kw):
            c = dict(
                kind="match",
                topic=topic,
                summary="Share 60%",
                date="2020-01-01",
                fixture_link=False,
                competition_link=False,
                **kw,
            )
            editorial_rank.assess(
                c, date(2020, 1, 10), {"weights": editorial_rank.WEIGHTS}
            )
            return c["points"]

        w = editorial_rank.WEIGHTS
        for topic, evidence in [
            ("multi_century", dict(prior_matches_with_combo=0)),
            ("losing_centuries", dict(unbeaten=True, days=10)),
        ]:
            attributes = dict(
                history={
                    "format": dict(prior=100, rank=1, prior_ties=0, denominator=101)
                },
                evidence=[evidence],
            )
            p = points(topic, **attributes)
            self.assertLess(p["relevance"], w["relevance"])
            self.assertLess(p["timeliness"], w["timeliness"])
            self.assertEqual(
                points(topic, matchup=True, **attributes)["relevance"], w["relevance"]
            )
        for value in (45, 59, 60, 61):
            p = points("batting_share", _lead=dict(runs=value, team_runs=100))
            self.assertEqual(p["storytelling"] == w["storytelling"], value >= 60)
        self.assertIn("all_five", maxima(dict(score=100, points=w), w))
        self.assertEqual(distribution(range(1, 21))["p95"], 19)


class BlindTests(unittest.TestCase):
    def test_blind_projection_and_separate_key(self):
        card = dict(
            topic="other",
            date="2020-01-01",
            summary="</script> & cricket",
            score=90234,
            selection_score=76543,
            series="Hidden series",
        )
        fixture = dict(date="2020-01-02", team="A", opponent="B", format="ODI")
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            reports = [
                dict(arm=a, picks=[dict(card, score=90234 + i)], fixture=fixture)
                for i, a in enumerate(("baseline", "current"))
            ]
            self.assertEqual(build(folder, reports, "test"), 1)
            html = (folder / "review.html").read_text(encoding="utf8")
            for secret in (
                "90234",
                "90235",
                "76543",
                "</script> & cricket",
                "Hidden series",
                '"baseline"',
                '"current"',
            ):
                self.assertNotIn(secret, html)
            self.assertEqual(len(RATINGS), 8)
            self.assertTrue(all(option in html for option in RATINGS))
            key = json.loads((folder / "key.json").read_text())
            self.assertEqual(len(next(iter(key.values()))), 2)
