"""Offline VPS capacity fixture: python -m tools.bench_vps. No network or existing database."""
import hashlib
import json
import math
import statistics
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import psutil
from market_archive import MarketArchive, MARKET_LIMIT
from scanner.screening_history import ScreeningHistory
from scanner.venue_feed import Feed, kind
from scanner.vps import Live, m
from stream_engine import TF, close_at

START = 1800000000000
SIZES = {'futures':186, 'spot':225}


def bar(t, step):
    p=100+(t//step%11)*.02
    return [t-step+1,str(p),str(p+.2),str(p-.2),str(p),10,t,'1001',None,None,None,None]


def seed(feed, db):
    batch=[]
    for tf,n in feed.frames.items():
        step=TF[tf]
        end=close_at(START,step)
        for name in feed.native.values():
            for t in range(end-(n-1)*step,end+1,step):
                saved=dict(route='REST',available=START+1,multiplier=1,bar=bar(t,step),event=None)
                batch.append((kind('Gate',feed.market,tf),name,t,START+1,json.dumps(saved)))
            if len(batch)>=4000:
                db._write_rows(batch)
                batch=[]
    if batch:db._write_rows(batch)


def run(folder, minutes=30):
    proc=psutil.Process()
    if hasattr(proc,'cpu_affinity'):proc.cpu_affinity(proc.cpu_affinity()[:2])
    if hasattr(psutil,'BELOW_NORMAL_PRIORITY_CLASS'):proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    path=folder/'signals.sqlite3'
    path.touch()
    archive=MarketArchive(folder/'market.sqlite3',threading.RLock(),max_bytes=MARKET_LIMIT)
    cfg=m.old.configuration(Path('formulas.json'))
    cfg['paper'].update(main=dict(futures='V2',spot='S1'),experimental=[])
    live=Live(ScreeningHistory(path,threading.RLock()),archive,cfg)
    for market,count in SIZES.items():
        pairs={f'T{i}USDT':(f'T{i}_USDT',1) for i in range(count)}
        feed=Feed('Gate',market,pairs,archive)
        live.attach(market,feed,None)
        seed(feed,archive)
    rows=[]
    calls=Counter()
    hits=Counter()
    original=m.Windows.frame
    def measured(cache,stream,market,s,tf,*args):
        before=cache.hits
        frame=original(cache,stream,market,s,tf,*args)
        calls[market+tf]+=1
        hits[market+tf]+=cache.hits-before
        return frame
    with patch('scanner.venue_feed.ms',return_value=START+6000):
        start=time.perf_counter()
        for feed in live.streams.values():feed.restore()
        print('restore_ms',round((time.perf_counter()-start)*1000),flush=True)
    digest=hashlib.sha256()
    with patch.object(m.Windows,'frame',measured),patch('scanner.venues.request',side_effect=AssertionError('network')):
        for i in range(minutes):
            at=START+i*60000
            for market,feed in live.streams.items():
                for s in feed.native:
                    for tf,step in TF.items():
                        if i and tf in feed.frames and at%step==0:
                            feed.remember(s,tf,bar(at-1,step),dict(route='WS',event=at+1800),at+2000)
                    feed.live[s]=at-1
                    feed.live_receipts[s]=at+2000
                    feed.quotes[s]=(100,at+5900)
                    feed.tickers[s]=dict(quoteReceived=at+5900)
            cpu=time.process_time()
            start=time.perf_counter()
            with patch('time.time',new=lambda:(at+6000)/1000+time.perf_counter()-start):
                live.run_ticks()
                elapsed=round((time.perf_counter()-start)*1000,2)
                used=round((time.process_time()-cpu)*1000,2)
                health=live.health()
            counts={}
            for market,expected in SIZES.items():
                data=live.views[live.main[market]]['rows']
                counts[market]=sum(r.get('score') is not None and not r.get('incomplete') for r in data)
                assert len(data)==expected and not live.errors[market],(market,live.errors)
                for k,snap in sorted(live.views.items()):
                    if live.formulas[k]['market']==market:
                        for r in sorted(snap['rows'],key=lambda r:r['symbol']):
                            digest.update(str((k,r['symbol'],r.get('score'),r.get('points'),r['state'])).encode())
            info=proc.memory_info()
            rows.append(dict(ms=elapsed,cpu_ms=used,rss_mb=round(info.rss/2**20,2),
                peak_mb=round(getattr(info,'peak_wset',info.rss)/2**20,2),
                ready={k:v['readySymbols'] for k,v in health['markets'].items()},scores=counts,
                phase_ms={k:v['ms'] for k,v in live.metrics.items()}))
            if i in (0,1,15,minutes-1):print(i,rows[-1],flush=True)
    for market,f in live.streams.items():
        if hasattr(f,'windows'):print(market,f.windows.stats)
    print('accesses',dict(calls),'hits',dict(hits),'score_state_sha256',digest.hexdigest())
    print('coverage',Counter(str((r['scores'],r['ready'])) for r in rows))
    for field in ('ms','cpu_ms','peak_mb'):
        v=sorted(r[field] for r in rows)
        print(field,'median',statistics.median(v),'p95',v[math.ceil(.95*len(v))-1],'max',v[-1])


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as root:run(Path(root))
