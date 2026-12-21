"""Offline HOME diagnostics. Never starts a collector or submits orders."""
import csv, io, json, math, os, sqlite3, sys, zipfile, zlib
from pathlib import Path
from collections import Counter, defaultdict
from contextlib import closing
import numpy as np

M=60000
LAGS=(1,3,5,10,15,30)
TARGETS=(3,5,8,10,15,20)
FIELDS="spotMoneyFlow spotCvdZ spotPerpCvdZ open_interest funding_rate best_bid best_ask spread_bps mark_price data_origin trade_count".split()
def mask(x):
    return int(x is not None and np.isfinite(float(x)))
def decode(x):
    if isinstance(x,bytes):
        try:x=zlib.decompress(x)
        except zlib.error:pass
    for _ in range(4):
        if not isinstance(x,(str,bytes)):break
        x=json.loads(x)
    return x
def keys(x):
    found=set()
    if isinstance(x,dict):
        for k,v in x.items():
            if isinstance(v,(dict,list)):found.update(keys(v))
            elif v is not None and str(v).lower() not in ('','nan','null','none'):
                found.add(k.lower().replace('_',''))
    elif isinstance(x,list):
        for v in x:found.update(keys(v))
    return found
def audit(path):
    out={}
    if not path.is_file():return {'status':'DATABASE UNAVAILABLE'}
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
        db.execute('pragma query_only=on')
        for table in ('r12_feature_samples','r12_events'):
            n=bad=0;hits=Counter()
            try:
                for x, in db.execute('select payload from '+table+' order by rowid desc limit 5000'):
                    n+=1
                    try:k=keys(decode(x))
                    except (ValueError,TypeError,UnicodeError):bad+=1;continue
                    for f in FIELDS:hits[f]+=int(f.lower().replace('_','') in k)
                out[table]=dict(recent_n=n,decode_failed=bad,non_null_pct={f:100*hits[f]/n if n else None for f in FIELDS})
            except sqlite3.Error as e:out[table]=str(e)
    return out

def prior(p,pop,sample=1/6):
    a=p*pop*(1-sample);return a/(a+(1-p)*(1-pop)*sample)
def missed(trigger,rejected,late):
    if trigger:return 'CAPTURED'
    if rejected:return 'FILTER_REJECTED:'+rejected
    return 'LATE_ENTRY' if late else 'NO_TRIGGER'
def dynamic_exit_step(values,n,active='HOLD',margin=.5):
    if n<50 or not values or not all(np.isfinite(v) for v in values.values()):
        return 'FIXED_FALLBACK','INSUFFICIENT DATA'
    best=max(values,key=values.get)
    return (best if values[best]-values[active]>margin else active),'EXPLORATORY'
def net_stop(fill,slip,spread=0):
    return 10*(fill-.10-max(slip,2*spread))
def cif(times,cause,h):
    times=np.asarray(times);cause=np.asarray(cause)
    s=1.;a=b=0.
    for j in range(1,h+1):
        risk=int((times>=j).sum())
        if not risk:break
        p=((times==j)&(cause==1)).sum()/risk
        q=((times==j)&(cause==2)).sum()/risk
        a+=s*p;b+=s*q;s*=1-p-q
    return [float(a),float(b),float(s)]
def vr(c,q):
    r=np.diff(np.log(c))
    if len(r)<=q or not r.var():return np.nan
    return np.var(np.log(c[q:]/c[:-q]))/(q*r.var())
def features(x,i,lag):
    w=x[i-lag-60:i-lag+1]
    o,h,l,c,v,b=w.T
    r=np.diff(np.log(c));tr=np.maximum(h[1:]-l[1:],np.maximum(abs(h[1:]-c[:-1]),abs(l[1:]-c[:-1])))
    with np.errstate(divide='ignore',invalid='ignore'):
        return np.array([(c[-1]-c[-16])/tr[-14:].mean(),tr[-5:].mean()/tr.mean(),
            abs(r[-15:].sum())/abs(r[-15:]).sum(),v[-1]/v[-21:-1].mean(),
            (2*b[-1]-v[-1])/v[-1],vr(c,5),vr(c,15),r.std(),r.sum(),
            (h[-1]-max(o[-1],c[-1]))/(h[-1]-l[-1]),(min(o[-1],c[-1])-l[-1])/(h[-1]-l[-1])])
