import hashlib
import json
import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from cricsheet_lakehouse import catalog, daily, insight_rank, insight_store, situations as s, story_lab, storycraft as sc


def ball(n=0, batter="Ann", bowler="Bea", **values):
    return dict(batter=batter, non_striker="Kay", bowler=bowler,
                runs={"batter": n, "total": n, "extras": 0}, **values)


def inning(*overs):
    return {"team": "A", "overs": [dict(over=i, deliveries=o) for i, o in enumerate(overs)]}


def fixture():
    return dict(team="A", opponent="B", gender="female", format="T20", competition="Cup",
                level="club", balls_per_over=6, date="2025-01-05")


def game():
    first = inning(*[[ball(0 if i % 2 == 0 else 2, bowler="Bea" if i%2 == 0 else "Joy")
                      for _ in range(6)] for i in range(20)])
    second = inning(*[[ball(0, batter="Bea", bowler="Ann") for _ in range(6)] for _ in range(20)])
    second.update(team="B", target=dict(runs=121, overs=20))
    return dict(info=dict(teams=["A", "B"], dates=["2025-01-01"], season=2025, venue="Ground",
                          event=dict(name="Cup"), gender="female", team_type="club", overs=20,
                          match_type="T20", balls_per_over=6, outcome=dict(winner="A"),
                          registry=dict(people={x: x.lower() for x in ("Ann", "Kay", "Bea", "Joy")})),
                innings=[first, second])


