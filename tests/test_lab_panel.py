import unittest
import sqlite3
from pathlib import Path
from contextlib import closing
from research.r8_panel import peers,coverage,attribution
from research.r8_lifecycle import Episode
from research.compare_periods import compare
from research.swing_rules import select,evaluate
from research.shadow_replay import M,Bar,Series
from eval_r8 import Bar as OHLC
from r8_shadow import schema,save_coverage,RULES

class Panel(unittest.TestCase):
    def test_saved_periods(self):
        out=compare(Path(__file__).resolve().parents[1]/"research/results/gemini-round6-2026-12-20")
        self.assertEqual(out["shared"],384)
        self.assertEqual(out["30"]["eligible"],216)
        self.assertEqual(out["30"]["both"],[])
    def test_controls(self):
        p={str(i):(1,100,1) for i in range(20)}
        p["18"]=(1,100,-1)
        self.assertEqual(len(peers(p,"0",set(p)-{"2"})),17)
        with closing(sqlite3.connect(":memory:")) as db:
            schema(db)
            save_coverage(db,M,["A","B"],{("A","LONG",RULES[0]):(1,0)})
            self.assertEqual(coverage(db,M)[1]["A","LONG",RULES[0]],(1,0))
            self.assertIsNone(coverage(db,2*M))
    def test_panel_uses_only_exact_no_trigger(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory=sqlite3.Row
            schema(db)
            symbols=[str(i) for i in range(16)]
            t=3000*M
            codes={(s,"LONG",RULES[0]):(1 if s=="0" else 2 if s=="1" else 0,3) for s in symbols}
            save_coverage(db,t,symbols,codes)
            db.execute("INSERT INTO r8_raw_triggers VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       ("a","s","0",RULES[0],"LONG",t-1,t+1,"PATH",100,1,1,None,None,None,1,"{}"))
            def make(step):
                return Series([Bar(t+i*step-1,t+i*step,100,101,99,100,100,50) for i in range(-300,21)],step)
            data=[{s:make(n*M) for s in symbols} for n in (1,5,15)]
            rows=attribution(data,db,t+20*M)
            self.assertEqual(rows[0]["matchedN"],14)
            self.assertEqual(rows[0]["grossMatchedExcess"],0)
            self.assertIsNone(rows[0]["beta"])
            self.assertEqual(rows[-1]["status"],"PENDING")
    def test_phases(self):
        e=Episode("session","A","LONG")
        x=dict(c=100,atr=2,pre=True,ignition=False,expansion=False,exhaustion=False,
               reclaim=False,flow5=.4,prior=100,bound=99,ext=.2)
        e.step(M,x,[])
        e.step(2*M,dict(x,ignition=True),[])
        e.step(3*M,dict(x,c=104,expansion=True),[])
        e.step(4*M,dict(x,c=103,reclaim=True),[])
        e.step(5*M,dict(x,c=103,exhaustion=True),[])
        self.assertEqual([v["phase"] for v in e.transitions],
                         ["PRE_MOVE","IGNITION","EXPANSION","CONTINUATION","EXHAUSTION"])
        e.step(6*M,None,[])
        self.assertIsNone(e.state)
        e.step(7*M,dict(x,ignition=True,bound=101),[])
        e.step(8*M,dict(x,flow5=-.2),[])
        self.assertEqual(e.transitions[-2]["phase"],"FAILED_BREAK")
    def test_swing(self):
        seq=[OHLC(i,100,102,98,100) for i in range(200)]
        vol=[(2e6,1.2e6)]*200
        self.assertIsNone(select(seq,seq[:15],"LONG",None,0,1,vol))
        self.assertEqual(select(seq,seq[:15],"LONG",4,0,1,vol),[])
        self.assertEqual(evaluate(None,"A",0,"LONG",0,"holdout")["status"],"PURGED")
