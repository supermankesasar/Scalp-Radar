"""Offline HTTP integration smoke test with a mocked Binance transport."""
import gzip
import json
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import app
from signals import SignalStore
from scanner.research_history import ResearchHistory
from tests.test_app import fake_market

class HttpApiTests(unittest.TestCase):
    def test_scoped_paper_inspector_uses_native_cache_on_office_and_vps(self):
        from types import SimpleNamespace
        from urllib.error import HTTPError
        from urllib.parse import urlencode
        from scanner import vps
        from scanner.venue_feed import Feed
        from stream_engine import StreamEngine
        from tests.test_experimental import NOW, bars
        s='BTCUSDT'
        for remote in (False,True):
            venue,native=('Gate','BTC_USDT') if remote else ('Binance',s)
            def stream(market):
                feed=Feed(venue,market,{s:(native,None)},None) if remote else StreamEngine()
                feed.set_symbols({s})
                feed.seed(s,'15m',bars('15m',slope=1 if market=='spot' else -1,count=24),NOW)
                feed.quotes[s]=(100,NOW-11000)
                return feed
            spot=stream('spot')
            live=SimpleNamespace(guard=threading.RLock(),streams=dict(spot=spot,futures=stream('futures')),
                formulas=dict(S2=dict(market='spot',id='S2-01'),C=dict(market='futures',id='C-01')))
            if remote:
                # Exercise the actual generation checks without starting a scanner.
                instance=vps.Live.__new__(vps.Live)
                vars(instance).update(vars(live),views={},errors={},metrics={})
                live=instance
            q=dict(symbol=s,market='spot',venue=venue,native=native,code='S2',version='S2-01')
            handler=vps.handler(app,live) if remote else app.Handler
            with patch.object(app,'PAPER',live),patch('app.snapshot',side_effect=AssertionError('REST')), \
                    patch('time.time',return_value=NOW/1000),ThreadingHTTPServer(('127.0.0.1',0),handler) as server:
                threading.Thread(target=server.serve_forever,daemon=True).start()
                def read(**changes):
                    url=f'http://127.0.0.1:{server.server_port}/api/snapshot?'+urlencode(dict(q,**changes))
                    with urllib.request.urlopen(url,timeout=3) as response:return json.load(response)
                try:
                    data=read()
                    self.assertEqual((data['venue'],data['native'],data['market']),(venue,native,'spot'))
                    self.assertIsNone(data['lastPrice'])
                    self.assertFalse(data['chart5m'])
                    self.assertGreater(data['charts']['15m'][-1]['close'],100)
                    self.assertLess(read(code='C',version='C-01',market='futures')['charts']['15m'][-1]['close'],100)
                    for bad in [dict(version='old'),dict(market='futures'),dict(native='other'),dict(venue='OKX')]:
                        with self.assertRaises(HTTPError):read(**bad)
                    end=data['charts']['15m'][-1]['closeTime']
                    if remote:
                        spot.blocked.add((s,'15m',end))
                        with self.assertRaises(HTTPError):read()
                        spot.blocked.clear()
                    spot.candle_origins[s,'15m'][end]=('WS',NOW+1,NOW+1)
                    with self.assertRaises(HTTPError):read()
                finally:
                    server.shutdown()

    def test_compact_dashboard_and_history_stay_on_selected_preset(self):
        from stream_engine import StreamEngine
        from scanner import experimental as exp
        from tests.test_experimental import NOW, bars

        candles = {tf: bars(tf) for tf in exp.FRAMES}
        alternate = exp.load_formula(selection='experimental')
        rows = [exp.score(f'S{i}', candles, NOW, alternate) for i in range(12)]
        state = dict(app.SCAN_STATE, rows=[{'symbol':r['symbol']} for r in rows], errors=[])
        snap = dict(formula=alternate, version=alternate['version'], rows=rows,
                    history=[{'symbol':'ONLY_ALT'}], observedAt=NOW)
        with ThreadingHTTPServer(('127.0.0.1',0),app.Handler) as srv, \
             patch.object(app, 'COMPACT', True), patch.object(app, 'STREAM', StreamEngine()), \
             patch.object(app, 'EXPERIMENTAL', snap), patch.object(app, 'FUTURES_SCORE', {}), \
             patch.object(app, 'schedule_scan', return_value=(state,False,'all',NOW)):
            threading.Thread(target=srv.serve_forever,daemon=True).start()
            base = f'http://127.0.0.1:{srv.server_port}/api/'
            try:
                req = urllib.request.Request(base+'scan?preset=experimental', headers={'Accept-Encoding':'gzip'})
                with urllib.request.urlopen(req,timeout=5) as r:
                    self.assertEqual(r.headers['Content-Encoding'], 'gzip')
                    payload = json.loads(gzip.decompress(r.read()))
                self.assertEqual(payload['preset'], 'experimental')
                self.assertEqual(payload['signals'], [])  # score observations with no admitted episode
                self.assertEqual(payload['rows'][0]['mtfScore']['version'], alternate['version'])
                with urllib.request.urlopen(base+'events?preset=experimental',timeout=5) as r:
                    self.assertEqual(json.load(r)['events'], snap['history'])
                with urllib.request.urlopen(base+'events',timeout=5) as r:
                    self.assertEqual(json.load(r)['events'], [])
            finally:
                srv.shutdown()

    def test_health_and_scanner_end_to_end(self):
        with tempfile.TemporaryDirectory() as td:
            old_store=app.STORE
            old_history=app.HISTORY
            app.STORE=SignalStore(Path(td)/'db.sqlite3')
            app.HISTORY=ResearchHistory(app.STORE.path,app.STORE.lock)
            with app.SCAN_LOCK:
                app.SCAN_STATE.update({'running':False,'rows':[],'processed':0,'total':0,
                    'eligible':0,'errors':[],'startedAt':None,'completedAt':None,'generation':0,
                    'mode':'all','requestedMode':'all','requestedMinTurnover':30000000,
                    'minTurnover':30000000,'universe':0,'missingTicker':0,'trackedExtra':0,'message':'Fresh'})
            srv=ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
            threading.Thread(target=srv.serve_forever,daemon=True).start()
            base='http://127.0.0.1:%d'%srv.server_port
            try:
                with patch.object(app,'request_market',side_effect=fake_market):
                    health=json.load(urllib.request.urlopen(base+'/api/health',timeout=3))
                    self.assertTrue(health['ok'])
                    self.assertEqual(health['version'],'0.5')
                    js=urllib.request.urlopen(base+'/ui.js',timeout=3).read().decode()
                    self.assertIn('modeLabel',js)
                    result={}
                    for _ in range(100):
                        result=json.load(urllib.request.urlopen(base+'/api/scan?mode=liquid&min_turnover=30000000',timeout=5))
                        if not result['running']:break
                        time.sleep(.04)
                    self.assertEqual(result.get('processed'),4)
                    self.assertEqual(result.get('universe'),6)
                    self.assertEqual(result.get('errorCount'),0)
                    self.assertEqual(len(result['rows']),4)
                    self.assertTrue(all('journeys' in r and 'categories' in r for r in result['rows']))
                    detail=json.load(urllib.request.urlopen(base+'/api/snapshot?symbol=AAAUSDT',timeout=5))
                    self.assertEqual(detail['symbol'],'AAAUSDT')
                    events=json.load(urllib.request.urlopen(base+'/api/events',timeout=3))
                    self.assertIn('events',events)
            finally:
                srv.shutdown();srv.server_close();app.STORE=old_store;app.HISTORY=old_history

if __name__=='__main__':unittest.main()