"""R12 Adaptive v2: opt-in causal shadow features, not a probability or trade signal."""
import math
from collections import deque
from statistics import median, pstdev, mean
from filters import r12

VERSION='r12-adaptive-v2'
SPREAD_FLOOR=.02
SPREAD_CAP=.08
STEP=60000
WINDOW=240
MIN=60
BASIS_WINDOW=7*1440
BASIS_MIN=20
KEYS=('vpin','weightedObiQuote','ofiNormalized','rvol','tradeAcceleration','spreadPct','amihud','bbWidth','basisPct')
SIGNED={'weightedObiQuote','ofiNormalized'}

def valid(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)

def percentile(x,history,minimum=MIN):
    if not valid(x) or len(history)<minimum:return None
    return (sum(v<x for v in history)+.5*sum(v==x for v in history))/len(history)

def robust_z(x,history,minimum=MIN):
    if not valid(x) or len(history)<minimum:return None
    m=median(history);mad=median(abs(v-m) for v in history)
    return (x-m)/(1.4826*mad) if mad>1e-14 else None

def annual_funding(rate,interval):
    return rate*(24/interval)*365 if valid(rate) and valid(interval) and 0<interval<=24 else None

def residual(rows,btc,h,fit=20):
    # Fit strictly before evaluation window; sum out-of-fit log residuals.
    n=fit+1+h
    if len(rows)<n:return None
    p=rows[-n:];by={r[0]:r[4] for r in btc}
    if any(r[0] not in by for r in p):return None
    if any(b[0]-a[0]!=STEP for a,b in zip(p,p[1:])):return None
    y=[math.log(b[4]/a[4]) for a,b in zip(p,p[1:])]
    x=[math.log(by[b[0]]/by[a[0]]) for a,b in zip(p,p[1:])]
    xs,ys=x[:fit],y[:fit];mx,my=mean(xs),mean(ys)
    den=sum((v-mx)**2 for v in xs)
    if den<1e-12:return None
    beta=sum((a-mx)*(b-my) for a,b in zip(xs,ys))/den
    alpha=my-beta*mx
    return {'beta':beta,'logResidual':sum(b-alpha-beta*a for a,b in zip(x[fit:],y[fit:]))}

def candle_features(raw,btc_raw,cut):
    m=r12.parse(raw,cut);btc=r12.parse(btc_raw,cut)
    if len(m)<35 or not r12.contiguous(m,STEP,cut):return {}
    cl=[x[4] for x in m[-20:]]
    tr=r12.trs(m)
    q=sum(x[6] for x in m[-5:])
    return {'ker12':r12.chopker(m,12)[1],'ker14':r12.chopker(m,14)[1],
            'bbWidth':400*pstdev(cl)/mean(cl),
            'atrRatio':r12.div(mean(tr[-5:]),mean(tr[-25:-5])),
            'amihud5m':r12.div(abs(math.log(m[-1][4]/m[-6][4])),q),
            'btcResidual':{str(h):residual(m,btc,h) for h in (1,5,15,30)},
            'btcResidualFit60':{str(h):residual(m,btc,h,fit=60) for h in (1,5,15,30)}}

def asset_group(contract_type):
    return {'PERPETUAL':'CRYPTO','TRADIFI_PERPETUAL':'TRADIFI'}.get(contract_type,'UNKNOWN')

def execution(spread,rank,floor=SPREAD_FLOOR):
    if not valid(spread) or spread<0:return 'UNKNOWN'
    if spread>.10:return 'WIDE'
    if spread>.08:return 'CAP_008_FAIL'
    if rank is None:return 'WARMUP'
    return 'RELATIVE_WIDE' if spread>floor and rank>.90 else 'ELIGIBLE'

def dual_spread_cap(history):
    if len(history)<MIN:return None
    m=median(history);mad=median(abs(x-m) for x in history)
    return min(SPREAD_CAP,max(SPREAD_FLOOR,m+2*mad))

def dual_execution(spread,cap):
    if not valid(spread) or spread<0:return 'UNKNOWN'
    if spread>.10:return 'WIDE'
    if spread>SPREAD_CAP:return 'CAP_008_FAIL'
    if cap is None:return 'WARMUP'
    return 'RELATIVE_WIDE' if spread>cap else 'ELIGIBLE'

