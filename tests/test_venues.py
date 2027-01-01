import asyncio
from email.message import Message
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from market_archive import MarketArchive, MARKET_LIMIT
from scanner import momentum as m
from scanner.forward import Paper, episode
from scanner.screening_history import ScreeningHistory
from scanner.venues import instruments, candle, Public, order
from scanner.venue_feed import Feed, supervise
from scanner.vps import Live, preflight, admin_allowed
from stream_engine import StreamEngine

NOW = 1800000000000
RAW = [str(NOW-60000),'10','12','9','11','40','4','42','1']
PAIR = {'BTCUSDT':('BTC-USDT-SWAP',None)}


class Venues(unittest.TestCase):
    def test_metadata(self):
        ok = dict(instId='BTC-USDT-SWAP',instType='SWAP',settleCcy='USDT',ctType='linear',state='live',ruleType='normal')
        self.assertEqual(instruments('OKX','futures',[ok]),PAIR)
        for key,value in [('ctType','inverse'),('instId','PAXG-USDT-SWAP'),('instId','TSLA-USDT-SWAP'),('state','suspend')]:
            self.assertFalse(instruments('OKX','futures',[dict(ok,**{key:value})]))
        a = dict(name='BTC_USDT',type='direct',in_delisting=False,quanto_multiplier='0.1')
        self.assertEqual(instruments('Gate','futures',[a])['BTCUSDT'],('BTC_USDT',.1))
        self.assertFalse(instruments('Gate','futures',[dict(a,in_delisting=True)]))

    def test_candles(self):
        def ok(x):return candle('OKX','futures','1m',x,NOW)
        self.assertIsNone(ok(RAW[:-1]+['0']))
        self.assertIsNone(ok([str(NOW)]+RAW[1:]))
        self.assertEqual(ok(RAW)[5:11],['4',NOW-1,'42',None,None,None])
        spot=[str((NOW-60000)//1000),'42','11','12','9','10','4','true']
        self.assertEqual(candle('Gate','spot','1m',spot,NOW)[1:6],['10','12','9','11','4'])
        self.assertIsNone(candle('Gate','spot','1m',spot[:-1]+['false'],NOW))
        d=dict(t=(NOW-60000)//1000,o='10',h='12',l='9',c='11',a='42',v=40,w=True,n='1m_BTC_USDT')
        self.assertEqual(candle('Gate','futures','1m',d,NOW,.1,True)[5],4)
        self.assertIsNone(candle('Gate','futures','1m',dict(d,w=False),NOW,.1,True))
        self.assertIsNone(candle('Gate','futures','1m',d,NOW,1,True))
        d.update(a='4',v='42')
        self.assertEqual(candle('Gate','spot','1m',d,NOW,None,True)[7],'42')
        msg=dict(channel='spot.candlesticks',event='update',time_ms=NOW,result=d)
        self.assertEqual(list(Public('Gate','spot').messages(msg)),[('BTC_USDT','1m',d,NOW)])

    def test_cache_and_clocks(self):
        cache=m.Windows('x')
        for venue in ('OKX','Gate'):
            feed=Feed(venue,'futures',PAIR,None)
            name='BTC-USDT-SWAP'
            feed.accept(name,None,('10',None,None),NOW+4000,NOW)
            self.assertFalse(feed.quotes)
            feed.accept(name,None,('10',None,None),NOW,NOW)
            feed.mult['BTCUSDT']=.1
            raw=RAW if venue=='OKX' else dict(t=(NOW-60000)//1000,o='10',h='12',l='9',c='11',a='42',v=40,w=True)
            feed.accept(name,'1m',raw,None,NOW-400)
            self.assertFalse(feed.fresh('BTCUSDT',NOW-1))
            self.assertTrue(feed.fresh('BTCUSDT',NOW))
            self.assertFalse(feed.fresh('BTCUSDT',NOW+10001))
            self.assertIsNotNone(cache.frame(feed,'futures','BTCUSDT','1m',1,NOW))
            self.assertIsNone(cache.frame(feed,'futures','BTCUSDT','1m',2,NOW))
        self.assertEqual(len(cache.items),2)

    def test_env_registry_budget_and_settlement(self):
        with tempfile.TemporaryDirectory() as d:
            # Windows runners may return a short 8.3 alias. The service requires a canonical path.
            db=Path(d).resolve()/'signals.sqlite3'
            db.touch()
            history=ScreeningHistory(db,threading.RLock())
            archive=MarketArchive(db.with_name('market.sqlite3'),threading.RLock(),max_bytes=MARKET_LIMIT)
            cfg=m.old.configuration(m.old.CONFIG)
            cfg['paper'].update(main=dict(futures='V1',spot='S1'),experimental=[])
            path=db.with_name('local.json')
            path.write_text(json.dumps(cfg))
            with patch.dict(os.environ,SCANNER_FORMULAS=str(path),SCANNER_DB=str(db)):
                self.assertEqual(Paper(history,archive,StreamEngine(),True).main['futures'],'V1')
                live=Live(history,archive,preflight())
            self.assertFalse(live.health()['ok'])
            feed=Feed('OKX','futures',PAIR,archive)
            live.attach('futures',feed,None)
            e=episode(dict(symbol='BTCUSDT',venue='OKX',native='BTC-USDT-SWAP',market='futures'),
                      live.formulas['V1'],NOW,False)
            gate=Feed('Gate','futures',{'BTCUSDT':('BTC_USDT',.1)},archive)
            live.attach('futures',gate,None)
            live.recover(e,NOW)
            self.assertEqual(e['state'],'UNAVAILABLE')
            self.assertNotEqual(e['version'],live.formulas['V1']['id'])
            feed.accept('BTC-USDT-SWAP','1m',RAW,None,NOW)
            gate.accept('BTC_USDT','1m',dict(t=(NOW-60000)//1000,o='10',h='12',l='9',c='11',a='42',v=40,w=True),NOW,NOW)
            archive._write_rows(feed.pending+gate.pending+feed.pending)
            with archive.db() as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM market_observations').fetchone()[0],2)
                self.assertLess(2*archive.page_limit*conn.execute('PRAGMA page_size').fetchone()[0],2_000_000_000)

    def test_admin(self):
        with patch.dict(os.environ,SCANNER_ADMIN_USER='owner'):
            headers=Message()
            for name in ('mama','test','owner, test','owner'):
                headers=Message()
                headers['X-Scalp-User']=name
                self.assertEqual(admin_allowed(headers),name=='owner')
            headers['X-Scalp-User']='owner'
            self.assertFalse(admin_allowed(headers))

    def test_blocked(self):
        calls=[]
        def get(obj):
            calls.append(obj.venue)
            if obj.venue=='Binance':raise HTTPError('',451,'blocked',{},None)
            return PAIR
        async def connected(feed):
            raise asyncio.CancelledError()
        with patch.dict(os.environ,SCANNER_VENUES='Binance,OKX,Gate'),patch.object(Public,'universe',get),patch.object(Feed,'run',connected):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(supervise('futures',None,lambda *a:None))
        self.assertEqual(calls,['Binance','OKX'])
        with patch.dict(os.environ,SCANNER_VENUES='untrusted'):
            with self.assertRaises(ValueError):order()
