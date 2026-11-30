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
            if len(calls)==10: stream.stop.done=True
            return []
        with patch.object(app,'STREAM',stream),patch.object(app,'ARCHIVE',None),patch.object(app,'RUNTIME',None),patch.object(app,'request_market',side_effect=fetch),patch.object(app.STORE,'active_symbols',return_value=set()):
            app.minute_seed_loop()
        expected=['5m','15m','1h','4h','1m']
        self.assertEqual(calls,[('BTCUSDT',tf) for tf in expected]+[('ETHUSDT',tf) for tf in expected])

    def test_stale_candle_not_promoted_after_restart(self):
        now=1_900_000_000_000
        row={'symbol':'BTCUSDT','potentialUp':True,'longScore':99,'lastClosed5m':now-10*60_000,'turnover24h':100_000_000,'price':100.,'atr5mPct':.5}
        diag={}
        self.assertEqual(app.promotion_candidates([row],now,{'BTCUSDT':100.},diag),[])
        self.assertEqual(row['promotionReasons']['UP'],'STALE_CANDLE')

if __name__=='__main__': unittest.main()
