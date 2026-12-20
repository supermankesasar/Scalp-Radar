import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from filters.r7_live import Forward, VERSION, M
from radar_r12 import RadarR12
from stream_engine import StreamEngine


def bar(t,o=100,h=101,l=99,c=100,q=100,buy=50):
    return (t,o,h,l,c,1,q,buy,10)


class R7LiveTests(unittest.TestCase):
    def test_directional_sweep(self):
        cut=61*M-1
        one=[bar((i+1)*M-1) for i in range(61)]
        one[-1]=bar(cut,99.2,99.4,98.6,99.25,200,150)
        five=[bar((i+1)*5*M-1,100,100.5,99.5,100) for i in range(12)]
        # ATR needs 15 prior bars; prepend older contiguous warmup.
        five=[bar(i*5*M-1,100,100.5,99.5,100) for i in range(-2,13)]
        f=Forward()
        signals,cov=f.select('TESTUSDT',cut,one,five,[],[],[])
        self.assertIn(('SWEEP_RECLAIM','UP'),signals)
        self.assertNotIn(('SWEEP_RECLAIM','DOWN'),signals)
        self.assertEqual(cov['SWEEP_RECLAIM','UP'],'trigger')
        invalid=one[:-2]+one[-1:]
        self.assertEqual(f.select('TESTUSDT',cut,invalid,five,[],[],[])[0],[])

    def test_only_opt_in_and_distinct_persistence(self):
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/'db.sqlite';e=StreamEngine();e.set_symbols({'TESTUSDT'})
            with patch.dict(os.environ,{'SCANNER_R7_FORWARD':'0','SCANNER_R12_DATASET':'0'}):
                self.assertIsNone(RadarR12(db,threading.RLock(),e).r7)
            with patch.dict(os.environ,{'SCANNER_R7_FORWARD':'1','SCANNER_R12_DATASET':'0'}):
                r=RadarR12(db,threading.RLock(),e)
            cut=600*M-1;r.new_cycle(cut)
            r.r7_rows=[('TESTUSDT','SWEEP_RECLAIM','UP',cut+2000,1.,100.,None,None,None,False)]
            r.r7_counts['SWEEP_RECLAIM:PATH_READY']=1
            r.r7_counts['SWEEP_RECLAIM:BOOK_WAIT']=1
            with patch.object(r,'settle'),patch.object(r,'refresh_context'):r.finish()
            with closing(sqlite3.connect(db)) as c:
                self.assertEqual(c.execute('SELECT rule,state,version FROM r12_events ORDER BY rule').fetchall(),
                    [('R7_SWEEP_RECLAIM_BOOK','WAIT',VERSION),('R7_SWEEP_RECLAIM_PATH','READY',VERSION)])
                self.assertEqual(c.execute('SELECT rule,entry_at,quote FROM r12_entries').fetchone(),
                    ('R7_SWEEP_RECLAIM_PATH',cut+M+1,None))
                self.assertEqual(c.execute('SELECT COUNT(*) FROM r7_cycles').fetchone()[0],1)
