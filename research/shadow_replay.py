"""Gemini round 6: fixed, causal offline replay; writes no database or live orders.

Run from repository root: py -3 research/shadow_replay.py DETAIL.zip --output report.json
All percent values are percentage points. Each ZIP is a separate cohort.
"""
import argparse
import bisect
import csv
import io
import json
import math
import statistics as st
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from move_path import classify
from precursor_study import number

M=60000
TARGETS=(3,5,8,10,15,20)
HORIZONS=(5,15,30,60,120,240,480)
POLICIES=('E0','E1','E2','E3','E4','E5','E6')
RULES=('ORIG_CONT','PURE_INV','EXH_PRICE','EXH_FLOW','EXH_PRICE_15S','EXH_FLOW_15S','ORIG_SWEEP',
       'SWEEP_RECLAIM','COILED_TRIGGER','IGNITION_UNCOILED','RUNNER_A')
CONTRACT='eval_contract_v1'


class Bar(NamedTuple):
    close: int
    receipt: int
    o: float
    h: float
    l: float
    c: float
    q: float
    buy: float


class Series:
    def __init__(self,rows,step):
        self.b=sorted(rows,key=lambda b:b.close);self.step=step
        self.t=[b.close for b in self.b]
        if len(set(self.t))!=len(self.t):raise ValueError('duplicate close')
        self.idx={t:i for i,t in enumerate(self.t)}
        self.run=[1]*len(self.t)
        for i in range(len(self.t)-2,-1,-1):
            if self.t[i+1]-self.t[i]==step:self.run[i]=self.run[i+1]+1

    def past(self,decision,n,skip=0):
        end=decision//self.step*self.step-1-skip*self.step
        i=self.idx.get(end)
        if i is None or i+1<n:return None
        j=i+1-n
        if self.run[j]<n:return None
        rows=self.b[j:i+1]
        return rows if all(b.receipt<=decision for b in rows) else None

    def path(self,anchor,h):
        i=self.idx.get(anchor+self.step-1)
        if i is None or self.run[i]<h:return None
        return self.b[i:i+h]

    def return_pct(self,anchor,h):
        i=self.idx.get(anchor+self.step-1)
        if i is None or self.run[i]<h:return None
        return 100*(self.b[i+h-1].c/self.b[i].o-1)


def atr(b,n=14):
    if not b or len(b)<n+1:return None
    return sum(max(y.h-y.l,abs(y.h-x.c),abs(y.l-x.c)) for x,y in zip(b[-n-1:-1],b[-n:]))/n


def flow(b):
    q=sum(x.q for x in b)
    return sum(2*x.buy-x.q for x in b)/q if q>0 else None


def er(b):
    d=sum(abs(y.c-x.c) for x,y in zip(b,b[1:]))
    return abs(b[-1].c-b[0].c)/d if d else 0.


def clv(b):
    return (2*b.c-b.l-b.h)/(b.h-b.l) if b.h>b.l else 0.


def wick(b,s):
    return ((b.h-max(b.o,b.c)) if s==1 else (min(b.o,b.c)-b.l))/(b.h-b.l) if b.h>b.l else 0.


def rvol(b):
    q=st.median(x.q for x in b[:-1])
    return b[-1].q/q if q>0 else None


def effort(b):
    a=atr(b[:-1]);v=rvol(b)
    return v/(abs(b[-1].c-b[-1].o)/a+.05) if a and v is not None else None


def exhaust(one,five,s):
    """Subset of the same original continuation decisions; no future input."""
    if not one or not five:return None,None
    a=atr(five);p=one[-1];ef=effort(one);f=flow(one[-1:]);f3=flow(one[-3:]);prev=flow(one[-6:-3])
    if not a or None in (ef,f,f3,prev):return None,None
    price=(s*(p.c-one[-16].c)/a>=2.2 and ef>=2.8
           and wick(p,s)>=.45 and er(five[-13:])<=.55)
    extreme=max(b.h for b in one[-6:]) if s==1 else min(b.l for b in one[-6:])
    flip=price and s*f<=-.10 and s*(f3-prev)<=-.25 and .20<=s*(extreme-p.c)/a<=1.
    return price,flip


