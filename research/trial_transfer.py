"""Read-only scanner export and public USD-M cache. Python 3.10+, stdlib."""
import argparse, csv, hashlib, io, json, math, os, re, sqlite3, time, zipfile, zlib
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta, datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
ROOT=Path(r'D:\ScalpRadar')
LIMIT=199_000_000
SPOT='spotMoneyFlow spotCvdZ spotPerpCvdZ'.split()
BOOK='best_bid best_ask spread_bps'.split()
def js(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False)
def save(p,obj):
    tmp=p.with_suffix('.tmp')
    tmp.write_text(js(obj),encoding='utf8')
    tmp.replace(p)
def decode(raw):
    if isinstance(raw,bytes):
        try:raw=zlib.decompress(raw)
        except zlib.error:pass
    for _ in range(3):
        if not isinstance(raw,(bytes,str)):break
        raw=json.loads(raw)
    return raw
def number(x):
    try:
        if not isinstance(x,bool) and math.isfinite(float(x)):return float(x)
    except (ValueError,TypeError,OverflowError):pass
def project(obj):
    out={};stack=[obj]
    aliases={'bestbid':'best_bid','bestask':'best_ask','spreadbps':'spread_bps','spreadpct':'spread_pct','meanspreadpct':'meanSpreadPct','sumopeninterest':'open_interest','openinterest':'open_interest','lastfundingrate':'funding_rate','fundingrate':'funding_rate',**{k.lower():k for k in SPOT}}
    while stack:
        v=stack.pop()
        if isinstance(v,list):stack.extend(v)
        if not isinstance(v,dict):continue
        for k,x in v.items():
            if isinstance(x,(dict,list)):stack.append(x);continue
            key=aliases.get(k.lower().replace('_',''))
            if key and number(x) is not None:out.setdefault(key,number(x))
    if 'spread_pct' in out:out.setdefault('spread_bps',100*out['spread_pct'])
    if 'meanSpreadPct' in out:out['meanSpreadBps']=100*out['meanSpreadPct']
    return out
class Sink:
    def __init__(self,path,mb,cols):
        self.f=path.open('xb');self.left=int(mb*1e6);self.n=0;self.cols=cols;self.full=False
        self.buf=io.StringIO();self.writer=csv.writer(self.buf,lineterminator='\n')
        if cols:self.put(dict(zip(cols,cols)));self.n=0
    def put(self,d):
        if self.full:return
        if self.cols:
            self.buf.seek(0);self.buf.truncate()
            self.writer.writerow([js(v) if isinstance(v,(dict,list)) else v for v in (d.get(c) for c in self.cols)])
            b=self.buf.getvalue().encode()
        else:b=(js(d)+'\n').encode()
        if len(b)>self.left:self.full=True;return
        self.f.write(b);self.left-=len(b);self.n+=1
