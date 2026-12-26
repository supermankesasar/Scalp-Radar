import json
import tempfile
import unittest
from pathlib import Path
from signals import SignalStore, PENDING_MS
from stream_engine import StreamEngine

T = 1_800_000_000_000-1
STEP = 300_000
START = T+20_000
END = START+PENDING_MS

def bar(i, price):
    t=T+i*STEP
    return [t-STEP+1,100,max(price,100),min(price,100),price,10,t,1000,2,5,500,0]

class ExpiryOrderTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s=SignalStore(Path(tmp.name)/'signals.sqlite3')
        with self.s._conn() as db:
            db.execute("""CREATE TABLE market_observations(kind TEXT,symbol TEXT,source_ts INTEGER,
                      received_at INTEGER,payload TEXT,PRIMARY KEY(kind,symbol,source_ts))""")
        self.add('A')

    def add(self,sym):
        self.s.refresh(dict(symbol=sym,price=100,lastClosed5m=T,atr5mPct=.3,
            longScore=90,potentialUp=True,shortScore=0,potentialDown=False,liveFilter='R08_MULTI_CORE'),
            [dict(closeTime=T,close=100,high=100,low=100)],START)

    def archive(self,idx,price=100,received=None,sym='A'):
        raw=bar(idx,price)
        with self.s._conn() as db:
            db.execute("INSERT INTO market_observations VALUES('kline_5m',?,?,?,?)",
                (sym,raw[6],received or raw[6]+500,json.dumps(raw)))

    def result(self):
        return {e['symbol']:e for e in self.s.audit_events()}

    def test_cross_symbol_watch_reads_last_closes_without_fabricating_quotes(self):
        self.add('B');self.add('C')
        for sym,price in [('A',101),('B',99),('C',100)]:
            self.archive(1,sym=sym);self.archive(2,sym=sym);self.archive(3,price,END,sym)
        self.assertEqual(self.s.watch_symbols(now_ms=END+1),['A'])
        e=self.result()
        self.assertEqual(e['A']['endReason'],'TARGET_REACHED')
        self.assertEqual(e['A']['confirmedAt'],T+STEP*3)
        self.assertEqual(e['A']['lastSeen'],START)
        self.assertEqual(e['B']['endReason'],'STOP_HIT')
        self.assertEqual(e['C']['endReason'],'TIMEOUT')

    def test_no_inference_over_gap_or_late_candle_or_rewrite(self):
        self.add('B')
        self.archive(1);self.archive(3,101)
        self.archive(1,sym='B');self.archive(2,sym='B');self.archive(3,101,END+1,'B')
        self.s.active_symbols(END+2)
        self.archive(2)
        self.s.active_symbols(END+3)
        for e in self.result().values():self.assertEqual(e['endReason'],'TIMEOUT_UNOBSERVED')

    def test_stream_only_before_archive(self):
        stream=self.s.outcome_stream=StreamEngine()
        stream.set_symbols({'A'})
        stream.seed('A','5m',[bar(1,100),bar(2,100),bar(3,101)],END)
        self.s.active_pending(END+5)
        self.assertEqual(self.result()['A']['endReason'],'TARGET_REACHED')

    def test_late_seed_and_late_direct_update_do_not_leak(self):
        stream=self.s.outcome_stream=StreamEngine()
        stream.set_symbols({'A'})
        stream.seed('A','5m',[bar(1,101)],END+1)
        self.s.fast_update('A',[dict(closeTime=T+STEP,close=101,high=101,low=100)],101,END+2)
        self.assertEqual(self.result()['A']['endReason'],'TIMEOUT_UNOBSERVED')

    def test_conflicting_or_invalid_bar_is_gap(self):
        self.archive(1,101)
        stream=self.s.outcome_stream=StreamEngine()
        stream.set_symbols({'A'})
        stream.seed('A','5m',[bar(1,99)],END)
        self.s.active_pending(END+3)
        self.assertEqual(self.result()['A']['endReason'],'TIMEOUT_UNOBSERVED')

    def test_direct_update_explicit_receipt(self):
        self.s.fast_update('A',[dict(closeTime=T+STEP,close=99,high=100,low=99,receivedMs=T+STEP+2)],99,END+1)
        self.assertEqual(self.result()['A']['endReason'],'STOP_HIT')
