"""OFFICE Futures only. Read the existing scanner pair and seal hourly parts by WIB day."""
import argparse
from contextlib import closing
from datetime import datetime
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time
import zlib

from candle_recovery import valid_kline
from scanner.forward import M, WIB, encode
from scanner.momentum import GOLD
from tools.paper_export import read

H = 60*M
DAY = 24*H
SCHEMA = 'office-binance-usdt-perp-1'
HOLD_START = int(datetime(2027,1,1,17,4,tzinfo=WIB).timestamp()*1000)
HOLD_END = int(datetime(2027,1,2,10,tzinfo=WIB).timestamp()*1000)
SOURCE = dict(venue='Binance',market='futures',schema=SCHEMA)
FEATURES = 'A z r1 r3 r5 r15 r60 prior drsi di di5 di15 ad5 ema5 accel comp rng rv rv5 va ta flow df clv lower upper wick'.split()


def day(t):
    return datetime.fromtimestamp(t/1000,WIB).strftime('%Y-%m-%d')


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def atomic(path,rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp = path.with_suffix('.partial')
    with tmp.open('wb') as raw:
        with gzip.GzipFile(filename='',mode='wb',fileobj=raw,compresslevel=2,mtime=0) as out:
            for row in rows:
                out.write(encode(row).encode()+b'\n')
        raw.flush()
        os.fsync(raw.fileno())
    tmp.replace(path)


def lines(path):
    with gzip.open(path,'rt',encoding='utf-8') as f:
        for line in f:
            yield json.loads(line)


def tick_path(root,t):
    return root/day(t)/'inputs'/f'{t}.json.gz'


def save_tick(root,t,decision,tick):
    path = tick_path(root,t)
    if path.exists():
        return
    if root.exists() and shutil.disk_usage(root).free<10*1024**3:
        raise OSError('Capture paused below 10 GiB free')
    # No per-formula copies of prices, input features or candle arrays.
    def rows():
        yield dict(**SOURCE,at=t,decision=decision,asof=tick['asof'],versions=tick['versions'])
        for symbol,versions in tick['rows'].items():
            if symbol in GOLD or not symbol.endswith('USDT'):
                continue
            g = tick['inputs'].get(symbol,{})
            results = {k:{field:r[field] for field in ('score','state','reason','points','candidate','zone','tp','sl','structure','zones') if field in r}
                       for k,r in versions.items()}
            q = g.get('quoteAt')
            fresh = bool(q and 0<=decision-q<=10000 and g.get('quote') and
                         t<=tick['asof']<=decision<=t+15000 and
                         0<g.get('known',0)<=tick['asof'] and 0<g.get('receipt',0)<=tick['asof'] and not g.get('error'))
            yield dict(symbol=symbol,inputs=g,fresh=fresh,results=results)
    atomic(path,rows())


def movement(decision,bars,horizon=30):
    start = (decision//M+1)*M
    window = [bars.get(start+i*M) for i in range(horizon)]
    missing = sum(b is None for b in window)
    if missing:
        return dict(status='MISSING',missing=missing,up=None,down=None)
    entry = window[0][0]
    up = [100*(b[1]/entry-1) for b in window]
    down = [100*(1-b[2]/entry) for b in window]
    def touch(seq):
        return next((start+i*M for i,x in enumerate(seq) if x>=3-1e-9),None)
    a,b = touch(up),touch(down)
    return dict(status='COMPLETE',entryOpen=entry,first=start,end=start+horizon*M,
                up=a is not None,down=b is not None,upAt=a,downAt=b,ambiguous=a is not None and a==b,
                maxUp=max(up),maxDown=max(down),closePct=100*(window[-1][3]/entry-1))


def native(db,left,right,allowed,root):
    origins = {}
    for tick in range(left+M,right+M,M):
        path = tick_path(root,tick)
        if path.exists():
            for r in lines(path):
                for tf,meta in r.get('inputs',{}).get('frameTimes',{}).items():
                    origins.setdefault((r['symbol'],tf,meta['close']),meta)
    for tf,step in [('1m',M),('5m',5*M),('15m',15*M)]:
        for t in range(left,right,5*M):
            rows = db.execute("""SELECT o.symbol,o.source_ts,o.received_at,o.payload,
                r.received_at,r.available_at,r.exchange_at,r.route FROM market_observations o
                LEFT JOIN paper_receipts r ON r.tf=? AND r.symbol=o.symbol AND r.source_ts=o.source_ts
                WHERE o.kind=? AND o.source_ts>=? AND o.source_ts<? ORDER BY o.source_ts,o.symbol""",
                (tf,'kline_'+tf,t,min(t+5*M,right))).fetchall()
            for symbol,ts,seen,payload,receipt,avail,event,route in rows:
                if symbol not in allowed or symbol in GOLD or not symbol.endswith('USDT'):
                    continue
                bar = json.loads(payload)
                meta = origins.get((symbol,tf,ts))
                if receipt is None and meta and meta['known']==seen:
                    receipt,avail,event,route = meta['receipt'],meta['known'],meta.get('event'),meta['route']
                yield dict(symbol=symbol,tf=tf,source=ts,recorded=seen,received=receipt,available=avail,
                           event=event,route=route,raw=bar,valid=valid_kline(bar,step) and bar[6]==ts and ts<seen)


def native_path(root,t):
    return root/day(t)/f'native-{t}.json.gz'


def label_rows(root,hour,paths,counts):
    bars = {}
    for h in (hour,hour+H):
        for row in lines(native_path(root,h)):
            if row['tf']=='1m' and row['valid']:
                b = row['raw']
                bars.setdefault(row['symbol'],{})[b[0]] = tuple(map(float,b[1:5]))
    for path in paths:
        data = lines(path)
        head = next(data)
        for r in data:
            s = r['symbol']
            label = movement(head['decision'],bars.get(s,{}))
            counts['rows'] += 1
            counts['fresh'] += r['fresh']
            counts['missing'] += label['status']=='MISSING'
            counts['ambiguous'] += bool(label.get('ambiguous'))
            yield dict(symbol=s,decision=head['decision'],**label)


def archive(folder,root,now):
    with closing(read(folder/'signals.sqlite3')) as db,closing(read(folder/'market.sqlite3')) as raw:
        start = db.execute("SELECT min(at) FROM paper_ticks WHERE market='futures'").fetchone()[0]
        if start is None:
            raise ValueError('Missing OFFICE paper_ticks')
        root.mkdir(parents=True,exist_ok=True)
        free = shutil.disk_usage(root).free
        if free<40*1024**3:
            print('WARNING: less than 40 GiB free. No automatic deletion.',file=sys.stderr)
        if free<10*1024**3:
            raise OSError('Archive paused below 10 GiB free')
        watermark = root/'watermark.json'
        hour = json.loads(watermark.read_text())['next'] if watermark.exists() else start//H*H
        # Freeze only after the next full hour and a grace period. Retention is six hours.
        while hour+2*H+6*M<=now:
            if shutil.disk_usage(root).free<10*1024**3:
                raise OSError('Archive disk reserve reached')
            target = root/day(hour)
            target.mkdir(parents=True,exist_ok=True)
            paths = []
            for t in range(hour,hour+H,M):
                path = tick_path(root,t)
                if not path.exists():
                    item = db.execute("SELECT decision,payload FROM paper_ticks WHERE market='futures' AND at=?",(t,)).fetchone()
                    if item:
                        tick = json.loads(zlib.decompress(item[1]))
                        save_tick(root,t,item[0],tick)
                if path.exists():
                    paths.append(path)
            hashes = {str(p.relative_to(root).as_posix()):digest(p) for p in paths}
            allowed = {r['symbol'] for p in paths for r in lines(p) if 'symbol' in r}
            # Carry symbols to the next hour for outcomes, including delistings.
            for t in range(hour+H,hour+2*H,M):
                future = tick_path(root,t)
                if future.exists():
                    allowed.update(r['symbol'] for r in lines(future) if 'symbol' in r)
                else:
                    item = db.execute("SELECT payload FROM paper_ticks WHERE market='futures' AND at=?",(t,)).fetchone()
                    if item:
                        allowed.update(json.loads(zlib.decompress(item[0]))['rows'])
            begin = hour-3*H if hour==start//H*H else hour
            for t in range(begin,hour+2*H,H):
                path = native_path(root,t)
                if not path.exists():
                    atomic(path,native(raw,t,t+H,allowed,root))
                hashes[path.relative_to(root).as_posix()] = digest(path)
            counts = dict(rows=0,missing=0,fresh=0,ambiguous=0,minutes=len(paths))
            labels = target/f'labels-{hour}.json.gz'
            atomic(labels,label_rows(root,hour,paths,counts))
            episodes = target/f'episodes-{hour}.json.gz'
            # Preserve actual recorded paper statuses separately, never infer them from movement.
            def events():
                for row in db.execute('SELECT payload FROM paper_events WHERE decision>=? AND decision<?',(hour,hour+H)).fetchall():
                    e = json.loads(row[0])
                    if e['market']=='futures' and e['symbol'] in allowed:
                        yield e
            atomic(episodes,events())
            for p in (labels,episodes):
                hashes[p.relative_to(root).as_posix()] = digest(p)
            registry = [dict(r) for r in db.execute('SELECT * FROM screening_formulas ORDER BY id')
                        if json.loads(r['evaluation']).get('market')=='futures']
            manifest = target/f'block-{hour}.json.gz'
            atomic(manifest,[dict(**SOURCE,hour=hour,sealed=now,hashes=hashes,counts=counts,
                registry=registry,features=FEATURES,thresholdPct=3,horizonMinutes=30,
                holdout=hour<HOLD_END and hour+H+31*M>HOLD_START)])
            hour += H
            tmp = watermark.with_suffix('.partial')
            tmp.write_text(encode(dict(next=hour,block=digest(manifest))))
            tmp.replace(watermark)
            print(manifest,counts,flush=True)

def lower_priority():
    for name in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS'):
        os.environ[name]='1'
    if os.name=='nt':
        import ctypes
        if not ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1),0x00004000):
            raise OSError('Could not set below-normal priority')
    else:
        os.nice(10)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('job',choices=['archive','train'])
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--db',type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    if os.name!='nt' or root.drive.upper()!='D:':
        raise ValueError('Only a D: OFFICE archive is supported')
    lower_priority()
    if args.db and root.is_relative_to(args.db.resolve()):
        raise ValueError('Archive must be outside database directory')
    root.mkdir(parents=True,exist_ok=True)
    import msvcrt
    with (root/'job.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        if args.job=='archive':
            if not args.db or args.db.resolve().drive.upper()!='D:':
                raise ValueError('--db OFFICE folder required')
            archive(args.db,root,int(time.time()*1000))
        else:
            from tools.train_office import train
            print(train(root))


if __name__=='__main__':
    main()
