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
