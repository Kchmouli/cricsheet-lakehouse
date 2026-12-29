import json
import unittest
from collections import Counter
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from cricsheet_lakehouse import editorial_rank as ed, record_research as rr, review, storycraft

TODAY = date(2026,12,29)


def ball(n, ex=None, wicket=None):
    return dict(batter="A",non_striker="B",bowler="C",extras=ex or {},
                runs=dict(total=n+sum((ex or {}).values()),batter=n),
                wickets=[{"kind":wicket}] if wicket else [])


class ArchiveRules(unittest.TestCase):
    def test_legal_balls_extras_and_recovery(self):
        raw = {"overs":[{"over":5,"deliveries":[ball(6)]},
                       {"over":6,"deliveries":[ball(0,{"wides":2}),ball(4,{"noballs":1}),
                          ball(0,{"byes":1}),ball(0,wicket="run out"),ball(0,wicket="bowled")]}]}
        self.assertEqual(rr.recovery_stand(raw),dict(pair=["A","B"],runs_after_six=8,legal_balls=3))
        detail = rr.batting_detail(raw,"A")
        self.assertEqual((detail["runs"],detail["balls"],detail["fours"],detail["sixes"]),(10,5,1,1))
        count = rr.passage(raw,7,7)
        self.assertEqual((count["runs"],count["wickets"],count["longest_dot_sequence"]),(8,2,2))
        self.assertEqual(count["bowlers"]["C"],dict(runs=7,wickets=1))
        self.assertEqual(count["most_wickets_within_12_balls"],2)

    def test_windows_and_result_filters(self):
        cuts = {n:(n,0,n*6) for n in range(1,7)}
        self.assertTrue(rr.complete(cuts,1,6))
        cuts[2] = (2,0,11)
        self.assertFalse(rr.complete(cuts,1,6))
        del cuts[2]
        self.assertFalse(rr.complete(cuts,1,6))
        game = dict(canonical_format="T20", balls_per_over=6, result="win",winner="A",
                    first_team="A",second_team="B",first_runs=120,second_runs=90,
                    target_runs=121,method=None,scheduled=20,target_overs=20)
        self.assertTrue(rr.standard(game))
        for change in (dict(method="D/L"),dict(target_runs=117),dict(target_overs=18),
                       dict(scheduled=18),dict(result="tie"),dict(second_runs=120),dict(winner="B"),
                       dict(canonical_format="Test"),dict(balls_per_over=5)):
            self.assertFalse(rr.standard({**game,**change}))

    def test_history_excludes_same_day_overlap_and_later_results(self):
        history = rr.History(None,[],True)
        m = dict(date="2025-02-02",competition="X",season="2025",level="club",venue_key="A")
        inn = dict(team="Red",opponent="Blue")
        def obs(end,key,value):
            return dict(m,date="2025-01-30",end_date=end),inn,value,key
        pool = [obs("2025-02-01","1",100),obs("2025-02-02","2",110),obs("2025-02-04","3",130),
                obs("2025-02-01","4",102),obs("2025-02-01","5",99)]
        r = history.compare(m,inn,100,pool)["format"]
        self.assertEqual((r["prior"],r["rank"],r["prior_ties"],r["denominator"]),(3,2,1,4))
        self.assertEqual(r["evidence_ids"],["1","4","5"])
        self.assertIsNone(rr.rank(500,[]))
        self.assertEqual(rr.rank(1,[(0,"2024-01-01","A")],low=True)["rank"],2)
        self.assertEqual(rr.positions([("A","B"),("A","C"),("X","Y")]),
                         {"A":"opener","B":"opener","C":3,"X":None,"Y":None})

    def test_bowling_team_and_scope(self):
        m = dict(date="2026-02-02",competition="X",season="2025",level="club",venue_key="A")
        inn = dict(team="Red",opponent="Blue")
        p = dict(m,date="2025-01-01",end_date="2025-01-01")
        pool = [(p,dict(inn,team="Yellow"),5,"a"),(dict(p,competition="Z"),inn,7,"b")]
        ranks = rr.History(None,[],False).compare(m,inn,6,pool,bowling=True)
        self.assertNotIn("opposition",ranks)
        self.assertEqual((ranks["team"]["rank"],ranks["format"]["rank"]),(1,2))


