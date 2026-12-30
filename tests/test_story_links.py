"""Regressions for linked findings, ranking and point-in-time replay."""

import os
import sqlite3
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from cricsheet_lakehouse import (
    editorial_rank,
    insight_rank,
    record_research,
    story_links,
    storycraft,
)
from examples import editorial_trials


class StoryChecks(unittest.TestCase):
    def test_allow_only_verified_distinct_matches(self):
        c = {
            "kind": "linked",
            "topic": "losing_centuries",
            "summary": "Two losses",
            "subject": "pair",
            "date": "2025-01-02",
            "matches": ["1", "2"],
            "evidence": [{"runs": 240}],
            "source_revisions": {"1": "a", "2": "b"},
        }
        valid = {"1": "a", "2": "b"}
        day = date(2025, 1, 3)
        self.assertTrue(editorial_rank.validate(c, valid, day))
        self.assertFalse(editorial_rank.validate(c, {"1": "a", "2": "c"}, day))
        self.assertFalse(
            editorial_rank.validate(dict(c, matches=["1", "1"]), valid, day)
        )
        self.assertFalse(editorial_rank.validate(c, valid, date(2025, 1, 2)))
        self.assertEqual(
            insight_rank.story_subject(dict(c, matches=["1"])), ("match", "1")
        )

    def test_replay_checks_completion_not_start(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""CREATE TABLE match_dates(match_id TEXT,end_date TEXT);
            INSERT INTO match_dates VALUES('1','2025-01-01'),('2','2025-01-05');""")
        c = {
            "subject": "a",
            "date": "2025-01-01",
            "matches": ["1"],
            "evidence": [{"recent_ids": ["2/1/bat"]}],
        }
        self.assertEqual(editorial_trials.checked_sources(db, c, "2025-01-06"), 2)
        for day in ("2025-01-04", "2025-01-05"):
            with self.assertRaises(ValueError):
                editorial_trials.checked_sources(db, c, day)
        c["matches"].append("missing")
        with self.assertRaises(ValueError):
            editorial_trials.checked_sources(db, c, "2025-01-06")

    def test_historical_join_requires_same_innings_and_player(self):
        archive = {
            "kind": "archive",
            "topic": "individual_score",
            "subject": "m",
            "player_id": "p",
            "history": {
                "successful chase": {
                    "prior": 60,
                    "rank": 2,
                    "denominator": 61,
                    "prior_ties": 0,
                }
            },
            "evidence": [{"innings": 2, "runs": 115, "balls": 53}],
        }
        calc = {
            "role": "batting",
            "innings": 2,
            "player": "P",
            "player_id": "p",
            "runs": 115,
            "balls": 53,
            "expected_runs": 62.4,
        }
        for changes in (
            {"player_id": "q"},
            {"innings": 1},
            {"balls": 54},
            {"runs": 114},
            {},
        ):
            c = {
                "kind": "critical",
                "topic": "impact_above_expected",
                "subject": "m",
                "calculation": calc | changes,
            }
            editorial_rank.contextualize([archive, c])
            self.assertEqual(bool(c.get("linked_chase")), not changes)
            self.assertIn("about 62", c["summary"])

    def test_copy_holds_and_feedback_survive_reframing(self):
        card = {"role": "Context", "title": "The chase", "body": "A rapid start."}
        c = {
            "kind": "critical",
            "topic": "impact_above_expected",
            "subject": "m",
            "summary": "A useful lead.",
        }
        for cards in (
            [],
            [card],
            [card, dict(card, body=" ")],
            [card, dict(card, title=None)],
        ):
            c["deep_thread"] = {"eligible": True, "card_count": 2, "cards": cards}
            self.assertEqual(storycraft.critique(c, [], {})["decision"], "hold")
        c["deep_thread"]["cards"] = [card, card]
        self.assertNotEqual(storycraft.critique(c, [], {})["decision"], "hold")
        c["previous_key"] = storycraft.fingerprint(c)
        c["summary"] = "A fresh headline."
        self.assertEqual(
            storycraft.critique(c, [], {c["previous_key"]: {"mark": "incorrect"}})[
                "decision"
            ],
            "hold",
        )

    def test_spell_minimum_and_boundaries(self):
        self.assertEqual(
            [
                record_research.spell_minimum(f)
                for f in ("IT20", "T20", "ODI", "ODM", "Test")
            ],
            [24, 24, 60, 60, 0],
        )
        m = {
            "canonical_format": "T20",
            "balls_per_over": 6,
            "result": "win",
            "winner": "B",
            "method": None,
            "scheduled": 20,
            "target_overs": 20,
            "first_team": "A",
            "second_team": "B",
            "first_runs": 10,
            "second_runs": 11,
            "target_runs": 11,
        }

        def innings(team, runs):
            deliveries = [{"runs": {"total": r, "batter": r}} for r in runs]
            return {"team": team, "overs": [{"over": 0, "deliveries": deliveries}]}

        doc = {"innings": [innings("A", [6, 4]), innings("B", [4, 3, 3, 1])]}
        leads = story_links.scoring_contrasts(m, doc)
        self.assertEqual(len(leads), 3)
        self.assertFalse(story_links.scoring_contrasts(dict(m, method="D/L"), doc))
        doc["innings"][0]["overs"][0]["deliveries"][0]["runs"]["non_boundary"] = True
        self.assertFalse(
            any("more sixes" in x for x in story_links.scoring_contrasts(m, doc))
        )


@unittest.skipUnless(
    os.getenv("CRICKET_RESEARCH_ROOT"), "requires local research archive"
)
class ArchiveLinks(unittest.TestCase):
    def test_linked_research(self):
        root = Path(os.environ["CRICKET_RESEARCH_ROOT"])
        db = editorial_trials.connect(root)
        self.addCleanup(db.close)
        day = date(2026, 12, 22)
        fixtures = [
            {
                "competition": "India Women tour of South Africa",
                "gender": "female",
                "format": "T20",
                "balls_per_over": 6,
                "level": "international",
                "team": "South Africa",
                "opponent": "India",
            }
        ]
        pairs = insight_rank.matchup_links(db, fixtures, day)
        focus = {"1563433", "1386123", "1493253", "1493258", "1527255", "1501348"}
        anchors = lambda matches, *args: [m for m in matches if m["match_id"] in focus]
        archives = sorted(
            (root / "landing").glob("*/source.zip"), key=lambda p: -p.stat().st_size
        )
        with patch.object(record_research, "select_matches", side_effect=anchors):
            cards, issues = record_research.research(db, archives, day, pairs=pairs)
        self.assertFalse(issues)
        evidence = {
            c["topic"]: c["evidence"][0] for c in cards if c["kind"] == "linked"
        }
        warner = evidence["losing_centuries"]
        self.assertEqual(
            (warner["runs"], warner["balls"], warner["days"], warner["unbeaten"]),
            (240, 130, 13, True),
        )
        self.assertEqual(
            (
                warner["multiple_players"],
                warner["multiple_unbeaten"],
                warner["season_runs"],
            ),
            (1, 1, 426),
        )
        self.assertEqual(warner["shortest"][0], 13)
        duel = evidence["haul_contrast"]
        self.assertEqual(
            (
                duel["duel"]["runs"],
                duel["duel"]["balls"],
                duel["spell"]["charged_runs"],
                duel["share"],
            ),
            (39, 13, 51, 76.5),
        )
        self.assertEqual(evidence["repeat_share"]["combined_sr"], 189.91)
        self.assertEqual(evidence["repeat_share"]["total"], 825)
        stands = evidence["repeat_stands"]
        self.assertEqual((stands["series_total"], stands["series_rank"]), (411, 2))
        by_key = {(c["subject"], c["topic"]): c["evidence"][0] for c in cards}
        pair = by_key["1386123", "opposing_spells"]["lower_pairs"][0]
        self.assertEqual((pair["match_id"], pair["runs"]), ("756785", 15))
        scan = by_key["1563433", "multi_century"]["recurring_centurions"][0]
        self.assertEqual((scan["games"], scan["sample"]), (3, 5))
        burst = by_key["1501348", "individual_score"]["closing_burst"]
        self.assertEqual((burst["runs"], burst["balls"], burst["total"]), (45, 16, 85))
        days = editorial_trials.sample(db)
        self.assertEqual(len({f["date"] for _, f in days}), 30)
        self.assertEqual({label for label, _ in days}, set(editorial_trials.GROUPS))
