import asyncio
from email.message import Message
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from market_archive import MarketArchive, MARKET_LIMIT
from scanner import momentum as m
from scanner import binance_list as listings
from scanner.forward import Paper, episode, high_moves, radar_trend
from scanner.screening_history import ScreeningHistory
from scanner.venues import instruments, candle, Public, order
from scanner.venue_feed import Feed, supervise, prepare, warm_candidates, save_metadata, META_TTL
from scanner.vps import Live, preflight, admin_allowed
from stream_engine import StreamEngine

NOW = 1800000000000
RAW = [str(NOW-60000),'10','12','9','11','40','4','42','1']
PAIR = {'BTCUSDT':('BTC-USDT-SWAP',None)}


class Venues(unittest.TestCase):
    def test_metadata(self):
        ok = dict(instCategory='1',instId='BTC-USDT-SWAP',instType='SWAP',settleCcy='USDT',ctType='linear',state='live',ruleType='normal')
        self.assertEqual(instruments('OKX','futures',[ok]),PAIR)
        for key,value in [('ctType','inverse'),('instId','PAXG-USDT-SWAP'),('instId','TSLA-USDT-SWAP'),('state','suspend')]:
            self.assertFalse(instruments('OKX','futures',[dict(ok,**{key:value})]))
        a = dict(name='BTC_USDT',type='direct',contract_type='',status='trading',is_pre_market=False,in_delisting=False,quanto_multiplier='0.1')
        self.assertEqual(instruments('Gate','futures',[a])['BTCUSDT'],('BTC_USDT',.1))
        self.assertFalse(instruments('Gate','futures',[dict(a,in_delisting=True)]))

        for cat in ('stocks','indices','metals','commodities','forex',None):
            self.assertFalse(instruments('Gate','futures',[dict(a,contract_type=cat)]))
        self.assertFalse(instruments('Gate','futures',[dict(a,is_pre_market=True)]))
        for cat in ('3','4','',None):
            self.assertFalse(instruments('OKX','futures',[dict(ok,instCategory=cat)]))
        self.assertIn('UNI2USDT',instruments('OKX','futures',[dict(ok,instId='UNI2-USDT-SWAP')]))

    def test_gate_spot_requires_verified_currency(self):
        def eligible(name,**kw):
            pair=dict(id=name+'_USDT',base=name,quote='USDT',type='normal',trade_status='tradable')
            asset=dict(currency=name,category=[],chain='ETH',chains=[{}],delisted=False,trade_disabled=False)
            return instruments('Gate','spot',[pair],[dict(asset,**kw)])
        self.assertTrue(eligible('GNO'))
        for x in ('BTC3S','AAPL3L','XAUT','PAXG','XAU'):
            self.assertFalse(eligible(x))
        for kw in (dict(category=None),dict(category=['stocks']),dict(category=['forex']),
                   dict(category=['metals']),dict(delisted=True),dict(trade_disabled=True),dict(chains=[])):
            self.assertFalse(eligible('NEW',**kw))

    def test_binance_spot_and_perpetual_lists_are_independent(self):
        spot=dict(symbol='GNOUSDT',baseAsset='GNO',quoteAsset='USDT',status='TRADING',isSpotTradingAllowed=True,
                  filters=[dict(filterType='PRICE_FILTER',tickSize='0.01')])
        contract=dict(spot,symbol='BTCUSDT',pair='BTCUSDT',baseAsset='BTC',contractType='PERPETUAL',
                      marginAsset='USDT',underlyingType='COIN',underlyingSubType=['Crypto'],isSpotTradingAllowed=False)
        asset=dict(assetCode='GNO',assetName='Gnosis',trading=True,isLegalMoney=False,etf=False,test=0,
                   delisted=False,preDelist=False,isLedgerOnly=False,tags=['defi'])
        assets=[asset,dict(asset,assetCode='USDT',assetName='TetherUS'),
                dict(asset,assetCode='TSLAB',assetName='Tesla',tags=['bStocks'])]
        info=dict(symbols=[spot,dict(spot,symbol='TSLABUSDT',baseAsset='TSLAB'),
                           dict(spot,symbol='XAUUSDT',baseAsset='XAU'),contract])
        self.assertEqual(listings.symbols('spot',info,assets),{'GNOUSDT':['Gnosis','0.01']})
        self.assertEqual(listings.symbols('futures',dict(symbols=[contract]),assets),{'BTCUSDT':[None,'0.01']})
        for kw in (dict(pair='BTCUSD'),dict(underlyingType='EQUITY'),dict(status='BREAK'),
                   dict(underlyingSubType=['Crypto','Pre-IPO']),dict(contractType='CURRENT_QUARTER')):
            with self.assertRaises(listings.ListUnavailable):
                listings.symbols('futures',dict(symbols=[dict(contract,**kw)]),assets)
        for kw in (dict(tags=['Unknown']),dict(etf=True),dict(delisted=True),dict(isLegalMoney=True)):
            with self.assertRaises(listings.ListUnavailable):
                listings.symbols('spot',info,[dict(asset,**kw),*assets[1:]])

    def test_shards_cover_each_instrument_once(self):
        names=['ASSET%dUSDT'%i for i in range(1501)]
        for venue in ('Binance','Gate','OKX'):
            with self.subTest(venue=venue):
                seen=[]
                for url,requests in Public(venue,'futures').sockets(names,{'1m':1,'15m':1}):
                    if venue=='Binance':
                        self.assertLess(len(url),8000)
                        seen.extend(t.split('@')[0].upper() for t in url.split('=')[1].split('/') if t.endswith('@ticker'))
                    elif venue=='Gate':
                        seen.extend(requests[0]['payload'])
                    else:
                        self.assertLess(len(json.dumps(requests).encode()),64000)
                        seen.extend(x['instId'] for x in requests[0]['args'] if x['channel']=='tickers')
                self.assertEqual(seen,names)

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

    def test_radar_uses_only_the_last_six_closed_native_15m_bars(self):
        pair='BTCUSDT'
        step=900000
        now=NOW+4000
        office=StreamEngine()
        office.set_symbols({pair})
        for feed in [office]+[Feed(v,'futures',PAIR,None) for v in ('Binance','Gate','OKX')]:
            row=dict(symbol=pair,state='WAIT',trend1h='BEARISH',trend4h='BEARISH')
            feed.quotes[pair]=(107,now)
            if feed is not office:
                row.update(venue=feed.venue,native=feed.native[pair],market='futures')
                feed.tickers[pair]=dict(quoteReceived=now)
            def trend(t=now):
                return radar_trend(feed,row,t)
            self.assertIsNone(trend())
            key=pair,'15m'
            def seed(closes):
                feed.bars[key]={}
                for i,c in enumerate(closes):
                    start=NOW-(6-i)*step
                    bar=[start,c,c,c,c,1,start+step-1,c,1,.5,c/2,'0']
                    if getattr(feed,'venue','Binance')!='Binance':bar[8:11]=[None]*3
                    feed.seed(pair,'15m',[bar],now)
            for prices,expected in [([99,100,101,103,102,101],'BULLISH'),
                                    ([101,100,99,97,98,99],'BEARISH'),
                                    ([100,100,100,100,100,120],'MIXED'),
                                    ([100,100,100,103,102,99],'MIXED'),
                                    ([100]*6,'MIXED')]:
                seed(prices)
                self.assertEqual(trend(),expected)
            seed([100,100,100,101,102,103])
            self.assertEqual(trend(),'BULLISH')
            with patch.dict(feed.quotes,{pair:(107,NOW+step)}):
                self.assertIsNone(trend(NOW+step))
            with patch.dict(feed.quotes,{pair:(107,now-10000)}):self.assertIsNone(trend())
            with patch.dict(row,market='spot'):self.assertIsNone(trend())
            with patch.dict(row,venue='Other'):self.assertIsNone(trend())
            with patch.dict(row,native='Other'):self.assertIsNone(trend())
            t=NOW-step-1
            feed.candle_origins[key][t]=('WS',now,now+1)
            self.assertIsNone(trend())
            feed.candle_origins[key][t]=('ws_held',t+1,t-1)
            self.assertEqual(trend(),'BULLISH')
            if feed is not office:
                with patch.object(feed,'checked',0):self.assertIsNone(trend())
                with patch.dict(feed.tickers[pair],barConflict={'tf':'15m'}):self.assertIsNone(trend())
            feed.bars[key][t][4]=-1
            self.assertIsNone(trend())
            del feed.bars[key][t]
            self.assertIsNone(trend())

    def test_native_high_move_parity_even_without_scores(self):
        symbols={str(i)+'USDT':('T'+str(i)+'_USDT',1) for i in range(8)}
        office=StreamEngine()
        office.set_symbols(set(symbols))
        feeds=[office]+[Feed(v,'futures',symbols,None) for v in ('Binance','OKX','Gate')]
        now=NOW+4000
        for feed in feeds:
            for i,(s,delta) in enumerate(zip(symbols,[2,-2,1,-3,4,5,-6,7])):
                rows=[]
                for j in range(16):
                    start=NOW-(16-j)*60000
                    p=100+delta if j==15 else 100
                    rows.append([start,p,p,p,p,10,start+59999,p*10,1,5,p*5,'0'])
                feed.seed(s,'1m',rows,now,source='WS')
                feed.quotes[s]=(p,now)
                if feed is not office:
                    feed.live[s]=NOW-1
                    feed.live_receipts[s]=now
                    feed.tickers[s]=dict(quoteReceived=now)
            result=high_moves(feed,now)
            self.assertEqual(result['covered'],8)
            self.assertEqual([r['pct15m'] for r in result['rows']],[7,-6,5,4,-3,2])
            feed.quotes['7USDT']=(107,now-10001)
            self.assertEqual(high_moves(feed,now)['rows'][-1]['pct15m'],-2)
            key=('6USDT','1m')
            t=NOW-60001
            feed.candle_origins[key][t]=('REST',now+1,now+1)
            self.assertEqual(high_moves(feed,now)['covered'],6)
            del feed.bars['5USDT','1m'][t]
            self.assertEqual(high_moves(feed,now)['covered'],5)
            self.assertFalse(high_moves(feed,now+60000)['covered'])
            if feed is not office:
                feed.checked=0
                self.assertEqual(high_moves(feed,now)['covered'],0)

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

    def test_prior_main_open_is_restored_on_v2_switch(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d).resolve()/'signals.sqlite3';db.touch()
            hist=ScreeningHistory(db,threading.RLock())
            archive=MarketArchive(db.with_name('market.sqlite3'),threading.RLock(),max_bytes=MARKET_LIMIT)
            cfg=m.old.configuration(m.old.CONFIG)
            cfg['paper'].update(main=dict(futures='V1',spot='S1'),experimental=[])
            old=Live(hist,archive,cfg)
            now=NOW//60000*60000+8000
            e=episode(dict(symbol='TESTUSDT',state='LONG',tp=3,sl=1.5,horizon=60,zone=[99,101]),old.formulas['V1'],now,False)
            e.update(state='OPEN',entry=100,entryAt=e['next'],tpPrice=103,slPrice=98.5)
            with hist.db() as con:
                con.execute('INSERT INTO paper_events VALUES(?,?,?,?,?,?)',(e['id'],e['version'],e['symbol'],e['decision'],e['state'],json.dumps(e)))
            cfg['paper']['main']['futures']='V2'
            new=Live(hist,archive,cfg)
            self.assertEqual(new.main['futures'],'V2')
            self.assertEqual(new.events[e['version'],e['symbol']],e)
            self.assertIn(e['id'],new.persisted_ids)
            self.assertNotIn('A',new.codes);self.assertNotIn('D',new.codes)

    def test_vps_previews_share_feed_and_never_persist(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/'signals.sqlite3'
            db.touch()
            hist=ScreeningHistory(db,threading.RLock())
            archive=MarketArchive(db.with_name('market.sqlite3'),threading.RLock(),max_bytes=MARKET_LIMIT)
            config=m.old.configuration(m.old.CONFIG)
            config['paper'].update(main=dict(futures='V1',spot='S1'),experimental=[])
            live=Live(hist,archive,config)
            now=NOW//60000*60000+8000
            live.cut=now-1
            feed=Feed('Gate','futures',{'BTCUSDT':('BTC_USDT',.1)},archive)
            live.attach('futures',feed,None)
            feed.accept('BTC_USDT',None,('100',0,100),now,now)
            feed.accept('BTC_USDT','1m',dict(t=(NOW-60000)//1000,o='100',h='100',l='100',c='100',
                        v=10,a='100',w=True),None,now)
            def analyze(market,s,t,codes,q):
                self.assertEqual(codes,['V1','V2','B','C'])
                return {k:dict(symbol=s,market=market,native='BTC_USDT',venue='Gate',code=k,quoteAt=t,
                               livePrice=100,state='LONG' if k in ('V1','C') else 'WAIT',score=80,
                               reason='fixture',zone=[99,101],tp=3,sl=1.5,horizon=60) for k in codes},{}
            with patch.object(live,'analyze',side_effect=analyze) as call, \
                 patch('scanner.forward.time.time',return_value=now/1000):
                live.tick('futures',now)
                live.tick('futures',now)
            self.assertEqual(call.call_count,1)
            for i in range(6):
                t=NOW-(6-i)*900000
                p=105-i
                feed.seed('BTCUSDT','15m',[[t,p,p,p,p,1,t+899999,p,None,None,None,None]],now)
            self.assertEqual(live.dashboard('futures',now)['boards'][0]['rows'][0]['trend15m'],'BEARISH')
            self.assertNotIn('trend15m',live.views['V1']['rows'][0])
            b=live.dashboard('experimental',now)
            self.assertEqual(len(b['boards']),6)
            self.assertEqual([len(v['signals']) for v in b['boards']],[1,0,0,1,0,0])
            self.assertEqual(b['boards'][2]['profile'],'NO_PROFILE')
            self.assertEqual(len(b['navDeadlines']['experimental']),2)
            self.assertEqual(len(live.events),2)
            preview=live.events[live.formulas['C']['id'],'BTCUSDT']
            live.recover(preview,now+1)
            self.assertEqual(preview['state'],'WAIT_ENTRY')
            changed=dict(preview,plan=dict(preview['plan'],multiplier=1))
            live.recover(changed,now+1)
            self.assertEqual(changed['state'],'UNAVAILABLE')
            with patch.dict(feed.quotes,BTCUSDT=(102,now)):
                self.assertFalse(live.dashboard('futures',now)['boards'][0]['signals'])
                self.assertFalse(live.nav_deadlines(now)['experimental'])
            with patch.dict(preview['plan'],venue='OKX'):
                self.assertEqual(len(live.nav_deadlines(now)['experimental']),1)
            with patch.object(feed,'checked',0),patch('scanner.vps.ms',return_value=now):
                stale=live.dashboard('experimental',now)
                self.assertFalse(any(x['signals'] or x['watch'] or x['tracking'] or x['fresh'] or x['scored']
                                     for x in stale['boards']))
                self.assertFalse(any(stale['navDeadlines'].values()))
                self.assertEqual(live.inspect('C','BTCUSDT'),{'status':'UNAVAILABLE'})
                self.assertEqual(live.status('futures',now)['waitReasons'],{'Metadata kedaluwarsa':1})
                self.assertFalse(live.dashboard('futures',now)['boards'][0]['signals'])
            self.assertEqual(live.status('futures',now+10000)['waitReasons'],{'Quote kedaluwarsa':1})
            self.assertFalse(any(v['signals'] for v in live.dashboard('experimental',now+10001)['boards']))
            with hist.db() as con:
                self.assertEqual([x[0] for x in con.execute('SELECT version FROM paper_events')],[live.formulas['V1']['id']])
                self.assertEqual(con.execute('SELECT count(*) FROM paper_ticks').fetchone()[0],0)
            with patch('scanner.forward.time.time',return_value=(now+67000)/1000), \
                 patch.object(live,'analyze') as skipped:
                live.tick('futures',now+60000)
                skipped.assert_not_called()
                self.assertEqual(live.metrics['futures']['deferred'],1)
            with hist.db() as con:
                self.assertEqual(con.execute('SELECT count(*) FROM paper_events WHERE version=?',
                    (live.formulas['C']['id'],)).fetchone()[0],0)
            live.attach('futures',None,'test')
            self.assertFalse(any(v['signals'] for v in live.dashboard('experimental',now)['boards']))
            spot=Feed('Gate','spot',{'BTCUSDT':('BTC_USDT',None)},archive)
            live.attach('spot',spot,None)
            self.assertIs(live.spot,spot)
            live.attach('spot',None,'WAIT · No current Binance list')
            self.assertIsNot(live.spot,spot)
            self.assertEqual(live.status('spot',now)['status'],'WAIT')

    def test_episode_native_history_range(self):
        from scanner.venues import Public
        start=60_000*100;end=start+3*60_000
        for venue,path,params in [
            ('Binance','/klines',dict(symbol='ABCUSDT',interval='1m',startTime=start,endTime=end-1,limit=3)),
            ('OKX','/market/history-candles',dict(instId='ABCUSDT',bar='1m',after=end,limit=3)),
            ('Gate','/candlesticks',dict(contract='ABCUSDT',interval='1m',**{'from':start//1000,'to':(end-1)//1000})),
        ]:
            pub=Public(venue,'futures')
            with patch('scanner.venues.request',return_value=[]) as req:
                self.assertEqual(pub.history_range('ABCUSDT',start,end),[])
                req.assert_called_once_with(pub.root,path,**params)
            with self.assertRaises(ValueError):pub.history_range('ABCUSDT',start,end+1)
        with self.assertRaises(ValueError):Public('Gate','spot').history_range('ABC_USDT',start,end)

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


# Gate VPS conflict reported on 1 Jan 2027. Original WS envelope time unavailable.
REST = dict(o='0.04369',v=18592,t=1798815600,c='0.0439',l='0.04365',h='0.04392',sum='8147.0259')
WS = dict(o='0.04369',v=10661,t=1798815600,c='0.04372',l='0.04365',h='0.04392',a='4674.6355',w=True)
OPEN = 1798815600000
END = 1798816499999
FIRST = 1798816517681
SECOND = 1798816586122
SYMBOL = 'HBARUSDT'


class GateConflict(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        self.archive=MarketArchive(root/'market.sqlite3',threading.RLock(),max_bytes=MARKET_LIMIT)
        self.pairs={SYMBOL:('HBAR_USDT',10),'BTCUSDT':('BTC_USDT',.0001)}
        self.feed=Feed('Gate','futures',self.pairs,self.archive)
        self.name='HBAR_USDT'

    def stored(self,tf='15m'):
        with self.archive.read_db() as db:
            at,raw=db.execute("SELECT received_at,payload FROM market_observations WHERE kind=? AND symbol=?",
                              ('live:Gate:futures:'+tf,self.name)).fetchone()
            return at,json.loads(raw)

    def test_exact_ws_rest_and_restart(self):
        f=self.feed
        f.accept(self.name,'15m',WS,None,FIRST)
        cache=m.Windows('test')
        before=cache.frame(f,'futures',SYMBOL,'15m',1,FIRST)
        self.assertEqual(before[0][0]['volume'],106610)
        self.assertIsNone(before[0][0]['tradeCount'])
        f.accept('BTC_USDT','15m',dict(WS,v=1066100000),None,FIRST)
        # A batch still awaiting its flush must not restore the withdrawn WS value.
        with self.assertLogs('scanner.venue_feed',level='WARNING') as log:
            f.accept(self.name,'15m',REST,None,SECOND,False)
        self.assertIn('HBAR_USDT 15m',log.output[0])
        self.archive._write_rows(f.pending)
        self.assertIsNone(cache.frame(f,'futures',SYMBOL,'15m',1,SECOND))
        self.assertIsNotNone(cache.frame(f,'futures','BTCUSDT','15m',1,SECOND))
        at,rec=self.stored()
        self.assertEqual(at,SECOND)
        self.assertIsNone(rec['bar'])
        self.assertEqual([r['received'] for r in rec['evidence']],[FIRST,SECOND])
        f=Feed('Gate','futures',self.pairs,self.archive)
        with patch('scanner.venue_feed.ms',return_value=SECOND):
            f.restore()
        f.accept(self.name,'15m',REST,None,SECOND+50,False)
        self.assertIsNone(f.candles(SYMBOL,'15m',1,SECOND+50))
        with self.assertLogs('scanner.venue_feed'):
            f.accept(self.name,'15m',REST,None,SECOND+6000,False)
        self.assertIsNone(cache.frame(f,'futures',SYMBOL,'15m',1,SECOND+100))
        self.assertEqual(cache.frame(f,'futures',SYMBOL,'15m',1,SECOND+6000)[0][0]['volume'],185920)
        at,rec=self.stored()
        self.assertEqual((at,rec['version'],rec['status']),(SECOND+6000,3,'REPAIRED'))
        self.assertEqual(rec['bar'],[OPEN,'0.04369','0.04392','0.04365','0.0439',185920.,END,'8147.0259',None,None,None,None])
        self.assertIsNone(rec['event'])
        restarted=Feed('Gate','futures',self.pairs,self.archive)
        with patch('scanner.venue_feed.ms',return_value=SECOND+30000):
            restarted.restore()
        restarted.accept(self.name,'15m',REST,None,SECOND+30000,False)
        self.assertEqual(restarted.candle_origins[SYMBOL,'15m'][END],('REST',at,at))
        self.assertEqual(len(restarted.evidence[SYMBOL,'15m',END]),3)

    def test_rest_first_duplicate_and_conflicting_reads(self):
        f=self.feed
        f.accept(self.name,'15m',REST,None,FIRST,False)
        self.archive._write_rows(f.pending)
        f.accept(self.name,'15m',dict(WS,c='0.0439000',v=18592,a='8147.02590'),None,FIRST+100)
        self.assertFalse(f.blocked)
        self.assertEqual(f.candle_origins[SYMBOL,'15m'][END],('REST',FIRST,FIRST))
        with self.assertLogs('scanner.venue_feed'):
            f.accept(self.name,'15m',WS,None,SECOND)
            f.accept(self.name,'15m',dict(WS,w=False),None,SECOND+1000)
            f.accept(self.name,'15m',dict(REST,c='0.04389'),None,SECOND+6000,False)
            self.assertTrue(f.blocked)
            f.accept(self.name,'15m',REST,None,SECOND+12000,False)
            self.assertTrue(f.blocked)
            f.accept(self.name,'15m',REST,None,SECOND+18000,False)
        self.assertFalse(f.blocked)
        self.assertEqual(self.stored()[1]['bar'][4],'0.0439')

    def test_archive_is_not_a_live_quote_or_a_gap_fill(self):
        f=self.feed
        f.accept(self.name,'15m',REST,None,FIRST,False)
        self.archive._write_rows(f.pending)
        def restored(t):
            other=Feed('Gate','futures',self.pairs,self.archive)
            with patch('scanner.venue_feed.ms',return_value=t):
                other.restore()
            return other
        self.assertFalse(restored(FIRST-1).bars)
        warm=restored(SECOND)
        self.assertIsNotNone(warm.candles(SYMBOL,'15m',1,SECOND))
        self.assertIsNone(warm.candles(SYMBOL,'15m',2,SECOND))
        self.assertEqual(warm.candle_origins[SYMBOL,'15m'][END],('REST',FIRST,FIRST))
        self.assertEqual((warm.live,warm.quotes,warm.pending),({},{},[]))
        stamp=warm.stamp(SYMBOL,['15m'],SECOND)
        with self.assertLogs('scanner.venue_feed'):
            warm.accept(self.name,'15m',WS,None,SECOND)
        self.assertNotEqual(stamp,warm.stamp(SYMBOL,['15m'],SECOND))
        self.assertIsNone(warm.candles(SYMBOL,'15m',1,SECOND))

    def test_metadata_change_blocks_existing_feed(self):
        f=self.feed
        t=OPEN+60001
        f.accept(self.name,'1m',WS,None,t)
        f.accept(self.name,None,('0.04372',None,None),t,t)
        self.assertTrue(f.fresh(SYMBOL,t))
        with patch.object(f.public,'universe',return_value={'BTCUSDT':self.pairs['BTCUSDT']}), \
             patch('scanner.venue_feed.asyncio.sleep',return_value=None):
            asyncio.run(f.check_metadata())
        self.assertFalse(f.fresh(SYMBOL,t))

    def test_unresolved_minute_cannot_settle(self):
        f=self.feed
        db=Path(self.archive.path).with_name('signals.sqlite3')
        db.touch()
        cfg=m.old.configuration(m.old.CONFIG)
        cfg['paper'].update(main=dict(futures='V1',spot='S1'),experimental=[])
        live=Live(ScreeningHistory(db,threading.RLock()),self.archive,cfg)
        live.attach('futures',f,None)
        e=episode(dict(symbol=SYMBOL,market='futures',venue='Gate',native=self.name,
                       state='LONG',zone=[.043,.044],tp=3,sl=1.5,horizon=60),live.formulas['V1'],OPEN-5000,False)
        t=OPEN+60000
        f.accept(self.name,'1m',WS,None,t+100)
        self.archive._write_rows(f.pending)
        with self.assertLogs('scanner.venue_feed'):
            f.accept(self.name,'1m',REST,None,t+1000,False)
            live.recover(e,t+2000)
            self.assertEqual(e['state'],'WAIT_ENTRY')
            f.accept(self.name,'1m',REST,None,t+21000,False)
        live.recover(e,t+20000)
        self.assertEqual(e['state'],'WAIT_ENTRY')
        live.recover(e,t+22000)
        self.assertEqual((e['state'],e['confirmedAt'],e['lastClose']),('OPEN',t+21000,.0439))

    def test_backfill_timeout_is_local_but_restrictions_propagate(self):
        f=self.feed
        f.frames={'15m':1}
        with patch('scanner.venue_feed.ms',return_value=SECOND), \
             patch.object(f.public,'history',side_effect=[URLError(TimeoutError()),[dict(REST,v=1859200000)]]), \
             patch('scanner.venue_feed.asyncio.sleep',side_effect=asyncio.CancelledError), \
             self.assertLogs('scanner.venue_feed') as log, self.assertRaises(asyncio.CancelledError):
            asyncio.run(f.backfill())
        self.assertIn('REST_TIMEOUT Gate futures HBAR_USDT',log.output[0])
        self.assertIsNone(f.candles(SYMBOL,'15m',1,SECOND))
        self.assertIsNotNone(f.candles('BTCUSDT','15m',1,SECOND))
        self.assertFalse(f.fresh('BTCUSDT',SECOND))
        with patch.object(f.public,'history',side_effect=HTTPError('',451,'blocked',{},None)), \
             self.assertRaises(HTTPError):
            asyncio.run(f.backfill())

    def test_gate_missing_final_stays_unready_and_times_out(self):
        f=self.feed
        f.started=f.last_bar=FIRST
        f.live[SYMBOL]=END
        f.accept(self.name,None,('0.0439',None,None),FIRST+110000,FIRST+110000)
        self.assertFalse(f.fresh(SYMBOL,FIRST+110000))
        with patch.object(f,'restore'),patch.object(f.public,'sockets',return_value=[]), \
             patch('scanner.venue_feed.ms',side_effect=[FIRST+110000,FIRST+136000]) as clock, \
             patch('scanner.venue_feed.asyncio.sleep',return_value=None),self.assertRaises(TimeoutError):
            asyncio.run(f.run())
        self.assertEqual(clock.call_count,2)

    def listing(self,market='futures'):
        return dict(schema=1,market=market,source=listings.URL[market],assets=listings.ASSETS,
                    sourceSha256='ab'*32,assetSha256='cd'*32,checked=NOW,expires=NOW+listings.TTL,
                    rows={'BTCUSDT':['Bitcoin','0.10'],'SOLUSDT':['Solana','0.01'],'ETHUSDT':['Ethereum','0.01']})

    def test_pinned_snapshot_expiry_corruption_and_market_isolation(self):
        path=Path(self.archive.path).parent/'operator.json'
        listing=self.listing()
        raw=json.dumps({'futures':listing}).encode()
        path.write_bytes(raw)
        with patch.object(listings,'MANIFEST',path),patch('time.time',return_value=NOW/1000):
            def read():return listings.cached(self.archive,'futures')
            with self.assertRaises(listings.ListUnavailable):read()
            path.with_suffix('.sha256').write_text('a'*64)
            with self.assertRaises(listings.ListUnavailable):read()
            path.with_suffix('.sha256').write_text(listings.digest(raw))
            self.assertEqual(read(),listing)
            listings.remember(self.archive,read())
            with patch.object(listings,'MANIFEST',path.with_name('absent.json')):
                self.assertEqual(read(),listing)
                with self.assertRaises(listings.ListUnavailable):listings.cached(self.archive,'spot')
                with patch('time.time',return_value=(NOW+listings.TTL)/1000):
                    self.assertEqual(read(),listing)
                with self.archive.db() as db:
                    db.execute("UPDATE market_observations SET payload=replace(payload,'Bitcoin','fake') WHERE kind LIKE 'binance-list:%'")
                with self.assertRaises(listings.ListUnavailable):read()
            with patch('time.time',return_value=(NOW-1)/1000):
                with self.assertRaises(listings.ListUnavailable):listings.cached(None,'futures')
            with self.assertRaises(listings.ListUnavailable):read()  # Corrupt DB must not roll back to disk.
            with patch('time.time',return_value=(NOW+listings.TTL)/1000),patch('scanner.venues.request') as rest:
                self.assertEqual(listings.cached(None,'futures'),listing)
                with self.assertRaises(listings.ListUnavailable):Public('Gate','spot').universe()
                rest.assert_not_called()

    def test_gate_rejects_unrelated_and_ambiguous_instruments(self):
        p=Public('Gate','futures')
        def coin(base,name):
            return dict(currency=base,name=name,category=[],chains=[{}],chain=base,trade_disabled=False,delisted=False)
        assets=[coin('USDT','Tether'),coin('BTC','Bitcoin'),coin('ETH','Different'),coin('NEW','New token')]
        contract=dict(name='BTC_USDT',type='direct',contract_type='',status='trading',is_pre_market=False,
                      in_delisting=False,quanto_multiplier='0.0001',order_price_round='0.1')
        data=[contract,dict(contract,name='ETH_USDT'),dict(contract,name='NEW_USDT')]
        with patch.object(listings,'cached',return_value=self.listing()),patch('time.time',return_value=NOW/1000):
            def check(rows,classes):
                with patch('scanner.venues.request',side_effect=[rows,classes]):return p.universe()
            self.assertEqual(check(data,assets),{'BTCUSDT':('BTC_USDT',.0001)})
            self.assertEqual([p.coverage[k] for k in ['canonical','matched','missingNative','rejected','venueOnly']],
                             [3,1,1,1,1])
            self.assertFalse(check(data+[contract],assets))
            self.assertFalse(check(data,assets+[coin('DUP','Bitcoin')]))
            self.assertFalse(check([dict(contract,quanto_multiplier='0')],assets))
            self.assertFalse(check([dict(contract,name='1000BTC_USDT')],assets))
            unknown=self.listing()
            unknown['rows']['BTCUSDT'][0]=None
            with patch.object(listings,'cached',return_value=unknown):
                self.assertFalse(check(data,assets))

    def test_okx_native_contract_unit_and_spot_are_not_interchangeable(self):
        swap=dict(instId='BTC-USDT-SWAP',instType='SWAP',settleCcy='USDT',ctType='linear',state='live',
                  instCategory='1',ruleType='normal',ctVal='0.01',ctValCcy='BTC',uly='BTC-USDT',ctMult='1',tickSz='0.1')
        spot=dict(instId='BTC-USDT',instType='SPOT',quoteCcy='USDT',baseCcy='BTC',state='live',
                  instCategory='1',ruleType='normal',tickSz='0.01')
        def check(market,row):
            with patch.object(listings,'cached',return_value=self.listing(market)),patch('time.time',return_value=NOW/1000), \
                 patch('scanner.venues.request',return_value=[row]):
                return Public('OKX',market).universe()
        self.assertEqual(check('futures',swap),{'BTCUSDT':('BTC-USDT-SWAP',.01)})
        self.assertEqual(check('spot',spot),{'BTCUSDT':('BTC-USDT',None)})
        self.assertFalse(check('spot',swap))
        self.assertFalse(check('futures',spot))
        for kw in (dict(ctVal='nan'),dict(ctValCcy='ETH'),dict(ctMult='1000'),dict(uly='BTC-USDC')):
            self.assertFalse(check('futures',dict(swap,**kw)))

    def test_direct_primary_seeds_sqlite_for_verified_fallback_without_rest_relay(self):
        listing=self.listing()
        swap=dict(instId='BTC-USDT-SWAP',instType='SWAP',settleCcy='USDT',ctType='linear',state='live',
                  instCategory='1',ruleType='normal',ctVal='0.01',ctValCcy='BTC',uly='BTC-USDT',ctMult='1',tickSz='0.1')
        with patch.object(listings,'MANIFEST',Path(self.archive.path).with_suffix('.absent')), \
             patch('time.time',return_value=NOW/1000),patch.object(listings,'official',return_value=listing) as source, \
             patch('scanner.venues.request',return_value=[swap]) as rest:
            main=asyncio.run(prepare('Binance','futures',self.archive))
            self.assertEqual(main.symbols,set(listing['rows']))
            self.assertEqual(main.coverage['matched'],3)
            with patch('time.time',return_value=(listing['expires']-1000)/1000):
                other=asyncio.run(prepare('OKX','futures',self.archive))
                self.assertEqual(other.symbols,{'BTCUSDT'})
                self.assertTrue(other.metadata_current())
                self.assertEqual(other.list_status(listing['expires']-1)['status'],'FRESH')
            source.assert_called_once_with('futures')
            rest.assert_called_once_with(other.public.root,'/public/instruments',instType='SWAP')
            with patch('time.time',return_value=listing['expires']/1000):
                self.assertTrue(other.metadata_current())
                self.assertEqual(other.list_status(listing['expires'])['status'],'STALE')
                self.assertFalse(main.metadata_current())
                with patch.object(other,'refresh_by',0):
                    self.assertFalse(other.metadata_current())
                    with self.assertRaises(listings.ListUnavailable):asyncio.run(other.subscribe(None,[{}]))

    def test_stale_manifest_restart_requires_native_data_and_refresh_removes_delisted(self):
        listing=self.listing()
        t=NOW+3*listings.TTL+5000
        path=Path(self.archive.path).parent/'list.json'
        raw=json.dumps({'futures':listing}).encode()
        path.write_bytes(raw)
        path.with_suffix('.sha256').write_text(listings.digest(raw))
        contract=dict(name='BTC_USDT',type='direct',contract_type='',status='trading',is_pre_market=False,
                      in_delisting=False,quanto_multiplier='0.1',order_price_round='0.1')
        def coin(code,name):
            return dict(currency=code,name=name,category=[],chains=[{}],chain=code,trade_disabled=False,delisted=False)
        assets=[coin('BTC','Bitcoin'),coin('USDT','Tether'),coin('NEW','Other'),coin('ETH','Unrelated')]
        data=[contract,dict(contract,name='NEW_USDT'),dict(contract,name='ETH_USDT')]
        def start(archive,rows):
            with patch('scanner.venues.request',side_effect=[rows,assets]) as rest:
                result=asyncio.run(prepare('Gate','futures',archive))
                self.assertEqual(rest.call_count,2)
                return result
        with patch.object(listings,'MANIFEST',path),patch('time.time',return_value=t/1000):
            first=start(self.archive,data)
            self.assertEqual(first.symbols,{'BTCUSDT'})
            self.assertFalse(first.fresh('BTCUSDT',t))
            archive=MarketArchive(self.archive.path,threading.RLock(),max_bytes=MARKET_LIMIT)
            with patch.object(listings,'MANIFEST',path.with_name('absent.json')):
                with self.assertRaises(listings.ListUnavailable):start(archive,[dict(contract,in_delisting=True)])
                f=start(archive,data)
            self.assertEqual(f.symbols,{'BTCUSDT'})
            self.assertEqual(f.coverage['checkedAt'],NOW)
            db=Path(archive.path).with_name('signals.sqlite3')
            db.touch()
            cfg=m.old.configuration(m.old.CONFIG)
            cfg['paper'].update(main=dict(futures='V1',spot='S1'),experimental=[])
            live=Live(ScreeningHistory(db,threading.RLock()),archive,cfg)
            live.attach('futures',f,None)
            status=live.dashboard('futures',t)['provider']
            self.assertTrue(status['metadataCurrent'])
            self.assertEqual(status['binance']['status'],'STALE')
            self.assertEqual(status['binance']['ageMs'],t-NOW)
            self.assertEqual(status['binance']['matched'],1)
            self.assertEqual(status['total'],1)
            self.assertFalse(status['readySymbols'])
            self.assertEqual(live.dashboard('experimental',t)['binance']['futures'],status['binance'])
            f.accept('BTC_USDT',None,('100',0,100),t,t)
            self.assertFalse(f.fresh('BTCUSDT',t))
            f.accept('BTC_USDT','1m',dict(t=(t-65000)//1000,o='100',h='100',l='100',c='100',
                     v=10,a='100',w=True),None,t)
            self.assertTrue(f.fresh('BTCUSDT',t))
            self.assertFalse(f.fresh('BTCUSDT',t+10000))
            with patch.object(f,'refresh_by',0):self.assertFalse(f.fresh('BTCUSDT',t))
            fresh=dict(listing,checked=t,expires=t+listings.TTL,rows={'SOLUSDT':['Solana','0.01']})
            f.primary_retry=0
            with patch.object(listings,'official',return_value=fresh),patch('scanner.venue_feed.asyncio.sleep',return_value=None):
                asyncio.run(f.check_metadata())
            self.assertFalse(f.fresh('BTCUSDT',t))
            self.assertEqual(listings.cached(archive,'futures'),fresh)
            with self.assertRaises(listings.ListUnavailable):start(archive,data)
            with archive.read_db() as con:
                self.assertEqual(con.execute("SELECT count(*) FROM market_observations WHERE kind='binance-list:v1:futures'").fetchone()[0],1)

    def test_stale_list_survives_market_pruning(self):
        archive=MarketArchive(Path(self.archive.path).with_name('compact.sqlite3'),threading.RLock(),max_bytes=1000000)
        for market in ('futures','spot'):listings.remember(archive,self.listing(market))
        for i in range(70):
            archive.put('live:Gate:spot:1m','BTC_USDT',[(NOW+i+1,{'p':'x'*10000})],NOW+i+2)
        with patch.object(listings,'MANIFEST',Path(archive.path).with_suffix('.absent')), \
             patch('time.time',return_value=(NOW+2*listings.TTL)/1000):
            for market in ('futures','spot'):
                self.assertEqual(listings.cached(archive,market),self.listing(market))
        with archive.read_db() as db:
            self.assertLess(db.execute("SELECT count(*) FROM market_observations WHERE kind LIKE 'live:%'").fetchone()[0],70)

    def test_primary_revalidation_respects_restriction_backoff(self):
        f=self.feed
        f.primary_retry=10
        with patch('time.monotonic',return_value=9),patch.object(listings,'official') as probe:
            self.assertFalse(asyncio.run(f.primary_available()))
            probe.assert_not_called()
        with patch.object(listings,'official',side_effect=HTTPError('',451,'blocked',{},None)):
            self.assertFalse(asyncio.run(f.primary_available()))
        self.assertGreater(f.primary_retry,6*3600)
        f.primary_retry=0
        with patch('time.time',return_value=NOW/1000),patch.object(listings,'official',return_value=self.listing()),patch(
             'scanner.venue_feed.asyncio.sleep',return_value=None):
            asyncio.run(f.check_metadata())
        self.assertFalse(f.metadata_current())

    def test_profiles_and_receipts_use_native_values(self):
        f=self.feed
        t=OPEN+60001
        self.assertEqual(f.missing_profiles(t),{})
        f.accept(self.name,None,('0.04372',None,None),t,t+1)
        f.accept(self.name,'1m',WS,None,t+2)
        self.assertEqual(f.wait_reason(SYMBOL,t),'Quote belum tersedia')
        self.assertEqual(f.wait_reason(SYMBOL,t+1),'Menunggu candle WS 1m')
        self.assertTrue(f.fresh(SYMBOL,t+2))
        self.assertEqual(f.missing_profiles(t),{})
        self.assertEqual(set(f.missing_profiles(t+2)),{'B','D'})
        bar=f.bars[SYMBOL,'1m'][OPEN+59999]
        bar[8]=0
        self.assertEqual(set(f.missing_profiles(t+2)),{'D'})
        bar[10]=0
        self.assertEqual(f.missing_profiles(t+2),{})

    def test_metadata_warmup_stays_offline_until_official_validation(self):
        f=self.feed
        f.accept(self.name,'15m',REST,None,FIRST,False)
        self.archive._write_rows(f.pending)
        public=f.public
        public.ticks={self.name:'0.00001'}
        save_metadata(self.archive,public,self.pairs,FIRST)
        def verified(p):
            p.ticks=public.ticks.copy()
            return self.pairs
        def start():return asyncio.run(prepare('Gate','futures',self.archive))
        with patch('scanner.venue_feed.ms',return_value=SECOND),patch.object(Public,'sockets') as ws:
            hint=warm_candidates(public,self.archive)
            self.assertTrue(hint.bars)
            self.assertFalse(hint.metadata_current() or hint.live or hint.quotes)
            self.assertIsNone(warm_candidates(Public('Gate','spot'),self.archive))
            self.assertIsNone(warm_candidates(Public('OKX','futures'),self.archive))
            with patch.object(Public,'universe',side_effect=HTTPError('',451,'blocked',{},None)):
                with self.assertRaises(HTTPError):start()
            ws.assert_not_called()
            with patch.object(Public,'universe',verified):
                ready=start()
            self.assertTrue(ready.metadata_current())
            self.assertEqual(ready.warmed,2)
            self.assertTrue(ready.bars)
            self.assertFalse(ready.fresh(SYMBOL,SECOND))
            with patch.object(Public,'universe',return_value={'BTCUSDT':self.pairs['BTCUSDT']}):
                other=start()
            self.assertEqual(other.warmed,0)
            self.assertNotIn(SYMBOL,other.native)
            self.assertFalse(other.bars)
        with self.archive.read_db() as db:
            rows=db.execute("SELECT payload FROM market_observations WHERE kind LIKE 'instruments:%'").fetchall()
            self.assertEqual(len(rows),1)
            self.assertEqual(json.loads(rows[0][0])['checked_at'],SECOND)
        for clock in (SECOND-1,SECOND+META_TTL*1000):
            with patch('scanner.venue_feed.ms',return_value=clock):
                self.assertIsNone(warm_candidates(public,self.archive))

    def test_refresh_does_not_extend_ttl_on_failure(self):
        f=self.feed
        before=f.checked,f.refresh_by
        def run(responses):
            with patch.object(f.public,'universe',side_effect=responses),patch(
                 'scanner.venue_feed.asyncio.sleep',side_effect=[None,asyncio.CancelledError()]):
                asyncio.run(f.check_metadata())
        with self.assertLogs('scanner.venue_feed'),self.assertRaises(asyncio.CancelledError):
            run([TimeoutError()])
        self.assertEqual((f.checked,f.refresh_by),before)
        self.assertTrue(f.metadata_current())
        f.refresh_by=0
        with self.assertLogs('scanner.venue_feed'),self.assertRaises(asyncio.CancelledError):
            run([HTTPError('',503,'retry',{},None)])
        self.assertFalse(f.metadata_current())
        with self.assertRaises(asyncio.CancelledError):run([self.pairs])
        self.assertTrue(f.metadata_current())
        with self.assertRaises(HTTPError):run([HTTPError('',403,'blocked',{},None)])
        self.assertFalse(f.metadata_current())

    def test_trim_conflicts_keeps_archive_quarantined(self):
        f=self.feed
        f.accept(self.name,'15m',WS,None,FIRST)
        with self.assertLogs('scanner.venue_feed'):
            f.accept(self.name,'15m',REST,None,SECOND,False)
        f.incompatible.add((SYMBOL,'15m',END))
        f.trim_conflicts(END+12*900000)
        self.assertTrue(f.evidence and f.blocked and f.incompatible)
        f.trim_conflicts(END+12*900000+1)
        self.assertFalse(f.evidence or f.blocked or f.incompatible)
        self.assertEqual(self.stored()[1]['status'],'QUARANTINE')

    def test_v1_no_invented_count(self):
        cfg=m.registry(m.old.configuration(m.old.CONFIG),{'futures':'Gate'})['V1']
        g=dict(v1=70,V1points=[1]*6,va=1.2,ta=None)
        r=m.decide(cfg,g)
        self.assertTrue(r['incomplete'])
        self.assertEqual(r['state'],'WAIT')
        self.assertNotIn('tp',r)
