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
