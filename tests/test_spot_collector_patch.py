import json, sqlite3, tempfile, threading, time, unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
from contextlib import contextmanager
from spot_flow import SpotFlow,STEP
import rest_guard

class TestSpot(unittest.TestCase):
    def flow(self,archive=None):
        engine=SimpleNamespace(lock=threading.RLock(),symbols={'XUSDT','1000YUSDT','ZUSDT'},stop=threading.Event())
        f=SpotFlow(engine,archive);f.mapped={'XUSDT'};f.discovered=True;f.online=1
        return f
    def msg(self,i,q=100,b=65):
        t=i*STEP-1
        return {'data':{'E':t+1,'k':{'s':'XUSDT','i':'1m','x':True,'t':t-STEP+1,'T':t,'q':str(q),'Q':str(b),
                                    'o':'100','h':'101','l':'99','c':'100','v':'1','V':'.65','n':1}}}
    def test_early_and_availability_dedup(self):
        f=self.flow();t=STEP-1
        f.ingest(self.msg(1),t-100);self.assertIn(t,f.rows['XUSDT'])
        self.assertEqual(f.snapshot('XUSDT',t,t,[])[0]['status'],'NOT_YET_AVAILABLE')
        self.assertEqual(f.snapshot('XUSDT',t,t+1,[])[0]['status'],'WARMUP_OR_GAP')
        f.ingest(self.msg(1),t+100);self.assertEqual(f.by_symbol['XUSDT']['duplicates'],1)
        f.ingest(self.msg(2),2*STEP+16000)
        self.assertEqual(f.snapshot('XUSDT',2*STEP-1,2*STEP+16001,[])[0]['status'],'LATE_FINAL')
        self.assertIsNone(f.divergence('ZUSDT',t,t+1,[]))
    def test_ready_and_original_decision_race(self):
        f=self.flow();rows=[]
        for i in range(1,22):
            t=i*STEP-1;f.ingest(self.msg(i,100,40+i),t+5000)
            rows.append([t-STEP+1,100,101,99,100,1,t,100,1,.5,40+i])
        self.assertEqual(f.snapshot('XUSDT',t,t+1000,rows)[0]['status'],'NOT_YET_AVAILABLE')
        status,flow=f.snapshot('XUSDT',t,t+5000,rows)
        self.assertEqual(status['status'],'READY');self.assertEqual(flow['divergenceZ'],0)
        self.assertEqual(status['rvol1m'],1)
    def test_verified_mapping(self):
        f=self.flow()
        f.set_futures_metadata({'symbols':[dict(symbol=s,baseAsset=b,quoteAsset='USDT',contractType='PERPETUAL',status='TRADING')
                        for s,b in [('XUSDT','X'),('1000YUSDT','1000Y'),('ZUSDT','DIFFERENT')]]})
        info={'symbols':[dict(symbol=s,baseAsset=b,quoteAsset='USDT',status='TRADING')
                         for s,b in [('XUSDT','X'),('1000YUSDT','Y'),('ZUSDT','Z')]]}
        with patch('spot_flow.public_get',return_value=(info,0)):self.assertEqual(f.discover(),{'XUSDT'})
    def test_persist_existing_table_and_original_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'db.sqlite'
            with sqlite3.connect(p) as db:db.execute('CREATE TABLE market_observations(kind,symbol,source_ts,received_at,payload,PRIMARY KEY(kind,symbol,source_ts))')
            @contextmanager
            def db():
                with sqlite3.connect(p) as c:yield c
            f=self.flow(SimpleNamespace(db=db));t=STEP-1
            f.ingest(self.msg(1),t-100);f.flush();f.ingest(self.msg(1),t+400);f.flush()
            with sqlite3.connect(p) as db:
                rows=db.execute('SELECT * FROM market_observations').fetchall()
            self.assertEqual(len(rows),1);self.assertEqual(rows[0][:4],('spot_kline_1m','XUSDT',t,t+1))
            self.assertEqual(json.loads(rows[0][4])[-1]['rawReceivedMs'],t-100)
    def test_shared_cache_and_retry_after(self):
        from concurrent.futures import ThreadPoolExecutor
        from datetime import datetime,timezone,timedelta
        from email.utils import format_datetime
        calls=[]
        class Response:
            headers={}
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def read(self):return b'{"x":1}'
        def open_(req,timeout):
            calls.append(req.full_url);time.sleep(.05);return Response()
        with patch.object(rest_guard,'REST_GUARD',rest_guard.RestGuard()),patch.object(rest_guard,'SPOT_REST_GUARD',rest_guard.RestGuard()):
            def req(p):return rest_guard.public_get('https://fapi.binance.com','/test-only',p,ttl=2,opener=open_)
            with ThreadPoolExecutor(max_workers=2) as e:
                a,b=list(e.map(req,[{'a':1,'b':2},{'b':2,'a':1}]))
            self.assertEqual(a,b);self.assertEqual(req({'b':2,'a':1}),a);self.assertEqual(len(calls),1)
            rest_guard.SPOT_REST_GUARD.pause({'Retry-After':format_datetime(datetime.now(timezone.utc)+timedelta(seconds=600),usegmt=True)})
            self.assertGreater(rest_guard.SPOT_REST_GUARD.remaining(),590)
            with self.assertRaises(RuntimeError):req({'a':2})
            self.assertEqual(len(calls),1)
