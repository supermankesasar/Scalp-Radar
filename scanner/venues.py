"""Public, venue-local USDT instruments. No private endpoints or cross-market bars."""
from collections import Counter
import gzip
import logging
import threading
import json
import math
import os
import time
from urllib.parse import urlencode
from urllib.request import build_opener, ProxyHandler, Request

from candle_recovery import valid_kline
from scanner import binance_list as listings
from scanner import gate_identity
from scanner.binance_list import EXCLUDED
from stream_engine import TF

ORDER = ('Binance', 'OKX', 'Gate')
# Public OKX instruments have no full asset names. Only accept reviewed bindings.
# See https://www.okx.com/price/<name>-<code> and the review in docs/VPS.md.
OKX_NAMES={'BTC':'Bitcoin','ETH':'Ethereum','SOL':'Solana','ADA':'Cardano','DOGE':'Dogecoin',
           'LTC':'Litecoin','LINK':'Chainlink','DOT':'Polkadot','AVAX':'Avalanche','BCH':'Bitcoin Cash','TRX':'Tron'}


def order():
    raw = os.getenv('SCANNER_VENUES', ','.join(ORDER))
    result = [s.strip() for s in raw.split(',')]
    if len(set(result)) != len(result) or not set(result) <= set(ORDER):
        raise ValueError('Invalid SCANNER_VENUES')
    return result


log=logging.getLogger(__name__)
_currency_lock=threading.Lock()
_currency_snapshot=None


def gate_currencies():
    """One concurrent metadata fetch for both markets. Never cache a failure."""
    global _currency_snapshot
    with _currency_lock:
        if _currency_snapshot:
            source,at,items=_currency_snapshot
            if source is request and 0<=time.monotonic()-at<5:return items
        items=request(Public('Gate','spot').root,'/currencies')
        _currency_snapshot=(request,time.monotonic(),items)
        return items


def request(base, path, **params):
    url = base + path + ('?' + urlencode(params) if params else '')
    start=time.monotonic()
    with build_opener(ProxyHandler({})).open(Request(url,headers={'Accept-Encoding':'gzip'}),timeout=8) as resp:
        raw=resp.read()
        compressed=resp.headers.get('Content-Encoding','').lower()=='gzip'
        data=json.loads(gzip.decompress(raw) if compressed else raw)
        if path not in ('/klines','/market/candles','/candlesticks'):
            log.info('METADATA %s bytes=%d gzip=%s ms=%d',path,len(raw),compressed,1000*(time.monotonic()-start))
    if isinstance(data, dict) and 'code' in data:
        if str(data['code']) != '0':
            raise ValueError('Exchange rejected request')
        return data['data']
    return data


def instruments(venue, market, metadata, classification=None):
    """Return only native, active USDT products with a reviewed asset classification."""
    spot = market == 'spot'
    pairs = {}
    now = time.time()
    if venue == 'OKX':
        for x in metadata:
            name = x['instId']
            base = name.split('-')[0]
            if (x['state']!='live' or x.get('ruleType')!='normal' or x.get('instCategory')!='1'
                    or x.get('stk') or (x.get('expTime') and int(x['expTime']) <= now*1000)):
                continue
            if spot:
                if x['instType']!='SPOT' or x['quoteCcy']!='USDT' or x['baseCcy']!=base or name!=base+'-USDT':
                    continue
            elif (x['instType']!='SWAP' or x['settleCcy']!='USDT' or x['ctType']!='linear'
                  or name!=base+'-USDT-SWAP'):
                continue
            pairs[base+'USDT']=(name,None)
    elif venue=='Gate':
        assets={x['currency']:x for x in classification or []}
        for x in metadata:
            name=x['id' if spot else 'name']
            if not name.endswith('_USDT'):
                continue
            base=name[:-5]
            if spot:
                a=assets.get(base,{})
                if (x['trade_status']!='tradable' or x['quote']!='USDT' or x['base']!=base
                        or x.get('type')!='normal' or a.get('category')!=[] or a.get('trade_disabled') is not False
                        or a.get('delisted') is not False or not a.get('chains') or a.get('chain')=='ITSNOTACHAIN'
                        or (a.get('tokenized_security_info') or {}).get('current_multiplier')
                        or max(int(x.get(k) or 0) for k in ('buy_start','sell_start'))>now):
                    continue
                multiplier=None
            else:
                if (x['type']!='direct' or x.get('in_delisting') is not False or x.get('status')!='trading'
                        or x.get('is_pre_market') is not False or x.get('contract_type')!=''
                        or int(x.get('launch_time') or 0)>now):
                    continue
                multiplier=float(x['quanto_multiplier'])
                if not math.isfinite(multiplier) or multiplier<=0:
                    continue
            pairs[base+'USDT']=(name,multiplier)
    return {s:pairs[s] for s in sorted(pairs,key=lambda s:(s not in ('BTCUSDT','ETHUSDT'),s))
            if s.endswith('USDT') and s[:-4].isalnum() and s[:-4] not in EXCLUDED
            and not s[:-4].endswith(('3L','3S','5L','5S'))}


