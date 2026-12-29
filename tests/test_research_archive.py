"""Offline editorial regression. Set CRICKET_RESEARCH_ROOT to the local catalog directory."""

import hashlib
import json
import os
import sqlite3
import unittest
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from zipfile import ZipFile

from cricsheet_lakehouse import flagship_insights, record_research

DAY = date(2026, 12, 29)
FOCUS = ("1324652", "1527255", "1493258", "1493253", "1563433", "1561123", "1386123")
TEAMS = {
    "Australia",
    "England",
    "India",
    "New Zealand",
    "Pakistan",
    "South Africa",
    "Sri Lanka",
    "West Indies",
}


def independently_score(inn, start=0, stop=1000):
    runs = outs = legal = extras = 0
    scores, faced, fours, sixes = Counter(), Counter(), Counter(), Counter()
    for over in inn["overs"][start:stop]:
        for ball in over["deliveries"]:
            bat = ball["batter"]
            ex = ball.get("extras", {})
            value = ball["runs"]["batter"]
            assert ball["runs"]["total"] == value + sum(ex.values())
            runs += value + sum(ex.values())
            extras += sum(ex.values())
            scores[bat] += value
            if not ball["runs"].get("non_boundary"):
                fours[bat] += value == 4
                sixes[bat] += value == 6
            faced[bat] += "wides" not in ex
            legal += not (ex.get("wides") or ex.get("noballs"))
            outs += sum(
                w["kind"] not in {"retired hurt", "retired not out", "absent hurt"}
                for w in ball.get("wickets", [])
            )
    return (runs, outs, legal), scores, faced, extras, fours, sixes