def sweep(one,a,s):
    if not one or len(one)<32 or not a:return None
    p=one[-1];ref=min(b.l for b in one[-32:-2]) if s==1 else max(b.h for b in one[-32:-2])
    ext=min(b.l for b in one[-2:]) if s==1 else max(b.h for b in one[-2:])
    f,prev,v=flow(one[-1:]),flow(one[-2:-1]),rvol(one[-21:])
    if None in (f,prev,v):return None
    return (.10<=s*(ref-ext)/a<=1.25 and 0<=s*(p.c-ref)/a<=.40 and wick(p,-s)>=.45
            and v>=1.5 and (s*f>=.05 or s*(f-prev)>=.20) and 100*a/p.c>=.22)


def ignition(five,fifteen,s):
    if not five or not fifteen:return None,None
    a=atr(fifteen);p=five[-1];f=flow(five[-1:]);v=rvol(five[-21:])
    if not a or None in (f,v):return None,None
    bound=max(b.h for b in five[-13:-1]) if s==1 else min(b.l for b in five[-13:-1])
    return (0<s*(p.c-bound)/a<=.65 and s*f>=.20 and v>=1.8
            and s*clv(p)>=.40 and 100*a/p.c>=.35),a


def coiled_watch(hist,five,s):
    # 96 prior ATR values plus the current one; never shorten warmup.
    if not hist or not five:return None
    a=atr(hist);baseline=st.median(atr(hist[i-14:i+1]) for i in range(len(hist)-97,len(hist)-1))
    p=hist[-1];v=rvol(hist[-21:]);f=flow(hist[-1:]);f5=flow(five[-1:])
    if not a or not baseline or None in (v,f,f5):return None
    return (a/baseline<=.80 and 100*a/p.c>=.35 and 1.15<=v<=2.5 and
            (s*f>=.12 or s*(f5-f)>=.18 or (abs(p.c-p.o)<.6*a and s*clv(p)>=.30)))


def excursion(path,s):
    base=path[0].o;peak=0.;worst=0.;first=set();touch=set();adverse=False
    for b in path:
        high=s*((b.h if s==1 else b.l)/base-1)*100
        low=s*((b.l if s==1 else b.h)/base-1)*100
        peak=max(peak,high);worst=min(worst,low)
        if low<=-3:adverse=True
        for t in TARGETS:
            if high>=t:
                touch.add(t)
                if not adverse:first.add(t)
    return peak,worst,first,touch


def exit_replay(path,s,a,prior=(),cost=.20):
    """Same path/entry for all policies. Resting stop before target in a tie.

    Updates based on closed bars are activated no sooner than the next
    full minute after their receipt. Stop gaps are adverse open fills.
    """
    base=path[0].o
    signed=lambda p:s*(p-base)/base*100
    end=signed(path[-1].c)
    result={'E0':(end,len(path))}
    if not a or a<=0:return result
    result['E0_ATR_MATCHED']=result['E0']
    for policy in POLICIES[1:]:
        stop=-1.5*a;remaining=1.;gross=0.;best=0.;mfe=0.;pending={};exit_at=set()
        for i,b in enumerate(path):
            if i in pending:stop=max(stop,pending[i])
            op,hi,lo=signed(b.o),signed(b.h if s==1 else b.l),signed(b.l if s==1 else b.h)
            if op<=stop:
                gross+=remaining*op;result[policy]=(gross,i+1);break
            if i in exit_at:
                gross+=remaining*op;result[policy]=(gross,i+1);break
            if lo<=stop:
                gross+=remaining*stop;result[policy]=(gross,i+1);break
            if policy=='E1' and hi>=2.5*a:
                result[policy]=(2.5*a,i+1);break
            if policy=='E2' and remaining==1 and hi>=2*a:
                gross+=a;remaining=.5
                # First locking change is delayed, not assumed before wick.
                pending[i+2]=max(pending.get(i+2,stop),cost+.02)
            best=max(best,signed(b.c));mfe=max(mfe,hi)
            if 0<=b.receipt-b.close<=15000:
                j=i+2
                if policy=='E3' or (policy=='E2' and remaining<1):
                    pending[j]=max(pending.get(j,stop),best-2.5*a)
                if policy=='E4' and best>=a:pending[j]=max(stop,cost+.02)
                if policy=='E5' and signed(b.c)>=.75*a:
                    hist=(list(prior[-21:])+path[max(0,i-20):i+1])[-21:]
                    ef=effort(hist) if len(hist)==21 else None;f=flow([b])
                    if ef is not None and f is not None and ef>=2.8 and wick(b,s)>=.45 and s*f<=-.10:exit_at.add(j)
                if policy=='E6' and i+1==max(1,math.ceil(.3*len(path))) and mfe<.75*a:exit_at.add(j)
        else:result[policy]=(gross+remaining*end,len(path))
    return result