def valid_native(row, step):
    try:
        o,h,l,c,v,q = (float(row[i]) for i in (1,2,3,4,5,7))
        return (row[0] % step == 0 and row[6] == row[0]+step-1 and
                0 < l <= min(o,c) <= max(o,c) <= h and v >= 0 and q >= 0 and
                all(math.isfinite(x) for x in (o,h,l,c,v,q)) and
                ((v == q == 0) or (v > 0 and l*.99999 <= q/v <= h*1.00001)))
    except (ArithmeticError, IndexError, ValueError, TypeError):
        return False


def gate_ws_bar(raw,spot,step,multiplier):
    """Validate the native WS payload after finality has been established."""
    try:
        t=int(raw['t'])*1000
        base=raw['a'] if spot else float(raw['v'])*multiplier
        quote=raw['v'] if spot else raw['a']
        row=[t,raw['o'],raw['h'],raw['l'],raw['c'],base,t+step-1,quote,None,None,None,None]
        if valid_native(row,step):return row
    except (KeyError,TypeError,ValueError,ArithmeticError):
        return None


def candle(venue, market, tf, raw, received, multiplier=None, ws=False):
    step = TF[tf]
    spot = market == 'spot'
    if venue == 'Binance':
        if ws:
            if raw['x'] is not True or raw['i'] != tf:
                return
            raw = [raw[k] for k in 't o h l c v T q n V Q'.split()]+[raw.get('B')]
        return raw if valid_kline(raw,step) and raw[6] < received else None
    if venue == 'OKX':
        if raw[8] != '1':
            return
        t = int(raw[0])
        prices = raw[1:5]
        base, quote = raw[5 if spot else 6], raw[7]
    elif ws:
        if raw.get('w') is not True:return
        row=gate_ws_bar(raw,spot,step,multiplier)
        return row if row and row[6]<received else None
    elif not spot:
        t=int(raw['t'])*1000
        prices=[raw[k] for k in 'ohlc']
        base,quote=float(raw['v'])*multiplier,raw['sum']
    else:
        if str(raw[7]).lower() != 'true':
            return
        t = int(raw[0])*1000
        prices = [raw[i] for i in (5,3,4,2)]
        base, quote = raw[6], raw[1]
    # Unknown trade count and taker amounts stay null, including in SQLite.
    row = [t,*prices,base,t+step-1,quote,None,None,None,None]
    if row[6] < received and valid_native(row,step):
        return row


def normalized(name):
    return ''.join(name.split()).casefold() if isinstance(name,str) else ''


def same_asset(base,full,other):
    # A ticker alone, a renamed asset, or a bundle is not an identity proof.
    name=normalized(full)
    return (not base.startswith(('1000','1M','1K')) and len(name)>=3 and name!=normalized(base)
            and name==normalized(other))


def gate_names(assets):
    codes=Counter(x['currency'] for x in assets)
    names=Counter(normalized(x.get('name')) for x in assets)
    verified={}
    for x in assets:
        code=x['currency']
        name=x.get('name')
        if (codes[code]==1 and name and names[normalized(name)]==1 and x.get('category')==[]
                and x.get('trade_disabled') is False and x.get('delisted') is False
                and x.get('chains') and x.get('chain') not in (None,'','ITSNOTACHAIN')
                and not (x.get('tokenized_security_info') or {}).get('current_multiplier')):
            verified[code]=name
    if verified.get('USDT')!='Tether':raise ValueError('Gate USDT identity unavailable')
    return verified


