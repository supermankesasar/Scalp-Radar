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

    def test_summary_independent_of_display_tape_and_window(self):
        x=self.tape()
        # More than MAX_EVENTS, alternating sides. Summary cannot use display cap.
        for i in range(650):
            t=T+i*100
            x.trade('XUSDT',i,t,t+1,100,6000,'BUY' if i%2 else 'SELL')
        now=T+65000
        result=x.snapshot(now)
        self.assertEqual(len(result['events']),100)
        self.assertEqual(len(result['latestByTier']['SHARK']),3)
        sides=result['summary']['XUSDT']['tiers']['SHARK']
        self.assertEqual(sides['BUY'],{'count':325,'quoteUSDT':1950000.})
        self.assertEqual(sides['SELL'],{'count':325,'quoteUSDT':1950000.})
        self.assertFalse(result['summary']['XUSDT']['complete'])
        self.assertEqual(x.snapshot(T+6*60000,5)['summary']['XUSDT']['tiers']['SHARK']['BUY']['count'],25)
        self.assertEqual(x.snapshot(T+61*60000,60)['summary']['XUSDT']['tiers']['SHARK']['BUY']['count'],25)
        self.assertEqual(x.snapshot(T+62*60000)['summary']['XUSDT']['tiers']['SHARK']['BUY']['count'],0)
    def test_cluster_moves_tier_and_bucket_without_double_count(self):
        x=self.tape()
        # Five sub-threshold legs create Shark, later legs promote same cluster.
        start=T+59900
        for i in range(12):
            t=start+i*50
            x.trade('XUSDT',i,t,t+1,100,1800,'BUY')
        stats=x.snapshot(start+600)['summary']['XUSDT']['tiers']
        self.assertEqual(stats['SHARK']['BUY'],{'count':0,'quoteUSDT':0.})
        self.assertEqual(stats['WHALE']['BUY'],{'count':1,'quoteUSDT':21600.})
        self.assertEqual(len(x.snapshot(start+600)['events']),1)
    def test_coverage_and_symbol_removal(self):
        x=self.tape()
        x.trade('XUSDT',1,T,T,100,6000,'BUY')
        self.assertTrue(x.snapshot(T)['summary']['XUSDT']['observed'])
        self.assertFalse(x.snapshot(T)['summary']['BTCUSDT']['observed'])
        self.assertFalse(x.snapshot(T+20000)['summary']['XUSDT']['fresh'])
        x.interrupt('XUSDT')
        result=x.snapshot(T+1000)['summary']['XUSDT']
        self.assertTrue(result['observed']);self.assertFalse(result['complete'])
        # No synthetic zero coverage after a gap.
        x.trade('XUSDT',3,T+2000,T+2000,100,6000,'SELL')
        self.assertEqual(x.snapshot(T+2000)['summary']['XUSDT']['coverageSinceMs'],T+2000)
        x.set_market({'BTCUSDT':META['BTCUSDT']})
        self.assertNotIn('XUSDT',x.snapshot(T+2000)['summary'])
        self.assertEqual(x.snapshot(T+2000)['events'],[])
    def test_window_complete_after_contiguous_observation(self):
        x=self.tape()
        for i in range(62):
            t=T+i*60000
            x.ticker('XUSDT',10e6,t,t)
            x.trade('XUSDT',i,t,t,100,6000,'BUY')
        result=x.snapshot(T+61*60000)
        self.assertTrue(result['summary']['XUSDT']['complete'])
        self.assertEqual(result['summary']['XUSDT']['tiers']['SHARK']['BUY']['count'],61)
        self.assertLessEqual(len(x.minute_totals['XUSDT']),61)
        self.assertEqual(x.snapshot(T+61*60000,5)['summary']['XUSDT']['tiers']['SHARK']['BUY']['count'],6)
        self.assertEqual(x.snapshot(T+61*60000+500,5)['summary']['XUSDT']['tiers']['SHARK']['BUY']['count'],5)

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
                self.assertEqual(result['summaryMinutes'],60)
                with urlopen('http://127.0.0.1:%s/api/large-trades?minutes=5'%server.server_port,timeout=2) as r:
                    self.assertEqual(json.load(r)['summaryMinutes'],5)
                from urllib.error import HTTPError
                with self.assertRaises(HTTPError) as err:
                    urlopen('http://127.0.0.1:%s/api/large-trades?minutes=7'%server.server_port,timeout=2)
                self.assertEqual(err.exception.code,400)
        finally:server.shutdown();server.server_close();th.join()
