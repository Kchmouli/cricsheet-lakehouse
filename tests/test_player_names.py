import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse import player_names as pn


class PlayerNamesTests(unittest.TestCase):
    def test_name_consistency_checks(self):
        self.assertTrue(pn.name_matches_cricsheet("GJ Maxwell", "Glenn Maxwell"))
        self.assertTrue(pn.name_matches_cricsheet("M Kapp", "Marizanne Kapp"))
        self.assertTrue(pn.name_matches_cricsheet("ADS Fletcher", "Andre Fletcher"))
        self.assertTrue(pn.name_matches_cricsheet("GWHM Perera", "Hasini Perera"))
        self.assertTrue(pn.name_matches_cricsheet("S Luus", "Suné Luus"))
        self.assertTrue(pn.name_matches_cricsheet("Shafali Verma", "Shafali Verma"))
        self.assertTrue(pn.name_matches_cricsheet("GJ Maxwell", "Glenn Maxwell (cricketer)"))
        # Mismatched surname or initial must be rejected
        self.assertFalse(pn.name_matches_cricsheet("GJ Maxwell", "Virat Kohli"))
        self.assertFalse(pn.name_matches_cricsheet("GJ Maxwell", "Adam Maxwell"))
        self.assertFalse(pn.name_matches_cricsheet("GWHM Perera", "Chamari Perera"))
        self.assertFalse(pn.name_matches_cricsheet("M Kapp", "Laura Wolvaardt"))

    def test_validate_entry_requires_https_source_and_consistent_name(self):
        ok = pn.validate_entry(
            "b681e71e",
            {
                "cricsheet_name": "GJ Maxwell",
                "full_name": "Glenn Maxwell",
                "source": "https://www.wikidata.org/wiki/Q5568989",
            },
        )
        self.assertEqual(ok["full_name"], "Glenn Maxwell")
        with self.assertRaises(ValueError):
            pn.validate_entry(
                "b681e71e",
                {"cricsheet_name": "GJ Maxwell", "full_name": "Glenn Maxwell", "source": "http://insecure.org"},
            )
        with self.assertRaises(ValueError):
            pn.validate_entry(
                "b681e71e",
                {"cricsheet_name": "GJ Maxwell", "full_name": "Wrong Person", "source": "https://www.wikidata.org/wiki/Q1"},
            )

    def test_merge_register_with_wikidata_preserves_manual_and_rejects_mismatches(self):
        reg = {
            "b681e71e": {"identifier": "b681e71e", "name": "GJ Maxwell", "key_cricinfo": "325026", "key_cricketarchive": ""},
            "bad00001": {"identifier": "bad00001", "name": "AB Smith", "key_cricinfo": "999999", "key_cricketarchive": ""},
            "manual01": {"identifier": "manual01", "name": "M Kapp", "key_cricinfo": "351836", "key_cricketarchive": ""},
            "ca000001": {"identifier": "ca000001", "name": "FH Allen", "key_cricinfo": "", "key_cricketarchive": "1777961"},
        }
        cricinfo_map = {
            "325026": ("Glenn Maxwell", "https://www.wikidata.org/wiki/Q5568989"),
            "999999": ("Completely Different", "https://www.wikidata.org/wiki/Q12345"),
            "351836": ("Marizanne Kapp", "https://www.wikidata.org/wiki/Q9999"),
        }
        ca_map = {
            "1777961": ("Finn Allen", "https://www.wikidata.org/wiki/Q60736800"),
        }
        existing = {
            "manual01": {
                "cricsheet_name": "M Kapp",
                "full_name": "Marizanne Kapp",
                "source": "https://example.org/verified-profile",
            }
        }
        merged, stats = pn.merge_register_with_wikidata(reg, cricinfo_map, ca_map, existing=existing)
        self.assertEqual(stats["accepted"], 2)
        self.assertEqual(stats["rejected_mismatch"], 1)
        self.assertEqual(stats["preserved_existing"], 1)
        self.assertEqual(merged["b681e71e"]["full_name"], "Glenn Maxwell")
        self.assertEqual(merged["ca000001"]["full_name"], "Finn Allen")
        # Manual source was preserved, not overwritten
        self.assertEqual(merged["manual01"]["source"], "https://example.org/verified-profile")
        self.assertNotIn("bad00001", merged)

    def test_add_and_load_roundtrip(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            reg_dir = root / "registers" / "20261220"
            reg_dir.mkdir(parents=True)
            (reg_dir / "people.csv").write_text(
                "identifier,name,unique_name,key_cricinfo\nb681e71e,GJ Maxwell,GJ Maxwell,325026\n",
                encoding="utf-8",
            )
            pn.add_entry(
                root,
                "b681e71e",
                "Glenn Maxwell",
                "https://www.wikidata.org/wiki/Q5568989",
            )
            loaded = pn.load_player_names(root / "player-names.json")
            self.assertEqual(loaded["b681e71e"]["full_name"], "Glenn Maxwell")

    def test_apply_to_daily_picks_replaces_verified_and_keeps_unverified_cricsheet(self):
        import sqlite3

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE figures (match_id TEXT, player_id TEXT, player TEXT)")
        db.executemany(
            "INSERT INTO figures VALUES (?,?,?)",
            [
                ("1324652", "p_green", "CJ Green"),
                ("1324652", "p_turner", "AJ Turner"),
                ("1324652", "p_unknown", "XY Unlisted"),
            ],
        )
        verified = {
            "p_green": {
                "cricsheet_name": "CJ Green",
                "full_name": "Chris Green",
                "source": "https://www.wikidata.org/wiki/Q18686464",
            },
            "p_turner": {
                "cricsheet_name": "AJ Turner",
                "full_name": "Ashton Turner",
                "source": "https://www.wikidata.org/wiki/Q16228070",
            },
        }
        picks = [
            {
                "kind": "critical",
                "subject": "1324652",
                "headline": "CJ Green and XY Unlisted stood out",
                "summary": "CJ Green bowled tightly while AJ Turner hit 61.",
                "why_selected": "Top spell by CJ Green.",
                "deep_thread": {
                    "eligible": True,
                    "cards": [
                        {"role": "Lead", "title": "CJ Green saved +24.4", "body": "CJ Green beat XY Unlisted."},
                        {"role": "Support", "title": "AJ Turner outpaced the match", "body": "AJ Turner made 61."},
                    ],
                },
            }
        ]
        pn.apply_to_daily_picks(db, picks, verified)
        self.assertEqual(picks[0]["headline"], "Chris Green and XY Unlisted stood out")
        self.assertIn("Chris Green", picks[0]["summary"])
        self.assertIn("Ashton Turner", picks[0]["summary"])
        self.assertIn("XY Unlisted", picks[0]["deep_thread"]["cards"][0]["body"])
        self.assertIn("Ashton Turner", picks[0]["deep_thread"]["cards"][1]["title"])


if __name__ == "__main__":
    unittest.main()