class Situations(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = sqlite3.connect(self.root / "analytics.sqlite", isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.executescript(catalog.SCHEMA)
        self.db.execute("INSERT INTO checkpoint VALUES(1,'','')")
        self.day = date(2025, 1, 5)
        self.rules = s.Rules()

    def test_config(self):
        path = self.root / "insight-rules.json"
        for obj in ({"bad": 1}, {"rebuild": 0}, {"duel_balls": True}, {"peer_innings": 1}):
            path.write_text(json.dumps(obj))
            with self.assertRaises(ValueError):
                s.Rules.load(self.root)
        path.write_text('{"drought": 18}')
        self.assertEqual(s.Rules.load(self.root).drought, 18)

    def test_legal_and_faced(self):
        wide = ball(extras={"wides": 1})
        wide["runs"].update(total=1, extras=1)
        no = ball(4, extras={"noballs": 1})
        no["runs"].update(total=5, extras=1)
        run = ball(4)
        run["runs"]["non_boundary"] = True
        rows = s.trace(inning([wide, no, run, ball()]), None)
        self.assertEqual([r["legal"] for r in rows], [0, 0, 0, 1])
        self.assertEqual([r["faced"] for r in rows], [False, True, True, True])
        self.assertEqual([r["hit"] for r in rows], [False, True, False, False])
        self.assertEqual(rows[-1]["score"], 10)
        self.assertFalse(s.trace(inning([wide], [no]), (6, 15, 20)))

    def test_targets(self):
        doc = game()
        self.assertEqual(s.windows(doc), (6, 15, 20))
        doc["innings"][1]["target"]["overs"] = 18
        self.assertIsNone(s.windows(doc))
        doc = game()
        doc["info"]["outcome"]["method"] = "D/L"
        self.assertIsNone(s.windows(doc))
        doc = game()
        doc["innings"][0]["penalty_runs"] = {"post": 1}
        self.assertIsNone(s.windows(doc))
        doc = game()
        doc["innings"][1]["target"]["runs"] = 120
        self.assertIsNone(s.windows(doc))
        doc = game()
        doc["innings"].append(dict(super_over=True))
        self.assertIsNone(s.windows(doc))

    def test_required_rate(self):
        rows = s.trace(inning([ball(4)] + [ball()]*5), (6, 15, 20))
        for r in rows:
            r.update(legal=r["legal"]+102, score=r["score"]+120, over=18)
        f, = s.chase_angles(rows, 156, (6, 15, 20))
        self.assertEqual((f["before"], f["after"]), (12, 16))
        self.assertIsNone(sc.assess(f))
        self.assertTrue(sc.assess(dict(f, after=17)))
        self.assertFalse(list(s.chase_angles(rows[:-1], 156, (6, 15, 20))))
        rows[2]["bowler"] = "Joy"
        self.assertFalse(list(s.chase_angles(rows, 156, (6, 15, 20))))

    def test_finishing_ball(self):
        rows = s.trace(inning([ball(6)]), None)
        rows[0].update(legal=119, over=20, score=167)
        f, = s.chase_angles(rows, 172, (6, 15, 20))
        self.assertEqual(f["need"], 5)
        self.assertIn("for six", sc.tell(dict(f, ref=dict(team="A", opponent="B")))[1])

    def test_dots_reset(self):
        out = ball(wickets=[dict(player_out="Ann", kind="bowled")])
        rows = s.trace(inning([ball(), ball(), ball(), out], [ball(), ball(bowler="Joy")]), None)
        self.assertEqual(s.dot_trials(rows), dict(one=1, one_out=0, three=1, three_out=1))
        out["wickets"][0]["kind"] = "run out"
        self.assertEqual(s.dot_trials(s.trace(inning([ball(), out]), None))["one_out"], 0)

    def test_recovery_and_drought(self):
        rows = s.trace(inning([ball()]*12 + [ball(4)]*3 + [ball(2)]*15), None)
        rows[0].update(fallen=3, score=32)
        change, release = s.batter_angles(rows, self.rules)
        self.assertEqual((change["early"], change["late"]), (12, 30))
        self.assertEqual((release["dots"], release["n"]), (12, 12))
        self.assertTrue(sc.assess(dict(release, dots=1)))
        self.assertFalse(list(s.batter_angles(rows, s.Rules(rebuild=18, drought=15))))

    def test_breaker(self):
        out = ball(bowler="New", wickets=[dict(player_out="Ann", kind="caught")])
        inn = inning([ball(4)]*6, [ball(6)]*6, [out])
        rows = s.trace(inn, None)
        fact, = s.stand_angles(inn, rows)
        self.assertEqual((fact["topic"], fact["runs"], fact["balls"]), ("breaker", 60, 13))
        out["bowler"] = "Bea"
        self.assertFalse(list(s.stand_angles(inn, s.trace(inn, None))))

    def test_equal_starts(self):
        rows = s.trace(inning([ball(1)]*15 + [ball(4, batter="Kay")]*4 +
                              [ball(0, batter="Kay")]*11), None)
        fact, = s.parallel_starts(rows, 15)
        self.assertEqual((fact["runs"], fact["other_runs"]), (15, 16))

    def test_rivalry_stability(self):
        samples = [dict(ref=dict(match_id=str(i)), n=10, runs=5, other_n=20, other_runs=30,
                        batter_id="a", bowler_id="b", player="Ann", bowler="Bea", dismissed=1)
                   for i in range(3)]
        def angles():
            return list(s.pooled({("rivalry",): samples}, self.rules))
        self.assertEqual(angles()[0]["stability"], [-1, -1])
        samples[0]["runs"] = 24
        self.assertFalse(angles())
        samples.pop()
        self.assertFalse(angles())

    def test_dot_association(self):
        samples = [dict(ref=dict(match_id=str(i)), one=20, one_out=1, three=10, three_out=2)
                   for i in range(3)]
        f, = s.pooled({("dot_risk",): samples}, self.rules)
        self.assertEqual((f["three"], f["three_out"]), (30, 6))
        self.assertIsNone(sc.assess(f))
        self.assertIsNotNone(sc.assess(dict(f, three_out=0)))

    def test_date_safe_peers(self):
        for i in range(14):
            doc = game()
            doc["info"]["dates"] = [f"2025-01-{i+1:02}"]
            if i == 0:
                doc["info"]["gender"] = "male"
            if i == 1:
                doc["info"]["event"]["name"] = "Other"
            raw = json.dumps(doc).encode()
            catalog.insert(self.db, str(i), raw, hashlib.sha256(raw).hexdigest())
        ref = dict(match_id="12", date="2025-01-13", competition="Cup", format="T20",
                   gender="female", level="club", innings=1)
        phase = dict(topic="era", start=1, end=6, runs=85, initial=0, initial_score=0)
        f, = s.peer_angle(self.db, ref, phase, s.Rules(peer_innings=10))
        self.assertEqual(len(f["peers"]), 10)
        self.assertTrue(all(p["date"] < ref["date"] for p in f["peers"]))
        self.assertIsNone(sc.assess(dict(f, ref=ref)))
        self.assertTrue(sc.assess(dict(f, ref=dict(ref, date="2025-01-12"))))
        self.assertFalse(list(s.peer_angle(self.db, ref, phase, self.rules)))

    def archive(self):
        folder = self.root / "landing" / "test"
        folder.mkdir(parents=True)
        raw = json.dumps(game()).encode()
        catalog.insert(self.db, "a", raw, hashlib.sha256(raw).hexdigest())
        path = folder / "source.zip"
        with ZipFile(path, "w") as z:
            z.writestr("a.json", raw)
        return path

    def test_replay_and_review(self):
        archive = self.archive()
        report = story_lab.run(self.root, ["a"], self.day, 1, player="Ann")
        item, = report["examples"]
        self.assertEqual(item["topic"], "duel")
        self.assertIn("**After**", story_lab.markdown(report))
        self.assertEqual(sc.critique(dict(item, summary="Invented numbers"), [], {})["decision"], "hold")
        self.assertEqual(sc.critique(item, [item], {})["decision"], "hold")
        self.assertEqual(sc.critique(dict(item, summary="A world record"), [], {})["decision"], "hold")
        with ZipFile(archive, "w") as z:
            z.writestr("a.json", b"{}")
        facts, status = s.research(self.db, [archive], {}, self.day, self.rules)
        self.assertFalse(facts)
        self.assertIn("withheld", status["status"])
        with self.assertRaises(ValueError):
            story_lab.run(self.root, ["a"], self.day, 1)

    def test_daily_feedback(self):
        self.archive()
        insight_store.refresh(self.root)
        with patch.object(daily, "india_today", return_value=self.day), patch.object(
                insight_rank, "india_today", return_value=self.day):
            def run():
                return daily.daily(self.root, [fixture()], self.day, 3)
            first = run()
            c = first["picks"][0]
            self.assertEqual(c["topic"], "duel")
            self.assertIn("Source matches", daily.page(first))
            self.assertFalse((self.root / "editorial-feedback.jsonl").exists())
            sc.record(self.root, c, "misleading")
            other = run()
            self.assertTrue(other["editorial_holds"])
            self.assertNotIn(c["editorial"]["key"], [i["editorial"]["key"] for i in other["picks"]])
            sc.record(self.root, c, "clear")
            self.assertEqual(run()["picks"][0]["summary"], c["summary"])
            with self.assertRaises(ValueError):
                sc.record(self.root, dict(c, summary="Altered"), "irrelevant")
        self.assertFalse((self.root / "owner-decisions.sqlite").exists())

    def test_reviewed_history(self):
        self.archive()
        insight_store.refresh(self.root)
        with patch.object(daily, "india_today", return_value=self.day), patch.object(
                insight_rank, "india_today", return_value=self.day):
            report = daily.daily(self.root, [fixture()], self.day, 3)
            with self.assertRaises(ValueError):
                sc.remember(self.root, dict(report, posting_day="2025-01-06"))
            sc.remember(self.root, report)
            with self.assertRaises(FileExistsError):
                sc.remember(self.root, report)
            self.assertFalse(insight_rank.reviewed_subjects(self.root, self.day))
        self.assertEqual(insight_rank.reviewed_subjects(self.root, date(2025, 1, 12)), {("match", "a")})
        self.assertFalse(insight_rank.reviewed_subjects(self.root, date(2025, 1, 13)))
        with patch.object(insight_rank, "india_today", return_value=date(2025, 1, 6)):
            ranked = insight_rank.shortlist(self.root, mix=True)
            self.assertEqual(ranked["reviewed_subjects_excluded"], 1)
            self.assertFalse(ranked["picks"])
            self.assertTrue(insight_rank.shortlist(self.root)["picks"])
        self.assertFalse((self.root / "owner-decisions.sqlite").exists())

    def test_recurring_feedback(self):
        rows = {k: dict(topic="rebuild", mark="unclear") for k in ("a", "b")}
        self.assertEqual(sc.preferences(rows), {"rebuild": -6})
        rows["a"]["mark"] = "clear"
        self.assertFalse(sc.preferences(rows))

    def test_profile_precedes_match(self):
        for i in range(5):
            doc = game()
            doc["info"]["dates"] = [f"2025-01-0{i+1}"]
            raw = json.dumps(doc).encode()
            catalog.insert(self.db, str(i), raw, hashlib.sha256(raw).hexdigest())
        ref = dict(fixture(), date="2025-01-04")
        label = s.profile(self.db, ref, "ann", self.rules)
        self.assertEqual(label["band"], "low")
        self.assertEqual([p["match_id"] for p in label["prior"]], ["0", "1", "2"])
        self.assertIsNone(s.profile(self.db, dict(ref, gender="male"), "ann", self.rules))
        self.assertIsNone(s.profile(self.db, ref, "ann", s.Rules(profile_balls=400)))

    def test_profile_minima(self):
        records = {}
        for i in range(3):
            for band in ("high", "low"):
                records[i, band] = dict(band=band, bowler="Pat", batter_id=f"{band}{i}",
                                        ref=dict(match_id=str(i), date="2025-01-10"),
                                        runs=6 if band == "low" else 18, n=8, prior=[])
        key = ("Cup", "female", "T20", "A", "Pat", 7, 15)
        f, = s.profile_angles({key: records}, self.rules)
        self.assertEqual(f["high_runs"], 54)
        self.assertIsNone(sc.assess(f))
        records[0, "high"]["prior"].append({"date": "2025-01-10"})
        self.assertIsNotNone(sc.assess(f))
        records[0, "high"]["n"] -= 1
        self.assertFalse(list(s.profile_angles({key: records}, self.rules)))

    def test_multiday_cutoff_and_source_integrity(self):
        doc = game()
        doc["info"].update(match_type="Test", dates=["2025-01-03", "2025-01-05"])
        raw = json.dumps(doc).encode()
        catalog.insert(self.db, "x", raw, hashlib.sha256(raw).hexdigest())
        with ZipFile(self.root / "test.zip", "w") as archive:
            archive.writestr("x.json", raw)
        with self.assertRaisesRegex(ValueError, "finishes"):
            s.research(self.db, [self.root / "test.zip"], {}, self.day, self.rules, specific={"x"})
        facts, report = s.research(self.db, [self.root / "test.zip"], {}, self.day, self.rules)
        self.assertFalse(facts)
        self.assertEqual(report["excluded"], ["x"])

    def test_duel_thresholds_and_reconciliation(self):
        self.archive()
        doc = game()
        rows = s.trace(doc["innings"][0], (6, 15, 20))
        people = doc["info"]["registry"]["people"]
        first, second = s.duel_rows(self.db, "a", 1, rows, people, (6, 15, 20))
        self.assertEqual(first["n"], sum(p["balls"] for p in first["splits"]))
        self.assertEqual(first["other_n"], second["n"])
        short = dict(first, n=12, dots=12)
        self.assertTrue(list(s.duel_angle(short, self.rules, "T20")))
        for fmt in ("Test", "ODI", "ODM", "MDM"):
            self.assertFalse(list(s.duel_angle(short, self.rules, fmt)))
        self.db.execute("UPDATE duels SET runs=1")
        self.assertFalse(list(s.duel_rows(self.db, "a", 1, rows, people, None)))

    def test_unchanged_key_across_wording(self):
        self.archive()
        result = story_lab.run(self.root, ["a"], self.day, 1)
        item, = result["examples"]
        variant = dict(item, variant=1-item["variant"])
        variant["headline"], variant["summary"], variant["angle"], variant["before_copy"] = (
            sc.tell(item["calculation"], variant["variant"]))
        self.assertEqual(sc.fingerprint(item), sc.fingerprint(variant))
        sc.record(self.root, item, "incorrect")
        variant["why_selected"] = variant["angle"]
        self.assertEqual(sc.critique(variant, [], sc.feedback(self.root))["decision"], "hold")

    def test_recent_angles_decay_and_legacy_history(self):
        folder = self.root / "idea-history"
        folder.mkdir()
        for i in (1, 2, 3, 4, 5):
            record = {"subjects": [["match", str(i)]],
                      "topics": ["counterattack", "squeeze", "duel"]}
            (folder / f"2025-01-0{i}.json").write_text(json.dumps(record))
        (folder / "2024-12-31.json").write_text('[["match","old"]]')
        seen, costs = insight_rank.review_history(self.root, self.day)
        self.assertEqual(costs, {"asking rate": 21, "duel": 21})
        self.assertIn(("match", "old"), seen)
        self.assertNotIn(("match", "5"), seen)
        self.assertEqual(insight_rank.review_history(self.root, date(2025,1,8))[1]["duel"], 3)
        self.assertFalse(insight_rank.review_history(self.root, date(2025,1,9))[1])