class Adaptive:
    """Prior-only, bounded observations; no synthetic history after a gap or process restart."""
    def __init__(self):
        self.history={};self.last={};self.previous={};self.epoch={}

    def prune(self,symbols):
        for store in (self.history,self.last,self.previous,self.epoch):
            for s in list(store):
                if s not in symbols:del store[s]

    def observe(self,s,cut,f,raw,btc,contract_type=None,funding_interval=None):
        if cut<=self.last.get(s,-1):return None
        extra=candle_features(raw,btc,cut)
        if not extra:return None
        last=self.last.get(s)
        prev=self.previous.get(s) if last==cut-STEP else None
        hist=self.history.setdefault(s,{k:deque(maxlen=BASIS_WINDOW if k=='basisPct' else WINDOW) for k in KEYS})
        epoch=(f.get('vpinEpoch'),f.get('vpinBucketBase'))
        completed=f.get('vpinCompleted')
        old_completed=(prev or {}).get('vpinCompleted')
        # VPIN bucket definitions can change; invalidate its history on epoch changes.
        if epoch!=self.epoch.get(s) or last!=cut-STEP or not valid(f.get('vpin')) or (valid(completed) and valid(old_completed) and completed<old_completed):hist['vpin'].clear()
        self.epoch[s]=epoch
        vals={k:f.get(k) for k in KEYS};vals['bbWidth']=extra['bbWidth']
        if epoch[0] is None or not valid(epoch[1]) or not valid(completed):vals['vpin']=None
        ranks={};counts={};zs={};spread_cap=None
        for k,h in hist.items():
            # Calendar time lookback, rather than bridging gaps using stale observations.
            window=BASIS_WINDOW if k=='basisPct' else WINDOW
            minimum=BASIS_MIN if k=='basisPct' else MIN
            while h and h[0][0]<cut-window*STEP:h.popleft()
            x=vals[k];v=[p[1] for p in h]
            if k=='spreadPct':spread_cap=dual_spread_cap(v)
            t=(f.get('derivativeSource') or {}).get('fundingSourceTs') if k=='basisPct' else cut
            # Exclude the current source observation even if repeated on later minutes.
            if k=='basisPct':v=[value for ts,value in h if valid(t) and ts<t]
            ranks[k]=percentile(x,v,minimum);counts[k]=len(v)
            zs[k]=robust_z(x,v,minimum) if k in ('basisPct','amihud') else None
            # Basis snapshots repeat; use each actual source timestamp once.
            if k=='basisPct':
                if not valid(t) or t>cut or (h and t<=h[-1][0]):continue
            if valid(x):h.append((t,float(x)))
        compressed=prev is not None and prev.get('bbRank') is not None and prev['bbRank']<=.20
        expanding=bool(compressed and extra['atrRatio'] is not None and extra['atrRatio']>=1.5 and ranks['bbWidth'] is not None and ranks['bbWidth']>prev['bbRank'])
        direction={}
        for key in SIGNED:
            x=vals[key];p=ranks[key]
            direction[key]='UP' if valid(x) and x>0 and p is not None and p>=.90 else 'DOWN' if valid(x) and x<0 and p is not None and p<=.10 else None
        rate=f.get('fundingPct')
        out={'version':VERSION,'group':asset_group(contract_type),'priorCounts':counts,'percentile':ranks,'robustZ':zs,
             'movement':{'vpinRank':ranks['vpin'],'rvolRank':ranks['rvol'],'tradeRank':ranks['tradeAcceleration'],'compressionExpansion':expanding if prev is not None and prev.get('bbRank') is not None and ranks['bbWidth'] is not None and extra['atrRatio'] is not None else None},
             'direction':direction,'directionContext':{k:f.get(k) for k in ('tfi','cvdSlope','oiRegime','ret5','ret15')},
             'execution':execution(vals['spreadPct'],ranks['spreadPct']),
             'executionLegacy':execution(vals['spreadPct'],ranks['spreadPct'],floor=0),
             'executionDual':dual_execution(vals['spreadPct'],spread_cap),'spreadDualCapPct':spread_cap,
             'fundingAnnualizedPct':annual_funding(rate,funding_interval),'fundingIntervalHours':funding_interval,
             **extra}
        self.last[s]=cut;self.previous[s]={'bbRank':ranks['bbWidth'],'vpinCompleted':completed}
        return out

def rankings(rows,limit=10):
    """Separate rank lists for each feature; no aggregate score, no order intent."""
    out={}
    for group in ('CRYPTO','TRADIFI','UNKNOWN'):
        subset=[(s,a) for s,a in rows if a and a['group']==group]
        result={'covered':len(subset)}
        by=dict(subset)
        for key in ('vpin','rvol','tradeAcceleration','bbWidth','weightedObiQuote','ofiNormalized'):
            vals=[(s,a['percentile'][key]) for s,a in subset if a['percentile'][key] is not None]
            result[key]={'n':len(vals),'high':sorted(vals,key=lambda x:(-x[1],x[0]))[:limit]}
            if key in SIGNED:
                result[key]['upAnomalies']=[s for s,p in sorted(vals,key=lambda x:(-x[1],x[0])) if by[s]['direction'][key]=='UP'][:limit]
                result[key]['downAnomalies']=[s for s,p in sorted(vals,key=lambda x:(x[1],x[0])) if by[s]['direction'][key]=='DOWN'][:limit]
                result[key]['low']=sorted(vals,key=lambda x:(x[1],x[0]))[:limit]
        out[group]=result
    return out