def office(root):
    p=root/'database'/'signals.sqlite3'
    if not p.is_file():raise FileNotFoundError(p)
    out=root/'trial'/'office-upload'/str(time.time_ns());out.mkdir(parents=True)
    stats={};files={};now=int(time.time()*1000);start=now-86400000
    def sink(name,mb,cols=''):
        files[name]=s=Sink(out/name,mb,cols.split());return s
    depth=sink('adaptive_depth.csv',7,'source symbol timestamp best_bid best_ask spread_bps meanSpreadBps')
    tech=sink('technical.csv',42,'symbol recordedMs closeMs researchCandidates atr5mPct turnover24h ema15mDistancePct')
    micro=sink('micro_1m.csv',32,'symbol closeMs observedMs close lagMs tradeQuote cvdQuote flow imbalance weightedObiQuote ofiQuote best_bid best_ask spread_bps')
    bars=sink('candles_1m.csv',25,'symbol closeMs receivedMs openMs open high low close volume quoteVolume trades takerBuyVolume takerBuyQuote')
    market=sink('market.csv',18,'symbol source_ts received_at kind open_interest funding_rate')
    sample={'BTCUSDT','ETHUSDT'}
    with closing(sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
        db.execute('PRAGMA query_only=ON');db.execute('PRAGMA temp_store=MEMORY')
        db.row_factory=sqlite3.Row
        tables={r[0] for r in db.execute("select name from sqlite_master where type='table'")}
        def scan(table,sql,args,dest,fields,kind=None):
            key=kind or table
            if table not in tables:stats[key]={'status':'MISSING'};return
            counts=Counter();n=bad=0
            try:
                for row in db.execute(sql,args):
                    d=dict(row);raw=d.pop('payload',None);n+=1
                    try:x=decode(raw) if raw is not None else {}
                    except (ValueError,TypeError,UnicodeError):bad+=1;x={}
                    if kind=='kline_1m':
                        if isinstance(x,list) and len(x)>=11:
                            dest.put(dict(zip(dest.cols,[d['symbol'],d['source_ts'],d['received_at'],*x[:6],*x[7:11]])))
                        else:bad+=1
                        continue
                    if not isinstance(x,dict):x={}
                    sym=d.get('symbol');ts=next((d[k] for k in ('decision','observed_at','recorded_at','source_ts','cutoff','timestamp') if d.get(k)!=None),None)
                    if table=='research_snapshots':
                        tags=x.get('researchCandidates') or []
                        if len(sample)<24 and isinstance(tags,list) and any(isinstance(a,dict) and a.get('id')=='R08_MULTI_CORE' for a in tags):sample.add(sym)
                        dest.put(dict(x,symbol=sym,recordedMs=ts,closeMs=d['candle_time']))
                        continue
                    v=project([d,x]);counts.update(k for k in fields if k in v)
                    if any(k in v for k in BOOK+['meanSpreadBps']):depth.put(dict(v,source=key,symbol=sym,timestamp=ts))
                    if table.startswith('r12_'):
                        dest.put({k:d.get(k) for k in ('symbol','exchange','cutoff','decision','direction','version','reason')}|{'spot':{k:v.get(k) for k in SPOT}})
                    elif table=='ws_minute_snapshots':
                        dest.put(dict(x.get('micro') or {},symbol=sym,closeMs=d['candle_time'],observedMs=ts,close=x.get('close'),lagMs=x.get('lagMs'))|v)
                    elif dest is market:dest.put(d|v)
                stats[key]=dict(rows=n,decode_errors=bad,non_null={k:counts[k] for k in fields},pct={k:100*counts[k]/n if n else None for k in fields})
            except sqlite3.Error as e:stats[key]=dict(error=str(e),partial_rows=n)
        allfields=SPOT+BOOK+['open_interest','funding_rate','meanSpreadBps']
        for t in ('r12_feature_samples','r12_events'):
            scan(t,f'SELECT * FROM {t} WHERE cutoff>? AND cutoff<=? ORDER BY rowid DESC',(start,now),sink(t+'-spot.jsonl',28),allfields)
        for t,clock,dest in [('research_snapshots','recorded_at',tech),('ws_minute_snapshots','observed_at',micro)]:
            scan(t,f'SELECT * FROM {t} WHERE {clock}>? AND {clock}<=? ORDER BY rowid DESC',(start,now),dest,allfields if dest is micro else [])
        for t in sorted(tables):
            if re.fullmatch('adaptive_depth[a-zA-Z0-9_]*',t):scan(t,'SELECT * FROM '+t,(),depth,allfields)
        for k in ('oi','mark_funding'):
            scan('market_observations','SELECT * FROM market_observations WHERE kind=? AND source_ts>? AND source_ts<=? AND received_at<=? ORDER BY source_ts DESC',(k,start,now,now),market,['open_interest' if k=='oi' else 'funding_rate'],k)
        scan('market_observations',"SELECT * FROM market_observations WHERE kind='kline_1m' AND source_ts>? AND source_ts<=? AND received_at<=? AND symbol IN ("+','.join('?'*len(sample))+') ORDER BY source_ts DESC',(start,now,now,*sorted(sample)),bars,[],'kline_1m')
    for s in files.values():s.f.close()
    if not depth.n:(out/'adaptive_depth.csv').unlink();del files['adaptive_depth.csv']
    save(out/'r12-spot-summary.json',stats)
    status={'status':'NO_OFFICE_BATCH_FOUND'}
    for f in sorted((root/'trial'/'results').glob('*/batch-status.json'),key=lambda p:p.stat().st_mtime,reverse=True):
        try:b=json.loads(f.read_text(encoding='utf-8-sig'))
        except (ValueError,OSError):continue
        if b.get('site')!='HOME' and f.stat().st_size<100000:status=b;break
    save(out/'batch-status.json',status)
    save(out/'manifest.json',dict(mode='OFFICE_EXPORT',snapshotMs=now,fromExclusiveMs=start,sample=sorted(sample),scope='24h per source clock, adaptive_depth tables all rows. Coverage before byte caps. Batch metadata separate.',files={k:dict(rows=s.n,truncated=s.full) for k,s in files.items()},coverage=stats))
    size=sum(f.stat().st_size for f in out.iterdir())
    if size>=LIMIT:raise RuntimeError('OVER LIMIT - DO NOT UPLOAD')
    print(out,round(size/1e6,3),'MB',js(stats))
    if os.name=='nt' and root==ROOT:os.startfile(out)
    return out

API='https://fapi.binance.com/fapi/v1/'
def get(url):
    for i in range(3):
        try:
            with urlopen(Request(url,headers={'User-Agent':'ScalpRadar-offline/1'}),timeout=25) as f:return f.read()
        except HTTPError as e:
            if e.code<500 or i==2:raise
        except OSError:
            if i==2:raise
        time.sleep(2**i)
def check(data,kind,sym,day):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if len(z.namelist())!=1:raise ValueError('unexpected archive')
        rows=csv.reader(io.StringIO(z.read(z.namelist()[0]).decode('utf-8-sig')))
        if kind=='metrics':
            if 'sum_open_interest' not in next(rows) or next(rows,None) is None:raise ValueError('missing OI')
            return None
        stamps=[]
        for i,r in enumerate(rows):
            if not i and r[0].lower() in ('open_time','opentime'):continue
            if len(r)<11 or any(number(r[k]) is None for k in (1,2,3,4,5,7,10)):raise ValueError('bad OHLCV/taker')
            stamps.append(int(r[0]))
        lo=(day-date(1970,1,1)).days*86400000
        if not stamps or stamps!=sorted(set(stamps)) or any(t%60000 or not lo<=t<lo+86400000 for t in stamps):raise ValueError('invalid minutes')
        return 1440-len(stamps)
def daily(job):
    folder,sym,day,kind=job
    key=sym+('-1m-' if kind=='klines' else '-metrics-')+day.isoformat()+'.zip'
    target=folder/kind/sym/key
    try:
        target.parent.mkdir(exist_ok=True,parents=True)
        meta=target.with_suffix('.json')
        if target.exists() and meta.exists():
            info=json.loads(meta.read_text())
            if hashlib.sha256(target.read_bytes()).hexdigest()==info['sha256']:return key,'cached',info['missing']
        url='https://data.binance.vision/data/futures/um/daily/'+kind+'/'+quote(sym)+'/'+('1m/' if kind=='klines' else '')+quote(key)
        expected=get(url+'.CHECKSUM').decode().split()[0].lower()
        data=get(url)
        if hashlib.sha256(data).hexdigest()!=expected:raise ValueError('checksum')
        missing=check(data,kind,sym,day)
        tmp=target.with_suffix('.part');tmp.write_bytes(data);tmp.replace(target)
        save(meta,dict(sha256=expected,missing=missing))
        return key,'ok',missing
    except Exception as e:return key,'ERROR '+str(e),None
def backfill(root,days):
    folder=root/'trial'/'backfill';folder.mkdir(parents=True,exist_ok=True)
    end=date(2026,12,21);start=end-timedelta(days=days-1)
    begin=(start-date(1970,1,1)).days*86400000;stop=begin+days*86400000-1
    manifest=folder/'active-usdt.json'
    if not manifest.exists():
        universe=json.loads(get(API+'exchangeInfo'))['symbols']
        pairs=sorted({x['symbol'] for x in universe if x['contractType']=='PERPETUAL' and x['quoteAsset']=='USDT' and x['status']=='TRADING' and re.fullmatch(r'\w+',x['symbol'])})
        if not pairs:raise ValueError('no symbols')
        save(manifest,dict(symbols=pairs,asof=datetime.now(timezone.utc).isoformat(),warning='ACTIVE ONLY: survivorship bias, no delisted instruments'))
    pairs=json.loads(manifest.read_text(encoding='utf8'))['symbols']
    print('ACTIVE ONLY / survivorship bias',len(pairs),start,end,flush=True)
    funding=folder/'funding';funding.mkdir(exist_ok=True)
    counts=Counter(); by_kind=defaultdict(Counter)
    with (folder/'progress.jsonl').open('a',encoding='utf8') as log:
        def note(name,status,missing=None):
            label=status.split()[0]
            kind='funding' if name.endswith('.json') else ('klines' if '-1m-' in name else 'metrics')
            counts[label]+=1; by_kind[kind][label]+=1
            if missing:
                counts['incomplete_days']+=1; by_kind[kind]['incomplete_days']+=1
            log.write(js([name,status,missing])+'\n');log.flush()
        def jobs():
            for i in range(days):
                for sym in pairs:
                    for kind in ('klines','metrics'):yield folder,sym,end-timedelta(days=i),kind
        with ThreadPoolExecutor(max_workers=6) as pool:
            jobs_it=iter(jobs())
            from itertools import islice
            import threading
            def funding_run():
                for sym in pairs:
                    p=funding/f'{sym}-{days}.json'
                    if p.is_file():yield p.name,'cached';continue
                    try:
                        rows=json.loads(get(API+'fundingRate?'+urlencode(dict(symbol=sym,startTime=begin,endTime=stop,limit=1000))))
                        if not isinstance(rows,list) or not rows or len(rows)>=1000 or any('fundingRate' not in x for x in rows):raise ValueError('empty/incomplete funding')
                        # Do not freeze an unfinished UTC day into the resume cache.
                        if time.time()*1000<=stop:
                            save(p.with_suffix('.partial.json'),rows);yield p.name,'PARTIAL UTC day'
                        else:save(p,rows);yield p.name,'ok'
                    except Exception as e:
                        yield p.name,'ERROR '+str(e)
                        if isinstance(e,HTTPError) and e.code in (418,429,451,403):break
                    time.sleep(.75)
            fund=iter(funding_run())
            import queue
            q=queue.Queue()
            def collect():
                for item in fund:q.put(item)
            thread=threading.Thread(target=collect,daemon=True);thread.start()
            while batch:=list(islice(jobs_it,72)):
                for item in pool.map(daily,batch):note(*item)
                while not q.empty():note(*q.get())
                print(dict(counts),flush=True)
            thread.join()
            while not q.empty():note(*q.get())
    save(folder/f'status-{days}.json',dict(start=str(start),end=str(end),symbols=len(pairs),counts=counts,byKind=by_kind,expectedJobs=len(pairs)*(2*days+1),recordedJobs=counts['ok']+counts['cached']+counts['ERROR']+counts['PARTIAL'],warning='Check coverage and missing days before replay. No live receipt timestamps.'))
    print(folder,dict(counts))
def decision(c):
    if c['blocks']>=180 and c['n']<100:return 'PARKIR_RARE'
    if c['n']<100 or c['blocks']<84 or c['represented']<24:return 'PARKIR_DATA'
    if number(c['net20']) is not None and c['net20']<=0:return 'STOP'
    if not all(number(c[k]) is not None for k in ('net20','pf20','ci_low','q')):return 'PARKIR_DATA'
    return 'ELIGIBLE' if c['pf20']>1 and c['ci_low']>0 and 0<=c['q']<=.05 else 'STOP'
def shortlist(candidates):
    return sorted((c for c in candidates if decision(c)=='ELIGIBLE'),key=lambda c:(-c['ci_low'],-c['net20'],c['name']))[:2]
if __name__=='__main__':
    p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--office-export',action='store_true');g.add_argument('--backfill',action='store_true')
    p.add_argument('--days',type=int,choices=(14,30),default=14);args=p.parse_args()
    if os.name!='nt' or (ROOT/'trial').resolve()!=ROOT/'trial':raise RuntimeError('Expected local D: trial directory')
    for name in ('office-upload','backfill'):
        if (ROOT/'trial'/name).resolve()!=ROOT/'trial'/name:raise RuntimeError('Redirected output refused')
    if args.office_export:office(ROOT)
    else:backfill(ROOT,args.days)