def describe(rows):
    vals=sorted(r['gross'] for r in rows)
    n=len(vals)
    if not n:return dict(n=0)
    k=n//10;trim=vals[k:n-k] if k else vals
    q=st.quantiles(vals,n=4,method='inclusive') if n>1 else [vals[0]]*3
    mfe=sum(r['mfe'] for r in rows)
    excess=[r['marketExcess'] for r in rows if r.get('marketExcess') is not None]
    matched=[r['matchedExcess'] for r in rows if r.get('matchedExcess') is not None]
    return dict(n=n,symbols=len({r['symbol'] for r in rows}),
                meanNet={str(c):round(st.mean(vals)-c,6) for c in (.10,.20,.35)},
                medianNet020=round(st.median(vals)-.20,6),iqr=round(q[2]-q[0],6),
                trimmedNet020=round(st.mean(trim)-.20,6),
                captureRatio=round(sum(vals)/mfe,6) if mfe>0 else None,
                meanGiveback=round(st.mean(r['mfe']-r['gross'] for r in rows),6),
                meanHoldMinutes=round(st.mean(r['hold'] for r in rows),3),
                first={str(t):sum(t in r['first'] for r in rows) for t in TARGETS},
                meanMFE=round(st.mean(r['mfe'] for r in rows),6),
                meanMAE=round(st.mean(r['mae'] for r in rows),6),
                marketExcessN=len(excess),
                marketExcessNet020=round(st.mean(excess)-.20,6) if excess else None,
                matchedExcessN=len(matched),
                matchedExcessNet020=round(st.mean(matched)-.20,6) if matched else None,
                directionalRegime=dict(Counter(r.get('regime','UNKNOWN') for r in rows)))


def robust(rows,h):
    locks={};episodes=[]
    for r in sorted(rows,key=lambda r:(r['anchor'],r['symbol'])):
        if r['anchor']<locks.get(r['symbol'],-1):continue
        locks[r['symbol']]=r['anchor']+h*M;episodes.append(r)
    contrib=Counter()
    for r in episodes:contrib[r['symbol']]+=r['gross']-.20
    top=sorted(contrib,key=lambda k:(-contrib[k],k))
    return dict(raw=describe(rows),episodes=describe(episodes),
                exTop1=describe([r for r in episodes if r['symbol'] not in top[:1]]),
                exTop3=describe([r for r in episodes if r['symbol'] not in top[:3]]),
                excluded=top[:3])


