import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from cricsheet_lakehouse.discover import response_report
from cricsheet_lakehouse.responses import comparison, observations, responses


def ball(runs=0, **changes):
    return {
        "batter": "A",
        "bowler": "B",
        "runs": {"total": runs, "batter": runs},
        **changes,
    }


class Responses(unittest.TestCase):
    def test_on_demand_responses(self):
        import hashlib
        import json
        import sqlite3
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile

        from cricsheet_lakehouse import catalog, on_demand

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        z = root / "landing" / "test" / "source.zip"
        z.parent.mkdir(parents=True)
        db = sqlite3.connect(root / "analytics.sqlite", isolation_level=None)
        self.addCleanup(db.close)
        db.executescript(catalog.SCHEMA)
        db.execute("INSERT INTO checkpoint VALUES(1,'','')")
        with ZipFile(z, "w") as archive:
            for i in range(10):
                mid = str(i)
                day = f"2025-01-{i + 1:02}"
                doc = {
                    "info": {
                        "dates": [day],
                        "registry": {"people": {"A": "bat", "B": "bowl"}},
                    },
                    "innings": [
                        {
                            "overs": [
                                {
                                    "deliveries": [
                                        ball(),
                                        ball(),
                                        ball(),
                                        ball(4),
                                        ball(4),
                                        ball(4),
                                    ]
                                }
                            ]
                            * 5
                        }
                    ],
                }
                raw = json.dumps(doc).encode()
                archive.writestr(mid + ".json", raw)
                db.execute(
                    "INSERT INTO matches VALUES(?,?,2025,'2025','Cup','club','T20','female',6,'Ground','A','B','A','win',?)",
                    (mid, day, hashlib.sha256(raw).hexdigest()),
                )
                for name, pid, other in [("A", "bat", "B"), ("B", "bowl", "A")]:
                    db.execute(
                        "INSERT INTO figures VALUES(?,1,?,?,?,?,1,10,6,0,0,0,0,0,0,0)",
                        (mid, name, other, pid, name),
                    )

        for topic, pid, expected in (
            ("dots", "bat", [50, 0, 50, 50]),
            ("boundaries", "bowl", [150, 50, 100, 100]),
        ):
            opts = {"competition": "Cup", "response": topic, "player": pid}
            result = on_demand.query(root, **opts)
            (candidate,) = result["candidates"]
            self.assertEqual(candidate["counts"], expected)
            self.assertEqual(candidate["source_matches"], 10)
            self.assertEqual(candidate["topic"], topic)
            self.assertEqual(candidate["player_id"], pid)
            self.assertEqual(
                on_demand.query(root, as_of="2025-01-09", **opts)["candidates"], []
            )
        self.assertFalse(
            on_demand.query(root, competition="Cup", response="dots", team="B")[
                "candidates"
            ]
        )
        with self.assertRaises(ValueError):
            on_demand.query(root, competition="Cup", response="dots", metric="runs")
        db.execute("UPDATE matches SET sha256='changed' WHERE match_id='1'")
        with self.assertRaisesRegex(ValueError, "Missing matching source"):
            on_demand.query(root, competition="Cup", response="boundaries")

    def test_registry_aliases_count_as_one_match(self):
        deliveries = [ball(), ball(), ball(), ball(4)]
        doc = {
            "info": {"registry": {"people": {"A": "p", "Alias": "p"}}},
            "innings": [
                {
                    "overs": [
                        {"deliveries": [{**d, "batter": name} for d in deliveries]}
                        for name in ("A", "Alias")
                    ]
                }
            ],
        }
        needed = {str(i): "hash" for i in range(10)}
        docs = [(mid, doc) for mid in needed]
        self.assertEqual(responses("dots", 1, needed, docs[:9])["qualified"], 0)
        result = responses("dots", 1, needed, docs)["candidates"][0]
        self.assertEqual(result["counts"], [20, 0, 20, 20])
        self.assertEqual(len(result["evidence"]), 10)

    def test_exact_streak(self):
        seq = [ball()] * 4 + [ball(6)]
        self.assertEqual(
            list(observations(seq, "dots")), [("A", False, False), ("A", True, False)]
        )
        for stop in (
            ball(wickets=[{}]),
            ball(extras={"wides": 1}),
            ball(batter="C"),
            ball(bowler="D"),
        ):
            self.assertFalse(
                any(
                    t
                    for _, t, _ in observations([ball(), stop, ball(), ball(4)], "dots")
                )
            )

    def test_next_attempt(self):
        seq = [ball(6), ball(runs=4), ball(0, extras={"wides": 1}), ball(4, bowler="X")]
        seq[1]["runs"]["non_boundary"] = True
        self.assertEqual(
            list(observations(seq, "boundaries")),
            [("B", True, False), ("B", False, False)],
        )

    def test_no_cross_over_or_super_over(self):
        over = {"deliveries": [ball(6)]}
        doc = {
            "info": {"registry": {"people": {"B": "id"}}},
            "innings": [
                {"overs": [over, over]},
                {"super_over": True, "overs": [{"deliveries": [ball(6), ball(4)]}]},
            ],
        }
        self.assertEqual(
            responses("boundaries", 1, {"1": "hash"}, [("1", doc)])[
                "fixtures_with_observations"
            ],
            0,
        )

    def test_samples_and_reversal(self):
        rows = [{"counts": [5, 1, 5, 1]} for _ in range(10)]
        self.assertIsNone(comparison(rows[:9], 1))
        rows[0] = {"counts": [5, 1, 5, 4]}
        self.assertIsNone(comparison(rows, 50))
        rows[1] = rows[0]
        self.assertIsNone(comparison(rows, 51))
        self.assertEqual(comparison(rows, 50)["gap_pp"], 12)

    @unittest.skipUnless(
        os.getenv("CATALOG_DB") and os.getenv("IPL_RUN"), "requires catalog and archive"
    )
    def test_history(self):
        uri = Path(os.environ["CATALOG_DB"]).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            for topic, player, counts in [
                ("dots", "DA Warner", [909, 176, 71, 6]),
                ("boundaries", "K Gowtham", [410, 55, 91, 30]),
            ]:
                report = response_report(
                    db, topic, [Path(os.environ["IPL_RUN"]) / "source.zip"]
                )
                self.assertEqual(report["fixtures_with_observations"], 1242)
                first = report["candidates"][0]
                self.assertEqual((first["player"], first["counts"]), (player, counts))
