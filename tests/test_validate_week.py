import hashlib
import json
import sqlite3
import struct
import unittest
import zlib
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from cricsheet_lakehouse.moments import moment
from cricsheet_lakehouse.preflight import verify
from cricsheet_lakehouse.validate_week import validate


class Validation(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""create table matches(match_id,sha256,team1,team2,format,gender,level,competition,date);
        create table batter_pressure(match_id);""")
        self.days = [
            {
                "day": f"2027-01-0{i}",
                "suggestion": None,
                "existing_draft": f"missing/{i}",
            }
            for i in range(1, 8)
        ]
        self.folder = self.root / "weekly-alternates" / "1"
        self.folder.mkdir(parents=True)
        archive = self.root / "test.zip"
        self.archives = [archive]
        with ZipFile(archive, "w") as z:
            for i in range(1, 11):
                mid = str(i)
                balls = [
                    {"bowler": "X", "batter": "Y", "runs": {"total": n, "batter": n}}
                    for n in ([0] * 10 + [1] * 10 if i == 1 else [0, 1] * 10)
                ]
                doc = {
                    "info": {
                        "venue": "Park",
                        "dates": ["2026-01-01"],
                        "gender": "female",
                        "match_type": "T20",
                        "teams": ["A", "B"],
                    },
                    "innings": [
                        {"team": "A", "overs": [{"over": 0, "deliveries": balls}]}
                    ],
                }
                raw = json.dumps(doc).encode()
                digest = hashlib.sha256(raw).hexdigest()
                z.writestr(mid + ".json", raw)
                self.db.execute(
                    "insert into matches values (?,?,'A','B','T20','female','club','Cup','2026-01-01')",
                    (mid, digest),
                )
                self.db.execute("insert into batter_pressure values (?)", (mid,))
                if i == 1:
                    self.doc, self.digest = doc, digest

    def export(self, pick):
        s = moment("1", self.digest, self.doc, pick)
        self.days[0]["suggestion"] = {
            **{k: s[k] for k in ("match_id", "sha256", "gender", "date", "format")},
            "title": s["slides"][0]["title"],
            "pick": pick,
            "fixture": ["A", "B"],
            "value": 10,
            "eligible_innings": 10,
            "equal_or_higher": 1,
            "catalog_matches": 10,
            "eligible_matches": 10,
        }
        for name, text in [
            ("instagram.txt", s["instagram"]),
            ("story.json", json.dumps(s)),
            ("x-01.txt", s["posts"][0]),
        ]:
            (self.folder / name).write_text(text, encoding="utf-8")

        def chunk(kind, data):
            return (
                struct.pack(">I", len(data))
                + kind
                + data
                + struct.pack(">I", zlib.crc32(kind + data))
            )

        (self.folder / "01.png").write_bytes(
            bytes.fromhex("89504e470d0a1a0a")
            + chunk(b"IHDR", bytes.fromhex("00000438000005460802000000"))
            + chunk(b"IDAT", zlib.compress(bytes(3241 * 1350)))
            + chunk(b"IEND", b"")
        )

    def test_corrupt_png(self):
        self.export("dots:X")
        path = self.folder / "01.png"
        data = bytearray(path.read_bytes())
        data[60] ^= 1
        path.write_bytes(data)
        self.assertIn("Damaged PNG chunk", self.report()[0]["issues"])

    def report(self):
        return validate(self.db, self.archives, self.root, self.days)

    def test_replay(self):
        for pick in ["bat:Y", "dots:X", "running:Y"]:
            self.export(pick)
            self.assertEqual(
                [r["status"] for r in self.report()], ["PASS"] + ["FAIL"] * 6
            )
            for field in (
                "value",
                "eligible_innings",
                "equal_or_higher",
                "catalog_matches",
            ):
                self.days[0]["suggestion"][field] += 1
                self.assertEqual(self.report()[0]["status"], "FAIL", field)
                self.days[0]["suggestion"][field] -= 1

    def test_export(self):
        self.export("bat:Y")
        (self.folder / "instagram.txt").write_text("altered")
        self.assertEqual(self.report()[0]["status"], "FAIL")
        self.export("bat:Y")
        self.archives = []
        self.assertEqual(self.report()[0]["status"], "FAIL")
        with self.assertRaises(ValueError):
            validate(self.db, [], self.root, self.days[:3])

    def test_dated_evidence_survives_lag(self):
        self.export("bat:Y")
        target = self.root / "landing" / "baseline"
        target.mkdir(parents=True)
        (target / "source.zip").write_bytes(self.archives[0].read_bytes())
        self.db.commit()
        with sqlite3.connect(self.root / "analytics.sqlite") as db:
            self.db.backup(db)
        db.close()
        with patch(
            "cricsheet_lakehouse.preflight.india_today", return_value=date(2027, 1, 1)
        ):
            self.assertEqual(verify(self.folder, "x", self.root)["scope"], "historical")
            (self.folder / "x-01.txt").write_text("Current record")
            with self.assertRaisesRegex(ValueError, "x-01"):
                verify(self.folder, "x", self.root)
            self.export("bat:Y")
            with sqlite3.connect(self.root / "analytics.sqlite") as db:
                db.execute("UPDATE matches SET sha256='revised'")
            db.close()
            with self.assertRaisesRegex(ValueError, "revised"):
                verify(self.folder, "instagram", self.root)
