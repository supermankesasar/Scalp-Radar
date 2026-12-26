import unittest
import numpy as np
from research.home_pattern_lab import M,peer_outcomes,recall_keys

class HomePairTest(unittest.TestCase):
    def test_time_resolution(self):
        exact,minute=recall_keys({("X",M+10,"LONG"):{"C2"}},{("X",2,"LONG"):[M+20]})
        self.assertFalse(exact[1]&exact[2])
        self.assertEqual(minute[1],minute[2])

    def test_same_peer_exit(self):
        class Peers:
            def match(self,*args):return ["A","B","C"]
        class Panel:
            def bundle(self,rows,delay,maxh):
                a=np.array([[[0,2.4,0,2.3],[2.3,6,2,5]]]*3,float)
                return a,None,np.array([[M,2*M]]*3),np.ones((3,2),bool),None,np.zeros(3,dtype=np.int64)
        results=[peer_outcomes(Panel(),Peers(),[("X",0,"LONG")],0,1,2,2.2,1.5,f)[0] for f in (None,.5,0.)]
        np.testing.assert_allclose(results,[2.2,3.6,5.])
