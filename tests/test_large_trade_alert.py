import unittest
from large_trade_alert import LargeTradeTape,thresholds
from stream_engine import StreamEngine
T=1800000000000
META={'XUSDT':dict(contractType='PERPETUAL',underlyingType='COIN'),'BTCUSDT':dict(contractType='PERPETUAL',underlyingType='COIN'),'STOCKUSDT':dict(contractType='TRADIFI_PERPETUAL',underlyingType='EQUITY')}

class LargeTradeTests(unittest.TestCase):
    def test_threshold_bounds(self):
        self.assertEqual(thresholds(10e6,False),(5000,20000))
        self.assertEqual(thresholds(1e9,True),(100000,500000))
        self.assertEqual(thresholds(1000,False),(1000,5000))
        self.assertIsNone(thresholds(float('nan'),False))
    def tape(self):
        x=LargeTradeTape();x.set_market(META);x.ticker('XUSDT',10e6,T,T)
        return x
    def test_single_direction_age_duplicate(self):
        x=self.tape()
        x.trade('XUSDT',1,T+1,T+2,100,20000,'BUY')
        x.trade('XUSDT',1,T+1,T+3,100,20000,'BUY')
        x.trade('XUSDT',2,T+3,T+4,100,8000,'SELL')
        es=x.snapshot(T+4)['events']
        self.assertEqual([(e['tier'],e['side']) for e in es],[('SHARK','SELL'),('WHALE','BUY')])
        self.assertEqual(x.snapshot(T+121000)['events'],[])
    def test_clusters_no_double_count_or_mixed_side(self):
        x=self.tape()
        for i in range(5):x.trade('XUSDT',i,T+100*i,T+100*i+1,100,1100,'BUY')
        es=x.snapshot(T+501)['events']
        self.assertEqual(len(es),1);self.assertEqual(es[0]['parts'],5);self.assertEqual(es[0]['quoteUSDT'],5500);self.assertEqual(es[0]['kind'],'CLUSTER')
        x.trade('XUSDT',5,T+500,T+501,100,1100,'BUY')
        self.assertEqual(len(x.snapshot(T+502)['events']),1)
        x.trade('XUSDT',7,T+600,T+601,100,1100,'BUY')
        self.assertEqual(x.clusters['XUSDT']['n'],1)
        for i in range(8,15):x.trade('XUSDT',i,T+100*i,T+100*i+1,100,1100,'BUY' if i%2 else 'SELL')
        self.assertEqual(len(x.snapshot(T+1600)['events']),1)
    def test_stale_missing_market(self):
        x=self.tape()
        x.trade('BTCUSDT',1,T+1,T+2,100,1e6,'BUY')
        x.trade('STOCKUSDT',1,T+1,T+2,100,1e6,'BUY')
        x.trade('XUSDT',1,T+181000,T+181001,100,1e6,'BUY')
        self.assertEqual(x.snapshot(T+181001)['events'],[])
    def test_existing_stream_integration(self):
        e=StreamEngine();e.set_symbols(set(META));e.set_alert_market(META)
        e.ingest({'e':'24hrTicker','s':'XUSDT','c':'100','q':'10000000','E':T},T)
        def msg(a,side):return {'e':'aggTrade','s':'XUSDT','a':a,'p':'100','q':'200','m':side,'T':T+100}
        e.ingest(msg(1,False),T+110);e.ingest(msg(1,False),T+111)
        e.connection('trades',['xusdt'],False,T+112);e.ingest(msg(1,False),T+113)
        e.ingest(msg(2,True),T+115)
        self.assertEqual([a['side'] for a in e.large_trade_status(T+120)['events']],['SELL','BUY'])
        self.assertEqual(e.large_trade_status(T+130000)['events'],[])

    def test_http_alert_endpoint(self):
        import app,json,threading
        from http.server import ThreadingHTTPServer
        from urllib.request import urlopen
        from unittest.mock import patch
        scanner=StreamEngine();scanner.set_symbols(set(META));scanner.set_alert_market(META)
        server=ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
        th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
        try:
            with patch.object(app,'STREAM',scanner):
                with urlopen('http://127.0.0.1:%s/api/large-trades'%server.server_port,timeout=2) as r:
                    result=json.load(r)
                self.assertTrue(result['enabled']);self.assertEqual(result['universe'],2)
                self.assertFalse(result['events'])
        finally:server.shutdown();server.server_close();th.join()
