import unittest
import numpy as np
from research.office_batch import precompute, H, NAMES, FIX, BASE, choose_nonoverlap, summarize, extreme_signals, challenger_signals, barrier_state
from collections import Counter, defaultdict
from research.lab_grid import outcome
from research.shadow_replay import Bar, Series, M
class OfficeBatch(unittest.TestCase):
    def test_exact_reference_fixed_trail_and_inverse(self):
        rng=np.random.default_rng(71)
        rows=[];p=100.
        for i in range(620):
            c=p*(1+rng.normal(0,.004));h=max(p,c)*(1+rng.random()*.004);l=min(p,c)*(1-rng.random()*.004)
            rows.append(Bar((i+1)*M-1,(i+1)*M+int(rng.integers(0,5000)),p,h,l,c,1,.5));p=c
        s=Series(rows,M); anchors=np.array([35*M,65*M,100*M])
        g,mfe,mae=precompute(s,anchors,700*M)
        specs=[(0,{"kind":"HOLD"}),(NAMES.index("TP5_SL0.5"),{"kind":"FIXED","tp":5,"sl":.5}),
               (NAMES.index("TP3_SL1"),{"kind":"FIXED","tp":3,"sl":1}),
               (NAMES.index("TRAIL5_1"),{"kind":"TRAIL","tp":5,"sl":1})]
        for k,a in enumerate(anchors):
            for si,side in enumerate(("LONG","SHORT")):
                for hi,h in enumerate(H):
                    path=s.path(int(a),int(h))
                    for pi,spec in specs:
                        exp=outcome(path,side,spec,None)
                        self.assertAlmostEqual(g[k,si,hi,pi],exp[0],places=5)
                        self.assertAlmostEqual(mfe[k,si,hi],exp[1],places=5)
                        self.assertAlmostEqual(mae[k,si,hi],exp[2],places=5)
    def test_gap_and_future_receipt(self):
        b=[Bar((i+1)*M-1,(i+1)*M,100.,101.,99.,100.,1,.5) for i in range(40) if i!=12]
        s=Series(b,M)
        g,_,_=precompute(s,np.array([10*M,15*M,36*M]),38*M)
        self.assertTrue(np.isnan(g[0,:,0]).all())
        self.assertTrue(np.isfinite(g[1,:,0,0]).all())
        self.assertTrue(np.isnan(g[2,:,0]).all())
    def test_top3_whole_symbols(self):
        g=np.array([3.,3.,2.,1.,.4,-.6]);s=np.array([0,0,1,2,3,4]);t=np.arange(6)*10*M
        out=summarize(g,np.ones(6),-np.ones(6),s,t,np.zeros(6),5,5)
        self.assertEqual(out["n"],2)
        self.assertAlmostEqual(out["gross"],-.1)
    def test_fast_profile(self):
        self.assertEqual(H.tolist(),[5,15,30,60,120])
        self.assertTrue(all(t>=3 for t,_ in FIX))
        self.assertNotIn("TP1.2_SL0.8",NAMES)
    def test_volatility_causal_whipsaw_dual_stale(self):
        def b(i,o,h,l,c,late=0):return Bar((i+1)*M-1,(i+1)*M+late,o,h,l,c,1,.5)
        series=Series([b(0,100,105,95,100), # exact 5%, not greater
                       b(1,100,106,99,106),
                       b(3,100,101,93,94),
                       b(4,100,106,94,100),
                       b(5,100,108,99,107,120000), # stale
                       b(9,100,108,99,107)],M)
        groups=defaultdict(list);rejected=Counter()
        events=extreme_signals({"X":series},groups,rejected,8*M)
        self.assertFalse(any(e["close_ms"]==M-1 for e in events))
        self.assertTrue(any(e["rule"]=="BODY_GT5" and e["direction"]=="LONG" for e in events))
        self.assertTrue(any(e["rule"]=="OPPOSITE_SHOCK_WITHIN15M" and e["direction"]=="SHORT" and e["decision_ms"]==4*M for e in events))
        self.assertEqual(sum(e["rule"]=="DUAL_WICK_GT5_AMBIGUOUS" for e in events),2)
        self.assertEqual(rejected["vol5:stale_or_invalid_clock"],1)
        self.assertTrue(all(e["decision_ms"]<=8*M for e in events))
    def test_conservative_conflict_and_zero_atr(self):
        # At entry a single bar crosses both fixed TP and SL.
        rows=[Bar((i+1)*M-1,(i+1)*M,100.,108. if i==35 else 100.,96. if i==35 else 100.,100.,1,.5) for i in range(160)]
        cube,mfe,mae,state=precompute(Series(rows,M),np.array([35*M]),161*M,True)
        pi=NAMES.index("TP3_SL1")
        self.assertAlmostEqual(cube[0,0,0,pi],-1)
        self.assertEqual(state[0,0,0,pi],4)
        self.assertTrue(np.isnan(cube[0,:,0,BASE:]).all()) # zero prior ATR is unavailable
        self.assertEqual(state[0,0,0,0],1)
    def test_nonoverlap_and_ambiguity_rates(self):
        ids=np.zeros(4,dtype=int);t=np.array([10,12,15,25])*M
        self.assertEqual(choose_nonoverlap(ids,t,np.ones(4,dtype=bool),10).tolist(),[0,3])
        g=np.array([3.,3.,2.,1.,.4,-.6])
        s=np.array([0,0,1,2,3,4]);a=np.arange(6)*10*M
        out=summarize(g,np.ones(6)*3,-np.ones(6),s,a,np.zeros(6),5,5,states=np.array([2,2,2,2,1,4]))
        self.assertEqual(out["ambiguous_same_bar_rate"],.5)
        self.assertEqual(out["time_exit_rate"],.5)
        self.assertEqual(out["tp_hit_rate"],0)
    def test_challenger_no_lookahead_gap_or_late_receipt(self):
        # First 30 bars initialize a narrow historical range, then a sweep/reclaim.
        rows=[Bar((i+1)*M-1,(i+1)*M,100.,100.1,99.9,100.,10.,5.) for i in range(160)]
        rows[35]=Bar(36*M-1,36*M,100.,100.2,96.,100.1,50.,40.)
        def decisions(seq):
            groups=defaultdict(list)
            challenger_signals({"X":Series(seq,M)},groups,Counter(),161*M)
            return sorted((k,tuple(v)) for k,v in groups.items())
        before=decisions(rows)
        self.assertTrue(any(k[2]=="C2_SWEEP_RECLAIM" and any(x[1]==36*M for x in v) for k,v in before))
        mutated=rows[:80]+[r._replace(h=200.,l=20.,c=150.,q=999.,buy=900.) for r in rows[80:]]
        def early(result):
            return sorted((k,tuple(x for x in v if x[1]<=36*M)) for k,v in result if any(x[1]<=36*M for x in v))
        self.assertEqual(early(before),early(decisions(mutated)))
        gap=rows[:20]+rows[21:]
        self.assertFalse(any(x[1]==36*M for k,v in decisions(gap) for x in v))
        late=rows.copy();late[30]=late[30]._replace(receipt=37*M)
        self.assertFalse(any(x[1]==36*M for k,v in decisions(late) for x in v))
    def test_multiwindow_volatility(self):
        def b(i,h,l):return Bar((i+1)*M-1,(i+1)*M,100.,h,l,100.,1.,.5)
        groups=defaultdict(list);events=extreme_signals({"X":Series([b(0,106,100),b(8,100,94)],M)},groups,Counter(),10*M)
        rules={e["rule"] for e in events if e["decision_ms"]==9*M}
        self.assertNotIn("OPPOSITE_SHOCK_WITHIN5M",rules)
        self.assertIn("OPPOSITE_SHOCK_WITHIN15M",rules)
        self.assertIn("OPPOSITE_SHOCK_WITHIN30M",rules)
if __name__=="__main__": unittest.main()
