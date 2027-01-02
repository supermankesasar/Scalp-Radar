"""Isolated realtime regression fixtures. No production sources or network."""
import asyncio
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from scanner import momentum as m
from scanner.venue_feed import Feed

T=1800000000000
S='BTCUSDT'
NAME='BTC_USDT'
PAIRS={S:(NAME,1)}


def feed(market='futures'):
    return Feed('Gate',market,PAIRS,None)


def bar(end=T-1,p=100):
    return [end-59999,p,p+1,p-1,p,10,end,p*10,None,None,None,None]


class Pipeline(unittest.TestCase):
    def test_cache_is_scoped_to_native_generation_revision_and_receipt(self):
        cache=m.Windows('test',limit=1)
        a,b=feed(),feed()
        def read(f,t=T+2000):
            return cache.frame(f,'futures',S,'1m',1,t)
        for f in (a,b):f.remember(S,'1m',bar(),dict(route='WS'),T+1000)
        first=read(a)
        with patch.object(a,'candles',side_effect=AssertionError('repeat window copy')):
            self.assertIs(first,read(a))
        self.assertIsNot(first,read(b))
        b.remember(S,'1m',bar(p=92),dict(route='REST'),T+1500)
        self.assertIsNone(read(b,T+1100))
        self.assertEqual(read(b)[0][0]['close'],92)
        self.assertIsNone(read(b,T+60000))
        self.assertEqual(cache.stats['1m']['hit'],1)

    def test_gate_missing_flag_needs_same_socket_next_bucket(self):
        f=feed()
        raw=dict(t=(T-60000)//1000,o='99',c='100',l='97',h='101',v=10,a='999')
        partial={}
        def update(store,row,at):
            f.gate_update(store,NAME,'1m',row,at,at+1)
        update(partial,raw,T-100)
        new=dict(raw,t=T//1000,w=False)
        update({},new,T+1000)
        self.assertFalse(f.live)
        update(partial,new,T+1100)
        self.assertEqual(f.live[S],T-1)
        self.assertEqual(f.route_counts,{'1m:ROLLOVER':1})
        self.assertIn('updateReceived',f.pending[0][-1])
        update(partial,dict(new,t=T//1000+60),T+62000)
        self.assertEqual(f.closed,1)

    def test_one_of_five_reconnects_others_keep_running(self):
        async def exercise():
            f=feed()
            called=[]
            done=asyncio.Event()
            async def socket(url,requests,stats):
                called.append(url)
                if url==0 and called.count(0)==1:raise ConnectionError()
                if len(called)==6:done.set()
                await asyncio.Future()
            async def delay(t):return
            f.socket=socket
            with patch('asyncio.sleep',delay):
                tasks=[asyncio.create_task(f.shard(i,i,[])) for i in range(5)]
                await asyncio.wait_for(done.wait(),1)
                self.assertEqual([called.count(i) for i in range(5)],[2,1,1,1,1])
                for t in tasks:t.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)
        asyncio.run(exercise())

    def test_rest_server_errors_do_not_drop_next_frame(self):
        async def exercise():
            f=feed()
            called=[]
            def history(name,tf,n):
                called.append(tf)
                if len(called)>2:raise asyncio.CancelledError()
                raise HTTPError('',[500,503][len(called)-1],'error',{},None)
            f.public.history=history
            async def delay(t):return
            with patch('asyncio.sleep',delay),self.assertRaises(asyncio.CancelledError):
                await f.backfill()
            self.assertEqual(called,['1m','5m','15m'])
        asyncio.run(exercise())

    def test_no_entry_for_seven_minutes_is_not_transport_failure(self):
        f=feed()
        f.started=f.evaluated=T
        f.last_quote=f.last_bar=T+420000
        f.check_transport(T+421000)
        with self.assertRaises(TimeoutError):f.check_transport(T+500000)

    def test_spot_ready_without_minute_but_hourly_entry_still_needs_live_proof(self):
        f=feed('spot')
        f.accept(NAME,None,(100,0,10),T+1000,T+1000)
        self.assertTrue(f.fresh(S,T+2000))
        self.assertEqual(f.admission_reason(S,T+2000),'Menunggu candle WS 1h')
        f.hourly[S]=T-1,T+1000
        self.assertEqual(f.admission_reason(S,T+2000),'Menunggu candle WS 1m')
        f.live[S],f.live_receipts[S]=T-1,T+1000
        self.assertIsNone(f.admission_reason(S,T+2000))
        self.assertFalse(f.fresh(S,T+11000))

    def test_retry_after_blocks_both_markets_of_one_venue(self):
        from scanner import venue_feed as vf
        with patch.dict(vf._pause,{},clear=True),patch('time.monotonic',return_value=50):
            vf.throttle('Gate',HTTPError('',429,'limit',{'Retry-After':'17'},None))
            self.assertEqual(vf._pause,{'Gate':67})

    def live(self):
        import tempfile
        from pathlib import Path
        from market_archive import MARKET_LIMIT,MarketArchive
        from scanner.screening_history import ScreeningHistory
        from scanner.vps import Live
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path=Path(temp.name)/'signals.sqlite3'
        path.touch()
        cfg=m.old.configuration(m.old.CONFIG)
        cfg['paper'].update(main=dict(futures='V2',spot='S1'),experimental=[])
        return Live(ScreeningHistory(path,threading.RLock()),
                    MarketArchive(path.with_name('market.sqlite3'),threading.RLock(),max_bytes=MARKET_LIMIT),cfg)

    def test_features_before_quote_and_late_arrivals_once_per_minute(self):
        live=self.live()
        pairs={f'T{i}USDT':(f'T{i}_USDT',1) for i in (6,8,10,16)}
        f=Feed('Gate','futures',pairs,None)
        live.attach('futures',f,None)
        calls=[]
        def analyze(market,s,t,codes,q):
            calls.append(s)
            return {k:dict(symbol=s,market=market,native=f.native[s],venue='Gate',code=k,quoteAt=q[1],
                      livePrice=q[0],state='LONG',observedAt=t,score=77,featureAt=t,scoredAt=t,
                      reason='fixture',zone=[99,101],tp=3,sl=1.5,horizon=60) for k in codes},{}
        def run(sec):
            at=T+sec*1000
            with patch('time.time',return_value=at/1000):
                live.run_ticks()
                self.assertIsNone(live.errors['futures'])
                return live.dashboard('futures',at)['boards'][0]
        with patch.object(live,'analyze',side_effect=analyze):
            b=run(2)
            self.assertFalse(b['signals'])
            self.assertFalse(live.events)
            self.assertTrue(all(r['score']==77 and r['state']=='WAIT' and 'tp' not in r for r in b['rows']))
            for i,sec in enumerate((6,8,10,16)):
                t=T+1000*sec
                s=f'T{sec}USDT'
                for _ in range(2):
                    f.accept(f.native[s],None,(100,0,100),t,t)
                    f.accept(f.native[s],'1m',dict(t=T//1000-60,o='99',c='100',l='98',h='100',v=10,a=1000,w=True),t,t)
                b=run(sec)
                run(sec)
                self.assertEqual(len(live.events),min(i+1,3)*len([v for v in live.codes if v in ('V1','V2','B','C')]))
                self.assertEqual(calls.count(s),2 if sec<15 else 1)
                if sec==10:
                    self.assertEqual(len(b['signals']),3)
                    with patch('time.time',return_value=t/1000):
                        status=live.health()['markets']['futures']
                        self.assertEqual(status['decision'],T+2000)
                        timing=status['timing']
                    self.assertEqual(timing['groups']['all']['total'],4)
                    self.assertEqual(timing['groups']['ready']['total'],3)
                    self.assertEqual(list(timing['groups']['ready']['publishedAt']['byMs'].values()),[0,0,1,2,3])
        with live.history.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM paper_events').fetchone()[0],3)
            self.assertEqual(db.execute('SELECT count(*) FROM paper_ticks').fetchone()[0],0)

    def test_detail_computation_is_outside_lock_and_rejects_superseded_feed(self):
        from types import SimpleNamespace
        live=self.live()
        f=feed()
        live.attach('futures',f,None)
        started=threading.Event()
        finish=threading.Event()
        def slow(*args):
            started.set()
            finish.wait(2)
            return [],[]
        app=SimpleNamespace(detail_bars=slow,detail_indicators=lambda data:dict(time=T))
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as pool:
            detail=pool.submit(live.snapshot,app,S,'Gate')
            self.assertTrue(started.wait(1))
            try:
                self.assertTrue(live.guard.acquire(timeout=.25))
                live.guard.release()
                live.attach('futures',feed(),None)
            finally:finish.set()
            with self.assertRaises(ValueError):detail.result()

    def test_opening_hint_never_publishes_or_extends_ttl_while_checking(self):
        from scanner import venue_feed as vf
        async def exercise():
            f=feed()
            f.checked=0
            f.hint_until=T+400
            entered=threading.Event()
            def warm():
                self.assertFalse(f.metadata_current())
                self.assertFalse(f.ingest_ready.is_set())
                self.assertTrue(f.subscription_allowed())
                f.shard_tasks.append(asyncio.create_task(asyncio.sleep(100)))
                entered.set()
            def verify(public):
                self.assertTrue(entered.wait(2))
                self.assertEqual(f.checked,0)
                self.assertFalse(f.subscription_allowed())
                return PAIRS
            with patch.object(vf,'warm_candidates',return_value=f),patch.object(f,'connect_shards',warm), \
                 patch.object(vf.Public,'universe',verify),patch.object(vf,'ms',side_effect=lambda:T+(500 if entered.is_set() else 0)):
                verified=await vf.prepare('Gate','futures',None,warm_ws=True)
            self.assertFalse(f.shard_tasks)
            self.assertIsNot(verified,f)
            self.assertFalse(verified.live)
            self.assertEqual(verified.checked,T+500)
        asyncio.run(exercise())

    def test_rollover_invalid_next_bucket_and_spot_conflict_fail_closed(self):
        f=feed('spot')
        raw=dict(t=(T-60000)//1000,o=99,c=100,l=97,h=101,v=999,a=10)
        partial={}
        f.gate_update(partial,NAME,'1m',raw,T-5,T-1)
        f.gate_update(partial,NAME,'1m',dict(raw,t=T//1000,h=2),T+100,T+120)
        self.assertFalse(f.live)
        f.accept(NAME,None,(100,0,10),T+100,T+110)
        f.hourly[S]=T-1,T+100
        f.live[S],f.live_receipts[S]=T-1,T+100
        f.blocked.add((S,'1m',T-1))
        self.assertEqual(f.admission_reason(S,T+2000),'Konflik candle')