class Public:
    def __init__(self, venue, market):
        self.venue, self.market = venue, market
        self.ticks = {}
        self.archive = None
        self.coverage = {}
        self.identity_context = None
        self.identity_expiry = {}
        self.spot = market == 'spot'
        self.kind = 'SPOT' if self.spot else 'SWAP'
        self.root = {'Binance':listings.SPOT_MARKET_ROOT if self.spot else 'https://fapi.binance.com/fapi/v1',
                     'OKX':'https://www.okx.com/api/v5',
                     'Gate':'https://api.gateio.ws/api/v4/'+('spot' if self.spot else 'futures/usdt')}[venue]

    def universe(self):
        primary=self.venue=='Binance'
        listing=listings.official(self.market) if primary else listings.cached(self.archive,self.market)
        rows=listing['rows']
        pairs={s:(s,None) for s in rows}
        ticks={s:r[1] for s,r in rows.items()}
        native=pairs
        if not primary:
            if self.venue=='Gate':
                data=request(self.root,'/currency_pairs' if self.spot else '/contracts')
                assets=gate_currencies()
                identities=gate_names(assets)
                key='id' if self.spot else 'name'
            else:
                data=request(self.root,'/public/instruments',instType=self.kind)
                assets=None
                identities=OKX_NAMES
                key='instId'
            native=instruments(self.venue,self.market,data,assets)
            counts=Counter(x[key] for x in data)
            names=Counter(normalized(name) for name,_ in rows.values() if name)
            details={x[key]:x for x in data}
            ticks={}
            pairs={}
            rejected={}
            for s,(full,_) in rows.items():
                base=s[:-4]
                if s not in native:continue
                name_match=names[normalized(full)]==1 and same_asset(base,full,identities.get(base))
                if not name_match and (self.venue!='Gate' or self.spot):continue
                name,mult=native[s]
                if counts[name]!=1:continue
                x=details[name]
                try:
                    if self.venue=='OKX':
                        tick=x['tickSz']
                        if not self.spot:
                            if (x.get('ctValCcy')!=base or x.get('uly')!=base+'-USDT'
                                    or float(x['ctMult'])!=1):continue
                            mult=float(x['ctVal'])
                            if not 0<mult<math.inf:continue
                    else:
                        tick='1e-'+str(x['precision']) if self.spot else x['order_price_round']
                    if not 0<float(tick)<math.inf:continue
                except (KeyError,TypeError,ValueError,OverflowError):
                    continue
                if name_match:
                    ticks[name]=str(tick)
                    pairs[s]=(name,mult)
                else:
                    rejected[s]=(name,mult,str(tick))
            if self.venue=='Gate' and not self.spot:
                sha=listings.fingerprint(listing)
                checked=gate_identity.ms()
                context=gate_identity.candidates(rows,rejected,assets)
                snapshot=gate_identity.load(self.archive,sha,checked)
                additions=gate_identity.current(context,snapshot,checked)
                for s in additions:
                    name,mult,tick=rejected[s]
                    pairs[s]=(name,mult)
                    ticks[name]=tick
                self.identity_context=(sha,context)
                self.identity_expiry={s:e['expiry'] for s,e in additions.items()}
        if not listings.valid(listing,self.market,int(time.time()*1000),allow_stale=not primary):
            raise listings.ListUnavailable('Invalid Binance list')
        listings.remember(self.archive,listing)
        self.coverage=dict(source=listing['source'],checkedAt=listing['checked'],expiresAt=listing['expires'],
                           assetSha256=listing['assetSha256'],
                           sha256=listings.fingerprint(listing),sourceSha256=listing['sourceSha256'],
                           canonical=len(rows),matched=len(pairs),missingNative=len(rows.keys()-native.keys()),
                           rejected=len(rows.keys() & native.keys())-len(pairs),venueOnly=len(native.keys()-rows.keys()))
        if self.venue=='Gate' and not self.spot:
            self.coverage.update(identityMatched=len(additions),identityUnresolved=len(context)-len(additions),
                                 identityPending=bool(context and checked>=snapshot['nextAttempt']))
        self.ticks=ticks
        return pairs

    def history(self, name, tf, n):
        if self.venue == 'Binance':
            return request(self.root,'/klines',symbol=name,interval=tf,limit=n+2)
        if self.venue == 'OKX':
            return request(self.root,'/market/candles',instId=name,bar=tf.replace('h','H'),limit=n+2)
        key = 'currency_pair' if self.spot else 'contract'
        return request(self.root,'/candlesticks',interval=tf,limit=n+2,**{key:name})

    def history_range(self,name,start,end):
        """Closed Futures 1m recovery only; timestamp range [start,end), <=120 bars."""
        n=(end-start)//60000
        if self.spot or start%60000 or end%60000 or not 1<=n<=120:
            raise ValueError('Invalid episode recovery range')
        if self.venue=='Binance':
            return request(self.root,'/klines',symbol=name,interval='1m',startTime=start,endTime=end-1,limit=n)
        if self.venue=='OKX':
            return request(self.root,'/market/history-candles',instId=name,bar='1m',after=end,limit=n)
        return request(self.root,'/candlesticks',contract=name,interval='1m',
                       **{'from':start//1000,'to':(end-1)//1000})

    def sockets(self, names, frames):
        if self.venue == 'Binance':
            base = 'wss://data-stream.binance.vision:443' if self.spot else 'wss://fstream.binance.com/market'
            for i in range(0,len(names),32):
                topics = [s.lower()+'@'+k for s in names[i:i+32] for k in ['ticker',*('kline_'+t for t in frames)]]
                yield base+'/stream?streams='+'/'.join(topics), []
        elif self.venue == 'OKX':
            for route, topics in [('public',['tickers']),('business',['candle'+t.replace('h','H') for t in frames])]:
                for i in range(0,len(names),80):
                    args = [dict(channel=k,instId=s) for s in names[i:i+80] for k in topics]
                    yield 'wss://ws.okx.com:8443/ws/v5/'+route, [dict(op='subscribe',args=args)]
        else:
            url = 'wss://api.gateio.ws/ws/v4/' if self.spot else 'wss://fx-ws.gateio.ws/v4/ws/usdt'
            for i in range(0,len(names),40):
                part = names[i:i+40]
                topics = [('tickers',part)]+[('candlesticks',[t,s]) for t in frames for s in part]
                yield url,[dict(time=int(time.time()),channel=self.market+'.'+k,event='subscribe',payload=p) for k,p in topics]

    def messages(self, msg):
        """native name, timeframe (None for last trade quote), payload, exchange publish time."""
        if self.venue == 'Binance':
            d = msg['data']
            if d['e'] == 'kline':
                if d['k']['s'] == d['s']:
                    yield d['s'],d['k']['i'],d['k'],d['E']
            elif d['e'] == '24hrTicker':
                yield d['s'],None,(d['c'],d['P'],d['q']),d['E']
        elif self.venue == 'OKX':
            if msg.get('event') == 'error':
                raise ValueError('Subscription rejected')
            for d in msg.get('data',[]):
                name,channel = msg['arg']['instId'],msg['arg']['channel']
                if channel == 'tickers' and d['instId'] == name and d['instType'] == self.kind:
                    p0 = float(d['open24h'] or 0)
                    change = 100*(float(d['last'])/p0-1) if p0 else None
                    yield name,None,(d['last'],change,d['volCcy24h'] if self.spot else None),int(d['ts'])
                elif channel.startswith('candle'):
                    yield name,channel[6:].lower(),d,None
        else:
            if msg.get('error'):
                raise ValueError('Subscription rejected')
            if msg.get('event') != 'update':
                return
            data = msg['result']
            for d in data if isinstance(data,list) else [data]:
                if msg['channel'] == self.market+'.tickers':
                    name = d['currency_pair' if self.spot else 'contract']
                    yield name,None,(d['last'],d['change_percentage'],d.get('quote_volume' if self.spot else 'volume_24h_quote')),msg['time_ms']
                elif msg['channel'] == self.market+'.candlesticks':
                    tf,name = d['n'].split('_',1)
                    yield name,tf,d,msg['time_ms']
