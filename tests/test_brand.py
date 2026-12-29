"""Local theme checks without private production files."""

import argparse
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from cricsheet_lakehouse import brand


class BrandTest(unittest.TestCase):
    def test_local_pack_and_export_tracking(self):
        from unittest.mock import patch

        with TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            config = folder / "brand-dir.txt"
            with patch.object(brand, "Path", wraps=Path) as paths, patch.object(brand, "Brand") as theme:
                paths.side_effect = lambda path: config if path == "data/brand-dir.txt" else Path(path)
                self.assertIsNone(brand.local_theme())
                config.write_text(str(folder), encoding="utf8")
                brand.local_theme()
                theme.assert_called_with(folder)
                brand.local_theme(folder / "other")
                theme.assert_called_with(folder / "other")
            image = folder / "post.png"
            image.write_bytes(b"original")
            brand.mark_export(folder, theme)
            self.assertTrue(brand.has_brand(folder))
            image.write_bytes(b"changed")
            self.assertFalse(brand.has_brand(folder))

    def test_opt_in(self):
        parser = argparse.ArgumentParser()
        brand.option(parser)
        self.assertIsNone(parser.parse_args([]).brand_dir)
        self.assertEqual(
            parser.parse_args(["--brand-dir", "pack"]).brand_dir, Path("pack")
        )

    def test_pack(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            tokens = root / "brand-tokens.json"
            tokens.write_text("{}")
            with self.assertRaises(ValueError):
                brand.Brand(root)
            tokens.write_text(json.dumps({"version": "A2.2", "name": "CricByNumbers"}))
            with self.assertRaises(FileNotFoundError):
                brand.Brand(root)
            for path in (
                "logos/wordmark.svg",
                "logos/symbol.svg",
                "fonts/Inter.ttf",
                "fonts/PlayfairDisplay.ttf",
            ):
                (root / path).parent.mkdir(exist_ok=True)
                (root / path).write_bytes(b"fixture")
            (root / "brand.css").write_text("fonts/Inter.ttf fonts/PlayfairDisplay.ttf")
            theme = brand.Brand(root)
            html = theme.stat(
                ("Runs", "A <B>", "55", "runs", "detail", "caption"),
                "2024",
                "ODI",
                1080,
            )
            self.assertIn("A &lt;B&gt;", html)
            self.assertEqual(html.count("data:font/ttf"), 2)
            self.assertEqual(html.count("data:image/svg+xml"), 2)
            self.assertIn("--height:600", html)
            self.assertIn("Cricsheet.org", html)
            fact = {
                "title": "Runs by season",
                "value": "55",
                "unit": "runs",
                "bars": [("2023", 20), ("2024", 35)],
            }
            data = {
                "competition": "Cup",
                "name": "A",
                "slides": [fact],
                "date": "2030-01-01",
            }
            slide = theme.slide(data, fact, 1)
            self.assertNotIn(data["date"], slide)
            self.assertIn("2023", slide)
            self.assertIn("2024", slide)
            with self.assertRaises(ValueError):
                theme.slide(
                    data,
                    {"title": "Boundary share", "value": "101%", "unit": "runs"},
                    1,
                )

    def test_fmt_label_and_multiline_note(self):
        self.assertEqual(
            brand.fmt_label("India Women tour of South Africa · Apr 2026"),
            "India Women tour of South Africa · Apr\u00a02026",
        )
        self.assertEqual(
            brand.fmt_label("Big Bash League · Throwback (2022)"),
            "Big Bash League · Throwback\u00a0(2022)",
        )
        self.assertEqual(
            brand.fmt_label("CWC Qualifier Play-off"),
            "CWC Qualifier Play\u2011off",
        )
        self.assertEqual(brand.fmt_label("A & B"), "A &amp; B")
        self.assertEqual(
            brand.fmt_note("Line <1>\nLine 2"),
            "Line &lt;1&gt;<br>Line 2",
        )

    def test_reject_overflow(self):
        page = Mock()
        page.evaluate.return_value = False
        with self.assertRaisesRegex(ValueError, "layout"):
            brand.show(page, "fixture")
