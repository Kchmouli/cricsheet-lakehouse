import sqlite3
import unittest
from copy import deepcopy

from cricsheet_lakehouse import league_desk as desk


def sample():
    return dict(
        provider="local",
        source="season",
        revision="1",
        retrieved="2024-01-03T00:00:00Z",
        rights="local-retention-confirmed",
        competition="Example",
        season="24",
        gender="female",
        format="T20",
        matches=[
            dict(
                id="a",
                teams=["A", "B"],
                date="2024-01-02",
                winner="A",
                status="final",
                innings=[
                    dict(team=t, runs=r, balls=120, wickets=4)
                    for t, r in zip("AB", [150, 123])
                ],
            )
        ],
    )


class Desk(unittest.TestCase):
    def test_reconstructed_bonus_and_head_to_head(self):
        d = sample()
        d.update(
            calculated_table=True,
            standard_table=dict(
                legal_balls=120, win_points=4, max_win_bonus=1, head_to_head=True
            ),
        )
        d["matches"] = []
        for n, (winner, loser, margin, bonus) in enumerate(
            [("A", "B", 1, 0), ("B", "C", 60, 0), ("C", "A", 40, 1)]
        ):
            d["matches"].append(
                dict(
                    id=str(n),
                    teams=[winner, loser],
                    date="2024-01-02",
                    status="final",
                    winner=winner,
                    method="standard",
                    card_source="https://example.org",
                    winner_bonus=bonus,
                    innings=[
                        dict(team=t, runs=r, balls=120, wickets=4)
                        for t, r in [(winner, 160), (loser, 160 - margin)]
                    ],
                )
            )
        desk.check(d)
        table = desk.standings(d)
        self.assertEqual([r[0] for r in table], ["C", "A", "B"])
        self.assertEqual(table[0][3], 5)
        self.assertLess(table[1][-1], table[2][-1])
        del d["matches"][0]["winner_bonus"]
        with self.assertRaisesRegex(ValueError, "bonus"):
            desk.check(d)

    def test_partial_figures_never_supply_full_cards(self):
        d = sample()
        m = d["matches"][0]
        m["card_source"] = "https://example.org"
        m["innings"][0]["selected"] = {
            "bat": dict(label="A Player", id="p", figures=[35, 23]),
            "bowl": dict(label="B Player", figures=[24, 16, 2]),
        }
        desk.check(d)
        rows = desk.reconcile(d, {})
        self.assertEqual(desk.eligible(rows, True), ["results", "innings totals"])
        self.assertFalse(list(desk.player_summary(rows, {})))
        self.assertIn("source name", list(desk.player_lines(m["innings"][0], {}))[1])
        replacement = deepcopy(m)
        replacement["innings"][0]["players"] = {"p": 34}
        self.assertIn("1.selected.bat", desk.compare(replacement, m))
        m["innings"][0]["selected"]["bowl"]["figures"] = [24, 16, 5]
        with self.assertRaisesRegex(ValueError, "bowling"):
            desk.check(d)

    def test_points_and_all_out_quota(self):
        d = sample()
        d["standard_table"] = dict(legal_balls=120, win_points=4)
        d["matches"][0].update(method="standard")
        d["matches"][0]["innings"][1].update(wickets=10, balls=90)
        d["table"] = [["A", 1, 1, 4, 1.35], ["B", 1, 0, 0, -1.35]]
        desk.check(d)
        for column, value in ((3, 2), (4, 0.7)):
            bad = deepcopy(d)
            bad["table"][0][column] = value
            with self.assertRaises(ValueError):
                desk.check(bad)
        d["matches"][0]["method"] = "DLS"
        with self.assertRaises(ValueError):
            desk.check(d)

    def test_inbox_atomic_retry(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        desk.ingest(db, sample())
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "a.json").write_text(json.dumps(dict(sample(), source="new")))
            (folder / "b.json").write_text("{")
            with self.assertRaisesRegex(ValueError, "b.json"):
                desk.import_inbox(db, folder)
            self.assertEqual(desk.snapshots(db, sample()["retrieved"]), [sample()])
            (folder / "b.json").write_text(json.dumps(sample()))
            for _ in range(2):
                desk.import_inbox(db, folder)
            self.assertEqual(
                db.execute("select count(*) from snapshots").fetchone()[0], 2
            )

    def test_probe_scope(self):
        d = dict(sample(), source="https://example.com/season")
        other = dict(d, gender="male")
        self.assertEqual(len(desk.expected_results([d, d, other])), 2)
        bad = deepcopy(d)
        bad["matches"][0]["winner"] = "B"
        with self.assertRaises(ValueError):
            desk.expected_results([d, bad])

    def test_bowling_reconciliation(self):
        d = sample()
        i = d["matches"][0]["innings"][0]
        i.update(
            bowling={"a": [90, 112, 2], "b": [30, 36, 1]}, uncharged=2, other_wickets=1
        )
        desk.check(d)
        for field, value in (
            ("uncharged", 1),
            ("other_wickets", 0),
            ("balls", 119),
            ("runs", 151),
        ):
            bad = deepcopy(d)
            bad["matches"][0]["innings"][0][field] = value
            with self.assertRaises(ValueError):
                desk.check(bad)
        i.update(players={"a": 40, "c": 45, "d": 25, "e": 30, "f": 8}, extras=2)
        with self.assertRaisesRegex(ValueError, "both sides"):
            desk.check(d)

    def test_supplementary_revision_keeps_result_clock(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        d = sample()
        desk.ingest(db, d)
        later = dict(
            d,
            provider="variant",
            revision="2",
            retrieved="2024-01-05T12:00:00Z",
            results_observed=d["retrieved"],
        )
        desk.ingest(db, later)
        aliases = {"variant": "local"}
        self.assertEqual(desk.snapshots(db, d["retrieved"], aliases), [d])
        self.assertEqual(len(desk.snapshots(db, later["retrieved"])), 2)
        merged = desk.snapshots(db, later["retrieved"], aliases)
        self.assertEqual(len(merged), 1)
        self.assertTrue(desk.holds(merged[0], later["retrieved"], {}, []))

    def test_player_gates(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table lineups(player_id,player)")
        db.executemany(
            "insert into lineups values (?,?)", [("a", "Bowler"), ("b", "Batter")]
        )
        rows = desk.reconcile(sample(), {})
        innings = rows[0]["match"]["innings"]
        innings[0].update(players={"b": 90}, bowling={"a": [24, 16, 2]})
        labels = desk.card_status(db, rows, {})
        self.assertFalse(list(desk.player_summary(rows, labels)))
        innings[1].update(players={"a": 10}, bowling={"b": [24, 30, 1]})
        labels = desk.card_status(db, rows, {})
        self.assertIn("Bowler 2", list(desk.player_summary(rows, labels))[1])
        innings[1]["players"] = {"missing": 10}
        desk.card_status(db, rows, {})
        self.assertFalse(desk.eligible(rows, True))
        self.assertFalse(list(desk.player_summary(rows, labels)))

    def test_shared_fields_and_three_sources(self):
        d = sample()
        m = d["matches"][0]
        m["method"] = "DLS"
        thin = dict(m, method="D/L")
        del thin["innings"]
        self.assertFalse(desk.compare(m, thin))
        self.assertEqual(desk.compare(m, dict(thin, method="standard")), ["method"])
        revised = deepcopy(m)
        revised["innings"][1]["runs"] += 1
        row = desk.reconcile(dict(d, matches=[thin]), {}, [m, revised])[0]
        self.assertEqual(row["issues"], ["2.runs"])

    def test_stale_unreported_and_disputed_tables(self):
        d = sample()
        d["table"] = [["A", 1, 1, 2, 1.2], ["B", 1, 0, 0, -1.2]]
        stamp = d["retrieved"]
        self.assertFalse(desk.holds(d, stamp, {}, []))
        self.assertTrue(desk.holds(d, "2024-01-04T00:00:01Z", {}, []))
        self.assertTrue(desk.holds(d, stamp, {("2024-01-01", ("A", "B")): []}, []))
        other = deepcopy(d)
        other["table"][0][-1] = 1.3
        self.assertTrue(desk.holds(d, stamp, {}, [other]))

    def test_revision_cannot_silently_drop_final(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        d = sample()
        desk.ingest(db, d)
        d.update(revision="2", retrieved="2024-01-04T00:00:00Z")
        d["matches"][0]["date"] = "2024-01-03"
        desk.ingest(db, d)
        latest = desk.snapshots(db, d["retrieved"])[0]
        self.assertEqual(latest["missing_previous"], 1)
        self.assertTrue(desk.holds(latest, d["retrieved"], {}, []))
        db.execute("UPDATE snapshots SET body='{}' WHERE revision='2'")
        with self.assertRaisesRegex(ValueError, "digest"):
            desk.snapshots(db, d["retrieved"])

    def test_api_and_completion(self):
        import io
        from unittest.mock import MagicMock, patch

        data = sample()
        with self.assertRaises(ValueError):
            desk.cricketdata(data)
        del data["matches"][0]["innings"]
        response = MagicMock()
        response.__enter__.return_value = io.BytesIO(
            b'{"status":"success","data":[{"id":"a","matchEnded":true,"date":"2024-01-02","matchWinner":"B","teams":["A","B"]}]}'
        )
        with (
            patch.dict(desk.os.environ, CRICKETDATA_KEY="test"),
            patch.object(desk, "urlopen", return_value=response),
        ):
            out = desk.cricketdata(data)
        self.assertEqual(out["matches"][0]["winner"], "B")
        out["matches"][0]["completed"] = "2099-01-01T12:00:00Z"
        with self.assertRaises(ValueError):
            desk.check(out)

    def test_preview(self):
        d = sample()
        m = d["matches"][0]
        del m["winner"], m["innings"]
        m["status"] = "scheduled"
        desk.check(d)
        self.assertEqual(desk.eligible(desk.reconcile(d, {}), True), ["preview"])
        with self.assertRaises(ValueError):
            desk.check(dict(d, finished=True))

    def test_revisions(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        d = sample()
        desk.ingest(db, d)
        desk.ingest(db, d)
        self.assertEqual(db.execute("select count(*) from snapshots").fetchone()[0], 1)
        d["matches"][0]["innings"][0]["runs"] = 160
        with self.assertRaises(ValueError):
            desk.ingest(db, d)
        d.update(revision="2", retrieved="2024-01-04T00:00:00Z")
        desk.ingest(db, d)
        self.assertEqual(desk.snapshots(db, "2024-01-04T02:00:00+05:30"), [sample()])
        self.assertEqual(desk.snapshots(db, d["retrieved"]), [d])
        d["matches"][0]["innings"].pop()
        with self.assertRaises(ValueError):
            desk.ingest(db, d)
        self.assertEqual(desk.snapshots(db, "2024-01-01T00:00:00Z"), [])

    def test_duplicate_and_standings(self):
        d = sample()
        d["matches"] *= 2
        with self.assertRaises(ValueError):
            desk.check(d)
        with self.assertRaises(ValueError):
            desk.check(dict(sample(), table=[["A", 1, 0, 0, 0], ["B", 1, 1, 2, 0]]))
        with self.assertRaises(ValueError):
            desk.utc("2024-01-01")
        with self.assertRaises(ValueError):
            desk.check(dict(sample(), rights="unknown"))

    def test_replacement(self):
        d = sample()
        m = deepcopy(d["matches"][0])
        k = desk.identity(m)
        pending = desk.reconcile(d, {})
        self.assertEqual(desk.eligible(pending, True), ["results", "innings totals"])
        self.assertFalse(desk.eligible(pending, False))
        self.assertFalse(desk.eligible([], True))
        self.assertEqual(desk.reconcile(d, {k: [m]})[0]["state"], "Cricsheet")
        self.assertTrue(desk.reconcile(d, {k: [m, m]})[0]["issues"])
        m["innings"][0]["balls"] = 115
        self.assertEqual(desk.reconcile(d, {k: [m]})[0]["issues"], ["1.balls"])
        self.assertFalse(desk.eligible(desk.reconcile(d, {}, [m]), True))

    def test_identity(self):
        d = sample()
        d["matches"][0]["innings"][0].update(players={"a": 149}, extras=1)
        d["aliases"] = {"player": {"a": "p1"}}
        m = desk.normalize(d)["matches"][0]
        self.assertIn("1.players", desk.compare(m, d["matches"][0]))
        d["aliases"]["player"]["b"] = "p1"
        with self.assertRaises(ValueError):
            desk.normalize(d)

    def test_levels(self):
        d = sample()
        del d["matches"][0]["innings"]
        self.assertEqual(desk.eligible(desk.reconcile(d, {}), True), ["results"])
        self.assertNotIn("milestones", desk.eligible(desk.reconcile(d, {}), True))
