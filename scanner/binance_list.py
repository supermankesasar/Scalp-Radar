"""Official, separate Binance listings. No prices or candles in this snapshot."""
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import time
from urllib.request import build_opener, ProxyHandler

from market_archive import signal_symbols
from spot_flow import swing_symbols

SPOT_MARKET_ROOT='https://data-api.binance.vision/api/v3'
LEGACY_SPOT_URL='https://api.binance.com/api/v3/exchangeInfo'
URL={'futures':'https://fapi.binance.com/fapi/v1/exchangeInfo',
     'spot':SPOT_MARKET_ROOT+'/exchangeInfo'}
ASSETS='https://www.binance.com/bapi/asset/v2/public/asset/asset/get-all-asset'
MANIFEST=Path('/etc/scalp-radar/binance-universe.json')
TTL=24*3600*1000
EXCLUDED={'XAU','XAG','XPT','XPD','XAUT','PAXG','GOLD','SILVER','TSLA','AAPL','NVDA','SPY','QQQ',
          'USD','EUR','JPY','GBP','CHF','AUD','NZD','CNY','HKD'}
# Reject unknown categories until checked, including new tokenized security classes.
TAGS=set('Payments mining-zone Layer1_Layer2 pos BSC stablecoin RWA AI defi storage-zone Monitoring '
         'Infrastructure Launchpad NFT Gaming Meme fan_token Solana innovation-zone Launchpool Seed '
         'Megadrop HODLer newListing bnbchain'.split())
UNTAGGED={'STEEM':'Steem','ONG':'Ontology Gas','TFUEL':'Theta Fuel','VTHO':'VeThor Token','REQ':'Request Network',
          'XEC':'eCash','POWR':'Powerledger','NEXO':'Nexo','GAS':'NeoGas','WBTC':'Wrapped Bitcoin'}


class ListUnavailable(ValueError):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(data):
    return digest(json.dumps(data,sort_keys=True,separators=(',',':'),allow_nan=False).encode())


def symbols(market,info,assets):
    spot=market=='spot'
    active=swing_symbols(info) if spot else signal_symbols(info,include_gold=False)
    counts=Counter(x['assetCode'] for x in assets)
    names={}
    for x in assets:
        base=x['assetCode']
        if not isinstance(x.get('tags'),list):continue
        tags=set(x['tags'])-{''}
        name=x.get('assetName')
        if (counts[base]==1 and name and x.get('trading') is True and x.get('isLegalMoney') is False
                and x.get('etf') is False and x.get('test')==0 and x.get('delisted') is False
                and x.get('preDelist') is False and x.get('isLedgerOnly') is False
                and (tags and tags<=TAGS or not tags and UNTAGGED.get(base)==name)):
            names[base]=name
    if names.get('USDT')!='TetherUS':raise ListUnavailable('Invalid USDT identity')
    rows={}
    counts=Counter(x['symbol'] for x in info['symbols'])
    for x in info['symbols']:
        s=x['symbol']
        b=x['baseAsset']
        if (s not in active or counts[s]!=1 or s!=b+'USDT' or not b.isalnum() or b in EXCLUDED
                or b.endswith(('3L','3S','5L','5S')) or (spot and b not in names)
                or (not spot and x.get('pair')!=s)):continue
        tick=next((v['tickSize'] for v in x['filters'] if v['filterType']=='PRICE_FILTER'),None)
        if not tick or not 0<float(tick)<math.inf:continue
        rows[s]=[names.get(b),tick]
    if not rows:raise ListUnavailable('No verified Binance instruments')
    return {s:rows[s] for s in sorted(rows,key=lambda s:(s not in ('BTCUSDT','ETHUSDT'),s))}


def fetch(url):
    with build_opener(ProxyHandler({})).open(url,timeout=10) as response:
        raw=response.read(32*1024*1024)
    return json.loads(raw),digest(raw)


