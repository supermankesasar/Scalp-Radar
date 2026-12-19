"""Frozen observation study, independent of R08 selection. No live DB writes."""
import argparse
import time
from urllib.parse import urlencode
from urllib.request import urlopen
import hashlib
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from move_path import MINUTE, HORIZONS, STATES, MoveWatch, prices, classify, path5
from stream_engine import StreamEngine

START=1797555600000  # 18 Dec 2026 08:00 WIB
END=1797564899999  # through 10:34:59.999 WIB including a post-10:05 half hour
FRESH=1797563100000  # start after the last earlier R08 follow-up
# Select once, five minutes before the study begins. No outcome-based exclusions.
def select(database):
    latest={}
    with closing(sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        for symbol,observed,raw in db.execute("""
            SELECT symbol,recorded_at,payload FROM research_snapshots
            WHERE recorded_at BETWEEN ? AND ? ORDER BY recorded_at,candle_time
            """,(START-28*MINUTE,START-5*MINUTE-1)):
            p=json.loads(raw)
            if p['computedAt']>observed or p['lastClosed5m']>=observed:
                continue
            cohort=classify(symbol,p.get('contractType'),p.get('underlyingType'))
            if cohort in ('CRYPTO','GOLD') and (p.get('atr5mPct') or 0)>0:
                latest[symbol]=(cohort,p['atr5mPct'])
    coins=[s for s in latest if latest[s][0]=='CRYPTO']
    high=sorted(coins,key=lambda s:(-latest[s][1],s))[:30]
    pool=set(coins)-set(high)
    comparison=sorted(pool,key=lambda s:hashlib.sha256(('sr-18-dec-'+s).encode()).digest())[:30]
    return {'highAtr':high,'comparison':comparison,'gold':sorted(s for s in latest if latest[s][0]=='GOLD')}

# Each five minutes from START, observe rolling 15/30/60 minute native 1m paths
# for both directions. Include a separate post-10:05 subset. Never stitch gaps.
# A touch uses the extreme, a held move requires two consecutive closes >=5%
# in that direction. Endpoint cost sensitivity subtracts 0.20 percentage points.
# Overlapping windows are descriptive. No extrapolation to R08 trades.

def load_panel(root):
    groups=json.loads((root/'panel.json').read_text(encoding='utf8'))
    syms=[s for key in ('highAtr','comparison','gold') for s in groups[key]]
    if len(set(syms))!=len(syms):
        raise ValueError('overlapping groups')
    extra={}
    for p in sorted(root.glob('extra*.json')):
        extra.update(json.loads(p.read_text()))
    data={}
    for i,symbol in enumerate(syms):
        native=json.loads((root/f's{i}.json').read_text())
        native.extend(extra.get(str(i),[]))
        if prices(native,END,(END+1-START)//MINUTE) is None:
            raise ValueError('incomplete panel '+symbol)
        data[symbol]=native
    return groups,data


def fetch(root,groups):
    root.mkdir(exist_ok=False,parents=True)
    (root/'panel.json').write_text(json.dumps(groups),encoding='utf8')
    syms=[s for key in ('highAtr','comparison','gold') for s in groups[key]]
    for i,s in enumerate(syms):
        query=urlencode(dict(symbol=s,interval='1m',startTime=START,endTime=END,
                              limit=(END+1-START)//MINUTE))
        with urlopen('https://fapi.binance.com/fapi/v1/klines?'+query,timeout=20) as response:
            raw=json.load(response)
        (root/f's{i}.json').write_text(json.dumps(raw),encoding='utf8')
        time.sleep(.8)


def summarize(samples):
    touched=[(s,side,p) for s,side,p in samples if p]
    by_symbol=Counter(s for s,_,_ in touched)
    delayed=[p['delayedNetPct'] for _,_,p in touched if p['delayedNetPct'] is not None]
    counts=Counter(p['state'] for _,_,p in touched)
    return dict(symbolWindows=len(samples)//2,sideWindows=len(samples),touched=len(touched),
                distinctSymbols=len(by_symbol),largestSymbolTouches=max(by_symbol.values(),default=0),
                up=sum(side=='UP' for _,side,_ in touched),
                states={k:counts[k] for k in STATES},delayedObserved=len(delayed),
                delayedPositive=sum(v>0 for v in delayed),
                delayedNetMeanPct=round(sum(delayed)/len(delayed),6) if delayed else None)


def replay(groups,data):
    engine=StreamEngine()
    engine.set_symbols(data)
    watch=MoveWatch()
    watch.set_market({s:dict(contractType='TRADIFI_PERPETUAL' if s=='XAUUSDT' else 'PERPETUAL',
                             underlyingType='COMMODITY' if s=='XAUUSDT' else 'COIN') for s in data})
    cohort={s:k for k,syms in groups.items() for s in syms}
    samples=defaultdict(list)
    reports=0
    for i in range(0,(END+1-START)//MINUTE,5):
        cutoff=START+(i+5)*MINUTE-1
        # Real prices, simulated availability in time for the 15 second grace.
        for s,bars in data.items():
            engine.seed(s,'1m',bars[i:i+5],cutoff+1000,source='rest')
        for h in HORIZONS:
            if i+5<h:
                continue
            d=watch.snapshot(engine,h,cutoff+16000)
            if d['ready']!=len(data) or d['cutoffMs']!=cutoff:
                raise ValueError('unexpected coverage')
            seen={(x['symbol'],x['side']):x for x in d['moves']}
            reports+=1
            for s,rows in data.items():
                section=rows[i+5-h:i+5]
                path=prices(section,cutoff,h)
                for side in ('UP','DOWN'):
                    result=path5(path,side)
                    actual=seen.pop((s,side),None)
                    if (actual is None)!=(result is None) or (result and any(actual[k]!=v for k,v in result.items())):
                        raise ValueError('monitor mismatch')
                    sample=(s,side,result)
                    samples[h,'all'].append(sample)
                    samples[h,cohort[s]].append(sample)
                    if section[0][0]>=FRESH:
                        samples[h,'post1005'].append(sample)
            if seen:
                raise ValueError('extraneous move')
    return dict(startMs=START,endMs=END,postStartMs=FRESH,symbols=groups,
                nativeRows=sum(map(len,data.values())),reports=reports,
                rowsSha256=hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).hexdigest(),
                cells=[dict(minutes=h,group=group,**summarize(rows)) for (h,group),rows in sorted(samples.items())],
                note='Rolling five-minute checkpoints on fixed native 1m data. Simulated arrival. '
                     'Count up/down separately. Overlapping observations, no R08 alerts or independent trades. '
                     'After two 5% closes, wait 60s, use next open to horizon close, subtract 0.20 pp. '
                     'Post1005 is a subset. No complete 60m window after 10:05.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--refetch',type=Path,help='Result JSON containing the frozen groups to download')
    parser.add_argument('--select-from',type=Path,help='Reconstruct the original panel from query-only SQLite')
    args=parser.parse_args()
    if args.refetch:
        fetch(args.folder,json.loads(args.refetch.read_text(encoding='utf8'))['symbols'])
    groups,data=load_panel(args.folder)
    if args.select_from and groups!=select(args.select_from):
        raise ValueError('panel differs from original selection')
    print(json.dumps(replay(groups,data),indent=2))
