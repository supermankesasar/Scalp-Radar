import json
import math
import unittest
from filters import r12, r12_micro as m
from stream_engine import StreamEngine

class R12MicroTests(unittest.TestCase):
    def test_equal_volume_and_split_prints(self):
        v=m.VolumeBuckets(10.,1)
        for _ in range(50):
            v.add(5.,True);v.add(5.,False)
        self.assertEqual(v.snapshot()['vpin'],0.)
        v.add(500.,True)
        self.assertEqual(v.snapshot()['vpin'],1.)
        self.assertEqual(v.snapshot()['vpinCompleted'],100)
        v.add(2.5,False)
        self.assertAlmostEqual(v.filled,2.5)
        self.assertEqual(len(v.values),50)
    def test_bucket_warmup_and_size(self):
        v=m.VolumeBuckets(1.,0);v.add(49.,True)
        self.assertIsNone(v.snapshot()['vpin'])
        rows=[[0,1,1,1,1,10.,59999+i*60000,10.,1,1,1,0] for i in range(20)]
        self.assertEqual(m.bucket_size(rows),10.)
        self.assertIsNone(m.bucket_size(rows[:-1]))
        rows[-1][6]+=60000
        self.assertIsNone(m.bucket_size(rows))
    def test_book_quote_weights_and_chase(self):
        bids=[(100-i,10.) for i in range(5)]
        asks=[(101+i,5.) for i in range(5)]
        b=m.book_features(bids,asks)
        self.assertAlmostEqual(b['bidQuote'],4900.)
        self.assertGreater(b['weightedObiQuote'],0.)
        self.assertIsNone(m.book_features(bids[:4],asks))
        self.assertEqual(m.chase(100.,1.,100.2,100.15,.05,'UP')['reason'],'ELIGIBLE')
        self.assertEqual(m.chase(100.,1.,100.5,100.45,.05,'UP')['reason'],'CHASE')
        self.assertEqual(m.chase(100.,1.,99.7,99.65,.05,'UP')['reason'],'ADVERSE')
        self.assertEqual(m.chase(100.,1.,100.2,100.0,.2,'UP')['reason'],'WIDE_SPREAD')
        self.assertIsNone(m.chase(100.,1.,None,100.,.05,'UP'))
        self.assertAlmostEqual(m.cash_flow(700.,300.)['tfi'],.4)
    def test_hawkes_bounded_fit(self):
        result=m.hawkes_fit([i*.2 for i in range(50)],0.,10.)
        self.assertIsNotNone(result)
        self.assertTrue(0<=result['branchingRatio']<1)
        self.assertIsNone(m.hawkes_fit([3.,2.],0.,5.))
    def test_stream_buckets_reconnect(self):
        e=StreamEngine();s='BTCUSDT';e.set_symbols({s})
        start=1800000060000
        rows=[[start-(20-i)*60000,100,101,99,100,10.,start-(19-i)*60000-1,1000.,1,5,500,0] for i in range(20)]
        e.seed(s,'1m',rows,start)
        e.connection('trades',[s],True,start)
        e.ingest({'e':'aggTrade','s':s,'a':1,'T':start+1,'p':'100','q':'500','m':False},start+2)
        v=e.minute(s,start+59999,start+60000)
        self.assertEqual(v['vpin'],1.)
        self.assertEqual(v['moneyFlow']['1']['netAggressiveQuote'],50000.)
        json.dumps(v,allow_nan=False)
        e.connection('trades',[s],False,start+60001)
        self.assertNotIn(s,e.r12_vpin)
        self.assertIsNone(e.minute(s,start+59999,start+60002)['vpin'])
    def test_gap_invalidates_current_minute(self):
        e=StreamEngine();s='BTCUSDT';e.set_symbols({s});start=1800000060000
        rows=[[start-(20-i)*60000,100,101,99,100,10.,start-(19-i)*60000-1,1000.,1,5,500,0] for i in range(20)]
        e.seed(s,'1m',rows,start);e.connection('trades',[s],True,start)
        for aid in (1,3):
            e.ingest({'e':'aggTrade','s':s,'a':aid,'T':start+aid,'p':'100','q':'500','m':False},start+aid+1)
        v=e.minute(s,start+59999,start+60000)
        self.assertFalse(v['coverage']['trades']);self.assertIsNone(v['vpin']);self.assertEqual(v['moneyFlow'],{})
if __name__=='__main__':unittest.main()
