import unittest
import numpy as np
from research.office_batch import precompute, H, NAMES, FIX, BASE, choose_nonoverlap, summarize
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
        specs=[(0,{"kind":"HOLD"}),(NAMES.index("TP1.2_SL0.8"),{"kind":"FIXED","tp":1.2,"sl":.8}),
               (NAMES.index("TP3_SL1"),{"kind":"FIXED","tp":3,"sl":1}),
               (NAMES.index("TRAIL2_1"),{"kind":"TRAIL","tp":2,"sl":1})]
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
        self.assertAlmostEqual(out["net20"],-.3)
if __name__=="__main__": unittest.main()
