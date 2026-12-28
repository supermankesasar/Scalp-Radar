import json, sqlite3, tempfile, threading, time, unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
from contextlib import closing, contextmanager
from spot_flow import SpotFlow,STEP
import os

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
    @patch.dict(os.environ,{'SCANNER_STORE_SPOT_FINAL':'1'})
    def test_persist_existing_table_and_original_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'db.sqlite'
            with closing(sqlite3.connect(p)) as db, db:db.execute('CREATE TABLE market_observations(kind,symbol,source_ts,received_at,payload,PRIMARY KEY(kind,symbol,source_ts))')
            @contextmanager
            def db():
                with closing(sqlite3.connect(p)) as c, c:yield c
            f=self.flow(SimpleNamespace(db=db));t=STEP-1
            f.ingest(self.msg(1),t-100);f.flush();f.ingest(self.msg(1),t+400);f.flush()
            with closing(sqlite3.connect(p)) as db, db:
                rows=db.execute('SELECT * FROM market_observations').fetchall()
            self.assertEqual(len(rows),1);self.assertEqual(rows[0][:4],('spot_kline_1m','XUSDT',t,t+1))
            self.assertEqual(json.loads(rows[0][4])[-1]['rawReceivedMs'],t-100)
    def test_no_archive_by_default_and_reject_wrong_symbol(self):
        with patch.dict(os.environ,{'SCANNER_STORE_SPOT_FINAL':'0'}):
            f=self.flow(SimpleNamespace())
            msg=self.msg(1);msg['data']['s']='OTHER'
            f.ingest(msg,STEP+50)
            self.assertEqual(f.counts['invalidFinal'],1)
            f.ingest(self.msg(1),STEP+50)
            self.assertFalse(f.status()['nativeStorage'])
            self.assertEqual(f.pending,{})

    def test_late_historical_bar_cannot_repair_decision(self):
        f=self.flow();rows=[]
        for i in range(1,22):
            t=i*STEP-1;f.ingest(self.msg(i,100,40+i),t+(15001 if i==12 else 120))
            rows.append([t-STEP+1,100,101,99,100,1,t,100,1,.5,40+i])
        status,flow=f.snapshot('XUSDT',t,t+2000,rows)
        self.assertIsNone(flow)
        self.assertEqual(status['status'],'WARMUP_OR_GAP')

    def test_held_final_is_not_receipt_or_dead_socket(self):
        from stream_engine import StreamEngine
        e=StreamEngine();e.set_symbols({'XUSDT'})
        for i in range(1,4):
            t=i*STEP-1
            msg=self.msg(i);msg['data'].update(e='kline',s='XUSDT')
            e.ingest(msg,t-100)
            with patch('stream_engine.ms',return_value=t+100):e.release_finals()
            self.assertFalse(e.minute_shard_check('g',['XUSDT'],t,t+15000))
            self.assertEqual(e.coverage_status(t+15000)['heldWithinMissing'],1)
            self.assertIsNone(e.receipt('XUSDT','1m',t))
        self.assertEqual(e.recovery_priorities(),set())
        msg=self.msg(4);msg['data'].update(e='kline',s='XUSDT')
        e.ingest(msg,4*STEP+500)
        self.assertEqual(e.status()['lag1m'],dict(n=1,eventMinusCloseMedianMs=1,receiptMinusEventMedianMs=500))
    def test_spot_socket_silence_reconnect(self):
        import asyncio
        from unittest.mock import AsyncMock,MagicMock
        try:from websockets.asyncio import client
        except ImportError:self.skipTest('needs websockets.asyncio')
        f=self.flow();f.online=0
        fake=MagicMock()
        async def receive():
            f.engine.stop.set()
            raise asyncio.TimeoutError()
        fake.recv=receive
        session=MagicMock()
        session.__aenter__.return_value=fake
        with patch.object(client,'connect',return_value=session) as connect,patch('spot_flow.asyncio.sleep',new_callable=AsyncMock):
            asyncio.run(f.session(['XUSDT']))
        self.assertIsNone(connect.call_args.kwargs['ping_interval'])
        self.assertEqual(f.counts['reconnects'],1)
        self.assertEqual(f.online,0)
        self.assertEqual(f.errors[0].split(':')[0],asyncio.TimeoutError.__name__)
