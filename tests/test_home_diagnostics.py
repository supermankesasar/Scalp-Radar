import unittest,zlib
import numpy as np
from research.home_diagnostics import *
class Diagnostics(unittest.TestCase):
    def test_future(self):
        x=np.random.default_rng(1).uniform(1,2,(150,6))
        for lag in LAGS:
            y=x.copy();y[100:131]*=4
            self.assertEqual(features(x,100,lag).tobytes(),features(y,100,lag).tobytes())
    def test_match(self):
        self.assertEqual(match(3,.1,[(2,.1,'A'),(3,.15,'B'),(3,.101,'C')],.002),['C'])
    def test_episode(self):
        self.assertEqual(list(episodes(range(20),[20]*20,30)),[(0,20)])
    def test_missing(self):
        self.assertEqual([missed(False,r,l) for r,l in [('',False),('flow',False),('',True)]],['NO_TRIGGER','FILTER_REJECTED:flow','LATE_ENTRY'])
    def test_decode(self):
        self.assertEqual(mask(np.nan),0);self.assertEqual(mask(0),1)
        self.assertIn('spotcvdz',keys(decode(zlib.compress(b'{"spotCvdZ":0}'))))
    def test_censor(self):
        self.assertEqual(cif([1,3],[0,1],3),[1,0,0])
    def test_prior(self):
        self.assertAlmostEqual(prior(1/6,.02),.02)
    def test_stop(self):
        self.assertLess(net_stop(.2,.3),0)
    def test_switch(self):
        v={'HOLD':1,'EXIT_NOW':1.2}
        self.assertEqual(dynamic_exit_step(v,49)[1],'INSUFFICIENT DATA')
        self.assertEqual(dynamic_exit_step(v,50)[0],'HOLD')
    def test_pipeline(self):
        from research.shadow_replay import Bar
        bars=[Bar((i+1)*M-1,(i+1)*M+10,100,121 if i==110 else 101,99,100,50,25) for i in range(240)]
        self.assertEqual(run_series({'A':bars})['episodes']['ROLLING_BAR_EVAL/120/1']['20'],1)
