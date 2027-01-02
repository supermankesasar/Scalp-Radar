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

    def test_gate_missing_flag_needs_explicit_final(self):
        f=feed()
        raw=dict(t=(T-60000)//1000,o='99',c='100',l='97',h='101',v=10,a='999')
        f.gate_update(NAME,'1m',raw,T-100,T-99)
        f.gate_update(NAME,'1m',dict(raw,t=T//1000,w=False),T+1000,T+1001)
        self.assertFalse(f.live)
        self.assertFalse(f.bars)
        self.assertFalse(f.route_counts)
        self.assertFalse(f.pending)
        f.gate_update(NAME,'1m',dict(raw,w=True),T+1100,T+1101)
        self.assertEqual(f.live[S],T-1)
        self.assertEqual(f.route_counts,{'1m:WS':1})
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
                        row=next(r for r in b['rows'] if r['symbol']=='T10USDT')
                        self.assertEqual(row['firstFeatureAt'],T+2000)
                        self.assertEqual(row['firstPublishedAt'],T+2000)
                        self.assertEqual(row['firstScoredPublishedAt'],T+2000)
                        self.assertEqual(row['firstAdmittedPublishedAt'],T+10000)
                        self.assertEqual(timing['groups']['admitted']['total'],3)
                        self.assertEqual(timing['groups']['scored']['total'],4)
                        self.assertEqual(timing['groups']['ready']['firstPublishedAt']['byMs']['2000'],3)
                        self.assertEqual(timing['groups']['admitted']['firstAdmittedPublishedAt']['byMs']['10000'],3)
                        self.assertEqual(timing['passes'],4)
                        self.assertEqual(set(timing['phaseMs']),{'snapshotRecovery','features','decisions','persistPublish'})
                    self.assertEqual(timing['groups']['all']['total'],4)
                    self.assertEqual(timing['groups']['ready']['total'],3)
                    self.assertEqual(list(timing['groups']['ready']['publishedAt']['byMs'].values()),[0,0,1,2,3])
        with live.history.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM paper_events').fetchone()[0],3)
            self.assertEqual(db.execute('SELECT count(*) FROM paper_ticks').fetchone()[0],0)

    def test_futures_memo_reuses_only_same_native_revision_and_copies_results(self):
        from stream_engine import close_at, TF
        live=self.live()
        f=feed()
        live.attach('futures',f,None)
        for tf,n in m.FUT.items():
            step=TF[tf]
            end=close_at(T+2000,step)
            count=180 if tf=='1m' else n
            for i in range(count):
                t=end-(count-i-1)*step
                price=100+i*.01
                row=[t+1-step,price,price+1,price-1,price+.1,10,t,price*10,None,None,None,None]
                f.remember(S,tf,row,dict(route='REST'),T+1000)
        codes=['V2','C','D']
        with patch.object(m,'futures',wraps=m.futures) as calc, patch.object(m,'legacy',wraps=m.legacy) as legacy, patch.object(m,'decide',wraps=m.decide) as decide:
            first,g=live.analyze('futures',S,T+2000,codes,(102,T+1000))
            self.assertEqual(calc.call_count,1)
            self.assertEqual(legacy.call_count,1)
            self.assertTrue(first['D']['incomplete'])
            self.assertEqual(decide.call_count,3)
            g['p']=-1
            g['V2points'][0]=-1
            second,g2=live.analyze('futures',S,T+3000,codes,(103,T+2900))
            self.assertEqual(calc.call_count,1)
            self.assertEqual(legacy.call_count,1)
            self.assertEqual(decide.call_count,3+sum(not r.get('incomplete') for r in first.values()))
            self.assertGreater(g2['p'],0)
            self.assertGreaterEqual(g2['V2points'][0],0)
            self.assertEqual(second['C']['livePrice'],103)
            self.assertEqual(second['D']['reason'],first['D']['reason'])
            f.derived.clear()
            uncached,g3=live.analyze('futures',S,T+3000,codes,(103,T+2900))
            def stable(rows):
                return {k:{a:b for a,b in r.items() if a not in ('featureAt','scoredAt')} for k,r in rows.items()}
            self.assertEqual(stable(second),stable(uncached))
            self.assertEqual(calc.call_count,2)
            # Same close, repaired candle; membership and scores must be computed anew.
            row=list(f.bars[(S,'1m')][T-1])
            row[4]+=.1
            f.remember(S,'1m',row,dict(route='WS'),T+3500)
            third,g4=live.analyze('futures',S,T+4000,codes,(103,T+3900))
            self.assertEqual(calc.call_count,3)
            self.assertNotEqual(g4['p'],g2['p'])
            # A new cutoff requiring an absent bar must not serve the memo.
            empty,_=live.analyze('futures',S,T+62000,codes,(103,T+61000))
            self.assertTrue(all(r['state']=='WAIT' and r.get('score') is None for r in empty.values()))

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
        f.gate_update(NAME,'1m',raw,T-5,T-1)
        f.gate_update(NAME,'1m',dict(raw,t=T//1000,h=2),T+100,T+120)
        self.assertFalse(f.live)
        f.accept(NAME,None,(100,0,10),T+100,T+110)
        f.hourly[S]=T-1,T+100
        f.live[S],f.live_receipts[S]=T-1,T+100
        f.blocked.add((S,'1m',T-1))
        self.assertEqual(f.admission_reason(S,T+2000),'Konflik candle')
