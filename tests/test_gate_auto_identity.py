"""Automatic Gate identity proofs: hermetic public metadata and cache tests."""
import asyncio
import copy
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from market_archive import MarketArchive
from scanner import gate_identity as gi, binance_list as listings
from scanner.venues import Public
from scanner.venue_feed import Feed

NOW=1798910200000
ADDR='0x1111111111166b7fe7bd91427724b487980afc69'
SOL='HNg5PYJmtqcmzXrv6S9zP1CDKk5BgDuyFBxbvNApump'
SHA='a'*64

def gate(base='ZORA',chain='BASEEVM',addr=ADDR,**kw):
    a=dict(currency=base,name='Project '+base,category=[],delisted=False,trade_disabled=False,
           chain=chain,chains=[dict(name=chain,addr=addr)],tokenized_security_info=dict(underlying=base,current_multiplier=''))
    return dict(a,**kw)

def alpha(base='ZORA',chain='BASEEVM',addr=ADDR,**kw):
    a=dict(symbol=base,name='Project '+base,chainId=gi.NETWORK[chain][0],chainName=gi.NETWORK[chain][1],
           contractAddress=addr,alphaId='ALPHA_1',offline=False,offsell=False,stockState=False,denomination=1)
    return dict(a,**kw)

def product(base,**kw):
    return dict(dict(name=base+'_USDT',type='direct',in_delisting=False,status='trading',
                     is_pre_market=False,contract_type='',launch_time=0,quanto_multiplier='10',
                     order_price_round='0.001'),**kw)

def index(native='ZORA_USDT',**kw):
    return dict(dict(index=native,time=NOW,constituents=[dict(exchange='BinanceFutures',symbols=[native],price='1.5',weight='.2')]),**kw)

def context(assets=None,full=None,base='ZORA'):
    return gi.candidates({base+'USDT':[full,'0.01']},{base+'USDT':(base+'_USDT',10.,'0.001')},
                         [gate(base)] if assets is None else assets)

def proof(c=None,when=NOW):
    m=gi.matching_alpha(c or context(),[alpha()])
    return dict(schema=1,canonical=SHA,attempt=when,nextAttempt=when+gi.REFRESH,
                rows={s:dict(e,verified=when,sourceTime=when,expiry=when+gi.TTL,alphaChecked=when,alphaHash=SHA,indexHash=SHA) for s,e in m.items()})

