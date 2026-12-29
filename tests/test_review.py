import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cricsheet_lakehouse.approval import check, ledger, record, snapshot, status
from cricsheet_lakehouse.brand import mark_export
from cricsheet_lakehouse.review import build, readiness


class Review(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "test.sqlite"
        self.folder = self.root / "Folder & one"
        self.folder.mkdir()
        (self.folder / "story.json").write_text('{"slides":[1],"posts":["test"]}')
        (self.folder / "01.png").write_bytes(b"image")
        (self.folder / "x-01.txt").write_text("<script>caption</script>")
        (self.folder / "instagram.txt").write_text("IG draft")

    def test_ranked_ideas_are_separate_from_draft_decisions(self):
        report = dict(posting_day="2026-12-29", latest_catalog_date="2026-12-21",
                      queue_available=False, picks=[])
        def render():
            return build(self.root, self.db, ideas=report).read_text(encoding="utf8")

        self.assertIn("No eligible recommendations", render())
        report["picks"].append(dict(category="Milestone", competition="Cup", topic="runs",
            summary="<script>invalid</script>", date="2026-12-20", why_selected="Top three",
            points={"sample": 10}, adjustments={}, selection_score=10, kind="milestone",
            subject="123"))
        html = render()
        self.assertIn("Recap queue unavailable", html)
        self.assertIn("&lt;script&gt;invalid", html)
        self.assertIn("Top three", html.split("<main>")[0])
        self.assertIn("Request another angle", html)
        self.assertIn('id="ideaTab"', html)
        self.assertNotIn("Read-only review", html)
        self.assertIn('id="draftArea"><div id="plan"', html)
        self.assertNotIn("Skips reset on reload", html)
        self.assertIn('<dialog id="requestBox"', html)
        self.assertIn('Evidence and scoring', html)
        self.assertFalse(self.db.exists())
        self.assertNotIn('id="ideas"', build(self.root, self.db).read_text(encoding="utf8"))

    def page(self):
        return build(self.root, self.db).read_text(encoding="utf-8")

    def test_absent_log(self):
        page = self.page()
        self.assertFalse(self.db.exists())
        self.assertIn('data-x="pending" data-instagram="pending"', page)
        self.assertIn("&lt;script&gt;caption", page)
        self.assertIn("Folder%20%26%20one/01.png", page)
        self.assertIn("IG draft", page)
        self.assertIn('data-art="unverified"', page)
        self.assertIn("Revise selected draft", page)
        self.assertIn("Copy request", page)

    def test_decision_and_revision(self):
        version = snapshot(self.folder, "x")[0]
        with closing(sqlite3.connect(self.db)) as db, db:
            ledger(db)
            db.execute(
                "INSERT INTO decisions(folder,platform,version,action,note) VALUES (?,'x',?,'approve','private note')",
                (str(self.folder.resolve()), version),
            )
        before = self.db.read_bytes()
        page = self.page()
        self.assertIn('data-x="approve" data-instagram="pending"', page)
        self.assertNotIn("private note", page)
        (self.folder / "01.png").write_bytes(b"changed")
        self.assertIn('data-x="changed"', self.page())
        self.assertEqual(before, self.db.read_bytes())

    def test_incomplete(self):
        (self.folder / "01.png").write_bytes(b"")
        self.assertNotIn("<article ", self.page())
        self.assertTrue((self.folder / "01.png").exists())
        (self.root / "review.html").write_text("user page")
        with self.assertRaises(ValueError):
            self.page()

    def test_checked_recap_and_launch_counts(self):
        (self.folder / "story.json").write_text(json.dumps({
            "slides": [1], "posts": ["test"], "recap": {"id": "cup"},
            "evidence": {"leads": [{"topic": "runs", "runs": 54}]},
            "date": "2026-12-01",
        }))
        (self.root / "launch-plan.json").write_text(json.dumps({
            "start": "2026-12-28", "days": {"2026-12-28": self.folder.name}, "reserves": [],
        }))
        version = snapshot(self.folder, "x")[0]
        with closing(sqlite3.connect(self.db)) as db, db:
            ledger(db)
            db.execute("INSERT INTO decisions(folder,platform,version,action) VALUES (?,'x',?,'approve')",
                       (str(self.folder.resolve()), version))
        before = self.db.read_bytes()
        with patch("cricsheet_lakehouse.approval.preflight", side_effect=[
            ValueError("Stale <source>"), {"warnings": ["Verify wording"], "evidence_dates": ["2026-12-01"]},
        ]):
            html = build(self.root, self.db, verify=True).read_text(encoding="utf8")
        self.assertIn('class="x" data-check="blocked"', html)
        self.assertIn('class="instagram" data-check="warning"', html)
        self.assertIn("Stale &lt;source&gt;", html)
        self.assertIn("Evidence dates: 2026-12-01", html)
        self.assertIn("X &middot; 0 days approved", html)
        self.assertIn("Check blocked", html)
        self.assertEqual(self.db.read_bytes(), before)

    def test_standalone_card_and_malformed_recap(self):
        (self.folder / "story.json").write_text('{"slides":[1],"posts":[1],"recap":{}}')
        single = self.root / "selected"
        single.mkdir()
        for suffix in (".txt", "-portrait.png", "-square.png"):
            (single / ("01" + suffix)).write_bytes(b"draft")
        (single / "01.json").write_text('{"story":{"id":"card"}}')
        with patch("cricsheet_lakehouse.approval.preflight", return_value={}):
            html = build(self.root, self.db, verify=True).read_text(encoding="utf8")
        self.assertIn('data-folder="selected"', html)
        self.assertIn('data-check="passed"', html)
        self.assertNotIn('data-folder="Folder &amp; one"', html)
        self.assertFalse(self.db.exists())

    def test_exclude_unverified_totals_before_launch_inventory(self):
        scope = {"level": "international", "fixtures": 8}
        story = {"story": {"id": "sample", "topic": "runs"}, "coverage": scope}
        path = self.folder / "story.json"
        story.update(slides=[1], posts=["test"])
        plan = {"start": "2027-01-03", "days": {"2027-01-03": self.folder.name}, "reserves": []}
        (self.root / "launch-plan.json").write_text(json.dumps(plan))
        path.write_text(json.dumps(story))
        for verify in (False, True):
            html = build(self.root, self.db, verify=verify).read_text(encoding="utf8")
            self.assertIn("Needs replacement", html)
            self.assertNotIn("<article ", html)
        scope["fixtures"] = 1
        path.write_text(json.dumps(story))
        self.assertIn("<article ", self.page())
        scope["research_only"] = "Coverage pending"
        path.write_text(json.dumps(story))
        self.assertNotIn("<article ", self.page())

    def test_nested_research_and_failed_exports(self):
        with patch("cricsheet_lakehouse.review.validation", return_value=("blocked", ["Invalid evidence"])):
            self.assertNotIn("<article ", build(self.root, self.db, verify=True).read_text(encoding="utf8"))
        item = {"scope": {"level": "international", "fixtures": 3},
                "story": {"id": "sample", "topic": "runs"}}
        path = self.folder / "story.json"
        path.write_text(json.dumps(dict(slides=[1], posts=["test"], evidence=[item])))
        self.assertNotIn("<article ", self.page())
        item["scope"]["fixtures"] = 1
        path.write_text(json.dumps(dict(slides=[1], posts=["test"], evidence=[item])))
        self.assertIn("<article ", self.page())

    def test_changed_during_check(self):
        with patch("cricsheet_lakehouse.review.check", return_value={"version": "other"}):
            html = build(self.root, self.db, verify=True).read_text(encoding="utf8")
        self.assertIn("changed during review", html)
        self.assertFalse(self.db.exists())

    def test_queue_navigation_and_escaped_title(self):
        (self.folder / "story.json").write_text(json.dumps({
            "name": "<Player>", "competition": "Cup & Shield",
            "slides": [1], "posts": ["caption"],
        }))
        page = self.page()
        self.assertIn("<h2>&lt;Player&gt;</h2>", page)
        self.assertIn("Cup &amp; Shield", page)
        for element in ("search", "bucket", "next", "prev", "back", "reset", "planBtn"):
            self.assertIn(f'id="{element}"', page)
        self.assertIn('id="plan" hidden', page)
        self.assertNotIn("{{cards}}", page)
        self.assertNotIn("{{stamp}}", page)
        self.assertNotIn("{{options}}", page)

    def test_readiness(self):
        approved = {"x": "approve", "instagram": "changed"}
        rows = {
            "day": ({"s"}, approved, "2027-01-03"),
            "copy": ({"s"}, approved, ""),
            "backup": ({"b"}, approved, ""),
            "wrong": ({"w"}, approved, "2027-01-07"),
        }
        plan = {
            "start": "2027-01-03",
            "days": {"2027-01-03": "day", "2027-01-04": "wrong"},
            "reserves": ["copy", "backup", "backup"],
        }
        html = readiness(plan, rows)
        self.assertIn("1 days approved", html)
        self.assertIn("1 backups approved", html)
        self.assertIn("0 days approved", html)
        self.assertIn("Wrong date", html)
        self.assertIn("Duplicate", html)
        self.assertIn("Edited since decision", html)

    def test_p03_x_and_instagram_handoff_post_thread_carousel_and_archive_isolation(self):
        """P0.3: exercise single post, X thread, and Instagram carousel through branded
        preview, evidence check, revision, independent owner review, and old-export isolation.
        """
        # 1. Single post (A2.2 branded)
        single = self.root / "handoff-single"
        single.mkdir()
        (single / "01-card.json").write_text(json.dumps({
            "story": {"id": "single-1", "topic": "turning_point_wpa", "headline": "Over 19 swing"},
            "date": "2026-06-21",
        }))
        (single / "01-card.txt").write_text("Throwback: Over 19 moved win probability from 53% to 98%.")
        (single / "01-card-portrait.png").write_bytes(b"a2-single-portrait")
        (single / "01-card-square.png").write_bytes(b"a2-single-square")
        mark_export(single, True)

        # 2. X thread (3 posts, A2.2 branded)
        thread = self.root / "handoff-thread"
        thread.mkdir()
        (thread / "story.json").write_text(json.dumps({
            "name": "Kapp Over 19 Thread",
            "slides": [1, 2, 3],
            "posts": ["1/ Powerplay 25/2", "2/ Middle 86/0", "3/ Over 19 sealed it"],
            "evidence": [{"story": {"id": "thread-1"}}],
            "date": "2026-06-21",
        }))
        for i in range(1, 4):
            (thread / f"0{i}.png").write_bytes(f"a2-thread-{i}".encode())
            (thread / f"x-0{i}.txt").write_text(f"{i}/3 Thread card {i} (Data: Cricsheet)")
        (thread / "instagram.txt").write_text("Full thread recap for Instagram.")
        mark_export(thread, True)

        # 3. Instagram carousel (4 slides, A2.2 branded)
        carousel = self.root / "handoff-carousel"
        carousel.mkdir()
        (carousel / "story.json").write_text(json.dumps({
            "name": "Maxwell 154* Carousel",
            "slides": [1, 2, 3, 4],
            "posts": ["Slide 1", "Slide 2", "Slide 3", "Slide 4"],
            "evidence": [{"story": {"id": "carousel-1"}}],
            "date": "2022-01-19",
        }))
        for i in range(1, 5):
            (carousel / f"0{i}.png").write_bytes(f"a2-carousel-{i}".encode())
            (carousel / f"x-0{i}.txt").write_text(f"{i}/4 Carousel slide {i}")
        (carousel / "instagram.txt").write_text("4-slide Instagram carousel caption.\nData: Cricsheet")
        mark_export(carousel, True)

        # 4. Old unbranded export (self.folder has no .a2-images) + research-only export (excluded)
        restricted = self.root / "handoff-research-only"
        restricted.mkdir()
        (restricted / "story.json").write_text(json.dumps({
            "slides": [1], "posts": ["Draft"], "coverage": {"research_only": "Hold"},
        }))
        (restricted / "01.png").write_bytes(b"img")
        (restricted / "x-01.txt").write_text("Hold me")
        (restricted / "instagram.txt").write_text("Hold me")

        with patch("cricsheet_lakehouse.approval.preflight", return_value={"evidence_dates": ["2026-06-21"]}):
            # Per-platform evidence check passes for all 3 branded formats before owner decisions
            for folder in (single, thread, carousel):
                for plat in ("x", "instagram"):
                    res = check(folder, plat, self.db)
                    self.assertEqual(res["blockers"], [])
                    self.assertEqual(res["decision"], "pending")

            # Record independent owner decisions in temporary ledger (never live ledger)
            with closing(sqlite3.connect(self.db)) as db, db:
                ledger(db)
                v_single = snapshot(single, "x")[0]
                v_thread = snapshot(thread, "x")[0]
                v_carousel = snapshot(carousel, "instagram")[0]
                record(db, single, "x", v_single, "approve")
                record(db, thread, "x", v_thread, "approve")
                record(db, carousel, "instagram", v_carousel, "approve")
                # Publishing stays manual: requires explicit owner reference
                with self.assertRaises(ValueError):
                    record(db, single, "x", v_single, "published", "")
                self.assertEqual(status(db, thread, "instagram", v_thread), "pending")
                self.assertEqual(status(db, carousel, "x", v_carousel), "pending")

            # Revision invalidates X approval on thread, while new revision folder starts cleanly pending
            (thread / "x-02.txt").write_text("2/3 Revised middle-overs recovery card")
            rev_thread = self.root / "handoff-thread-v2"
            rev_thread.mkdir()
            for p in thread.iterdir():
                if p.name != ".a2-images":
                    (rev_thread / p.name).write_bytes(p.read_bytes())
            mark_export(rev_thread, True)

            html = build(self.root, self.db, verify=True).read_text(encoding="utf8")

        # All branded formats appear with A2.2 badge and passed checks; research-only excluded
        self.assertIn('data-art="A2.2"', html)
        self.assertIn('data-folder="handoff-single" data-group="handoff-single" data-x="approve" data-instagram="pending"', html)
        self.assertIn('data-folder="handoff-thread" data-group="handoff-thread" data-x="changed" data-instagram="pending"', html)
        self.assertIn('data-folder="handoff-thread-v2" data-group="handoff-thread-v2" data-x="pending" data-instagram="pending"', html)
        self.assertIn('data-folder="handoff-carousel" data-group="handoff-carousel" data-x="pending" data-instagram="approve"', html)
        # Unbranded legacy export stays tagged unverified (sorted into Older artwork / archive)
        self.assertIn('data-art="unverified"', html)
        self.assertNotIn("handoff-research-only", html)
        # Request dialog JS expands all <details> (including deep research threads)
        self.assertIn("idea.querySelectorAll('details')", html)