class EditorialRules(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = ed.settings(self.root)

    def candidate(self,mid="m",topic="close_finish"):
        return dict(subject=mid,topic=topic,kind="archive",rank=1,gender="female",format="T20",
                    team="Red",competition="Cup",date="2026-12-27",matches=[mid],category="Archive",
                    summary="Red needed 12 from 5 balls.",headline="Red won by one wicket",
                    angle="Red reached 145 on the last ball.",fixture_link=False,competition_link=False,
                    evidence=[dict(sha256="abc",match_id=mid,innings=2,location="A",level="club",
                                   format="T20",balls_per_over=6,outcome="Red won")],history={},strength=2)

    def test_config_floor_no_model_or_thread_bonus(self):
        self.assertEqual(sum(self.config["weights"].values()),100)
        for spec in ({"shares":{"simple":100}},{"floor":True},{"weights":dict(ed.WEIGHTS,visual=-3)}):
            (self.root/"editorial-ranking.json").write_text(json.dumps(spec))
            with self.assertRaises(ValueError):
                ed.settings(self.root)
        a,b = self.candidate(),self.candidate()
        b.update(deep_thread={"eligible":True,"card_count":8},critical_score=100)
        self.assertEqual(ed.assess(a,TODAY,self.config),ed.assess(b,TODAY,self.config))
        self.assertEqual(a["points"],b["points"])
        self.assertLessEqual(a["score"],100)
        self.assertEqual(ed.prepare([self.candidate()],TODAY,{"m":"abc"},dict(self.config,floor=100),
                                    Counter(),Counter()),[])

    def test_gate_scope_ties_and_missing_evidence(self):
        c = self.candidate()
        self.assertFalse(ed.validate(c,{},TODAY))
        self.assertFalse(ed.validate(c,{"m":"other"},TODAY))
        r = rr.rank(30,[(30,"2026-01-01","a")])
        c["history"]["format"] = r
        valid = {"m":"abc"}
        self.assertFalse(ed.validate(c,valid,TODAY))
        r["qualification"]="runs"
        self.assertTrue(ed.validate(c,valid,TODAY))
        r["prior_ties"]=3
        self.assertFalse(ed.validate(c,valid,TODAY))
        r["prior_ties"]=1
        r["last"]=c["date"]
        self.assertFalse(ed.validate(c,valid,TODAY))
        self.assertFalse(ed.validate(dict(self.candidate(),date="2026-12-29"),valid,TODAY))
        self.assertFalse(ed.validate(dict(self.candidate(),comparison=dict(hits=1,sample=5)),valid,TODAY))

    def test_rejection_deduplication_and_interface(self):
        a,b = self.candidate(),self.candidate("x")
        extra = self.candidate(topic="team_streak")
        extra["summary"]="Red won four straight."
        holds = Counter()
        pool = ed.prepare([a,b,extra],TODAY,{"m":"abc","x":"abc"},self.config,Counter(),holds)
        picks,library = ed.choose(pool,TODAY,self.config,{storycraft.fingerprint(b):dict(mark="incorrect")},
                                  holds,lambda x:x["subject"],lambda x:x["angle"],5)
        self.assertEqual([p["subject"] for p in picks],["m"])
        self.assertEqual(len(picks[0]["related"]),1)
        self.assertFalse(library)
        self.assertTrue(holds)
        key = storycraft.fingerprint(a)
        a["display"]={"headline":"<Red> won"}
        markup = review.ideas_panel(dict(picks=picks,posting_day=str(TODAY),
                                          latest_catalog_date=a["date"],queue_available=False))
        for text in (key,"researchView","&lt;Red&gt;",'data-action="save"','data-action="feedback"',
                     'data-action="alternative"',"Other angles","Advanced analytics","On this day"):
            self.assertIn(text,markup)
        self.assertNotIn("<Red>",markup)
        self.assertEqual(storycraft.fingerprint(a),key)
