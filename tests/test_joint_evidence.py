import csv
import json
import tempfile
import unittest
import zipfile
from collections import Counter
from pathlib import Path
from unittest.mock import Mock

import numpy as np

from research import office_evidence as o
from research import joint_evidence as j
from research.shadow_replay import M, Series, Bar


class SharedPaths(unittest.TestCase):
    def test_same_path_all_exits_two_sides(self):
        # Includes same-bar SL, late receipt and partial/runner. Reuse must not
        # change any payoff, even when the side is flipped.
        x=np.full((3,30,4),100.)
        x[0,0]=[100,103,98,101]
        x[1,:3]=[[100,103,100,102],[102,105,101,104],[104,104,98,101]]
        x[2,:3]=[[100,100,97,98],[98,99,95,96],[96,101,96,99]]
        rec=np.tile(np.arange(1,31)*M,(3,1))
        rec[1,0]+=M+1
        v,ties,names=o.shared_outcomes(x,rec,0,30,30*M)
        for a,side in enumerate((1,-1)):
            path=o.lab.signed(100*(x/100-1),side)
            for p,(label,tp,frac) in enumerate(o.hist.policy_defs(30,0)):
                if tp is not None:
                    ref,state=o.lab.barrier(path,tp,1.5,30)
                elif frac is not None:
                    ref,state=o.lab.partial(path,rec,np.zeros(3,dtype=np.int64),2.2,np.inf,1.5,30,fraction=frac)
                else:
                    ref=path[3][:,-1]
                    state=np.ones(3)
                np.testing.assert_allclose(v[a,p,::30],ref)
                np.testing.assert_array_equal(ties[a,p,::30],state==4)
        self.assertEqual(v[0,names.index("TP2.2_SL1.5"),0],-1.5)

    def test_gap_and_receipt_cutoff(self):
        p=np.full((2,6,4),100.)
        r=np.tile(np.arange(1,7)*M,(2,1))
        r[0,0]=7*M
        p[1,4]=np.nan
        v,_,_=o.shared_outcomes(p,r,0,5,6*M)
        self.assertEqual(list(np.flatnonzero(np.isfinite(v[0,0]))),[1])

    def test_nonoverlap_and_no_delay_across_symbol(self):
        idx=np.array([0,2,5,9,10,11,19])
        got=o.retained(idx,np.ones(20,bool),10,3,1)
        self.assertEqual(got.tolist(),[0,2,4])

    def test_minute_dedup_next_open(self):
        bars=[Bar(i*M-1,i*M,1.,1.,1.,1.,1.,.5) for i in range(1,11)]
        g={("test","v","x"):[("A",M+55,"LONG"),("A",M+4,"LONG")]}
        _,_,_,e=o.to_arrays({"A":Series(bars,M)},g,10*M)
        ids,t=next(iter(e.values()))
        self.assertEqual(ids.tolist(),[2])
        self.assertEqual(t.tolist(),[M+4])

    def test_matched_purge_and_insufficient_blocks(self):
        m=o.compare(np.array([1.,-5.,4.]),np.array([0.,1.,np.nan]),np.array([235,236,260]),5)
        self.assertEqual(m["matched_n"],1)
        self.assertEqual(m["excess_pct"],1.)
        self.assertIsNone(m["p_value"])

    def test_top3_by_contribution_and_net(self):
        r=o.metrics(np.array([4.,3.,2.,.1,-.5]),np.arange(5),np.zeros(5,bool))
        self.assertEqual(r["n_ex_top3"],2)
        self.assertAlmostEqual(r[j.TRIM],-4.)
        self.assertAlmostEqual(r[j.NET],15.2)
        self.assertAlmostEqual(r["goal20_net20_rate"],.4)

    def test_fresh_gate_and_duplicate(self):
        z=Mock()
        z.namelist.return_value=[]
        row=dict(symbol="A",recordedMs=90000,closeMs=60000,turnover24h=6000000,
                 atr5mPct=1,ema15mDistancePct=2,contractType="PERPETUAL",underlyingType="COIN",
                 researchCandidates='[{"id":"R08_MULTI_CORE","direction":"UP","version":"r08-multi-v1"}]')
        counts=Counter()
        o.read_groups(z,300000,1,[row,row,dict(row,closeMs=120000,recordedMs=180001),
                          dict(row,closeMs=180000,recordedMs=190000,turnover24h="")],counts)
        self.assertEqual(counts["R08_core"],3)
        self.assertEqual(counts["C5_missing_inputs"],1)
        self.assertEqual(counts["R08_REJECTED_C5"],1)
        self.assertEqual(counts["C5_R08_FRESH_LIQUID_EMA_GATE"],1)


