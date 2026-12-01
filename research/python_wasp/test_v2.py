import unittest
from .trial_v2 import next_cut,window,routes,BASES,BACKUP
from .stream_v2 import Feed,binance_row
from .formulas_v2 import research,talib_rsi
from .data import fixture

class V2Test(unittest.TestCase):
    def test_cut(self):
        self.assertEqual(next_cut(60000+1000),60000)
        self.assertEqual(next_cut(60000+2000),120000)
    def test_feed(self):
        cut=1800000060000
        feed=Feed(["BTCUSDT"],{})
        k={"i":"1m","x":False,"s":"BTCUSDT","t":cut-60000,"T":cut-1,"o":"100","h":"101","l":"99","c":"100","v":"10","q":"1000","n":8,"V":"4","Q":"400"}
        payload={"e":"kline","s":"BTCUSDT","E":cut+1,"k":k}
        feed.accept_binance(payload,cut+10);self.assertIsNone(feed.final("BTCUSDT",cut))
        k["x"]=True;feed.accept_binance(payload,cut+10);feed.accept_binance(payload,cut+11)
        self.assertIsNotNone(feed.final("BTCUSDT",cut));self.assertEqual(feed.status()["counts"]["binance_duplicate_final"],1)
    def test_window_formula(self):
        rows,cut=fixture("1m",400)
        raw=[r+[r[0]+59999,1000.,10,4.,400.,0] for r in rows]
        good=window(raw,cut,cut+1)
        self.assertEqual(len(good),400)
        with self.assertRaises(ValueError):window(raw[:-2]+raw[-1:],cut,cut+1)
        f=research(good,cut)
        self.assertIsNotNone(f["r08"]["legacy"]);self.assertIsNotNone(f["r11"]["features"]);self.assertIsNotNone(f["r12"]["features"])
        self.assertFalse(f["signalAvailable"])
        self.assertEqual(talib_rsi([100.]*40),50)
    def test_route(self):
        p={"exchange":"binanceusdm","symbol":"BTC/USDT:USDT","cutoff_ms":60,"status":"OK"}
        m=dict(p,exchange="mexc")
        self.assertEqual(routes([p,m])[0]["route"],"BINANCE")
        self.assertEqual(routes([dict(p,status="WAIT"),m])[0]["route"],"MEXC_PRICE_ONLY")
        self.assertEqual(routes([dict(p,status="WAIT"),dict(m,cutoff_ms=120)])[0]["route"],"WAIT")
        self.assertEqual(len(BASES),24);self.assertEqual(len(BACKUP),4)
