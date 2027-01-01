"""Public, venue-local USDT instruments. No private endpoints or cross-market bars."""
import json
import math
import os
import time
from urllib.parse import urlencode
from urllib.request import build_opener, ProxyHandler

from candle_recovery import valid_kline
from market_archive import signal_symbols
from spot_flow import swing_symbols
from stream_engine import TF

ORDER = ('Binance', 'OKX', 'Gate')
EXCLUDED = {'XAU','XAG','XPT','XPD','XAUT','PAXG','GOLD','SILVER','TSLA','AAPL','NVDA','SPY','QQQ','USD','EUR','JPY','GBP','CHF','AUD','NZD','CNY','HKD'}


def order():
    raw = os.getenv('SCANNER_VENUES', ','.join(ORDER))
    result = [s.strip() for s in raw.split(',')]
    if len(set(result)) != len(result) or not set(result) <= set(ORDER):
        raise ValueError('Invalid SCANNER_VENUES')
    return result


def request(base, path, **params):
    url = base + path + ('?' + urlencode(params) if params else '')
    with build_opener(ProxyHandler({})).open(url, timeout=8) as resp:
        data = json.load(resp)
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
    if venue == 'Binance':
        names = swing_symbols(metadata) if spot else signal_symbols(metadata, include_gold=False)
        if spot:
            # Spot exchangeInfo alone also admits tokenized shares. Require independent
            # COIN/Crypto classification of the exact base from Binance's own metadata.
            names &= signal_symbols(classification or {},include_gold=False)
        pairs = {s:(s,None) for s in names}
    elif venue == 'OKX':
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
    elif ws or not spot:
        if ws and raw.get('w') is not True:
            return
        t = int(raw['t'])*1000
        prices = [raw[k] for k in 'ohlc']
        base = raw['a'] if spot else float(raw['v'])*multiplier
        quote = raw['v'] if spot else raw['a' if ws else 'sum']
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


class Public:
    def __init__(self, venue, market):
        self.venue, self.market = venue, market
        self.ticks = {}
        self.spot = market == 'spot'
        self.kind = 'SPOT' if self.spot else 'SWAP'
        self.root = {'Binance':'https://api.binance.com/api/v3' if self.spot else 'https://fapi.binance.com/fapi/v1',
                     'OKX':'https://www.okx.com/api/v5',
                     'Gate':'https://api.gateio.ws/api/v4/'+('spot' if self.spot else 'futures/usdt')}[venue]

    def universe(self):
        if self.venue == 'Binance':
            data = request(self.root,'/exchangeInfo')
        elif self.venue == 'OKX':
            data = request(self.root,'/public/instruments',instType=self.kind)
        else:
            data = request(self.root,'/currency_pairs' if self.spot else '/contracts')
        classification=None
        if self.spot and self.venue=='Gate':
            classification=request(self.root,'/currencies')
        elif self.spot and self.venue=='Binance':
            classification=request(Public('Binance','futures').root,'/exchangeInfo')
        pairs=instruments(self.venue,self.market,data,classification)
        ticks={}
        for x in data['symbols'] if self.venue=='Binance' else data:
            if self.venue=='Binance':
                name=x['symbol']
                tick=next((f.get('tickSize') for f in x.get('filters',[]) if f.get('filterType')=='PRICE_FILTER'),None)
            elif self.venue=='OKX':
                name,tick=x['instId'],x.get('tickSz')
            elif self.spot:
                name=x['id']
                tick='1e-'+str(x['precision']) if x.get('precision') is not None else None
            else:
                name,tick=x['name'],x.get('order_price_round')
            try:
                if tick and 0<float(tick)<math.inf:ticks[name]=str(tick)
            except (TypeError,ValueError):
                continue  # Never infer a tick from price history.
        self.ticks={name:ticks.get(name) for name,_ in pairs.values()}
        return pairs

    def history(self, name, tf, n):
        if self.venue == 'Binance':
            return request(self.root,'/klines',symbol=name,interval=tf,limit=n+2)
        if self.venue == 'OKX':
            return request(self.root,'/market/candles',instId=name,bar=tf.replace('h','H'),limit=n+2)
        key = 'currency_pair' if self.spot else 'contract'
        return request(self.root,'/candlesticks',interval=tf,limit=n+2,**{key:name})

    def sockets(self, names, frames):
        if self.venue == 'Binance':
            base = 'wss://stream.binance.com:443' if self.spot else 'wss://fstream.binance.com/market'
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
                topics = [('tickers',part)]+[('candlesticks',[t,s]) for s in part for t in frames]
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
