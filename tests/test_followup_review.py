import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse import catalog, storycraft
from cricsheet_lakehouse import story_display as sd
from cricsheet_lakehouse.insight_rank import review_history
from examples.blind_review import project, write_deck
from examples.followup_review import prior_answers, sample


def source(**opts):
    return dict(
        dict(
            team1="Red",
            team2="Green",
            gender="female",
            format="ODM",
            scheduled=50,
            competition="Shield",
            level="club",
            balls_per_over=6,
        ),
        **opts,
    )


def chase():
    def delivery(player, runs, **kw):
        return dict(batter=player, non_striker="B", runs={"total": runs}, **kw)

    balls = [
        delivery("A", 0, wickets=[dict(kind="bowled")]),
        delivery("C", 1, wickets=[dict(kind="run out")]),
        delivery("D", 1, extras={"wides": 1}),
        delivery("D", 4),
        delivery("D", 4),
    ]
    return dict(
        info=dict(
            match_type="ODM", overs=50, outcome=dict(winner="Green", by={"wickets": 8})
        ),
        innings=[
            dict(team="Red", overs=[dict(deliveries=[delivery("X", 9)])]),
            dict(
                team="Green",
                overs=[dict(deliveries=balls)],
                target=dict(runs=10, overs=50),
            ),
        ],
    )


class DisplayTests(unittest.TestCase):
    def test_evidence_first(self):
        item = dict(
            kind="match",
            topic="partnership",
            date="2021-02-02",
            matches=["a"],
            summary="A and B added 120.",
        )
        f = dict(
            team="Red",
            opponent="Green",
            date="2021-02-03",
            format="T20",
            balls_per_over=6,
            gender="female",
            level="club",
            competition="Shield",
        )
        item["story_context"] = sd.context(item, [source()], [f])
        view = project(item, f)
        self.assertEqual(view["relationship"], "Archive")
        self.assertIn("50 overs", view["fixture"])
        self.assertNotIn("T20", str(view))
        f["format"] = "ODM"
        self.assertEqual(sd.context(item, [source()], [f])["kind"], "Head-to-head")
        self.assertEqual(
            sd.context(item, [source(team2="White")], [f])["kind"], "Team history"
        )
        for g in [
            source(gender="male"),
            source(competition="Other"),
            source(balls_per_over=5),
            source(team1="Black", team2="White"),
        ]:
            self.assertFalse(sd.context(item, [g], [f])["links"])
        self.assertFalse(
            sd.context(item, [source(team1="White"), source(team2="Black")], [f])[
                "links"
            ]
        )

    def test_raw_recovery_requires_standard_chase(self):
        doc = chase()
        fact = sd.recovery(doc)
        self.assertEqual(
            (fact["start"], fact["wickets"], fact["stand"], fact["legal"]), (1, 2, 9, 2)
        )
        card = dict(
            topic="partnership",
            headline="B and D added 9",
            summary="B and D batted.",
            team="Green",
        )
        sd.frame(card, fact)
        self.assertIn("1/2", card["headline"])
        self.assertIn("9 in 2 legal balls", card["summary"])
        for key, val in (("method", "D/L"), ("winner", "Red")):
            bad = chase()
            bad["info"]["outcome"][key] = val
            self.assertIsNone(sd.recovery(bad))
        doc["innings"][1]["target"]["overs"] = 43
        self.assertIsNone(sd.recovery(doc))

    def test_partnership_must_match_the_actual_stand(self):
        fact = sd.recovery(chase())
        item = dict(
            topic="big_stand",
            team="Green",
            headline="B and D added 99",
            summary="Chase.",
        )
        sd.frame(item, fact)
        self.assertEqual(item["headline"], "B and D added 99")
        item.update(headline="B and D added 9", evidence=[{"innings": 1}])
        sd.frame(item, fact)
        self.assertEqual(item["headline"], "B and D added 9")

    def test_multiple_tours_and_innings_contrast(self):
        games = [source(), source(competition="Another tour")]
        item = dict(kind="matchup", competition="Another tour")
        info = sd.context(item, games, [])
        self.assertNotIn("Another tour", info["source"])
        self.assertIn("2 matches", info["source"])
        card = dict(
            topic="bowling_pair",
            team="Red",
            evidence=[dict(pair_wickets=8, opponent="Green")],
        )
        sd.bowling_contrast(card, dict(result="win", winner="Green"))
        self.assertIn("Green still won", card["headline"])

    def test_final_ball_verified_and_other_context_kept(self):
        doc = chase()
        doc["info"].update(
            overs=20,
            match_type="T20",
            outcome={"winner": "Green", "by": {"wickets": 2}},
        )
        chase_inn = doc["innings"][1]
        chase_inn["target"]["overs"] = 20
        balls = chase_inn["overs"][0]["deliveries"]
        dot = dict(batter="D", non_striker="B", runs={"total": 0})
        balls[2:2] = [
            dict(dot, batter=str(i), wickets=[dict(kind="caught")]) for i in range(6)
        ] + [dot] * 110
        card = dict(topic="early_collapse", headline="Red lost four early wickets")
        sd.frame(card, sd.recovery(doc))
        self.assertIn("final ball", card["headline"])
        self.assertIn("four early wickets", card["summary"])
        balls.pop(10)
        self.assertFalse(sd.recovery(doc)["final"])

    def test_overlay_preserves_fingerprint_and_ambiguous_names(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(catalog.SCHEMA)
            db.execute("""INSERT INTO matches(match_id,format,level,team1,team2,gender)
                         VALUES ('m','T20','club','Red','Green','female')""")
            db.executemany(
                "INSERT INTO figures(match_id,player_id,player) VALUES ('m',?,?)",
                [("x", "AA Player"), ("y", "BC Test"), ("z", "BC Test")],
            )
            card = dict(
                subject="m",
                matches=["m"],
                kind="match",
                topic="batting_share",
                summary="AA Player scored more runs than BC Test.",
            )
            old = storycraft.fingerprint(card)
            names = {
                "x": dict(
                    cricsheet_name="AA Player",
                    full_name="Ada Player",
                    source="https://example.com/a",
                ),
                "y": dict(
                    cricsheet_name="BC Test",
                    full_name="Ben Test",
                    source="https://example.com/b",
                ),
            }
            sd.prepare_display(db, [card], [], names)
            self.assertEqual(
                card["display"]["summary"], "Ada Player scored more runs than BC Test."
            )
            self.assertEqual(storycraft.fingerprint(card), old)

    def test_recent_variant_is_remembered(self):
        from datetime import date

        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "idea-history").mkdir()
            (base / "idea-history" / "2021-02-01.json").write_text(
                json.dumps(dict(subjects=[], topics=["big_stand", "partnership"]))
            )
            self.assertEqual(
                review_history(base, date(2021, 2, 2))[1], {"partnership": 12}
            )


