import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from market_archive import MarketArchive
from scanner.forward import Paper,pack
from scanner.screening_history import ScreeningHistory
from stream_engine import StreamEngine
from tools import office_archive as a, train_office as train
from tests.test_compact_storage import bar
from tests.test_experimental import bars,NOW

T = a.HOLD_END+2*a.H


class Learning(unittest.TestCase):
    def test_two_sides_missing_and_none(self):
        bars1 = {T+a.M:(100,104,96,102),T+2*a.M:(102,102,100,100)}
        self.assertTrue(a.movement(T+9,bars1,2)['ambiguous'])
        self.assertEqual(a.movement(T+9,bars1,3)['status'],'MISSING')
        self.assertIsNone(a.movement(T+9,bars1,3)['down'])
        bars1[T+a.M]=(100,101,99,100)
        self.assertFalse(a.movement(T,bars1,2)['up'])
        self.assertFalse(a.movement(T,bars1,2)['down'])
        bars1[T+a.M]=(100,100,97,100)
        self.assertTrue(a.movement(T,bars1,2)['down'])

    def test_embargo(self):
        cal,test=T+8*a.H,T+16*a.H
        for d in (a.HOLD_START-15*a.M,a.HOLD_END,a.HOLD_START,cal-30*a.M,test-30*a.M):
            self.assertIsNone(train.partition(d,d+31*a.M,cal,test))
        self.assertEqual(train.partition(T,T+31*a.M,cal,test),'train')
        self.assertEqual(train.partition(cal,cal+31*a.M,cal,test),'cal')
        self.assertEqual(train.partition(test,test+31*a.M,cal,test),'test')

    def test_incremental_no_signal_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'signals.sqlite3'
            db.touch()
            history=ScreeningHistory(db,threading.RLock())
            market=MarketArchive(db.with_name('market.sqlite3'),threading.RLock())
            Paper(history,market,StreamEngine())
            root=db.parent/'archive'
            g=dict.fromkeys(a.FEATURES,1.)
            g.update(quoteAt=T,quote=100,receipt=T,known=T)
            payload=dict(asof=T+1,versions={},inputs={'BTCUSDT':g,'ETHUSDT':dict(g,receipt=T+10)},
                         rows={s:{'B':dict(state='WAIT')} for s in ('BTCUSDT','ETHUSDT','XAUUSDT')})
            with history.db() as conn:
                conn.execute('INSERT INTO paper_ticks VALUES (?,?,?,?)',('futures',T,T+3,pack(payload)))
            raw=[bar(T+i*a.M,100,101,99) for i in range(1,31)]
            market.put('kline_1m','BTCUSDT',[(b[6],b) for b in raw],T+32*a.M)
            dbhash=a.digest(db)
            now=T+2*a.H+6*a.M
            a.archive(db.parent,root,now)
            first={p:a.digest(p) for p in root.rglob('*') if p.is_file()}
            a.archive(db.parent,root,now)
            self.assertEqual(first,{p:a.digest(p) for p in root.rglob('*') if p.is_file()})
            self.assertEqual(dbhash,a.digest(db))
            hour,manifest=train.blocks(root)[0]
            meta=next(a.lines(manifest))
            self.assertEqual(meta['counts']['rows'],2)
            self.assertEqual(meta['counts']['fresh'],1)
            self.assertEqual(meta['counts']['missing'],1)
            rows=list(train.samples(root,hour,manifest,train.Counter()))
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0][3],(0,0))
            a.tick_path(root,T).write_bytes(b'changed')
            with self.assertRaises(ValueError):list(train.samples(root,hour,manifest,train.Counter()))

    def test_after_cutoff_hook(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'signals.sqlite3'
            db.touch()
            history=ScreeningHistory(db,threading.RLock())
            market=MarketArchive(db.with_name('market.sqlite3'),threading.RLock())
            feed=StreamEngine()
            live=Paper(history,market,feed)
            live.cut=NOW-10000
            live.learning=db.parent/'archive'
            feed.set_symbols({'BTCUSDT','ETHUSDT'})
            feed.quotes['BTCUSDT']=(101,NOW-100)
            for tf,n in live.formulas['V1']['windows'].items():
                feed.seed('BTCUSDT',tf,bars(tf,count=n),NOW)
            with patch('scanner.forward.time.time',return_value=NOW/1000):
                live.tick('futures',NOW)
            head,r,missing=list(a.lines(a.tick_path(live.learning,NOW//a.M*a.M)))
            self.assertEqual(set(r['results']),{'V2'})
            self.assertIn('v1',r['inputs'])
            self.assertIn('v2',r['inputs'])
            self.assertFalse(missing['fresh'])
            with history.db() as c:
                self.assertEqual(c.execute('SELECT count(*) FROM paper_ticks').fetchone()[0],0)