def match(t,rv,pool,caliper):
    return [s for _,s in sorted((abs(v-rv),s) for ts,v,s in pool if t==ts and abs(v-rv)<=caliper)[:5]]
def episodes(indices,peaks,h):
    end=-1
    for i in indices:
        if i>=end and peaks[i]>=3-1e-9:
            yield int(i),max(q for q in TARGETS if peaks[i]>=q-1e-9)
            end=i+h
def controls(series,events):
    import bisect
    arrays={}
    for sym,b in series.items():
        if not b:continue
        arrays[sym]=(np.array([v.close for v in b]),np.array([v.receipt for v in b]),np.array([(v.o,v.h,v.l,v.c,v.q,v.buy) for v in b],float))
    stats=defaultdict(list);coverage=defaultdict(Counter)
    for key,by in events.items():
        mode,h,sign=key.split('/');h=int(h);sign=int(sign)
        for sym,times in by.items():
            for t0 in times:
                coverage[key]['events']+=1
                pool={}
                for name,(t,r,x) in arrays.items():
                    i=t.searchsorted(t0)
                    if i<1440 or i+h>=len(t) or t[i]!=t0 or t[i+h]-t[i-1440]!=(1440+h)*M or r[i-1440:i].max()>t0:continue
                    if name!=sym:
                        other=by.get(name,[])
                        if bisect.bisect_left(other,t0-h*M)<bisect.bisect_right(other,t0+h*M):continue
                        if mode=='CAUSAL_EARLY_ONSET' and not (sign*(x[i,3]/x[i,0]-1)>=.01 and sign*(x[i-1,3]/x[i-1,0]-1)<.01):continue
                        if (sign*(x[i+1:i+h+1,1 if sign==1 else 2]/x[i,3]-1)).max()>=.03:continue
                    v=x[i-1440:i,4].sum()
                    if not v>0:continue
                    ret=np.diff(np.log(x[i-61:i,3]))
                    pool[name]=(i,np.array([np.log(v),ret.std(),ret.sum()]))
                if sym not in pool or 'BTCUSDT' not in arrays:continue
                bt,br,bx=arrays['BTCUSDT'];bi=bt.searchsorted(t0)
                if bi<61 or bi>=len(bt) or bt[bi]!=t0 or bt[bi]-bt[bi-61]!=61*M or br[bi-61:bi].max()>t0:continue
                btc=np.log(bx[bi-1,3]/bx[bi-61,3])
                ii,ref=pool[sym];near=[]
                for name,(i,v) in pool.items():
                    if name==sym:continue
                    d=np.abs(v-ref)/[1,.002,.03]
                    if np.all(d<=1):near.append((float(d@d),name,i))
                if len(near)<5:continue
                coverage[key]['matched']+=1
                for lag in LAGS:
                    a=features(arrays[sym][2],ii,lag)
                    b=np.array([features(arrays[n][2],i,lag) for _,n,i in sorted(near)[:5]])
                    for j in range(len(a)):
                        if np.isfinite(a[j]) and np.isfinite(b[:,j]).all():
                            stats[key+'/'+str(lag)+'/'+str(j)].append((t0//(240*M),float(np.sign(a[j]-b[:,j]).mean())))
    out={}
    for k,rows in stats.items():
        blocks=defaultdict(list)
        for t,v in rows:blocks[t].append(v)
        avg=float(np.mean([v for _,v in rows]));n=len(blocks)
        out[k]=dict(n=len(rows),matched_sign_delta=avg,blocks=n,cluster_se=float(np.sqrt(n/(n-1)*sum((sum(v)-len(v)*avg)**2 for v in blocks.values()))/len(rows)) if n>=4 else None)
    for row in coverage.values():row['unmatched_rate']=1-row['matched']/row['events']
    return dict(coverage=coverage,paired=out)

def run_series(series):
    events=defaultdict(lambda:defaultdict(list))
    result=defaultdict(Counter);counts=Counter();samples=defaultdict(list)
    for symbol,bars in series.items():
        if not bars:continue
        t=np.array([b.close for b in bars]);rec=np.array([b.receipt for b in bars])
        x=np.array([(b.o,b.h,b.l,b.c,b.q,b.buy) for b in bars],float)
        counts['bars']+=len(t);counts['taker_buy_present']+=int(np.isfinite(x[:,5]).sum())
        counts['dual_wick_gt5']+=int(((x[:,1]>1.05*x[:,0])&(x[:,2]<.95*x[:,0])).sum())
        for h in (30,60,120):
            if len(t)<=90+h:continue
            idx=np.arange(90,len(t)-h)
            ok=(t[idx+h]-t[idx-90]==(90+h)*M)&(np.lib.stride_tricks.sliding_window_view(rec,90).max(1)[idx-90]<=t[idx])
            for sign,col in ((1,1),(-1,2)):
                hi=np.lib.stride_tricks.sliding_window_view(sign*x[1:,col],h).max(1)
                peak=100*(hi/x[:-h,3]-sign)
                impulse=100*sign*(x[:,3]/x[:,0]-1)
                for mode,gate in [('ROLLING_BAR_EVAL',ok),('CAUSAL_EARLY_ONSET',ok&(impulse[idx]>=1)&(impulse[idx-1]<1))]:
                    key=f'{mode}/{h}/{sign}'
                    result[key]['eligible_bars']+=int(gate.sum())
                    for i,bucket in episodes(idx[gate],peak,h):
                        result[key][str(bucket)]+=1;events[key][symbol].append(int(t[i]))
                        for lag in LAGS:samples[key+'/'+str(lag)].append(features(x,i,lag))
    return dict(event_controls=controls(series,events),coverage=counts,episodes=result,lag_feature_order='extension compression ER relative_volume flow VR5 VR15 rv60 return60 upper lower',
        lag_finite_counts={k:np.isfinite(v).sum(0).tolist() for k,v in samples.items()})

def run(root,sha):
    from research.shadow_replay import load_series
    trial=root/'trial'
    if json.loads((trial/'site.json').read_text())['site']!='HOME':raise ValueError('HOME only')
    files=[p for p in (trial/'results').glob('*/*.zip') if 'DETAIL' in p.name.upper() and not p.parent.name.startswith('HISTORICAL')]
    if not files:raise RuntimeError('No HOME DETAIL in trial/results')
    src=max(files,key=lambda p:p.stat().st_mtime)
    with zipfile.ZipFile(src) as z:
        cutoff=json.loads(z.read('detail/manifest.json'))['snapshotMs']
        data=load_series(z,'1m',M)
    result=run_series({s:[b for b in v.b if b.receipt<=cutoff and b.close<cutoff] for s,v in data.items() if v.b and v.b[0].receipt<=cutoff})
    result.update(node_id='HOME',sourceCommit=sha,replayed_from=str(src),run_mode='OFFLINE_DIAGNOSTIC',
        recent_payloads=audit(root/'database'/'signals.sqlite3'),universe='observed archive only',matched='event controls only, no full exit grid',
        dynamic='NOT FITTED',stress_NET_EST_10X={str(x):net_stop(.2,x) for x in (.1,.2,.3)},
        returns='GROSS_NO_FEE peak labels only, no executable fills')
    print(json.dumps(result,indent=2,allow_nan=False))
if __name__=='__main__':
    if os.name=='nt':
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(-1,64)
    run(Path(sys.argv[1]),sys.argv[2])
