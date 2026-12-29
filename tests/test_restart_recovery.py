"""Offline regression checks for restart cache recovery and hourly updater."""
import threading
import unittest
from unittest.mock import patch
import app
import local_runner

class StopAfter:
    def __init__(self): self.done=False
    def is_set(self): return self.done
    def wait(self, seconds): return self.done

class ColdStream:
    def __init__(self):
        self.stop=StopAfter()
        self.lock=threading.RLock()
        self.symbols={'AAAUSDT','BTCUSDT','ETHUSDT'}
    def candles(self,*args): return None

class RecoveryTests(unittest.TestCase):
    def test_hourly_update_interval(self):
        self.assertEqual(local_runner.UPDATE_INTERVAL,3600)

    def test_cold_cache_recovers_complete_major_first(self):
        stream=ColdStream()
        calls=[]
        def fetch(endpoint,params,ttl):
            calls.append((params['symbol'],params['interval']))
            if len(calls)==8: stream.stop.done=True
            return []
        with patch.object(app,'STREAM',stream),patch.object(app,'ARCHIVE',None),patch.object(app,'RUNTIME',None),patch.object(app,'request_market',side_effect=fetch),patch.object(app.STORE,'active_symbols',return_value=set()),patch.object(app.RECOVERY_PACER,'reserve',return_value=True):
            app.minute_seed_loop()
        # 5m is owned by the dedicated recovery worker.
        expected=['15m','1h','4h','1m']
        self.assertEqual(calls,[('BTCUSDT',tf) for tf in expected]+[('ETHUSDT',tf) for tf in expected])

    def test_stale_candle_not_promoted_after_restart(self):
        now=1_900_000_000_000
        row={'symbol':'BTCUSDT','potentialUp':True,'longScore':99,'lastClosed5m':now-10*60_000,'turnover24h':100_000_000,'price':100.,'atr5mPct':.5}
        diag={}
        self.assertEqual(app.promotion_candidates([row],now,{'BTCUSDT':100.},diag),[])
        self.assertEqual(row['promotionReasons']['UP'],'STALE_CANDLE')

    def test_gap_range_and_no_fabricated_receipt(self):
        from stream_engine import StreamEngine,close_at
        engine=StreamEngine();engine.set_symbols({'BTCUSDT'})
        now=1_800_000_015_000
        end=close_at(now,300000)
        def raw(t):return [t-299999,'100','100','100','100','1',t,'100',1,'1','100','0']
        engine.seed('BTCUSDT','5m',[raw(end-600000),raw(end)],now)
        self.assertEqual(engine.missing_span('BTCUSDT','5m',3,now),(end-300000,end-300000,1))
        engine.seed('BTCUSDT','5m',[raw(end-300000)],now)
        self.assertIsNone(engine.missing_span('BTCUSDT','5m',3,now))
        self.assertIsNone(engine.receipt('BTCUSDT','5m',end-300000))

    def test_displaced_event_keeps_tracking_and_no_gap_confirmation(self):
        from signals import SignalStore
        from tests.test_v05 import event_row,candle
        import tempfile
        from pathlib import Path
        now=1_800_000_000_000
        cut=now-1
        with tempfile.TemporaryDirectory() as td:
            store=SignalStore(Path(td)/'db.sqlite')
            for i in range(10):
                self.assertTrue(store.activate_top_candidate(event_row('C%d'%i,70+i,bar=cut),[candle(when=cut)],'UP',now))
            self.assertTrue(store.activate_top_candidate(event_row('NEW',95,bar=cut),[candle(when=cut)],'UP',now))
            self.assertEqual(len(store.active_pending(now)),11)
            self.assertIn('C0',store.watch_symbols(120,now))
            store.fast_update('C0',[candle(100,cut),candle(101,cut+600000)],None,now+600000)
            self.assertEqual(next(e for e in store.active_pending(now+600000) if e['symbol']=='C0')['status'],'PENDING')
            store.fast_update('C0',[candle(100,cut),candle(100.1,cut+300000),candle(101,cut+600000)],None,now+600001)
            self.assertEqual(next(e for e in store.audit_events() if e['symbol']=='C0')['status'],'REACHED')

if __name__=='__main__': unittest.main()