class GateAutoIdentity(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.archive=MarketArchive(Path(self.temp.name)/'market.sqlite3',threading.RLock(),max_bytes=2000000)
    def tearDown(self):
        self.temp.cleanup()

    def test_exact_chain_address_and_duplicate_rejection(self):
        c=context()
        self.assertEqual(set(gi.matching_alpha(c,[alpha()])),{'ZORAUSDT'})
        self.assertEqual(set(gi.matching_alpha(c,[alpha(addr='0x'+ADDR[2:].upper())])),{'ZORAUSDT'})
        bad=[alpha(addr='0x'+'f'*40),alpha(chain='ETH'),alpha(offline=True),alpha(offsell=True),
             alpha(stockState=True),alpha(denomination=1000),alpha(denomination=True),alpha(alphaId='')]
        for a in bad:self.assertFalse(gi.matching_alpha(c,[a]),a)
        self.assertFalse(gi.matching_alpha(c,[alpha(),alpha(offline=True,addr='0x'+'f'*40)]))
        self.assertFalse(gi.matching_alpha(c,[alpha(),alpha(base='COPY')]))
        self.assertFalse(gi.matching_alpha(context(full='Unrelated asset'),[alpha()]))
        s=context([gate('ALCH','SOL',SOL)],base='ALCH')
        self.assertIn('ALCHUSDT',gi.matching_alpha(s,[alpha('ALCH','SOL',SOL)]))
        self.assertFalse(gi.matching_alpha(s,[alpha('ALCH','SOL',SOL.lower())]))

    def test_native_asset_ambiguity_and_noncrypto(self):
        for a in (gate(category=['stocks']),gate(delisted=True),gate(trade_disabled=True),
                  gate(tokenized_security_info={'current_multiplier':'1'}),
                  gate(tokenized_security_info={'underlying':'OTHER'}),
                  gate(chains=[dict(name='BASEEVM',addr=ADDR),dict(name='BASEEVM',addr=ADDR)])):
            self.assertFalse(context([a]))
        self.assertFalse(context([gate(),gate()]))
        self.assertFalse(context([gate(),gate('OTHER')]))
        self.assertFalse(gi.candidates({}, {'ZORAUSDT':('ZORA_USDT',10.,'0.1')}, [gate()]))
        self.assertFalse(gi.candidates({'1000ZORAUSDT':[None,'0.01']},
                         {'1000ZORAUSDT':('1000ZORA_USDT',10.,'0.1')},[gate('1000ZORA')]))

    def test_index_exact_fresh_positive_native_link(self):
        self.assertEqual(gi.index_result(index(),'ZORA_USDT',NOW),NOW)
        for kw in (dict(index='OTHER_USDT'),dict(time=NOW-120001),dict(time=NOW+10001)):
            self.assertIsNone(gi.index_result(index(**kw),'ZORA_USDT',NOW))
        row=index()['constituents'][0]
        for kw in (dict(exchange='Binance'),dict(exchange='BinanceAlpha'),dict(exchange='BinanceIndex'),
                   dict(symbols=['ZORAUSDT']),dict(symbols=['ZORA_USDT','OTHER_USDT']),
                   dict(weight='0'),dict(weight='nan'),dict(weight='inf'),dict(price='-1')):
            self.assertIs(gi.index_result(index(constituents=[dict(row,**kw)]),'ZORA_USDT',NOW),False)
        self.assertIs(gi.index_result(index(constituents=[row,row]),'ZORA_USDT',NOW),False)

    def test_cache_expiry_canonical_tamper_and_live_chain(self):
        self.assertTrue(gi.save(self.archive,proof()))
        saved=gi.load(self.archive,SHA,NOW)
        self.assertEqual(set(gi.current(context(),saved,NOW)),{'ZORAUSDT'})
        self.assertFalse(gi.current(context(),saved,NOW+gi.TTL))
        self.assertFalse(gi.load(self.archive,'b'*64,NOW)['rows'])
        self.assertFalse(gi.current(context([gate(addr='0x'+'f'*40)]),saved,NOW))
        bad=context();bad['ZORAUSDT']['mult']=100.
        self.assertFalse(gi.current(bad,saved,NOW))
        c=context();c['ZORAUSDT']['gateName']='Other'
        self.assertFalse(gi.current(c,saved,NOW))
        with self.archive.db() as db:
            db.execute("UPDATE market_observations SET payload='{}' WHERE kind=?",(gi.KIND,))
        self.assertFalse(gi.load(self.archive,SHA,NOW)['rows'])

    def refresh(self,alpha_payload,index_side,stamp=NOW,context_override=None,wait=None,throttle=None):
        async def noop():pass
        with patch('scanner.gate_identity.listings.fetch',side_effect=alpha_payload) as fetch, \
             patch('scanner.gate_identity.asyncio.sleep',return_value=None) as sleep:
            req=unittest.mock.Mock(side_effect=index_side)
            result=asyncio.run(gi.refresh(self.archive,SHA,context_override or context(),req,
                            wait or noop,throttle or (lambda e:None),now=lambda:stamp))
        return result,fetch,req,sleep

    def test_refresh_failure_does_not_extend_and_rate_limits_stop(self):
        payload=({'success':True,'code':'000000','data':[alpha()]},SHA)
        changed,fetch,req,sleep=self.refresh([payload],[index()])
        self.assertTrue(changed);self.assertEqual(req.call_count,1)
        self.assertEqual(req.call_args.args,(gi.GATE_ROOT,'/index_constituents/ZORA_USDT'))
        sleep.assert_awaited_once_with(gi.PACE)
        old=gi.load(self.archive,SHA,NOW)['rows']['ZORAUSDT']
        # Cache not due: no network access.
        changed,fetch,req,_=self.refresh([payload],[index()],NOW+1)
        self.assertFalse(changed);fetch.assert_not_called();req.assert_not_called()
        error=HTTPError('url',429,'limit',{},None)
        throttle=unittest.mock.Mock()
        changed,fetch,req,_=self.refresh([payload],[error],NOW+gi.REFRESH,throttle=throttle)
        self.assertFalse(changed);throttle.assert_called_once_with(error);self.assertEqual(req.call_count,1)
        self.assertEqual(gi.load(self.archive,SHA,NOW+gi.REFRESH)['rows']['ZORAUSDT'],old)
        # Valid catalog detects migration, removes previous proof, no index calls.
        changed,fetch,req,_=self.refresh([({'success':True,'code':'000000','data':[alpha(),alpha(offline=True,addr='0x'+'f'*40)]},SHA)],[],NOW+gi.TTL)
        req.assert_not_called()
        self.assertFalse(gi.load(self.archive,SHA,NOW+gi.TTL)['rows'])
        with self.archive.read_db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM market_observations WHERE kind=?",(gi.KIND,)).fetchone()[0],1)

    def test_refresh_conflicting_index_revokes_before_expiry(self):
        gi.save(self.archive,proof())
        payload=({'success':True,'code':'000000','data':[alpha()]},SHA)
        stamp=NOW+gi.REFRESH
        self.refresh([payload],[index(time=stamp,constituents=[])],stamp)
        self.assertFalse(gi.load(self.archive,SHA,stamp)['rows'])

    def test_background_waits_for_native_live_data_and_wakes_metadata_only_on_change(self):
        f=Feed('Gate','futures',{'BTCUSDT':('BTC_USDT',10.)},self.archive)
        f.public.identity_context=(SHA,context())
        async def scenario(ready):
            f.identity_event=asyncio.Event()
            if ready:f.last_quote=f.last_bar=NOW
            with patch.object(f,'metadata_current',return_value=True), \
                 patch('scanner.venue_feed.ms',return_value=NOW), \
                 patch('scanner.venue_feed.gate_identity.refresh',new_callable=unittest.mock.AsyncMock,return_value=True) as refresh, \
                 patch('scanner.venue_feed.asyncio.sleep',side_effect=asyncio.CancelledError):
                with self.assertRaises(asyncio.CancelledError):
                    await f.gate_identity_loop()
            self.assertEqual(refresh.await_count,int(ready))
            self.assertEqual(f.identity_event.is_set(),ready)
        asyncio.run(scenario(False))
        asyncio.run(scenario(True))

    def test_public_universe_cold_and_enriched_no_hot_path_requests(self):
        listing=dict(schema=1,source=listings.URL['futures'],assets=listings.ASSETS,market='futures',
                     checked=NOW,expires=NOW+listings.TTL,sourceSha256='a'*64,assetSha256='b'*64,
                     rows={'BTCUSDT':['Bitcoin','0.1'],'ZORAUSDT':[None,'0.01']})
        sha=listings.fingerprint(listing)
        assets=[gate(),gate('BTC',name='Bitcoin'),gate('USDT',name='Tether')]
        # BTC and USDT need independent addresses only for the synthetic fixture.
        assets[1]['chains'][0]['addr']='0x'+'b'*40
        assets[2]['chains'][0]['addr']='0x'+'c'*40
        contracts=[product('BTC'),product('ZORA')]
        public=Public('Gate','futures');public.archive=self.archive
        with patch('scanner.venues.listings.cached',return_value=listing), \
             patch('scanner.venues.listings.remember'),patch('scanner.venues.listings.valid',return_value=True), \
             patch('scanner.venues.gate_currencies',return_value=assets), \
             patch('scanner.venues.request',return_value=contracts) as req, \
             patch('scanner.gate_identity.ms',return_value=NOW),patch('scanner.gate_identity.listings.fetch') as alpha_fetch:
            self.assertEqual(set(public.universe()),{'BTCUSDT'})
            p=proof();p['canonical']=sha
            self.assertTrue(gi.save(self.archive,p))
            self.assertEqual(set(public.universe()),{'BTCUSDT','ZORAUSDT'})
            self.assertEqual(public.coverage['identityMatched'],1)
            self.assertEqual(req.call_count,2)
            self.assertTrue(all(c.args[1]=='/contracts' for c in req.call_args_list))
            alpha_fetch.assert_not_called()
            self.assertEqual(public.identity_expiry['ZORAUSDT'],NOW+gi.TTL)
        f=Feed('Gate','futures',{'BTCUSDT':('BTC_USDT',10.),'ZORAUSDT':('ZORA_USDT',10.)},None)
        f.identity_expiry=public.identity_expiry
        with patch.object(f,'metadata_current',return_value=True):
            self.assertEqual(f.wait_reason('ZORAUSDT',NOW+gi.TTL),'Identitas aset kedaluwarsa')
            self.assertNotEqual(f.wait_reason('BTCUSDT',NOW+gi.TTL),'Identitas aset kedaluwarsa')