@unittest.skipUnless(
    os.getenv("CRICKET_RESEARCH_ROOT"), "needs historical research catalog and archives"
)
class ArchiveRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["CRICKET_RESEARCH_ROOT"])
        cls.db = sqlite3.connect(
            (root / "analytics.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
        cls.addClassCleanup(cls.db.close)
        archives = sorted(
            (root / "landing").glob("*/source.zip"), key=lambda p: -p.stat().st_size
        )
        since = (DAY - timedelta(days=1095)).isoformat()
        cls.selected = {
            mid: (sha, dt)
            for mid, sha, dt, t1, t2 in cls.db.execute(
                """
            SELECT match_id,sha256,date,team1,team2 FROM matches WHERE gender='female'
              AND level='international' AND format IN ('IT20','T20') AND date>=? AND date<?
              AND match_id NOT IN (SELECT match_id FROM lineup_conflicts)""",
                (since, DAY.isoformat()),
            )
            if {t1, t2} <= TEAMS
        }
        pending = {mid: sha for mid, (sha, _) in cls.selected.items()}
        placeholders = ",".join("?" for _ in FOCUS)
        pending.update(
            cls.db.execute(
                f"SELECT match_id,sha256 FROM matches WHERE match_id IN ({placeholders})", FOCUS
            )
        )
        cls.raw = {}
        for path in archives:
            with ZipFile(path) as z:
                for mid in list(pending):
                    if mid + ".json" not in z.NameToInfo:
                        continue
                    data = z.read(mid + ".json")
                    if hashlib.sha256(data).hexdigest() == pending[mid]:
                        cls.raw[mid] = json.loads(data)
                        del pending[mid]
            if not pending:
                break
        if pending:
            raise AssertionError(f"Missing matching source revisions {sorted(pending)}")
        cards, issues = record_research.research(cls.db, archives, DAY, ids=FOCUS)
        if issues:
            raise AssertionError(issues)
        cls.cards = {(c["subject"], c["topic"]): c for c in cards}

    def test_perth_windows(self):
        inn, reply = self.raw["1324652"]["innings"]
        self.assertEqual(
            inn["powerplays"][0], {"type": "mandatory", "from": 0.1, "to": 3.6}
        )
        self.assertEqual(independently_score(inn, 0, 4)[0], (10, 2, 24))
        self.assertEqual(independently_score(inn, 0, 6)[0], (20, 3, 36))
        self.assertEqual(independently_score(inn)[0][:2], (142, 9))
        self.assertEqual(independently_score(reply)[0], (143, 4, 102))
        early = self.cards["1324652", "early_collapse"]
        self.assertIn("20/3 after six", early["headline"])
        self.assertEqual(early["evidence"][0]["next_runs"], 122)
        inn, reply = self.raw["1493253"]["innings"]
        self.assertEqual(independently_score(inn, 0, 15)[0], (128, 5, 90))
        self.assertEqual(independently_score(inn, 15)[0], (74, 3, 30))
        self.assertEqual(independently_score(reply)[0][0], 131)
        self.assertEqual(
            inn["powerplays"][1], {"type": "batting", "from": 16.1, "to": 17.6}
        )
        self.assertEqual(
            self.cards["1493253", "late_surge"]["evidence"][0]["finish"]["runs"], 74
        )

    def test_perth_rank_membership_against_phase_table(self):
        # team_phases is calculated from deliveries separately from progression.
        for mid, topic, phase, cutoff, qualifier, operator, value in (
            (
                "1324652",
                "early_collapse",
                "powerplay",
                "2023-01-04",
                "tp.wickets>=3",
                "<",
                20,
            ),
            (
                "1493253",
                "late_surge",
                "death",
                "2025-12-30",
                "i.legal_balls=120",
                ">",
                74,
            ),
        ):
            counts = self.db.execute(
                f"""
                SELECT count(*),sum(tp.runs {operator} ?),sum(tp.runs=?) FROM team_phases tp
                JOIN matches m USING(match_id) JOIN innings i USING(match_id,number)
                JOIN chase_targets t USING(match_id) JOIN match_dates d USING(match_id)
                JOIN innings b ON b.match_id=m.match_id AND b.number=2
                WHERE tp.number=1 AND tp.phase=? AND tp.complete AND {qualifier}
                AND m.competition='Big Bash League' AND m.gender='male' AND m.format='T20'
                AND m.result='win' AND t.method IS NULL AND t.scheduled=20 AND t.target_overs=20
                AND t.target_runs=i.runs+1 AND b.runs!=i.runs AND d.end_date<?
                AND m.match_id NOT IN (SELECT match_id FROM lineup_conflicts)
                """,
                (value, value, phase, cutoff),
            ).fetchone()
            r = self.cards[mid, topic]["history"]["competition"]
            self.assertEqual((r["prior"], r["rank"] - 1, r["prior_ties"]), counts)

    def test_centuries(self):
        for mid, num, player, runs, balls, total, topic in (
            ("1527255", 1, "L Wolvaardt", 115, 53, (193, 1, 99), "individual_score"),
            ("1493258", 0, "DA Warner", 130, 65, (205, 4, 120), "losing_score"),
        ):
            inn = self.raw[mid]["innings"]
            score, scores, faced, ex, fours, sixes = independently_score(inn[num])
            self.assertEqual(
                (score, scores[player], faced[player]), (total, runs, balls)
            )
            ev = self.cards[mid, topic]["evidence"][0]
            self.assertEqual(
                (ev["fours"], ev["sixes"], ev["extras"]),
                (fours[player], sixes[player], ex),
            )
            self.assertEqual(ev["other_batters"], sum(scores.values()) - runs)
            self.assertEqual(ev["share"], round(100 * runs / total[0], 1))
        chase = independently_score(self.raw["1493258"]["innings"][1])
        self.assertEqual(
            (chase[0], chase[1]["TP Ward"], chase[2]["TP Ward"]),
            ((207, 4, 107), 90, 49),
        )
        self.assertEqual(
            independently_score(self.raw["1527255"]["innings"][0])[0], (192, 4, 120)
        )
        opening = 0
        for ball in (
            b
            for o in self.raw["1527255"]["innings"][1]["overs"]
            for b in o["deliveries"]
        ):
            opening += ball["runs"]["total"]
            if ball.get("wickets"):
                break
        self.assertEqual(opening, 183)
        self.assertEqual(
            self.cards["1527255", "big_stand"]["history"]["format"]["value"], 183
        )
        self.assertEqual(
            self.cards["1527255", "individual_score"]["history"]["career"][
                "prior_ties"
            ],
            1,
        )
        player = self.raw["1527255"]["info"]["registry"]["people"]["L Wolvaardt"]
        previous = self.db.execute(
            """
            SELECT count(*),max(runs),sum(runs=115) FROM figures JOIN matches USING(match_id)
            JOIN match_dates USING(match_id) WHERE batted=1 AND player_id=? AND gender='female'
            AND level='international' AND format IN ('T20','IT20') AND balls_per_over=6
            AND end_date<'2026-04-22' AND match_id NOT IN (SELECT match_id FROM lineup_conflicts)""",
            (player,),
        ).fetchone()
        self.assertEqual(previous, (85, 115, 1))
        # Independent denominator from the scorecards, without History or rank().
        counts = self.db.execute("""
            SELECT count(*),sum(f.runs>130),sum(f.runs=130) FROM figures f
            JOIN innings i USING(match_id,number) JOIN matches m USING(match_id)
            JOIN match_dates d USING(match_id)
            WHERE m.competition='Big Bash League' AND m.gender='male' AND m.level='club'
            AND m.balls_per_over=6 AND m.format='T20' AND m.result='win' AND m.winner=i.opponent
            AND NOT i.forfeited AND f.batted AND d.end_date<'2026-01-03'
            AND m.match_id NOT IN (SELECT match_id FROM lineup_conflicts)""").fetchone()
        r = self.cards["1493258", "losing_score"]["history"][
            "competition losing scores"
        ]
        self.assertEqual((r["prior"], r["rank"] - 1, r["prior_ties"]), counts)
        self.assertEqual(counts, (5795, 0, 0))

    def test_india_against_raw_peer_innings(self):
        recent, peers = {}, {}
        for mid, (_, dt) in self.selected.items():
            doc = self.raw[mid]
            for n, inn in enumerate(doc["innings"], 1):
                if inn.get("super_over") or len(inn["overs"]) < 6:
                    continue
                if any(independently_score(inn, j, j + 1)[0][2] != 6 for j in range(6)):
                    continue
                value = independently_score(inn, 0, 6)[0][0]
                if "India" not in doc["info"]["teams"]:
                    peers[f"{mid}/{n}"] = value
                elif (
                    inn["team"] == "India"
                    and dt >= (DAY - timedelta(days=240)).isoformat()
                ):
                    recent[mid] = value
                    pp = inn.get("powerplays", [{}])[0]
                    self.assertEqual(
                        (pp.get("type"), pp.get("from"), int(pp.get("to", 0))),
                        ("mandatory", 0.1, 5),
                    )
        result = next(
            x
            for x in flagship_insights.detect_repeat_patterns(self.db, DAY)
            if x["phase"] == "powerplay"
            and x["role"] == "batting"
            and x["team"] == "India"
            and x["gender"] == "female"
            and x["canonical_format"] == "IT20"
            and x["pattern_type"] == "phase_scoring"
        )
        calc = result["calculation"]
        self.assertEqual(set(result["matches"]), set(recent))
        self.assertEqual(set(calc["peer_ids"]), set(peers))
        self.assertEqual((len(recent), sum(recent.values()), len(peers)), (9, 477, 209))
        avg = sum(peers.values()) / len(peers)
        self.assertEqual(
            (calc["baseline_mean_runs"], calc["team_mean_runs"]), (round(avg, 1), 53)
        )
        hits = [
            self.raw[mid]["info"]["outcome"] for mid, v in recent.items() if v > avg
        ]
        self.assertEqual(
            (len(hits), sum(x.get("winner") == "India" for x in hits)), (7, 3)
        )
        self.assertEqual(
            (
                calc["consistent"],
                calc["won_in_consistent"],
                calc["decided_in_consistent"],
            ),
            (7, 3, 7),
        )

    def test_madavi_three_centuries_match(self):
        inn1, inn2 = self.raw["1563433"]["innings"]
        t1, s1, b1, _, f1, x1 = independently_score(inn1)
        t2, s2, b2, _, f2, x2 = independently_score(inn2)
        self.assertEqual(t1[:2], (332, 5))
        self.assertEqual(t2[:2], (281, 9))
        self.assertEqual((s1["EA Perry"], b1["EA Perry"], f1["EA Perry"], x1["EA Perry"]), (115, 117, 10, 1))
        self.assertEqual((s1["P Litchfield"], b1["P Litchfield"], f1["P Litchfield"], x1["P Litchfield"]), (110, 97, 15, 1))
        self.assertEqual((s2["H Madavi"], b2["H Madavi"], f2["H Madavi"], x2["H Madavi"]), (109, 109, 12, 0))
        mc = self.cards["1563433", "multi_century"]
        self.assertEqual(
            mc["headline"],
            "Three centuries and a five-wicket haul as Australia beat Sri Lanka",
        )
        self.assertEqual(mc["evidence"][0]["centuries_count"], 3)
        self.assertEqual(mc["evidence"][0]["prior_matches_with_as_many"], 5)
        self.assertEqual(mc["evidence"][0]["prior_matches_with_combo"], 0)
        self.assertEqual(len(mc["evidence"][0]["five_wicket_hauls"]), 1)
        self.assertEqual(len(mc["evidence"][0]["higher_century_matches"]), 1)
        self.assertEqual(mc["evidence"][0]["higher_century_matches"][0]["match_id"], "1434288")
        # Wolvaardt higher-ranked curiosity check
        wolv = self.cards["1527255", "individual_score"]
        higher_names = [h["match_id"] for h in wolv["evidence"][0].get("higher_ranked", [])]
        self.assertEqual(higher_names, ["1375864", "1131237"])
        self.assertTrue(wolv["evidence"][0].get("highest_sr_among_top"))
        r = mc["history"]["format"]
        counts = self.db.execute(
            """WITH c AS (
                 SELECT match_id, COUNT(*) AS n FROM figures
                 WHERE batted=1 AND runs>=100 GROUP BY match_id
               )
               SELECT COUNT(*),
                      SUM(CASE WHEN COALESCE(c.n,0)>3 THEN 1 ELSE 0 END),
                      SUM(CASE WHEN COALESCE(c.n,0)=3 THEN 1 ELSE 0 END)
               FROM matches m JOIN match_dates d USING(match_id) JOIN match_context mc USING(match_id)
               LEFT JOIN c USING(match_id)
               WHERE m.gender='female' AND m.level='international' AND mc.canonical_format='ODI'
                 AND m.balls_per_over=6 AND d.end_date<'2026-12-20'
                 AND m.match_id NOT IN (SELECT match_id FROM lineup_conflicts)"""
        ).fetchone()
        self.assertEqual((r["prior"], r["rank"] - 1, r["prior_ties"]), counts)
        self.assertEqual(counts, (626, 1, 4))

    def test_suri_dominant_share_lead(self):
        inn1, inn2 = self.raw["1561123"]["innings"]
        t1, _, _, _, _, _ = independently_score(inn1)
        t2, s2, b2, ex2, f2, x2 = independently_score(inn2)
        self.assertEqual(t1[:2], (96, 10))
        self.assertEqual(t2[:2], (101, 1))
        self.assertEqual((s2["T Suri"], b2["T Suri"], ex2, f2["T Suri"], x2["T Suri"]), (75, 48, 7, 10, 4))
        card = self.cards["1561123", "individual_score"]
        self.assertIn("74.3% of United Arab Emirates’ chase (75* of 101)", card["headline"])
        self.assertIn("Everyone else, including 7 extras, added just 26.", card["summary"])

    def test_agar_sangha_opposing_spells(self):
        opp = self.cards["1386123", "opposing_spells"]
        self.assertIn("8 overs, 20 runs:", opp["headline"])
        ev = opp["evidence"][0]
        self.assertEqual(ev["combined_legal_balls"], 48)
        self.assertEqual(ev["combined_conceded"], 20)
        self.assertEqual(ev["combined_wickets"], 2)
        self.assertIn("competition", opp["history"])
        self.assertEqual(opp["history"]["competition"]["rank"] - 1 + opp["history"]["competition"]["prior_ties"], 1)
