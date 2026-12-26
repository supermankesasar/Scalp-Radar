"""Offline fixtures; optional protobuf dependency kept out of live scanner."""
import unittest
try:
    from research.python_wasp.mexc_proto import Wrapper,decode
    HAS_PROTO=True
except ModuleNotFoundError as e:
    if e.name not in ('google','google.protobuf'):raise
    HAS_PROTO=False
@unittest.skipUnless(HAS_PROTO,'optional protobuf runtime not installed')
class MexcTests(unittest.TestCase):
    def setUp(self):
        self.ts=1800000000000
        self.w=Wrapper(symbol='BTC_USDT',channel='push.deal',ts=self.ts)
    def test_contract_conversion_and_side(self):
        self.w.deal.p='100';self.w.deal.v='5';self.w.deal.t=1;self.w.deal.ts=self.ts
        x=decode(self.w.SerializeToString(),self.ts+2,{'BTC_USDT':.01})[0]
        self.assertEqual(x['side'],'BUY');self.assertAlmostEqual(x['quoteQty'],5.)
        self.assertFalse(x['completeTape'])
        self.assertEqual(decode(self.w.SerializeToString(),self.ts+2,{}),[])
    def test_ticker_missing_fields(self):
        self.w.channel='push.ticker';self.w.tickerDetail.lastPrice='100'
        x=decode(self.w.SerializeToString(),self.ts+2,{'BTC_USDT':.01})[0]
        self.assertIsNone(x['oiContracts']);self.assertIsNone(x['spreadPct'])
    def test_depth_delta_is_not_snapshot(self):
        self.w.channel='push.depth';d=self.w.depthMerge
        d.beginVersion=3;d.endVersion=4;d.bids.add(price='100',vol='0')
        x=decode(self.w.SerializeToString(),self.ts+2,{'BTC_USDT':.01})[0]
        self.assertFalse(x['snapshotVerified']);self.assertEqual(x['bids'],[[100.,0.]])
    def test_candle_no_fabricated_flow_or_close(self):
        self.w.channel='push.kline';k=self.w.wsKline
        k.interval=2;k.t=self.ts//1000;k.o='100';k.c='101';k.h='102';k.l='99';k.a='2000';k.q='20'
        x=decode(self.w.SerializeToString(),self.ts+2,{'BTC_USDT':.01})[0]
        self.assertIsNone(x['closed']);self.assertIsNone(x['takerBuyQuote'])
    def test_unknown_side(self):
        self.w.deal.p='100';self.w.deal.v='5';self.w.deal.t=9;self.w.deal.ts=self.ts
        self.assertEqual(decode(self.w.SerializeToString(),self.ts+2,{'BTC_USDT':.01}),[])
if __name__=='__main__':unittest.main()
