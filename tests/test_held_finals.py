"""Native final timing, immutable session evidence, and target path regressions."""
import json
import tempfile
import threading
import unittest
from collections import Counter
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import app
from candle_recovery import RecoveryAudit
from market_archive import MarketArchive
from research.session_reach import followup, path_outcome, tally
from stream_engine import StreamEngine, TF
from scanner.stream_research import StreamResearch

END=1_800_000_000_000-1


def final(tf='5m', close='101', at=END):
    return {'e':'kline','s':'A','E':at+25,
            'k':dict(s='A',i=tf,x=True,t=at-TF[tf]+1,T=at,o='100',h='102',l='97',
                     c=close,v='10',q='1000',n=5,V='5',Q='500')}


class HeldFinalTests(unittest.TestCase):
    def setUp(self):
        self.engine=StreamEngine()
        self.engine.set_symbols({'A'})

    def release(self, stamp):
        with patch('stream_engine.ms',return_value=stamp):
            self.engine.release_finals()

    def test_delayed_release_has_separate_receipt_and_availability(self):
        e=self.engine
        for tf in TF:
            e.ingest(final(tf),END-150)
            e.ingest(final(tf),END-120)
        self.assertEqual(len(e.held_finals),5)
        self.release(END+24)
        self.assertFalse(e.bars)
        self.release(END+200)
        self.assertFalse(e.held_finals)
        for tf in TF:
            self.assertIsNone(e.receipt('A',tf,END))
            self.assertIsNone(e.candles('A',tf,1,END+1,observed_at=END+199))
            self.assertEqual(e.candles('A',tf,1,END+1,observed_at=END+200)[0][4],'101')
            self.assertEqual(e.candle_source('A',tf,END),'websocket_held')
            self.assertEqual(e.final_counts[tf]['heldDuplicate'],1)
            self.assertEqual(e.final_counts[tf]['heldReleased'],1)
        self.assertEqual(e.window_status('A','5m',1,END+1,END+199)['wsFinal'],'MISSING')
        status=e.window_status('A','5m',1,END+1,END+200)
        self.assertEqual((status['wsFinal'],status['heldReceiptMs'],status['heldAvailableMs']),
                         ('HELD',END-150,END+200))
        self.assertEqual(e.coverage_status(END+15000)['fresh'],0)
        e.ingest(final(),END+300)
        self.assertEqual(e.receipt('A','5m',END),END+300)
        self.assertEqual(e.window_status('A','5m',1,END+1,END+200)['wsFinal'],'HELD')
        self.assertEqual(e.window_status('A','5m',1,END+1,END+300)['wsFinal'],'TIMELY')

    def test_event_time_bounds_conflict_expiration_and_removal(self):
        e=self.engine
        for stamp in (None,END,END+1901,str(END+20)):
            e.ingest(dict(final(),E=stamp),END-100)
        e.ingest(final(close='103'),END-100)
        self.assertFalse(e.held_finals)
        e.ingest(final(),END-100)
        e.ingest(final(close='99'),END-50)
        e.ingest(final(),END-10)
        self.release(END+500)
        self.assertFalse(e.bars)
        e.ingest(final(),END-200)
        self.release(END+15001)
        self.assertEqual(e.final_counts['5m']['heldExpired'],1)
        e.ingest(final(),END-200)
        e.set_symbols({'B'})
        self.release(END+500)
        self.assertFalse(e.held_finals)
        self.assertFalse(e.bars)

    def test_normal_final_wins_before_release(self):
        e=self.engine
        e.ingest(final(),END-200)
        e.ingest(final(close='99'),END+100)
        self.release(END+200)
        self.assertEqual(e.candles('A','5m',1,END+1)[0][4],'99')
        self.assertEqual(e.receipt('A','5m',END),END+100)
        self.assertEqual(e.final_counts['5m']['heldSuperseded'],1)

    def test_archive_tail_with_gap_never_creates_a_research_snapshot(self):
        e=self.engine
        e.ingest(final('1m'),END-50)
        self.release(END+500)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'isolated.sqlite3'
            lock=threading.RLock()
            MarketArchive(path,lock)
            history=StreamResearch(path,lock)
            def write(cut,observed):
                return history.process(e,cut,observed,app.ema,app.atr,app.parse_klines)
            self.assertEqual(write(END,END+499),0)
            self.assertEqual(write(END+60000,END+65000),0)
            self.assertEqual(write(END+120000,END+125000),0)
            with history.db() as db:
                rows=db.execute('SELECT source_ts,received_at FROM market_observations').fetchall()
                self.assertEqual([tuple(r) for r in rows],[(END,END+65000)])
                self.assertEqual(db.execute('SELECT count(*) FROM ws_minute_snapshots').fetchone()[0],0)
                self.assertEqual(db.execute('SELECT count(*) FROM ws_candidates').fetchone()[0],0)

    def test_first_pass_is_not_replaced_by_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'audit.json'
            audit=RecoveryAudit(path,{},END-1)
            for dt,state in ((15001,'MISSING'),(45001,'HELD')):
                audit.scan(END,END+dt,{'A':{'5m':{'reason':'READY' if dt>20000 else 'TAIL_GAP',
                                                   'wsFinal':state}}},int(dt>20000))
            data=json.loads(path.read_text())
            self.assertEqual(len(data['firstScanByClose']),1)
            self.assertEqual(data['firstScanByClose'][0]['successful'],0)
            self.assertEqual(data['scanHistory'][-1]['wsFinal5m'],{'HELD':1})


class TargetPathTests(unittest.TestCase):
    def test_boundary_gap_and_same_minute_tie(self):
        bars={t:tuple(map(Decimal,values)) for t,values in (
            (0,(100,120,70)),(60000,(100,105,97)),(120000,(101,111,100)))}
        result=path_outcome(bars,59000,2,179999)
        counts=Counter()
        tally(counts,result,'UP')
        self.assertEqual((counts['touch5'],counts['ambiguous5'],counts['first5']),(1,1,0))
        self.assertEqual(counts['adverseBefore10'],1)
        self.assertEqual(path_outcome(bars,59000,2,179998),'pending')
        del bars[60000]
        self.assertEqual(path_outcome(bars,59000,2,179999),'gapped')

    def test_refetch_must_agree_with_stored_price(self):
        row=[60000,100,105,97,103,1,119999,100,1,1,100,0]
        with self.assertRaisesRegex(ValueError,'discrepancy'):
            followup({'freeze':119999,'rows':{'A':[row]}},[('A',100,'UP')],
                     {'A':{60000:(100,106,97)}},119000)
