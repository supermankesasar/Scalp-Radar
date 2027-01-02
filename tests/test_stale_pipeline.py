"""Stale decision snapshots must never become fresh signals or lose verified indicators."""
import unittest
from unittest.mock import patch
from tests import test_pipeline as fixtures
from tests.test_pipeline import feed, T, S, NAME


class StalePipeline(unittest.TestCase):
    def setUp(self):
        fixture=fixtures.Pipeline()
        self.live=fixture.live()
        self.addCleanup(fixture.doCleanups)

    def row(self, market):
        f=feed(market)
        self.live.attach(market,f,None)
        code=self.live.main[market]
        f.accept(NAME,None,(100,0,10),T+1000,T+1000)
        if market=='futures':
            f.live[S]=T-1; f.live_receipts[S]=T+1000
        row=dict(symbol=S,code=code,score=77,observedAt=T+2000,market=market,
                 state='WAIT',venue='Gate',native=NAME,quoteAt=T+1000,reference=100,
                 points=[10,20,30],reason='fixture',livePrice=100,zone=[99,101],tp=3,
                 sl=1.5,zones={'support':[], 'resistance':[]},candidate={'tp':3},
                 admitted=True,leverage=10,targetROI=30,stopROI=20)
        self.live.views[code]=dict(decision=T+2000,rows=[row])
        return f,code,row

    def test_stale_quote_keeps_score_for_both_markets_and_spot_experimental(self):
        for market in ('futures','spot'):
            with self.subTest(market=market):
                f,code,raw=self.row(market)
                now=T+12000
                with patch('time.time',return_value=now/1000):
                    b=self.live.dashboard(market,now)['boards'][0]
                    boards=[b]
                    if market=='spot':
                        boards.append(next(b for b in self.live.dashboard('experimental',now)['boards'] if b['formula']['code']==code))
                    for b in boards:
                        self.assertFalse(b['signals'])
                        self.check_row(b['rows'][0])
                    self.check_row(self.live.inspect(code,S))
                self.assertIn('zone',raw)  # never mutate the original decision

    def check_row(self,row):
        self.assertEqual(row['score'],77)
        self.assertEqual(row['points'],[10,20,30])
        self.assertEqual(row['observedAt'],T+2000)
        self.assertEqual(row['quoteAt'],T+1000)
        self.assertEqual(row['state'],'WAIT')
        self.assertTrue(row['stale'])
        self.assertFalse(row['admitted'])
        for field in ('zone','zones','tp','sl','candidate','episode','targetROI','stopROI'):
            self.assertNotIn(field,row)

    def test_conflict_or_wrong_identity_cannot_keep_verified_score(self):
        f,code,row=self.row('spot'); now=T+12000
        f.tickers[S]['barConflict']={'tf':'1h','close':T-1}
        with patch('time.time',return_value=now/1000):
            b=next(b for b in self.live.dashboard('experimental',now)['boards'] if b['formula']['code']==code)
            self.assertNotIn('score',b['rows'][0])
            self.assertEqual(b['rows'][0]['reason'],'Konflik candle')
            self.assertNotIn('score',self.live.inspect(code,S))
            f.tickers[S].pop('barConflict'); row['native']='OTHER'
            b=next(b for b in self.live.dashboard('experimental',now)['boards'] if b['formula']['code']==code)
            self.assertNotIn('score',b['rows'][0])
            self.assertEqual(self.live.inspect(code,S),{'status':'UNAVAILABLE'})
