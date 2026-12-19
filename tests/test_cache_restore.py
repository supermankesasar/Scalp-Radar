import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from market_archive import MarketArchive
from stream_engine import StreamEngine
import app

class CacheRestoreTests(unittest.TestCase):
    def test_batched_archive_preserves_source_and_receipt_bounds(self):
        cut=1800000000000
        with tempfile.TemporaryDirectory() as tmp:
            archive=MarketArchive(Path(tmp)/'test.sqlite3',threading.RLock())
            def row(t,step):
                return [t-step+1,'1','1','1','1','1',t,'1',1,'1','1','0']
            for tf,step in [('1m',60000),('5m',300000)]:
                archive.put('kline_'+tf,'A',[(cut-1,row(cut-1,step))],cut+100)
                archive.put('kline_'+tf,'A',[(cut-step-1,row(cut-step-1,step))],cut+1000)
                archive.put('kline_'+tf,'A',[(cut+step-1,row(cut+step-1,step))],cut+step+100)
            with patch.object(archive,'read_db',wraps=archive.read_db) as opened:
                result=archive.cached_windows('A',{'1m':2,'5m':2},cut,observed_at=cut+500)
                self.assertEqual(opened.call_count,1)
                self.assertEqual({k:[r[6] for r in v] for k,v in result.items()},
                                 {'1m':[cut-1],'5m':[cut-1]})
            self.assertEqual(archive.cached_rows('A','5m',2,cut,observed_at=cut+500),result['5m'])
            self.assertEqual(archive.cached_windows('B',{'1m':2},cut),{'1m':[]})

    def test_restore_never_fabricates_ws_receipt(self):
        cut=1800000000000
        engine=StreamEngine();engine.set_symbols({'A'})
        with tempfile.TemporaryDirectory() as tmp:
            archive=MarketArchive(Path(tmp)/'test.sqlite3',threading.RLock())
            for tf,step in [('5m',300000),('1m',60000)]:
                rows=[]
                for i in range(app.WS_LIMIT[tf]-1):
                    t=cut-1-i*step
                    rows.append((t,[t-step+1,'1','1','1','1','1',t,'1',1,'1','1','0']))
                archive.put('kline_'+tf,'A',rows,cut+100)
            with patch.object(app,'STREAM',engine),patch.object(app,'ARCHIVE',archive),patch.object(app,'RUNTIME',None),patch.object(app.time,'time',return_value=(cut+16000)/1000):
                count,errors=app.local_seed_pass(['A'],cut+16000)
            self.assertEqual((count,errors),(2,[]))
            self.assertIsNotNone(engine.candles('A','5m',309,cut+1000))
            self.assertIsNone(engine.receipt('A','5m',cut-1))
            self.assertIsNone(engine.candles('A','15m',229,cut+1000))
