import json
import sqlite3
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cricsheet_lakehouse import catalog, daily, insight_rank, insight_store, recaps


class Store(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = sqlite3.connect(self.root / "analytics.sqlite", isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.executescript(catalog.SCHEMA)
        self.db.execute("INSERT INTO checkpoint VALUES (1,'','')")
        self.add("a", 1)
        self.add("b", 3)
        self.add("c", 4, "Other")

    def add(self, mid, day, event="Cup"):
        self.db.execute(
            "INSERT INTO matches VALUES(?,?,2025,'2025',?,'club','T20','female',6,'Ground','A','B','A','win','v1')",
            (mid, f"2025-01-{day:02}", event),
        )
        self.db.execute("INSERT INTO innings VALUES(?,1,'A','B',150,5,120,0)", (mid,))
        self.db.execute(
            "INSERT INTO partnerships VALUES(?,1,1,'Ann','Bea',85,66)", (mid,)
        )

    def test_matchup_scope(self):
        from cricsheet_lakehouse.on_demand import query

        self.db.execute(
            "UPDATE matches SET competition='Indian Premier League' WHERE competition='Cup'"
        )
        for side, opp in (("A", "B"), ("B", "A")):
            self.db.execute(
                "INSERT INTO figures VALUES('a',1,?,?,?,?,1,40,20,0,0,0,0,0,0,0)",
                (side, opp, side, side),
            )
        self.db.execute("UPDATE matches SET team2='C' WHERE match_id='b'")
        pair = query(self.root, competition="iPl", matchup=["A", "B"], metric="runs")
        self.assertEqual(pair["scope"]["fixtures"], 1)
        self.assertTrue(pair["scope"]["both_sides"])
        self.assertEqual([p["player"] for p in pair["candidates"]], ["A", "B"])
        single = query(
            self.root, competition="IPL", team="A", opponent="B", metric="runs"
        )
        self.assertEqual([p["player"] for p in single["candidates"]], ["A"])
        with self.assertRaises(ValueError):
            query(self.root, matchup=["A", "B"], team="A")
        with self.assertRaises(ValueError):
            query(self.root, matchup=["A", "a"])

    def test_refresh_builds_one_queue(self):
        from cricsheet_lakehouse.on_demand import query

        fixture = {
            "date": "2025-01-01",
            "team": "A",
            "opponent": "B",
            "format": "T20",
            "competition": "Cup",
            "level": "club",
            "gender": "female",
        }
        cfg = [{"id": "Cup 2025", "complete": True, "fixtures": [fixture]}]
        config = self.root / "recap-series.json"
        config.write_text(json.dumps(cfg))
        insight_store.refresh(self.root)

        def run():
            with patch.object(recaps, "build", wraps=recaps.build) as build:
                report = recaps.refresh(self.root)
                build.assert_called_once()
                return report

        run()
        self.assertEqual(run()["changed_series"], 0)
        self.db.execute("UPDATE matches SET sha256='v2' WHERE match_id='a'")
        self.add("late", 2)
        self.assertEqual(run()["changed_series"], 1)
        queue = json.loads((self.root / "recap-queue.json").read_text())
        self.assertEqual(set(queue["changed_matches"]), {"a", "late"})
        with closing(sqlite3.connect(self.root / "insights.sqlite")) as store:
            data = store.execute(
                "SELECT payload FROM latest WHERE kind='series' AND subject='Cup 2025'"
            ).fetchone()[0]
        self.assertEqual(json.loads(data), queue["series"]["Cup 2025"])
        self.assertEqual(
            query(self.root, edition="cup")["scope"]["edition"], "Cup 2025"
        )
        config.write_text(json.dumps([*cfg, {**cfg[0], "id": "Cup 2024"}]))
        with self.assertRaises(ValueError):
            query(self.root, edition="cup")
        config.write_text("[]")
        self.assertEqual(run()["changed_matches"], 0)
        self.assertEqual(
            json.loads((self.root / "recap-queue.json").read_text())["series"], {}
        )

    def test_selected_card(self):
        import hashlib
        from zipfile import ZipFile

        from cricsheet_lakehouse import on_demand, preflight

        self.db.execute(
            "INSERT INTO figures VALUES('a',1,'A','B','pid','Ann',1,50,35,0,0,0,0,0,0,0)"
        )
        raw = b'{"info":{"dates":["2025-01-01"]}}'
        self.db.execute(
            "UPDATE matches SET sha256=? WHERE match_id='a'",
            (hashlib.sha256(raw).hexdigest(),),
        )
        args = {"root": self.root, "match_id": "a", "as_of": "2025-01-31"}
        out = self.root / "selection"
        with patch("cricsheet_lakehouse.social.render") as render:
            report = on_demand.query(**args)
            render.assert_not_called()
            self.assertGreater(len(report["candidates"]), 1)
            key = report["candidates"][1]["selection"]
            for invalid in (None, "1", "unknown", key):
                with self.assertRaises(ValueError):
                    on_demand.export_selected(**args, select=invalid, out=out)
            render.assert_not_called()
            self.assertFalse(out.exists())
            path = self.root / "landing" / "test" / "source.zip"
            path.parent.mkdir(parents=True)
            with ZipFile(path, "w") as archive:
                archive.writestr("a.json", raw)
            on_demand.export_selected(**args, select=key, out=out)
            render.assert_called_once()
            selected = render.call_args.args[0]
            self.assertEqual(len(selected["candidates"]), 1)
            card = selected["candidates"][0]
            self.assertEqual(card["id"], report["candidates"][1]["id"])
            scope = selected["scope"]
            self.assertEqual(
                preflight.replay(
                    self.db, [path], {"story": card}, scope, date(2025, 2, 1)
                ),
                "2025-01-01",
            )
            self.db.execute("UPDATE partnerships SET runs=82 WHERE match_id='a'")
            with self.assertRaises(ValueError):
                on_demand.export_selected(**args, select=key, out=out)
            with self.assertRaises(ValueError):
                preflight.replay(
                    self.db, [path], {"story": card}, scope, date(2025, 2, 1)
                )
            render.assert_called_once()

    def test_on_demand_snapshot(self):
        from cricsheet_lakehouse.on_demand import query

        def add_runs(mid, runs):
            self.db.execute(
                "INSERT INTO figures VALUES(?,1,'A','B','pid','A Example',1,?,10,0,0,0,0,0,0,0)",
                (mid, runs),
            )

        add_runs("a", 50)
        add_runs("b", 35)
        stale = self.root / "insights.sqlite"
        stale.write_bytes(b"not a database")
        queue = self.root / "recap-queue.json"
        queue.write_text("not a valid queue")
        before = set(self.root.iterdir())

        def runs(**kwargs):
            return query(
                self.root, competition="Cup", player="Example", metric="runs", **kwargs
            )["candidates"][0]["total"]

        with patch(
            "cricsheet_lakehouse.on_demand.india_today", return_value=date(2025, 1, 5)
        ):
            self.assertEqual(runs(), 85)
            self.db.execute("UPDATE figures SET runs=51 WHERE match_id='a'")
            self.assertEqual(runs(), 86)
            self.add("late", 2)
            add_runs("late", 12)
            self.add("today", 5)
            add_runs("today", 100)
            self.assertEqual(runs(), 98)
            self.assertEqual(runs(as_of="2025-01-02"), 63)
            with self.assertRaises(ValueError):
                runs(as_of="2025-01-05")
            self.assertEqual(
                query(self.root, match_id="a", limit=1)["candidates"][0]["match_id"],
                "a",
            )
            self.assertEqual(set(self.root.iterdir()), before)
            self.assertEqual(stale.read_bytes(), b"not a database")
            self.assertEqual(queue.read_text(), "not a valid queue")

    def test_on_demand_edition(self):
        from cricsheet_lakehouse.on_demand import query

        fixture = {
            "date": "2025-01-01",
            "team": "A",
            "opponent": "B",
            "format": "T20",
            "competition": "Cup",
            "level": "club",
            "gender": "female",
        }
        config = self.root / "recap-series.json"
        config.write_text(
            json.dumps([{"id": "series", "complete": True, "fixtures": [fixture]}])
        )
        with patch(
            "cricsheet_lakehouse.on_demand.india_today", return_value=date(2025, 1, 5)
        ):
            self.assertEqual(query(self.root, edition="series")["state"], "ready")
            self.db.execute("DELETE FROM matches WHERE match_id='a'")
            held = query(self.root, edition="series")
            self.assertEqual(held["state"], "hold")
            self.assertEqual(held["candidates"], [])
            self.assertFalse((self.root / "recap-queue.json").exists())
            with self.assertRaises(ValueError):
                query(self.root, edition="series", player="A")

    def test_discovery_extends_active_season(self):
        self.db.execute(
            "UPDATE matches SET date='2024-11-01',format='ODI' WHERE match_id='a'"
        )
        self.db.execute("UPDATE matches SET date='2024-11-02' WHERE match_id='c'")
        linked = {"Cup": {"fixtures": [{"match_id": "b"}]}}
        groups = daily.discover(self.db, date(2025, 1, 5), linked)
        self.assertEqual(
            [(g["format"], g["earlier"], g["matches"]) for g in groups],
            [("ODI", 1, ["a"])],
        )
        for col, value in (
            ("season", "2024"),
            ("gender", "male"),
            ("level", "international"),
        ):
            self.db.execute(f"UPDATE matches SET {col}=? WHERE match_id='a'", (value,))
            self.assertFalse(daily.discover(self.db, date(2025, 1, 5), linked))
            self.db.execute(
                "UPDATE matches SET season='2025',gender='female',level='club' WHERE match_id='a'"
            )

    def test_recent_competition_link(self):
        insight_store.refresh(self.root)
        fixture = dict(competition="Cup", team="A", opponent="B", gender="female",
                       level="club", format="T20", balls_per_over=6)
        day = date(2025, 1, 5)
        with patch.object(insight_rank, "india_today", return_value=day):
            def picks(row):
                return insight_rank.shortlist(self.root, fixtures=[row])["picks"]

            linked = picks(fixture)
            self.assertEqual(linked[0]["competition"], "Cup")
            self.assertTrue(linked[0]["competition_link"])
            self.assertEqual(linked[0]["selection_score"], linked[0]["score"] + 18)
            self.assertFalse(next(c for c in linked if c["subject"] == "c")["competition_link"])
            for change in (dict(kind="evergreen"), dict(level="international"),
                           dict(gender="male"), dict(format="ODI"), dict(balls_per_over=8),
                           dict(team="C", opponent="D"), dict(competition="Different")):
                self.assertFalse(any(c["competition_link"] for c in picks({**fixture, **change})))
        links = insight_rank.competition_links(self.db, [fixture], date(2025, 2, 2))
        self.assertEqual(set(links), {"b"})

    def test_lineup_milestones_without_figures(self):
        self.db.execute("BEGIN")
        row = dict(competition="Cup", gender="female", level="club", format="T20",
                   balls_per_over=6, team="A")
        day = date(2025, 1, 5)
        for i in range(100):
            mid = f"game-{i}"
            self.add(mid, 1 if i < 10 else 2)
            team = "C" if i < 10 else "A"
            award = None if i == 10 else int(i < 4 or 49 <= i < 54)
            self.db.execute("INSERT INTO lineups VALUES (?, 'p', 'Player', ?, ?)",
                            (mid, team, award))
            if i in (48, 98):
                watch = daily.milestone_watch(self.db, [row], day)
                self.assertEqual({m["metric"]: m["target"] for m in watch}, {
                    "matches played": i + 2, "Player of the Match awards": 5 if i == 48 else 10,
                })
                self.assertTrue(all(m["missing_awards"] == 1 for m in watch))
                self.assertFalse(daily.milestone_watch(self.db, [{**row, "team": "C"}], day))
            if i == 49:
                self.assertFalse(daily.milestone_watch(self.db, [row], day))
        self.assertEqual(len(daily.milestone_watch(self.db, [row], day)), 1)
        self.db.execute("DROP TABLE lineups")
        self.assertFalse(daily.milestone_watch(self.db, [row], day))

    def test_boundary_watch(self):
        row = dict(competition="Cup", gender="female", level="club", format="T20",
                   balls_per_over=6, team="A")
        for n in (1, 2, 3):
            for number in (1, 2):
                self.db.execute(
                    "INSERT INTO figures VALUES('a',?,'A','B',?,'Player',1,20,20,0,0,0,0,0,0,0)",
                    (number, str(n)),
                )
            self.db.execute("INSERT INTO boundaries VALUES ('a',?,?,?)",
                            (str(n), n * 100 - 5, n * 50 - 3))
        def watch():
            return daily.milestone_watch(self.db, [row], date(2025, 1, 5))

        for metric, step, gap in (("sixes", 50, 3), ("fours", 100, 5)):
            self.assertEqual(
                [(m["target"], m["gap"]) for m in watch() if m["metric"] == metric],
                [(step, gap), (2 * step, gap), (3 * step, gap)],
            )
        self.db.execute("UPDATE boundaries SET fours=fours+5, sixes=sixes+3")
        self.assertFalse(watch())
        self.db.execute("DROP TABLE boundaries")
        self.db.execute("PRAGMA user_version=5")
        self.assertFalse(daily.boundary_ready(self.db))
        self.db.execute("UPDATE figures SET runs=475")
        self.assertEqual([m["metric"] for m in watch()], ["runs"] * 3)

    def test_recurring_milestones(self):
        self.db.execute("BEGIN")
        row = dict(competition="Cup", gender="female", level="club", format="T20",
                   balls_per_over=6, team="A")
        for n in range(1, 5):
            for index in range(25 * n):
                mid = f"game-{n}-{index}"
                self.add(mid, 1)
                self.db.execute(
                    "INSERT INTO figures VALUES(?,1,'A','B',?,'Player',1,?,30,0,24,20,?,0,0,0)",
                    (mid, str(n), 39 if index < 10 else 40, 1 if index == 0 else 2),
                )
        watch = daily.milestone_watch(self.db, [row], date(2025, 1, 5))
        for metric, step, gap in (("runs", 1000, 10), ("wickets", 50, 1)):
            self.assertEqual(
                [(m["target"], m["gap"]) for m in watch if m["metric"] == metric],
                [(n * step, gap) for n in range(1, 5)],
            )

    def test_batting_bowling_fielding_milestones(self):
        self.db.execute("BEGIN")
        row = dict(competition="Cup", gender="female", level="club", format="T20",
                   balls_per_over=6, team="A")
        for i in range(49):
            mid = f"match-{i}"
            self.add(mid, 1)
            runs = 100 if i < 4 else 50 if i < 13 else 0
            self.db.execute(
                "INSERT INTO figures VALUES(?,1,'A','B','p','Player',1,?,20,0,20,10,?,?,?,?)",
                (mid, runs, 5 if i < 4 else 0, int(i < 48), int(i < 24), int(i < 19)),
            )
        watch = daily.milestone_watch(self.db, [row], date(2025, 1, 5))
        self.assertEqual({m["metric"]: (m["total"], m["target"]) for m in watch}, {
            "fifties": (9, 10), "centuries": (4, 5),
            "five-wicket hauls": (4, 5),
            "catches": (48, 50), "stumpings": (24, 25),
        })
        self.add("next", 2)
        self.db.execute(
            "INSERT INTO figures VALUES('next',1,'A','B','p','Player',1,50,20,0,20,10,5,2,1,1)"
        )
        self.db.execute(
            "INSERT INTO figures VALUES('next',2,'A','B','p','Player',1,100,20,0,20,10,0,0,0,0)"
        )
        self.assertFalse(daily.milestone_watch(self.db, [row], date(2025, 1, 5)))

    def test_bowling_crossing_ball(self):
        from cricsheet_lakehouse.milestone_pace import crossing_ball

        def ball(kind=None, extras=None, bowler="P"):
            return {"bowler": bowler, "extras": extras or {},
                    "wickets": [{"kind": kind}] if kind else []}

        doc = {"info": {"registry": {"people": {"P": "p", "Q": "q"}}}, "innings": [
            {"super_over": True, "overs": [{"deliveries": [ball("caught")]}]},
            {"overs": [{"deliveries": [ball("bowled", bowler="Q")]}]},
            {"overs": [{"deliveries": [ball("run out", {"noballs": 1})]}]},
            {"overs": [{"deliveries": [ball("run out"), ball("stumped", {"wides": 1}),
                                         ball("caught and bowled"), ball()]}]},
        ]}
        self.assertEqual(crossing_ball(doc, "p", "wickets", 1), (2, 1))
        self.assertEqual(crossing_ball(doc, "p", "wickets", 2), (2, 2))
        self.assertIsNone(crossing_ball(doc, "p", "wickets", 3))

    def test_bowling_pace_includes_prior_innings(self):
        import hashlib
        from zipfile import ZipFile

        archive = self.root / "bowling.zip"
        with ZipFile(archive, "w") as z:
            for mid, pid, before in (("a", "p", 0), ("b", "p", 1), ("b", "q", 2)):
                self.db.execute("INSERT INTO lineups VALUES (?,?,'A','A',0)", (mid, pid))
                self.db.execute(
                    "INSERT INTO figures VALUES(?,1,'A','B',?,'A',0,0,0,0,6,10,?,0,0,0)",
                    (mid, pid, int(before > 0)),
                )
            deliveries = []
            for pid, dots in (("p", 1), ("q", 2)):
                deliveries.extend([{"bowler": pid}] * dots)
                deliveries.append({"bowler": pid, "wickets": [{"kind": "bowled"}]})
                deliveries.extend([{"bowler": pid}] * (5 - dots))
            raw = json.dumps({"info": {"registry": {"people": {"p": "p", "q": "q"}}},
                              "innings": [{"overs": [{"deliveries": deliveries}]}]}).encode()
            z.writestr("b.json", raw)
            self.db.execute("UPDATE matches SET sha256=? WHERE match_id='b'",
                            (hashlib.sha256(raw).hexdigest(),))

        crossing = {"metric": "wickets", "target": 1}
        hits = [{"player_id": "p", "date": "2025-01-03", "match_id": "b", "crossings": [crossing]}]
        daily.compare_speeds(self.db, ("Cup", "female", "club", "T20", 6), hits, [archive])
        self.assertNotIn("batting_pace", crossing)
        pace = crossing["bowling_pace"]
        self.assertEqual(pace["innings"]["count"], 2)
        self.assertEqual(pace["balls"], {"count": 8, "rank": 2, "tied": False,
                                         "players": 2, "fastest": 3, "slower": 0})

    def test_milestone_competes_with_recap_once(self):
        import hashlib
        from zipfile import ZipFile

        archive = self.root / "samples.zip"
        with ZipFile(archive, "w") as z:
            for i in range(10):
                mid, pid = f"game{i}", f"player{i}"
                self.add(mid, i + 1)
                balls = [0] * (9 - i) + [6] * 50
                raw = json.dumps({
                    "info": {"registry": {"people": {"Ann": pid, "B": "other"}}},
                    "innings": [{"overs": [{"deliveries": [
                        {"batter": "Ann", "non_striker": "B", "runs": {"batter": score}}
                        for score in balls
                    ]}]}],
                }).encode()
                z.writestr(mid + ".json", raw)
                self.db.execute("UPDATE matches SET sha256=? WHERE match_id=?",
                                (hashlib.sha256(raw).hexdigest(), mid))
                self.db.execute("INSERT INTO lineups VALUES (?,?,'Ann','A',0)", (mid, pid))
                self.db.execute("INSERT INTO boundaries VALUES(?,?,0,50)", (mid, pid))
                self.db.execute(
                    "INSERT INTO figures VALUES(?,1,'A','B',?,'Ann',1,300,?,0,0,0,0,0,0,0)",
                    (mid, pid, len(balls)),
                )
        day = date(2025, 1, 11)
        insight_store.refresh(self.root)
        with patch.object(daily, "india_today", return_value=day), patch.object(
            insight_rank, "india_today", return_value=day
        ):
            report = daily.daily(self.root, [], day, 10, archives=[archive])
            self.assertEqual(report["milestone_candidates"], 1)
            same = [p for p in report["picks"] if p["subject"] == "game9"]
            self.assertEqual(len(same), 1)
            self.assertEqual(same[0]["kind"], "milestone")
            self.assertTrue(same[0]["research_only"])
            self.assertIn("50 sixes", same[0]["summary"])
            self.assertIn("9 needed more balls", same[0]["summary"])
            self.assertIn("10 qualifiers", same[0]["summary"])
            self.assertIn("Milestone research", daily.page(report))
            self.assertEqual(daily.daily(self.root, [], day)["milestone_candidates"], 0)

    def test_milestone_research_filters_and_ties(self):
        day = date(2025, 2, 1)
        row = dict(count=42, players=10, tied=True, rank=3, slower=6)
        pace = dict(innings=dict(row, rank=4), balls=row)
        crossing = dict(metric="wickets", target=50, bowling_pace=pace)
        hit = dict(date="2025-01-02", source="figures", level="club", format="T20",
                   balls_per_over=6, competition="Cup", player_id="p", player="Ann",
                   gender="female", team="A", sha256="hash", match_id="a", crossings=[crossing])
        def ideas(**changes):
            return list(insight_rank.milestone_candidates([{**hit, **changes}], day))
        item, = ideas()
        self.assertIn("joint rank 3", item["summary"])
        self.assertIn("legal balls bowled", item["summary"])
        for change in [dict(date="2025-01-01"), dict(date="2025-02-01"),
                       dict(level="international"), dict(source="lineups"),
                       dict(format="ODI"), dict(balls_per_over=5),
                       dict(crossings=[dict(crossing, pace_warning="missing replay")])]:
            self.assertFalse(ideas(**change))
        row["players"] = 9
        self.assertFalse(ideas())
        row.update(players=10, rank=4)
        self.assertFalse(ideas())
        row.update(rank=1, slower=0)
        self.assertFalse(ideas())

    def test_exact_crossing_ball(self):
        from cricsheet_lakehouse.milestone_pace import crossing_ball

        def ball(runs, extras=None, non_boundary=False):
            return {"batter": "A", "non_striker": "B", "extras": extras or {},
                    "runs": {"batter": runs, "non_boundary": non_boundary}}

        doc = {"info": {"registry": {"people": {"A": "a", "B": "b"}}}, "innings": [
            {"super_over": True, "overs": [{"deliveries": [ball(6)]}]},
            {"overs": [{"deliveries": [ball(0, {"wides": 1}), ball(6, non_boundary=True)]}]},
            {"overs": [{"deliveries": [ball(6, {"noballs": 1}), ball(4), ball(1)]}]},
        ]}
        self.assertEqual(crossing_ball(doc, "a", "runs", 5), (1, 1))
        self.assertEqual(crossing_ball(doc, "a", "sixes", 1), (2, 2))
        self.assertEqual(crossing_ball(doc, "a", "fours", 1), (2, 3))
        self.assertIsNone(crossing_ball(doc, "a", "sixes", 2))

    def test_batting_pace_requires_matching_sources(self):
        import hashlib
        from zipfile import ZipFile

        archive = self.root / "matches.zip"
        with ZipFile(archive, "w") as z:
            for mid, pid, scores in (("a", "p", [1, 6]), ("b", "q", [0, 6, 4])):
                raw = json.dumps({
                    "info": {"registry": {"people": {"A": pid, "B": "other"}}},
                    "innings": [{"overs": [{"deliveries": [
                        {"batter": "A", "non_striker": "B", "runs": {"batter": score}}
                        for score in scores
                    ]}]}],
                }).encode()
                z.writestr(mid + ".json", raw)
                self.db.execute("UPDATE matches SET sha256=? WHERE match_id=?",
                                (hashlib.sha256(raw).hexdigest(), mid))
                self.db.execute("INSERT INTO lineups VALUES (?,?,'A','A',0)", (mid, pid))
                self.db.execute(
                    "INSERT INTO figures VALUES(?,1,'A','B',?,'A',1,?,?,0,0,0,0,0,0,0)",
                    (mid, pid, sum(scores), len(scores)),
                )

        def compare():
            hits = [{"player_id": "q", "date": "2025-01-03", "match_id": "b",
                     "crossings": [{"metric": "runs", "target": 6}]}]
            daily.compare_speeds(self.db, ("Cup", "female", "club", "T20", 6), hits, [archive])
            return hits[0]["crossings"][0]

        pace = compare()["batting_pace"]
        self.assertTrue(pace["balls"]["tied"])
        self.assertEqual(pace["balls"]["count"], 2)
        self.assertEqual(pace["innings"]["count"], 1)
        self.db.execute("UPDATE matches SET sha256='revised' WHERE match_id='a'")
        for _ in range(2):
            result = compare()
            self.assertIn("speed", result)
            self.assertIn("pace_warning", result)
            self.assertNotIn("batting_pace", result)
            archive = self.root / "absent.zip"

    def test_speed_by_appearance_and_match_date(self):
        self.db.execute("BEGIN")
        self.add("later", 4)
        self.add("same", 3)
        for pid, mids in {
            "p": ["a", "b"], "tie": ["a", "b"], "fast": ["a"],
            "future": ["later"], "other": ["c"], "missing": ["a", "b"],
            "ambiguous": ["b", "same"], "conflict": ["a", "b"],
        }.items():
            for mid in mids:
                if pid == "conflict" and mid == "a":
                    self.db.execute("INSERT INTO lineup_conflicts VALUES (?,?)", (mid, pid))
                    continue
                if pid != "missing" or mid != "a":
                    self.db.execute("INSERT INTO lineups VALUES (?,?,?,'A',0)", (mid, pid, pid))
                if mid != mids[-1] and pid != "missing":
                    continue  # Listed but did not bat or bowl.
                score = 1000 if mid == mids[-1] else 1
                self.db.execute(
                    "INSERT INTO figures VALUES(?,1,'A','B',?,?,1,?,10,0,10,0,50,0,0,0)",
                    (mid, pid, pid, score),
                )
                self.db.execute("INSERT INTO boundaries VALUES (?,?,100,50)", (mid, pid))
        # A catch as an unlisted substitute does not invalidate the later crossing.
        self.db.execute(
            "INSERT INTO figures VALUES('a',1,'A','B','future','future',0,0,0,0,0,0,0,1,0,0)"
        )
        hits = daily.achieved_milestones(self.db, date(2025, 1, 6), {})
        players = {h["player_id"]: h for h in hits}
        for metric in ("runs", "wickets", "sixes", "fours", "all-rounder double"):
            crossing = next(c for c in players["p"]["crossings"] if c["metric"] == metric)
            self.assertEqual(crossing["speed"], {
                "appearances": 2, "rank": 2, "tied": True, "players": 3, "fastest": 1,
            })
        for pid in ("missing", "conflict", "fast", "other", "ambiguous"):
            self.assertFalse(any("speed" in c for c in players[pid]["crossings"]))
        self.assertEqual(players["future"]["crossings"][0]["speed"]["players"], 4)
        self.db.execute("DROP TABLE lineups")
        legacy = daily.achieved_milestones(self.db, date(2025, 1, 6), {})
        self.assertTrue(legacy)
        self.assertFalse(any("speed" in c for h in legacy for c in h["crossings"]))

    def test_achieved_milestones_replay(self):
        for mid, number, runs, wickets in (
            ("a", 1, 980, 49), ("b", 1, 15, 0), ("b", 2, 10, 2),
            ("c", 1, 30, 1),
        ):
            self.db.execute(
                "INSERT INTO figures VALUES(?,?,'A','B','p','Ann',1,?,20,0,20,10,?,0,0,0)",
                (mid, number, runs, wickets),
            )
        self.db.executemany("INSERT INTO boundaries VALUES (?,'p',?,?)",
                            [("a", 99, 48), ("b", 2, 3)])
        day = date(2025, 2, 1)
        def replay(queue):
            return daily.achieved_milestones(self.db, day, queue)

        self.assertFalse(replay({}))
        self.db.execute("UPDATE checkpoint SET history=?", (json.dumps([{"ids": ["b"]}]),))
        match, = replay({})
        self.assertEqual((match["date"], match["match_id"], match["sha256"]), ("2025-01-03", "b", "v1"))
        hits = {c["metric"]: c for c in match["crossings"]}
        self.assertEqual(set(hits), {"runs", "wickets", "sixes", "fours", "all-rounder double"})
        self.assertEqual(hits["sixes"], {"metric": "sixes", "target": 50, "before": 48, "after": 51})
        self.assertEqual(hits["all-rounder double"]["after"], {"runs": 1005, "wickets": 51})
        self.assertEqual(replay({"changed_matches": ["b"]}), [match])
        for state in ({"state": "hold"}, {"state": "ready", "sha256": "old"}):
            self.assertFalse(replay({"matches": {"b": state}}))
        self.db.execute("UPDATE checkpoint SET history='[]'")
        self.assertEqual(replay({"changed_matches": ["b"]}), [match])
        self.db.execute("UPDATE figures SET runs=5,wickets=0 WHERE match_id='b'")
        self.db.execute("UPDATE boundaries SET fours=0,sixes=0 WHERE match_id='b'")
        self.assertFalse(replay({"changed_matches": ["b"]}))

    def test_achieved_lineups_and_dates(self):
        self.db.execute("BEGIN")
        for i in range(50):
            mid = f"game-{i}"
            self.add(mid, 1 if i < 49 else 4)
            self.db.execute("INSERT INTO lineups VALUES (?, 'p', 'Ann', 'A', ?)",
                            (mid, int(i < 4 or i == 49)))
        self.assertFalse(daily.achieved_milestones(self.db, date(2025, 1, 4), {}))
        hit, = daily.achieved_milestones(self.db, date(2025, 1, 11), {})
        self.assertEqual([c["target"] for c in hit["crossings"]], [50, 5])
        self.assertFalse(daily.achieved_milestones(self.db, date(2025, 1, 12), {}))
        self.db.execute("UPDATE matches SET date='2025-01-04' WHERE match_id='game-48'")
        self.assertFalse(daily.achieved_milestones(self.db, date(2025, 1, 11), {}))

    def test_first_recorded_achievements(self):
        self.db.execute(
            "INSERT INTO figures VALUES('a',1,'A','B','p','<Ann>',1,101,20,0,20,10,5,0,0,0)"
        )
        self.db.execute("INSERT INTO lineup_conflicts VALUES ('a','other')")
        insight_store.refresh(self.root)
        day = date(2025, 1, 5)
        with (
            patch.object(daily, "india_today", return_value=day),
            patch.object(insight_rank, "india_today", return_value=day),
        ):
            report = daily.daily(self.root, [], day)
        hit, = report["achieved_milestones"]
        self.assertEqual([c["metric"] for c in hit["crossings"]], ["centuries", "five-wicket hauls"])
        html = daily.page(report)
        self.assertIn("Milestones reached", html)
        hit["crossings"][0]["speed"] = {
            "rank": 2, "appearances": 5, "players": 4, "fastest": 3, "tied": True
        }
        self.assertIn("Joint rank 2 of 4", daily.page(report))
        hit["crossings"][0]["bowling_pace"] = {
            "balls": {"rank": 1, "count": 1020, "players": 2, "fastest": 1020, "tied": False}
        }
        self.assertIn("1,020 legal balls bowled", daily.page(report))
        self.assertIn("these matches only: a.", html)
        self.assertIn("&lt;Ann&gt;", html)
        self.assertNotIn("<Ann>", html)

    def test_record_watch(self):
        fixture = dict(competition="Cup", gender="female", level="club", format="T20",
                       balls_per_over=6, team="A")
        self.db.execute("UPDATE matches SET date='2020-01-01' WHERE match_id='a'")
        self.add("today", 5)
        for mid, team, pid, runs, wickets, fours, sixes in (
            ("a", "B", "former", 500, 20, 50, 30),
            ("a", "B", "active", 200, 10, 15, 10),
            ("b", "A", "active", 250, 10, 30, 17),
            ("b", "A", "outside", 449, 16, 44, 26),
            ("c", "A", "other", 600, 30, 70, 40),
            ("today", "A", "future", 700, 40, 80, 50),
        ):
            self.db.execute(
                "INSERT INTO figures VALUES(?,1,?,'B',?,?,1,?,20,0,20,10,?,0,0,0)",
                (mid, team, pid, pid, runs, wickets),
            )
            self.db.execute("INSERT INTO boundaries VALUES (?,?,?,?)", (mid, pid, fours, sixes))

        def watch():
            return daily.milestone_report(self.db, [fixture, fixture], date(2025, 1, 5))["record_watch"]

        records = watch()
        self.assertEqual(len(records), 4)
        self.assertEqual({r["player_id"] for r in records}, {"active"})
        self.assertEqual({r["metric"]: (r["to_equal"], r["to_lead"]) for r in records}, {
            "runs": (50, 51), "wickets": (0, 1), "fours": (5, 6), "sixes": (3, 4),
        })
        self.assertEqual([h["player_id"] for h in records[0]["holders"]], ["active", "former"])
        self.db.execute("UPDATE figures SET runs=301 WHERE match_id='b' AND player_id='active'")
        self.assertNotIn("runs", [r["metric"] for r in watch()])
        self.db.execute("DROP TABLE boundaries")
        self.assertEqual([r["metric"] for r in watch()], ["wickets"])

    def test_all_rounder_thresholds(self):
        for runs, wickets in ((1000, 50), (1000, 100), (2000, 100), (3000, 200)):
            for dr, dw in ((50, 3), (1, -10), (-20, 1), (0, 1), (1, 0)):
                targets = [
                    t for t in daily.nearby_doubles(runs - dr, wickets - dw)
                    if (t["run_target"], t["wicket_target"]) == (runs, wickets)
                ]
                self.assertEqual(len(targets), 1)
                self.assertEqual(targets[0]["runs_needed"], max(0, dr))
                self.assertEqual(targets[0]["wickets_needed"], max(0, dw))
                self.assertEqual(targets[0]["run_target"], runs)
                self.assertEqual(targets[0]["wicket_target"], wickets)
            for dr, dw in ((51, 0), (0, 4), (0, 0), (-1, -1)):
                self.assertNotIn(
                    (runs, wickets),
                    [(t["run_target"], t["wicket_target"])
                     for t in daily.nearby_doubles(runs - dr, wickets - dw)],
                )

    def test_overlapping_doubles(self):
        fixture = dict(competition="Cup", gender="female", level="club", format="T20",
                       balls_per_over=6, team="A")
        self.db.execute(
            "INSERT INTO figures VALUES('a',1,'A','B','p','Player',1,1950,20,0,20,10,97,0,0,0)"
        )
        report = daily.milestone_report(self.db, [fixture, fixture], date(2025, 1, 5))
        player, = report["all_rounder_milestones"]
        self.assertEqual([(t["runs_needed"], t["wickets_needed"]) for t in player["targets"]],
                         [(0, 3), (50, 3)])

    def test_milestone_watch(self):
        day = date(2025, 1, 5)
        fixture = dict(date=day.isoformat(), competition="Cup", team="A", opponent="B",
                       gender="female", level="club", format="T20", balls_per_over=6)
        self.add("today", 5)
        for mid, number, team, pid, name, runs, wickets in (
            ("a", 1, "C", "p", "Earlier name", 900, 45),
            ("b", 1, "A", "p", "<Ann>", 25, 1),
            ("b", 2, "A", "p", "<Ann>", 25, 1),
            ("b", 1, "A", "q", "<Ann>", 1000, 50),
            ("b", 1, "A", "r", "Outside", 949, 46),
            ("c", 1, "A", "p", "<Ann>", 50, 3),
            ("today", 1, "A", "p", "<Ann>", 50, 3),
        ):
            self.db.execute(
                "INSERT INTO figures VALUES(?,?,?,'B',?,?,1,?,55,0,0,0,?,0,0,0)",
                (mid, number, team, pid, name, runs, wickets),
            )
        watch = daily.milestone_watch(self.db, [fixture, fixture], day)
        self.assertEqual([(m["total"], m["gap"], m["target"]) for m in watch],
                         [(950, 50, 1000), (47, 3, 50)])
        self.assertTrue(all(m["player_id"] == "p" and m["matches"] == 2 for m in watch))
        self.assertEqual(watch[0]["last"], "2025-01-03")
        for change in (dict(kind="evergreen"), dict(gender="male"), dict(format="ODI"),
                       dict(level="international"), dict(balls_per_over=8),
                       dict(team="C", opponent="D")):
            self.assertFalse(daily.milestone_watch(self.db, [{**fixture, **change}], day))
        self.assertFalse(daily.milestone_watch(self.db, [fixture], date(2025, 1, 6)))
        self.db.execute("UPDATE figures SET runs=1, wickets=0 WHERE match_id='today'")
        self.assertEqual(len(daily.milestone_watch(self.db, [fixture], date(2025, 7, 4))), 2)
        self.assertFalse(daily.milestone_watch(self.db, [fixture], date(2025, 7, 5)))
        insight_store.refresh(self.root)
        with (
            patch.object(daily, "india_today", return_value=day),
            patch.object(insight_rank, "india_today", return_value=day),
        ):
            report = daily.daily(self.root, [fixture], day, limit=1)
        self.assertEqual(len(report["picks"]), 1)
        self.assertEqual(report["milestones"], watch)
        double, = report["all_rounder_milestones"]
        self.assertEqual((double["player_id"], double["runs"], double["wickets"]), ("p", 950, 47))
        self.assertIn("50 runs and 3 wickets short of 1,000 runs and 50 wickets", daily.page(report))
        html = daily.page(report)
        self.assertIn("&lt;Ann&gt;", html)
        self.assertIn("50 short of 1,000", html)
        self.assertIn("Competition records in reach", html)
        self.assertIn("50 to tie", html)
        self.assertIn("51 to lead outright", html)
        report["milestones"] = [{**watch[0], "source": "lineups",
                                 "metric": "Player of the Match awards", "missing_awards": 2}]
        self.assertIn("Award unconfirmed in 2 listed matches", daily.page(report))

    def test_editorial_angles(self):
        total = dict(topic="runs", best=50, total=100)
        self.assertIsNone(insight_rank.preview_angle(total, 4))
        self.assertIsNone(insight_rank.preview_angle(dict(total, best=49), 5))
        self.assertIn("50.0%", insight_rank.preview_angle(total, 5))
        self.assertIsNone(insight_rank.preview_angle(dict(topic="catches", total=10, best=6), 5))
        self.assertIn("2026", insight_rank.preview_angle(
            dict(total, edition_lead={"year": 2026}), 5
        ))
        self.assertIn("None of 50", insight_rank.selection_reason({
            "kind": "match", "topic": "partnership",
            "comparison": {"hits": 0, "sample": 50},
        }))
        self.assertIn("50 off 30", insight_rank.selection_reason({
            "kind": "series", "topic": "chase_player", "_lead": {"role": "batting"},
        }))

    def test_preview_weights(self):
        day = date(2025, 1, 5)
        def points(story):
            return insight_rank.preview_score(story, 50, "2025-01-04", day)
        self.assertEqual(points({"total": 10000}), {"context": 15, "recency": 24})
        self.assertEqual(points({"priority": 80})["specialist ranking"], 24)
        self.assertEqual(points({"edition_lead": {"leaders": 2}})["checked season lead"], 30)
        with self.assertRaises(ValueError):
            insight_rank.preview_score({}, 1, day.isoformat(), day)

    def test_fixture_pair_and_older_story_floor(self):
        fixture = dict(team="B", opponent="A", gender="female", format="T20",
                       competition="Cup", level="club", balls_per_over=6)
        day = date(2025, 2, 10)
        def linked(*rows):
            return insight_rank.matchup_links(self.db, rows, day)
        self.assertEqual(set(linked(fixture)), {"a", "b"})
        self.assertFalse(linked(dict(fixture, opponent="C"), dict(fixture, team="D")))
        for change in (dict(gender="male"), dict(format="ODI"), dict(level="international"),
                       dict(balls_per_over=8), dict(kind="evergreen")):
            self.assertFalse(linked(dict(fixture, **change)))
        insight_store.refresh(self.root)
        with patch.object(insight_rank, "india_today", return_value=day):
            report = insight_rank.shortlist(self.root, mix=True, fixtures=[fixture])
            unrelated = insight_rank.shortlist(self.root, mix=True, fixtures=[dict(fixture, team="X", opponent="Y")])
            self.assertTrue(unrelated["below_floor"])
            self.assertFalse(unrelated["picks"])
            self.assertEqual([p["subject"] for p in report["picks"]], ["b"])
            self.assertIn("same opponents", report["picks"][0]["adjustments"])
        # Matchup picks older than five years must clear the 60-point older-story floor.
        with patch.object(insight_rank, "india_today", return_value=date(2031, 2, 10)):
            ancient = insight_rank.shortlist(self.root, mix=True, fixtures=[fixture])
            self.assertTrue(ancient["below_floor"])
            self.assertFalse(ancient["picks"])
        self.db.execute("UPDATE matches SET level='international'")
        self.assertEqual(len(linked(dict(fixture, level="international"))), 3)

    def test_match_story(self):
        lead = dict(topic="partnership", team="B", runs=145, team_runs=145)
        data = dict(teams=["A", "B"], result="win", winner="B", innings=[
            dict(team="A", runs=144, wickets=4), dict(team="B", runs=145, wickets=0)])
        self.assertIn("without losing a wicket", insight_rank.match_story(data, lead)[0])
        self.assertEqual(insight_rank.match_story(dict(data, result="tie"), lead), ("", 0))
        self.assertIn("B still won", insight_rank.match_story(data, dict(lead, team="A", runs=100))[0])

    def test_fixed_bowling_windows(self):
        fixture = dict(team="B", opponent="A", gender="female", format="T20",
                       competition="Cup", level="club", balls_per_over=6)
        day = date(2025, 1, 5)
        self.db.execute("INSERT INTO chase_targets VALUES('a',20,20,151,NULL)")
        for pid, legal, runs, wickets in (("Pat", 24, 14, 2), ("Team", 96, 125, 4)):
            self.db.execute(
                "INSERT INTO figures VALUES('a',1,'B','A',?,?,0,0,0,0,?,?,?,0,0,0)",
                (pid, pid, legal, runs, wickets),
            )
        self.db.executemany(
            "INSERT INTO phases VALUES('a',1,?,?,0,0,?,?,?)",
            [(1,"Pat",12,8,2), (1,"Team",24,26,1),
             (3,"Pat",12,6,0), (3,"Team",18,24,2)],
        )

        def picks():
            links = insight_rank.matchup_links(self.db, [fixture], day)
            return {p["topic"]: p for p in insight_rank.bowling_angles(self.db, links, day)}

        self.assertEqual(set(picks()), {"early_wickets", "death_bowling"})
        early = picks()["early_wickets"]
        self.assertIn("2 for 8", early["summary"])
        self.assertNotIn("powerplay", early["summary"].lower())
        death = picks()["death_bowling"]
        self.assertIn("3.00 runs per over", death["angle"])
        self.assertIn("overs 16-20", daily.pick_html(1, dict(death, why_selected=death["angle"],
                                                            adjustments={}, selection_score=55)))
        self.db.execute("UPDATE phases SET legal_balls=17 WHERE phase=3 AND player_id='Team'")
        self.assertEqual(set(picks()), {"early_wickets"})
        for field in ("method='D/L'", "target_overs=19", "target_runs=148", "scheduled=19"):
            self.db.execute("UPDATE chase_targets SET scheduled=20, target_overs=20, target_runs=151, method=NULL")
            self.db.execute("UPDATE chase_targets SET " + field)
            self.assertFalse(picks())

    def test_daily_bowling_samples(self):
        day = date(2025, 1, 5)
        fixture = dict(team="B", opponent="A", gender="female", format="T20",
                       competition="Cup", level="club", balls_per_over=6)
        self.db.execute("UPDATE matches SET competition='Cup'")
        for mid, wickets in (("a", 3), ("b", 2), ("c", 2)):
            for pid, balls, runs, wk in (("Pat", 18, 17, wickets), ("Other", 102, 130, 2)):
                self.db.execute(
                    "INSERT INTO figures VALUES(?,1,'B','A',?,?,0,0,0,0,?,?,?,0,0,0)",
                    (mid, pid, pid, balls, runs, wk),
                )

        def angles():
            links = insight_rank.matchup_links(self.db, [fixture], day)
            return {p["topic"]: p for p in insight_rank.bowling_angles(self.db, links, day)}

        picks = angles()
        self.assertIn("3 for 17", picks["strike_bowling"]["summary"])
        matchup = picks["bowling_matchup"]
        self.assertIn("7 wickets in 54", matchup["summary"])
        self.assertIn("51.0 balls per wicket", matchup["angle"])
        self.assertTrue(matchup["research_only"])
        self.assertIn("a, b, c", daily.pick_html(1, dict(matchup, why_selected=matchup["angle"],
                                                      adjustments={}, selection_score=55)))
        self.db.execute("UPDATE matches SET level='international'")
        fixture["level"] = "international"
        self.assertEqual(set(angles()), {"strike_bowling"})
        self.db.execute("UPDATE figures SET legal_balls=100 WHERE player_id='Other'")
        self.assertFalse(angles())
        self.db.execute("UPDATE figures SET legal_balls=102 WHERE player_id='Other'")
        self.db.execute("INSERT INTO lineup_conflicts VALUES('a','Pat')")
        self.assertFalse(angles())

    def test_daily_wording(self):
        data = dict(teams=["A", "B"], result="win", winner="B", innings=[
            dict(team="A", runs=158, wickets=7, balls=120),
            dict(team="B", runs=161, wickets=4, balls=115)])
        def render(topic, team, summary="", **lead):
            return insight_rank.daily_story(data, dict(topic=topic, team=team, summary=summary, **lead))[0]
        share = render("batting_share", "B", "Ann scored 81", runs=81, balls_faced=45, team_runs=161)
        self.assertIn("including extras, added 80", share)
        self.assertEqual(share.count("Ann"), 1)
        stand = render("partnership", "A", runs=120, team_runs=158, batters=["One", "Two"])
        self.assertIn("B still won", stand)
        bowl = render("wicketless_control", "A", "Pat took no wickets", legal_balls=18,
                      conceded=12, other_conceded=149, other_balls=102)
        self.assertIn("4.00 runs versus 8.76", bowl)
        data["winner"] = "A"
        data["innings"][1].update(runs=70, wickets=10)
        recovery = render("wicket_cluster", "B", first_over=6, last_over=7, runs=2,
                          wickets=3, recovery={"runs": 33})
        self.assertIn("33 without loss", recovery)
        self.assertIn("70 all out", recovery)
        data["result"] = "tie"
        self.assertEqual(render("batting_share", "A", "Original"), "Original")

    def test_daily_mix(self):
        for mid in ("a", "b", "c"):
            self.db.execute(
                "INSERT INTO figures VALUES(?,1,'A','B',?,'Ann',1,80,55,0,0,0,0,0,0,0)",
                (mid, mid),
            )
        fixture = {
            "date": "2025-01-05",
            "team": "A",
            "opponent": "B",
            "gender": "female",
            "level": "club",
            "competition": "Cup",
            "format": "T20",
            "balls_per_over": 6,
        }
        insight_store.refresh(self.root)
        day = date(2025, 1, 5)
        with (
            patch.object(daily, "india_today", return_value=day),
            patch.object(insight_rank, "india_today", return_value=day),
        ):
            quiet = daily.daily(self.root, [], day)
            self.assertEqual(len(quiet["picks"]), 2)
            self.assertTrue(quiet["stopped_early"])
            self.assertIn("zero or below", daily.page(quiet))
            self.assertFalse(quiet["queue_available"])
            self.assertTrue(
                all(p["category"] == "Historical research" for p in quiet["picks"])
            )
            report = daily.daily(self.root, [fixture], day, 3)
            self.assertEqual(
                [p["category"] for p in report["picks"]],
                ["Historical research", "Historical research"],
            )
            self.assertTrue(report["picks"][0]["fixture_link"])
            self.assertIn("Selection score", daily.page(report))
            for run in (quiet, report):
                counts = run["source_counts"]
                for stage in ("candidates", "eligible"):
                    self.assertEqual(sum(counts[stage].values()), run[stage])
                self.assertEqual(counts["selected"], {"match": 2})
                for kind, n in counts["eligible"].items():
                    self.assertLessEqual(n, counts["candidates"][kind])
            for item in report["picks"]:
                self.assertEqual(item["score"], sum(item["points"].values()))
                self.assertEqual(item["selection_score"], item["score"] + sum(item["adjustments"].values()))
            self.assertIn("Historical match only", daily.page(report))
            self.assertGreater(report["picks"][0]["selection_score"],
                               report["picks"][-1]["selection_score"])
            self.assertIn("Only basic totals", report["skipped"][0]["reason"])
            self.assertIn("Why it matters", daily.page(report))
            self.assertTrue(all(p["why_selected"] for p in report["picks"]))
            self.assertTrue(all(p["selection_score"] > 0 for p in report["picks"]))
            # Add a five-match sample where a single innings accounts for half.
            for i in range(5):
                mid = f"focus{i}"
                self.add(mid, 1 + i % 4, "Focus")
                self.db.execute(
                    "INSERT INTO figures VALUES(?,1,'A','B','p','Ann',1,?,30,0,0,0,0,0,0,0)",
                    (mid, 40 if i == 0 else 10),
                )
            focus = dict(fixture, competition="Focus")
            # A high-scoring preview can still win without a reserved slot.
            with patch.object(daily, "preview_score", return_value={"specialist": 75}):
                first = daily.daily(self.root, [focus], day, 1)["picks"][0]
                self.assertEqual(first["category"], "Fixture preview")
                self.assertEqual(first["selection_score"], 87)
                evergreen = daily.daily(self.root, [dict(focus, kind="evergreen")], day, 1)
                self.assertEqual(evergreen["picks"][0]["category"], "Evergreen")
                self.assertEqual(evergreen["picks"][0]["selection_score"], 75)
            from cricsheet_lakehouse.approval import claim_keys
            from cricsheet_lakehouse.preview import preview

            cards = preview(
                self.db, focus, day, None, 30, self.root / "story-reviews.sqlite", fresh=True
            )["candidates"]
            with patch.object(daily, "recent_facts", return_value=claim_keys(cards)) as lookup:
                repeat = daily.daily(self.root, [focus], day, 3, platform="x")
                lookup.assert_called_once_with(self.root, day, "x")
            preview_pick = next(p for p in repeat["picks"] if "slot" in p)
            self.assertIn("50.0%", preview_pick["why_selected"])
            self.assertTrue(preview_pick["recent_publication"])
            self.assertEqual(preview_pick["adjustments"]["recent publication"], -12)
            self.assertIn("Review before reuse", daily.page(repeat))
            self.assertNotIn("Review before reuse", daily.page(report))
            self.assertEqual(
                daily.daily(self.root, [fixture], day, 1)["picks"][0]["category"],
                "Historical research",
            )
            with self.assertRaises(ValueError):
                daily.daily(self.root, [], date(2025, 1, 7))
            config = [
                {
                    "id": "<test>",
                    "complete": False,
                    "fixtures": [{**fixture, "date": "2025-01-01"}],
                }
            ]
            (self.root / "recap-series.json").write_text(json.dumps(config))
            recaps.refresh(self.root)
            report = daily.daily(self.root, [], day, 2)
            self.assertEqual(
                [p["category"] for p in report["picks"]],
                ["Historical research", "Match review"],
            )
            self.assertIn("&lt;test&gt;", daily.page(report))
            self.assertIn("Series completion unconfirmed", daily.page(report))
            self.assertIn("Matched", daily.page(report))
            self.assertNotIn("<test>", daily.page(report))

    def test_completed_series_daily(self):
        self.add("extra", 2)
        fixtures = []
        for mid in ("a", "b", "extra"):
            self.db.executemany(
                "INSERT INTO progression VALUES(?,1,?,?,?,?)",
                [(mid, 1, 4, 1, 6), (mid, 2, 10, 3, 12)],
            )
            day = self.db.execute(
                "SELECT date FROM matches WHERE match_id=?", (mid,)
            ).fetchone()[0]
            fixtures.append(
                {
                    "team": "A",
                    "opponent": "B",
                    "gender": "female",
                    "level": "club",
                    "format": "T20",
                    "competition": "Cup",
                    "date": day,
                }
            )
        (self.root / "recap-series.json").write_text(
            json.dumps([{"id": "Cup 2025", "fixtures": fixtures, "complete": True}])
        )
        insight_store.refresh(self.root)
        recaps.refresh(self.root)
        picks = daily.daily(self.root, [], daily.india_today(), 3)["picks"]
        self.assertEqual(
            [p["category"] for p in picks],
            ["Series review", "Historical research"],
        )
        self.assertEqual((picks[0]["gender"], picks[0]["format"]), ("female", "T20"))
        self.assertEqual(picks[0]["subject"], "Cup 2025")

        import hashlib
        from zipfile import ZipFile

        from cricsheet_lakehouse import on_demand

        path = self.root / "landing" / "test" / "source.zip"
        path.parent.mkdir(parents=True)
        with ZipFile(path, "w") as archive:
            for mid, day in self.db.execute(
                "SELECT match_id,date FROM matches WHERE competition='Cup'"
            ).fetchall():
                raw = json.dumps({"info": {"dates": [day]}}).encode()
                archive.writestr(mid + ".json", raw)
                self.db.execute(
                    "UPDATE matches SET sha256=? WHERE match_id=?",
                    (hashlib.sha256(raw).hexdigest(), mid),
                )
        recaps.refresh(self.root)
        request = {"root": self.root, "edition": "Cup 2025"}
        key = on_demand.query(**request)["candidates"][0]["selection"]
        with patch("cricsheet_lakehouse.series.export") as export:
            on_demand.export_selected(**request, select=key, out=self.root / "single")
            self.assertEqual(len(export.call_args.args[0]["slides"]), 1)
            self.db.execute("UPDATE matches SET sha256='changed' WHERE match_id='a'")
            with self.assertRaises(ValueError):
                on_demand.export_selected(
                    **request, select=key, out=self.root / "other"
                )
            export.assert_called_once()

    def test_editorial_score(self):
        def points(n, hits):
            return insight_rank.score(
                {
                    "topic": "batting_share",
                    "runs": 60,
                    "team_runs": 120,
                    "comparison": {"hits": hits, "sample": [{}] * n},
                },
                1,
            )

        self.assertGreater(sum(points(50, 0).values()), sum(points(20, 0).values()))
        self.assertGreater(sum(points(50, 0).values()), sum(points(50, 2).values()))
        with self.assertRaises(ValueError):
            points(10, 0)
        self.assertEqual(
            insight_rank.score({"topic": "wicket_cluster", "wickets": 3}, 30)["rarity"],
            0,
        )

    def test_editorial_shortlist(self):
        self.db.execute(
            "INSERT INTO figures VALUES('b',1,'A','B','a','Ann',1,95,45,0,0,0,0,0,0,0)"
        )
        insight_store.refresh(self.root)
        with patch.object(insight_rank, "india_today", return_value=date(2025, 1, 5)):
            result = insight_rank.shortlist(self.root)
            self.assertEqual(result, insight_rank.shortlist(self.root))
            self.assertEqual(result["catalog_lag_days"], 1)
            self.assertFalse(result["picks"][0]["in_recap_queue"])
            self.assertEqual(result["candidates"], 4)
            self.assertEqual(len({p["subject"] for p in result["picks"]}), 3)
            self.assertEqual(len(result["picks"]), 3)
            self.assertEqual(
                insight_rank.shortlist(self.root, term="other", days=1)["picks"][0][
                    "subject"
                ],
                "c",
            )
            self.assertFalse(
                insight_rank.shortlist(self.root, term="cup", days=1)["picks"]
            )
            (self.root / "recap-queue.json").write_text(
                json.dumps({"matches": {"c": {"state": "conflict"}}})
            )
            self.assertFalse(insight_rank.shortlist(self.root, term="other")["picks"])
            self.db.execute("UPDATE checkpoint SET version=2")
            with self.assertRaisesRegex(ValueError, "behind"):
                insight_rank.shortlist(self.root)

    def test_read_only_lookup(self):
        insight_store.refresh(self.root)
        self.assertEqual(insight_store.search(self.root, "ANN", 1)[0]["subject"], "c")
        self.assertEqual(len(insight_store.search(self.root, "cup")), 2)
        self.assertEqual(insight_store.search(self.root, "unknown"), [])
        with self.assertRaises(ValueError):
            insight_store.search(self.root, "", 0)

    def test_recent_publication_without_export(self):
        from cricsheet_lakehouse.approval import claim_keys, ledger

        insight_store.refresh(self.root)
        with closing(sqlite3.connect(self.root / "insights.sqlite")) as store:
            lead = insight_store.cached(store, "a")[0][0]
        fact, = claim_keys([lead])
        with closing(sqlite3.connect(self.root / "owner-decisions.sqlite", isolation_level=None)) as db:
            ledger(db)
            db.execute("CREATE TABLE published_insights(platform, fact, version)")
            db.execute("INSERT INTO published_insights VALUES ('x', ?, 'old')", (fact,))
            db.execute("""INSERT INTO decisions(folder,platform,version,action,recorded)
                          VALUES ('missing','x','old','published','2025-01-04T18:30:00+00:00')""")

        def pick(platform, day):
            with patch.object(insight_rank, "india_today", return_value=date(2025, 1, day)):
                result = insight_rank.shortlist(self.root, platform=platform)
                return next(c for c in result["picks"] if c["subject"] == "a")

        x = pick("x", 18)
        self.assertEqual(x["recent_publication_penalty"], 12)
        self.assertLessEqual(x["selection_score"], x["score"] - 12)
        self.assertEqual(x["score"], pick("instagram", 18)["score"])
        self.assertEqual(pick(None, 18)["recent_publication_penalty"], 12)
        self.assertNotIn("recent_publication_penalty", pick("instagram", 18))
        self.assertNotIn("recent_publication_penalty", pick("x", 19))
        self.assertNotIn("recent_publication_penalty", pick("x", 4))

    def test_prior_export_link(self):
        from cricsheet_lakehouse.approval import snapshot

        insight_store.refresh(self.root)
        with closing(sqlite3.connect(self.root / "insights.sqlite")) as store:
            lead = insight_store.cached(store, "a")[0][0]
        folder = self.root / "fixture"
        folder.mkdir()
        story = {
            "recap": {"kind": "matches", "id": "a"},
            "slides": [1],
            "posts": ["test"],
            "evidence": {"leads": [lead]},
        }
        (folder / "story.json").write_text(json.dumps(story))
        for name in ("instagram.txt", "x-01.txt", "01.png"):
            (folder / name).write_bytes(b"fixture")
        version = snapshot(folder, "x")[0]
        with closing(
            sqlite3.connect(self.root / "owner-decisions.sqlite", isolation_level=None)
        ) as db:
            db.execute(
                "CREATE TABLE decisions(id,folder,platform,version,action,recorded)"
            )
            db.execute(
                "INSERT INTO decisions VALUES(1,?,'x',?,'defer','fixture')",
                (str(folder), version),
            )
        self.assertEqual(
            insight_store.search(self.root, "cup")[-1]["past_exports"][0][
                "last_action"
            ],
            "defer",
        )
        self.assertEqual(insight_rank.shortlist(self.root, platform="x")["eligible"], 2)
        self.assertEqual(
            insight_rank.shortlist(self.root, platform="instagram")["eligible"], 3
        )
        (folder / "01.png").write_bytes(b"changed")
        self.assertEqual(insight_store.search(self.root, "cup")[-1]["past_exports"], [])

    def test_revisions(self):
        self.assertEqual(insight_store.refresh(self.root)["computed"], 3)
        with patch.object(recaps, "match_leads", side_effect=AssertionError):
            self.assertEqual(insight_store.refresh(self.root)["reused"], 3)
        self.add("late", 2)
        self.assertEqual(insight_store.refresh(self.root)["computed"], 2)
        self.db.execute("UPDATE matches SET sha256='v2' WHERE match_id='a'")
        self.db.execute("UPDATE partnerships SET runs=90 WHERE match_id='a'")
        result = insight_store.refresh(self.root)
        self.assertEqual(result["computed"], 3)
        self.assertEqual(result["revisions"], 1)
        self.db.execute("DELETE FROM matches WHERE match_id='b'")
        self.assertEqual(insight_store.refresh(self.root)["removed"], 1)
        with closing(sqlite3.connect(self.root / "insights.sqlite")) as store:
            self.assertEqual(
                store.execute("SELECT count(*) FROM insights").fetchone()[0], 3
            )
            self.assertEqual(
                store.execute("SELECT count(*) FROM revisions").fetchone()[0], 5
            )
            self.assertEqual(insight_store.cached(store, "a")[0][0]["runs"], 90)

    def test_rollback_and_series(self):
        config = self.root / "recap-series.json"
        fixture = {
            "date": "2025-01-01",
            "team": "A",
            "opponent": "B",
            "gender": "female",
            "level": "club",
            "competition": "Cup",
            "format": "T20",
        }
        config.write_text(
            json.dumps([{"id": "sample", "fixtures": [fixture], "complete": True}])
        )
        insight_store.refresh(self.root)
        with patch.object(recaps, "match_leads", side_effect=AssertionError):
            recaps.refresh(self.root)
        self.db.execute("UPDATE matches SET sha256='v2'")
        config.write_text("[{}]")
        with self.assertRaises(KeyError):
            insight_store.refresh(self.root)
        with closing(sqlite3.connect(self.root / "insights.sqlite")) as store:
            self.assertEqual(
                store.execute("SELECT count(*) FROM revisions").fetchone()[0], 4
            )
            self.assertEqual(
                store.execute(
                    "SELECT count(*) FROM latest WHERE kind='series'"
                ).fetchone()[0],
                1,
            )
