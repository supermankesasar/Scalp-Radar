"""Public market-data-only Spot routes; Futures maintains its independent API."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from scanner import binance_list as listings
from scanner.venues import Public, candle

NOW=1798910200000
SPOT_ROOT='https://data-api.binance.vision/api/v3'
SPOT_URL=SPOT_ROOT+'/exchangeInfo'
LEGACY='https://api.binance.com/api/v3/exchangeInfo'
FUTURES='https://fapi.binance.com/fapi/v1/exchangeInfo'
SPOT=dict(symbol='GNOUSDT',baseAsset='GNO',quoteAsset='USDT',
          status='TRADING',isSpotTradingAllowed=True,
          filters=[dict(filterType='PRICE_FILTER',tickSize='0.01')])
ASSET=dict(assetCode='GNO',assetName='Gnosis',trading=True,isLegalMoney=False,etf=False,
           test=0,delisted=False,preDelist=False,isLedgerOnly=False,tags=['defi'])
ASSETS={'success':True,'code':'000000','data':[ASSET,dict(ASSET,assetCode='USDT',assetName='TetherUS'),
         dict(ASSET,assetCode='TSLAB',assetName='Tesla',tags=['bStocks'])]}

def snapshot(market,source,checked=NOW):
    return dict(schema=1,source=source,assets=listings.ASSETS,market=market,checked=checked,
                expires=checked+listings.TTL,sourceSha256='a'*64,assetSha256='b'*64,
                rows={'GNOUSDT':['Gnosis','0.01']})

class PublicBinanceSpot(unittest.TestCase):
    def test_official_source_provenance_and_classification(self):
        data={'symbols':[SPOT,dict(SPOT,symbol='TSLABUSDT',baseAsset='TSLAB'),
                         dict(SPOT,symbol='XAUTUSDT',baseAsset='XAUT')]}
        with patch('scanner.binance_list.fetch',side_effect=[(data,'a'*64),(ASSETS,'b'*64)]) as fetch, \
             patch('scanner.binance_list.time.time',return_value=NOW/1000):
            actual=listings.official('spot')
        self.assertEqual(actual,snapshot('spot',SPOT_URL))
        self.assertEqual([c.args[0] for c in fetch.call_args_list],[SPOT_URL,listings.ASSETS])
        # No weakened asset classification or unproven primary universe on failure.
        with patch('scanner.binance_list.fetch',side_effect=[(data,'a'*64),({'success':False},'b'*64)]):
            with self.assertRaises(listings.ListUnavailable):
                listings.official('spot')

    def test_exact_market_origin_and_legacy_cache(self):
        for src in (SPOT_URL,LEGACY):
            self.assertTrue(listings.valid(snapshot('spot',src),'spot',NOW))
            self.assertTrue(listings.valid(snapshot('spot',src),'spot',NOW+listings.TTL,allow_stale=True))
            self.assertFalse(listings.valid(snapshot('spot',src),'spot',NOW+listings.TTL))
        self.assertTrue(listings.valid(snapshot('futures',FUTURES),'futures',NOW))
        for src in (FUTURES,SPOT_URL+'?symbol=GNOUSDT',SPOT_URL.replace('https:','http:'),
                    'https://data-api.binance.vision.evil.invalid/api/v3/exchangeInfo'):
            self.assertFalse(listings.valid(snapshot('spot',src),'spot',NOW))
        for src in (SPOT_URL,LEGACY):
            self.assertFalse(listings.valid(snapshot('futures',src),'futures',NOW))

    def test_hash_pinned_legacy_and_new_fallback_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'binance-universe.json'
            with patch('scanner.binance_list.MANIFEST',path), \
                 patch('scanner.binance_list.time.time',return_value=(NOW+listings.TTL*2)/1000):
                for source in (LEGACY,SPOT_URL):
                    saved=snapshot('spot',source)
                    data=json.dumps({'spot':saved}).encode()
                    path.write_bytes(data)
                    path.with_suffix('.sha256').write_text(listings.digest(data))
                    self.assertEqual(listings.cached(None,'spot'),saved)
                path.write_bytes(data+b' ')
                with self.assertRaises(listings.ListUnavailable):
                    listings.cached(None,'spot')

    def test_market_specific_routes_and_socket_cap(self):
        spot=Public('Binance','spot');future=Public('Binance','futures')
        self.assertEqual(spot.root,SPOT_ROOT)
        self.assertEqual(future.root,'https://fapi.binance.com/fapi/v1')
        with patch('scanner.venues.request',return_value=[]) as call:
            spot.history('GNOUSDT','1m',10)
            call.assert_called_once_with(SPOT_ROOT,'/klines',symbol='GNOUSDT',interval='1m',limit=12)
            call.reset_mock()
            future.history('GNOUSDT','1m',10)
            call.assert_called_once_with(future.root,'/klines',symbol='GNOUSDT',interval='1m',limit=12)
        with self.assertRaises(ValueError):
            spot.history_range('GNOUSDT',0,60000)
        names=[f'ASSET{i}USDT' for i in range(407)]
        for public,base in ((spot,'wss://data-stream.binance.vision:443'),
                            (future,'wss://fstream.binance.com/market')):
            seen=[]
            for url,requests in public.sockets(names,{'1m':1,'5m':1,'15m':1}):
                self.assertTrue(url.startswith(base+'/stream?streams='))
                self.assertEqual(requests,[])
                topics=url.split('=',1)[1].split('/')
                self.assertLessEqual(len(topics),128)
                self.assertFalse(any('listenkey' in t or 'userdata' in t for t in topics))
                seen.extend(t.split('@')[0].upper() for t in topics if t.endswith('@ticker'))
            self.assertEqual(seen,names)

    def test_futures_451_is_not_retried_on_spot_domain(self):
        with patch('scanner.binance_list.fetch',side_effect=HTTPError(FUTURES,451,'Restricted',{},None)) as fetch:
            with self.assertRaises(HTTPError):
                listings.official('futures')
            fetch.assert_called_once_with(FUTURES)

    def test_binance_spot_partial_candle_never_accepted_as_closed(self):
        t=1798910100000
        raw=dict(t=t,o='10',h='12',l='9',c='11',v='4',T=t+59999,q='42',n=10,V='2',Q='21',
                 x=False,i='1m',s='GNOUSDT')
        self.assertIsNone(candle('Binance','spot','1m',raw,t+60005,ws=True))
        self.assertIsNone(candle('Binance','spot','1m',dict(raw,x=True),t+59999,ws=True))
        self.assertIsNotNone(candle('Binance','spot','1m',dict(raw,x=True),t+60005,ws=True))
