from contextlib import closing
import unittest, tempfile, sqlite3, json, hashlib
from pathlib import Path
from research.lab_grid import paired_rvol,mtf_native
from research.shadow_replay import Bar,Series,M
from research.office_batch import capture_market_health
from unittest.mock import patch

def bars(direction=1,delay=1000):
    out=[]
    for i in range(23):
        t=(i+1)*M-1;q=100 if i<20 else (240 if i==20 else 180)
        o=100+i*direction/10;c=o+direction*.05
        out.append(Bar(t,t+delay,o,max(o,c)+.1,min(o,c)-.1,c,q,q*.7))
    return out

class TestPaired(unittest.TestCase):
    def test_same_samples_and_actual_receipt(self):
        f=Series(bars(),M);s=Series(bars(-1,5000),M)
        g,n=paired_rvol(f,s,0,25*M)
        self.assertEqual(n,1);self.assertEqual(g['PAIR_RVOL_BOTH_OPPOSED'],[(s.b[-1].receipt,1)])
        self.assertEqual(g['PAIR_RVOL_SPOT_ONLY'],[(s.b[-1].receipt,-1)])
        self.assertEqual(paired_rvol(f,Series([],M),0,25*M)[1],0)
        self.assertEqual(paired_rvol(f,Series(s.b[1:],M),0,25*M)[1],0)
        self.assertEqual(paired_rvol(f,s,0,s.b[-1].receipt)[1],0)
        stale=s.b[:-1]+[s.b[-1]._replace(receipt=s.b[-1].close+16000)]
        self.assertEqual(paired_rvol(f,Series(stale,M),0,25*M)[1],0)
    def test_native_spot_readonly_and_runtime_offline(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'store.sqlite'
            with closing(sqlite3.connect(p)) as db, db:
                db.execute('CREATE TABLE market_observations(kind,symbol,source_ts,received_at,payload)')
                b=bars()[0]
                raw=[b.close-M+1,b.o,b.h,b.l,b.c,100,b.close,b.q,1,60,b.buy]
                db.execute('INSERT INTO market_observations VALUES(?,?,?,?,?)',('spot_kline_1m','XUSDT',b.close,b.receipt,json.dumps(raw)))
            before=hashlib.sha256(p.read_bytes()).digest()
            with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as db, db:
                self.assertEqual(len(mtf_native(db,'XUSDT',1,0,25*M,kind='spot_kline_1m').b),1)
            with patch('urllib.request.OpenerDirector.open',side_effect=OSError('offline')):
                r=capture_market_health(p,d,'test',25*M)
            self.assertEqual(r['storage']['spot_kline_1m']['XUSDT']['n'],1)
            self.assertEqual(r['endpoints']['radar/r12']['status'],'unavailable')
            self.assertEqual(hashlib.sha256(p.read_bytes()).digest(),before)