class Decision(unittest.TestCase):
    def test_gates(self):
        r=dict(n=250,n_ex_top3=240,net_roe10x_020=.05,net20_roe_ex_top3=.01,pf_net20=1.2,
               matched_n=122,matched_blocks=8,block_ci_low=.01,excess_pct=.03,q_global=.03,q_office=.04)
        k=("C2_SWEEP_FLOW","SHORT","INVERSE","LONG","0","30","HOLD")
        folds={f:r.copy() for f in j.FOLDS}
        self.assertEqual(j.verdict(k,folds,r,True),"REVIEW_ONLY")
        self.assertEqual(j.verdict(k,folds,r,False),"PARKIR_CONTROL")
        self.assertEqual(j.verdict(k,folds,{},True),"PARKIR_CONTROL")
        self.assertFalse(j.screen(dict(r,q_global=None),"q_global"))
        self.assertFalse(j.screen(dict(r,matched_blocks=1),"q_global"))
        folds[j.FOLDS[0]][j.TRIM]=-.1
        self.assertEqual(j.verdict(k,folds,r,True),"PARKIR_STABILITY")
        folds[j.FOLDS[1]][j.NET]=0.
        self.assertEqual(j.verdict(k,folds,r,True),"STOP_COST")

    def test_index_hash_and_cutoff(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"INDEX.json"
            name="01-TECHNICAL-part001.zip"
            with zipfile.ZipFile(path.parent/name,"w") as z:
                z.writestr("x.csv","a,b")
            path.write_text(json.dumps(dict(schema="complete-evidence-v1",to_inclusive_ms=123,
                status="complete",archives=[dict(name=name,members=[dict(file="x.csv",sha256="bad",rows=1)])])))
            with self.assertRaisesRegex(ValueError,"cutoff"):
                o.full_files(path,122)
            with self.assertRaisesRegex(ValueError,"checksum"):
                list(o.full_technical(path,123))

    def test_home_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"trial"
            p.mkdir()
            (p/"site.json").write_text('{"site":"HOME"}')
            with self.assertRaisesRegex(ValueError,"non-OFFICE"):
                j.run(p)
            self.assertFalse((p/"joint").exists())

    def test_duplicate_and_arithmetic(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            cov=dict(start="2026-12-08",end="2026-12-21",symbols=1,candles=1440,coverageBySymbol={"A":1440},
                     rowsByDate={"2026-12-08":1440},folds=[[f,a,b] for f,a,b in zip(j.FOLDS,[0,7200,14400],[7200,14400,20160])],
                     invalidArchives=[],missingSymbolDays={})
            s=dict(status="COMPLETE_RESEARCH_ONLY",dataset=cov,evaluated_rows=2,
                   data_origin="BINANCE_ARCHIVE_MODELED_RECEIPT",planned_matched_tests=len(o.hist.RULES)*4*21)
            (p/"summary.json").write_text(json.dumps(s))
            (p/"coverage.json").write_text(json.dumps(cov))
            (p/"progress.jsonl").write_text('{"completed":1,"symbol":"A"}')
            r=dict(formula="C2_SWEEP_FLOW",original_direction="LONG",orientation="ORIGINAL",direction="LONG",
                   delay=0,horizon=60,policy="HOLD",fold=j.FOLDS[0],n=10,n_ex_top3=0,matched_n=0,
                   gross_pct=.2,net_roe10x_010=1,net_roe10x_020=0,net_roe10x_030=-1,q_global="")
            for error,change in (("duplicate",{}),("Fee",dict(fold=j.FOLDS[2],net_roe10x_020=2))):
                with (p/"scorecard.csv").open("w",newline="") as f:
                    w=csv.DictWriter(f,fieldnames=list(r))
                    w.writeheader()
                    w.writerows([r,r|change])
                with self.assertRaisesRegex(ValueError,error):
                    j.validate_history(p)