def official(market):
    checked=int(time.time()*1000)
    info,source_hash=fetch(URL[market])
    assets,asset_hash=fetch(ASSETS)
    if assets.get('success') is not True or assets.get('code')!='000000':
        raise ListUnavailable('Asset classifications unavailable')
    rows=symbols(market,info,assets['data'])
    return dict(schema=1,source=URL[market],assets=ASSETS,market=market,checked=checked,expires=checked+TTL,
                sourceSha256=source_hash,assetSha256=asset_hash,rows=rows)


def valid(data,market,now,*,allow_stale=False):
    """Only integrity-checked fallback lists can outlive the freshness window."""
    try:
        return (data['schema']==1 and (data['source']==URL[market] or (market=='spot' and data['source']==LEGACY_SPOT_URL)) and data['market']==market
                and data['assets']==ASSETS and 0<data['checked']<=now
                and data['expires']==data['checked']+TTL and (allow_stale or now<data['expires'])
                and all(len(bytes.fromhex(data[k]))==32 for k in ('sourceSha256','assetSha256'))
                and bool(data['rows']) and all(s.endswith('USDT') and s[:-4].isalnum() and s[:-4] not in EXCLUDED
                and ((isinstance(name,str) and name.strip()) or (name is None and market=='futures'))
                and 0<float(tick)<math.inf
                for s,(name,tick) in data['rows'].items()))
    except (KeyError,AttributeError,ValueError,TypeError,OverflowError):
        return False


def cached(archive,market):
    """Only direct Binance downloads or independently pinned operator snapshots."""
    now=int(time.time()*1000)
    choices=[]
    if archive:
        with archive.read_db() as db:
            row=db.execute("SELECT source_ts,CASE WHEN length(payload)<1048576 THEN payload END "
                           "FROM market_observations WHERE kind=? AND symbol='USDT'",('binance-list:v1:'+market,)).fetchone()
        if row:
            try:
                sha,data=json.loads(row[1])
                if (not valid(data,market,now,allow_stale=True) or data['checked']!=row[0]
                        or fingerprint(data)!=sha):raise ValueError()
                choices.append(data)
            except (TypeError,ValueError) as exc:
                # An older manifest must not resurrect a pair removed by a newer snapshot.
                raise ListUnavailable('Invalid Binance cache') from exc
    if MANIFEST.is_file():
        try:
            if MANIFEST.stat().st_size>1048576:raise ValueError()
            raw=MANIFEST.read_bytes()
            if digest(raw)!=MANIFEST.with_suffix('.sha256').read_text().strip():raise ValueError()
            data=json.loads(raw)[market]
            if not valid(data,market,now,allow_stale=True):raise ValueError()
            choices.append(data)
        except (OSError,ValueError,KeyError,TypeError) as exc:
            raise ListUnavailable('Invalid Binance manifest') from exc
    if not choices:raise ListUnavailable('No verified Binance list')
    return max(choices,key=lambda d:d['checked'])


def remember(archive,data):
    if not archive:return
    market=data['market']
    stamp=data['checked']
    kind='binance-list:v1:'+market
    payload=json.dumps([fingerprint(data),data],separators=(',',':'))
    with archive.db() as db:
        current=db.execute("SELECT source_ts FROM market_observations WHERE kind=? AND symbol='USDT'",(kind,)).fetchone()
        if current and current[0]>=stamp:return
        if current:
            db.execute("UPDATE market_observations SET source_ts=?,received_at=?,payload=? WHERE kind=? AND symbol='USDT'",
                       (stamp,stamp,payload,kind))
        else:
            db.execute('INSERT INTO market_observations VALUES(?,?,?,?,?)',(kind,'USDT',stamp,stamp,payload))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='One-time Binance metadata export on an eligible host')
    parser.add_argument('output',type=Path)
    path=parser.parse_args().output
    data={market:official(market) for market in URL}
    raw=json.dumps(data,separators=(',',':')).encode()
    if path.suffix!='.json' or path.with_suffix('.sha256').exists():parser.error('Use a new .json path')
    with path.open('xb') as f:f.write(raw)
    with path.with_suffix('.sha256').open('x') as f:f.write(digest(raw)+'\n')
    print(path,digest(raw),{k:(len(v['rows']),v['checked'],v['expires']) for k,v in data.items()})
