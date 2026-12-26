import unittest

from export_detail import micro_anchor
from filters.r12 import chase_gate_reason
from research.shadow_replay import Bar, Series, excursion, exit_replay, robust, market_controls, M


def bar(i,o=100,h=101,l=99,c=100,receipt=None):
    t=(i+1)*M-1
    return Bar(t,receipt or t+1000,o,h,l,c,100,55)


class ShadowReplayTests(unittest.TestCase):
    def test_receipt_and_gap(self):
        x=Series([bar(0),bar(1,receipt=3*M),bar(3)],M)
        self.assertIsNone(x.past(2*M+15000,2))
        self.assertIsNone(x.path(0,3))
        self.assertEqual(x.path(0,2),[bar(0),bar(1,receipt=3*M)])

    def test_barrier_and_exit_tie(self):
        p=[bar(0,h=110,l=96)]
        self.assertEqual(excursion(p,1)[2],set())
        self.assertEqual(exit_replay(p,1,1)['E1'],(-1.5,1))
        self.assertEqual(exit_replay(p,-1,1)['E1'],(-1.5,1))

    def test_partial_trailing_only_after_receipt(self):
        p=[bar(0,h=103,l=100,c=103),bar(1,o=103,h=104,l=99,c=101),
           bar(2,o=101,h=103,l=100,c=102)]
        # Partial target first bar; lock cannot apply before third bar.
        self.assertAlmostEqual(exit_replay(p,1,1)['E2'][0],1.25)

    def test_exclusions(self):
        rows=[dict(symbol=s,anchor=t,gross=g,mfe=2,mae=-1,first=set(),hold=5)
              for s,t,g in [('A',0,1),('A',M,2),('B',0,-1)]]
        r=robust(rows,5)
        self.assertEqual(r['episodes']['n'],2)
        self.assertEqual(r['exTop1']['n'],1)
        self.assertEqual(r['exTop3']['n'],0)

    def test_micro_anchor(self):
        self.assertEqual(micro_anchor(dict(sessionStartMs=10,lastScanMs=20,sessionId='a',matchingProcessStart=True),100),20)
        self.assertEqual(micro_anchor(dict(sessionStartMs=10,lastScanMs=120,sessionId='a',matchingProcessStart=True),100),100)
        self.assertEqual(micro_anchor(dict(sessionStartMs=10,lastScanMs=20,matchingProcessStart=True),100),100)

    def test_peer_control_excludes_self_and_other_signals(self):
        peers=[('A',10,1,1),('B',20,1,1)]+[(str(i),1,1,1) for i in range(20)]
        self.assertEqual(market_controls(peers,'A',1,{'A','B'}),(1,1))
        self.assertEqual(market_controls(peers,'A',-1,{'A','B'}),(-1,-1))
        self.assertEqual(market_controls([('A',5,None,None)]+peers[1:],'A',1,{'A'}),(1,None))

    def test_gate_diagnostics(self):
        f=dict(price=100,atr5m=1,quoteUp=100.2,quoteDown=100,spreadPct=.03,longChaseAtr=.2,shortChaseAtr=0)
        self.assertEqual(chase_gate_reason(f,'UP'),'PASS')
        self.assertEqual(chase_gate_reason(dict(f,quoteUp=None),'UP'),'MISSING_FRESH_QUOTE')
        self.assertEqual(chase_gate_reason(dict(f,atr5m=None),'UP'),'MISSING_ATR5M')
        self.assertEqual(chase_gate_reason(dict(f,spreadPct=.2),'UP'),'GATE_REJECTED_SPREAD')
        self.assertEqual(chase_gate_reason(dict(f,longChaseAtr=.5),'UP'),'GATE_REJECTED_CHASE')
