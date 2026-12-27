"""Local theme checks without private production files."""

import argparse
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from cricsheet_lakehouse import brand


class BrandTest(unittest.TestCase):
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

    def test_reject_overflow(self):
        page = Mock()
        page.evaluate.return_value = False
        with self.assertRaisesRegex(ValueError, "layout"):
            brand.show(page, "fixture")