class FollowUpTests(unittest.TestCase):
    def test_skip_rated_evidence_and_interleave(self):
        def card(token, mid, kind="Archive", title=None):
            return dict(id=token, games=[mid], title=title or token, relationship=kind)

        rows = [
            ("stand", card("b", "1"), 2),
            ("stand", card("c", "2"), 3),
            ("stand", card("d", "3", "Team history"), 4),
            ("stand", card("e", "4"), 5),
            ("collapse", card("f", "5"), 6),
            ("duel", card("g", "6", title="a"), 7),
        ]
        deck, key, counts = sample(rows, [card("a", "1")])
        self.assertEqual([c["id"] for c in deck], ["d", "f", "c"])
        self.assertEqual(set(key), {"d", "f", "c"})
        self.assertEqual(sum(counts.values()), 3)

    def test_other_exports_and_stale_tokens_fail_closed(self):
        study = dict(study="one", deck=[dict(id="a")])
        answer = {"a": dict(rating="Irrelevant")}
        for data in (
            dict(study="two", answers=answer),
            dict(study="one", answers={"z": answer["a"]}),
            dict(study="one", answers={"a": dict(rating="")}),
        ):
            with self.assertRaises(ValueError):
                prior_answers(study, data)
        self.assertEqual(
            prior_answers(study, dict(study="one", answers=answer)), {"a": "Irrelevant"}
        )

    def test_cannot_replace_reviewed_deck(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            write_deck(folder, [{"id": "a"}], {"a": [1]}, "t")
            original = (folder / "review.html").read_bytes()
            with self.assertRaises(ValueError):
                write_deck(folder, [{"id": "z"}], {"z": [2]}, "t")
            self.assertEqual((folder / "review.html").read_bytes(), original)