def market_controls(peers,symbol,s,excluded):
    """Same timestamp and horizon, leave-one-out median.

    Matched comparison excludes all same-rule/side signals at this anchor,
    uses prior-known ATR quintile and turnover tertile, at least five peers.
    Missing metadata is never replaced by zero.
    """
    all_values=[p[1] for p in peers if p[0]!=symbol]
    market=s*st.median(all_values) if len(all_values)>=5 else None
    known=[p for p in peers if p[2] is not None and p[3] is not None]
    target=next((p for p in known if p[0]==symbol),None)
    if not target or len(known)<15:return market,None
    def cuts(i,n):
        a=sorted(p[i] for p in known)
        return [a[len(a)*k//n] for k in range(1,n)]
    ca,cv=cuts(2,5),cuts(3,3)
    qa,qv=bisect.bisect_right(ca,target[2]),bisect.bisect_right(cv,target[3])
    matched=[p[1] for p in known if p[0]!=symbol and p[0] not in excluded
             and bisect.bisect_right(ca,p[2])==qa and bisect.bisect_right(cv,p[3])==qv]
    return market,s*st.median(matched) if len(matched)>=5 else None


def direction_regime(btc,t):
    # At an exact minute boundary the final of the just-closed minute
    # is not yet received. Deliberately use the preceding closed minute.
    p=btc.past(t,61,skip=1) if btc else None
    if not p:return 'UNKNOWN'
    returns=[math.log(y.c/x.c) for x,y in zip(p,p[1:])]
    r=sum(returns);sigma=math.sqrt(sum(v*v for v in returns))
    if er(p)<.30 or sigma<=0:return 'RANGE'
    return 'BULL' if r>.8*sigma else 'BEAR' if r<-.8*sigma else 'RANGE'


def records(z,name):
    with z.open('detail/'+name+'.csv') as f:
        yield from csv.DictReader(io.TextIOWrapper(f,encoding='utf-8',newline=''))


def load_series(z,name,step):
    groups=defaultdict(list)
    for r in records(z,'candles_'+name):
        t,recv=int(r['closeMs']),int(r['receivedMs'])
        o,h,l,c,q,buy=(float(r[k]) for k in ('open','high','low','close','quoteVolume','takerBuyQuote'))
        if (t+1)%step or recv<=t or not all(map(math.isfinite,(o,h,l,c,q,buy))) or not 0<l<=min(o,c)<=max(o,c)<=h or not 0<=buy<=q:continue
        groups[r['symbol']].append(Bar(t,recv,o,h,l,c,q,buy))
    return {s:Series(b,step) for s,b in groups.items()}


def audit(z,cohort):
    root=json.loads(z.read('manifest.json'));rt=root.get('runtimeSnapshot',{})
    start,end=rt.get('sessionStartMs'),rt.get('lastScanMs')
    if not rt.get('matchingProcessStart') or not isinstance(start,int) or not isinstance(end,int) or not start<end:raise ValueError('matched runtime session required')
    start+=15*M
    data={tf:load_series(z,tf,step) for tf,step in (('1m',M),('5m',5*M),('15m',15*M))}
    meta=defaultdict(list)
    for r in records(z,'technical'):
        if int(r['recordedMs'])<=int(r['closeMs']):continue
        meta[r['symbol']].append((int(r['recordedMs']),classify(r['symbol'],r.get('contractType'),r.get('underlyingType')),r))
    for rows in meta.values():rows.sort(key=lambda v:v[0])
    mt={s:[v[0] for v in rows] for s,rows in meta.items()}
    def snapshot(sym,t):
        i=bisect.bisect_left(mt.get(sym,()),t)-1
        return meta[sym][i] if i>=0 else None
    candidates=[];coverage=Counter();byrule=Counter()
    def add(rule,sym,s,t,a,ok,absolute=False):
        coverage[rule,'unknown' if ok is None else 'selected' if ok else 'rejected']+=1
        if ok:
            anchor=(t//M+1)*M
            m=snapshot(sym,t)
            if m and m[1]=='CRYPTO':
                candidates.append((rule,sym,s,anchor,a,absolute));byrule[rule]+=1
            else:coverage[rule,'nonCryptoOrMissingMetadata']+=1
    # R12 entries are already exact historical decisions; no WAIT/WATCH fabrication.
    seen=set();r12times=[]
    for r in records(z,'r12'):
        if r['id'] in seen:continue
        seen.add(r['id']);t=int(r['decision']);r12times.append(t)
        if not start<=t<=end or r['direction'] not in ('UP','DOWN'):continue
        rule=r['rule'];sym=r['symbol'];s=1 if r['direction']=='UP' else -1
        if rule.startswith('R7_') and r.get('version')=='r7-forward-v1':
            add(rule,sym,s,t,number(r.get('atr')),True,absolute=True)
            continue
        if rule not in ('R12_2_CONTINUATION','R12_1_SWEEP'):continue
        one=data['1m'].get(sym);five=data['5m'].get(sym)
        p=one.past(t,21) if one else None;f=five.past(t,15,skip=1) if five else None
        a=atr(f)
        if a and p:a=100*a/p[-1].c
        if rule=='R12_1_SWEEP':add('ORIG_SWEEP',sym,s,t,a,True);continue
        add('ORIG_CONT',sym,s,t,a,True);add('PURE_INV',sym,-s,t,a,True)
        price,flip=exhaust(p,f,s)
        add('EXH_PRICE',sym,-s,t,a,price);add('EXH_FLOW',sym,-s,t,a,flip)
        # Additional, separately named delayed-feature ablation. R12 normally
        # decides within 15 seconds; both use the SAME next-minute entry.
        deadline=t//M*M+15000
        if t<=deadline:
            dp=one.past(deadline,21) if one else None
            df=five.past(deadline,15,skip=1) if five else None
            da=atr(df)
            if da and dp:da=100*da/dp[-1].c
            price,flip=exhaust(dp,df,s)
            add('EXH_PRICE_15S',sym,-s,deadline,da,price)
            add('EXH_FLOW_15S',sym,-s,deadline,da,flip)
    # Each one-minute trigger has a fixed 15s observation deadline. Entry next
    # full minute after decision, not the already-open minute.
    for sym,one in data['1m'].items():
        five=data['5m'].get(sym);fifteen=data['15m'].get(sym)
        if not five or not fifteen:continue
        armed={}
        for b in one.b:
            t=b.close+15000
            if not start<=t<=end or b.receipt>t:continue
            m=snapshot(sym,t)
            if not m or m[1]!='CRYPTO':continue
            f=five.past(t,15,skip=1);a=atr(f)
            p=one.past(t,32)
            for s in (1,-1):
                add('SWEEP_RECLAIM',sym,s,t,100*a/b.c if a else None,sweep(p,a,s))
            if (b.close+1)%(5*M):continue
            f=five.past(t,21);g=fifteen.past(t,15,skip=1)
            # Watch may remain armed only after a causal 15m close.
            if (b.close+1)%(15*M)==0:
                hist=fifteen.past(t,111)
                for s in (1,-1):
                    w=coiled_watch(hist,f,s)
                    coverage['COILED_WATCH','unknown' if w is None else 'selected' if w else 'rejected']+=1
                    if w:armed[s]=t
            for s in (1,-1):
                trigger,a=ignition(f,g,s)
                add('IGNITION_UNCOILED',sym,s,t,100*a/b.c if a else None,trigger)
                watch_known=s in armed and t-armed[s]<=60*M
                # If long ATR median unavailable, an absent watch is unknown.
                known=fifteen.past(t,111) is not None
                add('COILED_TRIGGER',sym,s,t,100*a/b.c if a else None,
                    trigger and watch_known if trigger is not None and (watch_known or known) else None)
    groups=defaultdict(list);censored=Counter();signal_symbols=defaultdict(set)
    for rule,sym,s,anchor,a,absolute in candidates:signal_symbols[rule,s,anchor].add(sym)
    previous_anchor=None;peer_cache={}
    for rule,sym,s,anchor,a,absolute in sorted(candidates,key=lambda r:r[3]):
        if anchor!=previous_anchor:peer_cache={};previous_anchor=anchor
        one=data['1m'].get(sym)
        regime=direction_regime(data['1m'].get('BTCUSDT'),anchor-M)
        for h in HORIZONS:
            if anchor+h*M-1>end:censored[rule,h,'session_tail']+=1;continue
            path=one.path(anchor,h) if one else None
            if not path:censored[rule,h,'missing_path']+=1;continue
            peak,worst,first,touch=excursion(path,s)
            # Used only by later close-triggered exits, not at entry.
            prior=one.past(anchor+15000,21) or []
            if h not in peer_cache:
                peers=[]
                for peer,series in data['1m'].items():
                    m=snapshot(peer,anchor-M)
                    if not m or m[1]!='CRYPTO' or anchor-M-m[0]>8*M:continue
                    ret=series.return_pct(anchor,h)
                    if ret is None:continue
                    peers.append((peer,ret,number(m[2].get('atr5mPct')),number(m[2].get('turnover24h'))))
                peer_cache[h]=peers
            market,matched=market_controls(peer_cache[h],sym,s,signal_symbols[rule,s,anchor])
            risk=100*a/path[0].o if absolute and a else a
            for policy,(gross,hold) in exit_replay(path,s,risk,prior).items():
                groups[rule,s,h,policy].append(dict(symbol=sym,anchor=anchor,gross=gross,mfe=peak,mae=worst,first=first,hold=hold,regime=regime,
                    marketExcess=gross-market if policy in ('E0','E0_ATR_MATCHED') and market is not None else None,
                    matchedExcess=gross-matched if policy in ('E0','E0_ATR_MATCHED') and matched is not None else None))
    output=[]
    for (rule,s,h,policy),rs in sorted(groups.items()):
        output.append(dict(rule=rule,direction='LONG' if s==1 else 'SHORT',assetGroup='CRYPTO',
                           horizon=h,entryRule='NEXT_1M_OPEN',exitPolicy=policy,**robust(rs,h)))
    return dict(schema=CONTRACT,cohort=cohort,sessionStartAfterWarmup=start,sessionEnd=end,
                exactCommit=rt.get('commit'),r12Ids=len(seen),r12DecisionRange=[min(r12times),max(r12times)] if r12times else None,
                plannedTrialCountM=len(set(RULES)|{r[0] for r in candidates})*2*len(HORIZONS)*len(POLICIES),
                trialCountM=len(groups),costScenarios=[.10,.20,.35],
                coverage=[dict(rule=r,status=k,n=v) for (r,k),v in sorted(coverage.items())],
                censored=[dict(rule=r,horizon=h,reason=k,n=v) for (r,h,k),v in sorted(censored.items())],
                groups=output,blocked={'RUNNER_A':'72 causal hourly beta-fit bars not supplied by DETAIL rolling 24h',
                                      'RUNNER_B':'requires Runner A and aligned OI/funding',
                                      'SWING_A_B':'requires 200+ causal 4h bars, daily context, OI and actual funding history',
                                      'E7':'WATCH transitions lack event-level timestamps in DETAIL'},
                notes=['Discovery only. Same inputs as existing audits, not independent holdout.',
                       'Price/flow arms without live spread, OI or book enrichment are price-only variants. No claim of executable fills.',
                       'ORIG_CONT/PURE_INV matched to real R12 READY decisions. EXH arms are conditional subsets. Original spread does not establish inverse-side execution.',
                       'EXH_*_15S uses a fixed 15s feature receipt deadline, retaining the original next-minute entry; never treats backfilled features as known at original decision.',
                       'E0-E6 use complete horizons and fixed percentage initial ATR. The partial runner uses 50% at 2ATR; other rule-specific structural exits are not implemented.',
                       'Compare E1-E6 against E0_ATR_MATCHED, which is the identical ATR-available entry cohort. E0 includes entries missing causal ATR.',
                       'Non-overlap locks per symbol/side/rule/horizon for the full horizon. Top coins ranked by cohort net contribution. No statistical significance claimed.',
                       'E0 excess subtracts signed median same-timestamp crypto return, leave-one-out. Matched control requires five non-signal peers in same prior ATR quintile and turnover tertile. Excess is not a hedged trade.',
                       'Directional regime uses prior 60m BTC realized log-return scale and efficiency; 7-day volatility regime, beta fit, bootstrap CI and funding need additional history.'])


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('zip',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--cohort',required=True)
    a=p.parse_args()
    with zipfile.ZipFile(a.zip) as z:r=audit(z,a.cohort)
    with a.output.open('x',encoding='utf8') as f:json.dump(r,f,ensure_ascii=True,separators=(',',':'))
    print('Replay',a.cohort,'groups',len(r['groups']),'R12 IDs',r['r12Ids'])
