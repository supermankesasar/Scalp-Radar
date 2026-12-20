"""Prospective R7 hypotheses. Closed Binance candles, no I/O or order logic.

All rules are experimental, frozen; separate PRICE_PATH and BOOK comparator
are persisted by RadarR12. No R08 ranking changes.
"""
import math
from statistics import median,mean
from filters import r12

VERSION='r7-forward-v1'
M=60000
RULES=('FLOW_REVERSAL','COIL_FLOW','EARLY_BREAK','COILED_BREAK',
       'SWEEP_RECLAIM','EXHAUSTION','RUNNER_RECLAIM')


def flow(rows):
    q=sum(r[6] for r in rows)
    return sum(2*r[7]-r[6] for r in rows)/q if q>0 else None


def rvol(rows):
    q=median(r[6] for r in rows[:-1])
    return rows[-1][6]/q if q>0 else None


def clv(r):
    return (2*r[4]-r[2]-r[3])/(r[2]-r[3]) if r[2]>r[3] else 0.


def wick(r,s):
    return ((r[2]-max(r[1],r[4])) if s==1 else (min(r[1],r[4])-r[3]))/(r[2]-r[3]) if r[2]>r[3] else 0.


def aggregate(rows):
    return (rows[-1][0],rows[0][1],max(r[2] for r in rows),min(r[3] for r in rows),
            rows[-1][4],sum(r[5] for r in rows),sum(r[6] for r in rows),
            sum(r[7] for r in rows),sum(r[8] for r in rows))


def hourly_beta(coin,btc):
    if len(coin)<73 or len(btc)<73:return None
    a,b=coin[-73:],btc[-73:]
    if [x[0] for x in a]!=[x[0] for x in b]:return None
    x=[math.log(v[4]/u[4]) for u,v in zip(b,b[1:])]
    y=[math.log(v[4]/u[4]) for u,v in zip(a,a[1:])]
    mx,my=mean(x),mean(y);den=sum((v-mx)**2 for v in x)
    if den<1e-12:return None
    beta=sum((u-mx)*(v-my) for u,v in zip(x,y))/den
    residual=[v-beta*u for u,v in zip(x,y)]
    rs=sum(residual[-4:]);prior=[sum(residual[i:i+4]) for i in range(0,len(residual)-4,4)]
    return beta,rs,math.sqrt(mean(v*v for v in prior))


def ema(values,n):
    a=2/(n+1);v=mean(values[:n])
    for x in values[n:]:v+=(x-v)*a
    return v


class Forward:
    def __init__(self):
        self.watch={};self.legs={};self.last={}

    def prune(self,cut,symbols):
        for d,ttl in ((self.watch,60*M),(self.legs,240*M),(self.last,60*M)):
            for k,v in list(d.items()):
                stamp=v[0] if isinstance(v,tuple) else v
                if k[0] not in symbols or cut-stamp>ttl:del d[k]

    def select(self,symbol,cut,one,five,fifteen,hourly,btc_hourly):
        """Return (rule,direction) and per-rule coverage.

        Higher timeframe inputs exclude the in-flight bar. The latest 5m
        and 15m close is aggregated from contiguous, already received 1m
        closes when necessary, so native closing-packet order cannot erase
        the newest trigger.
        """
        out=[];coverage={}
        def result(rule,s,selected):
            key=(rule,'UP' if s==1 else 'DOWN')
            coverage[key]='unknown' if selected is None else 'trigger' if selected else 'rejected'
            if selected:out.append(key)
        if not r12.contiguous(one,M,cut) or len(one)<61:return out,coverage
        p=one[-1];a=r12.atr(five) if len(five)>=15 else None
        f1,f5,f15,f60=(flow(one[-n:]) for n in (1,5,15,60))
        v1=rvol(one[-21:])
        for s in (1,-1):
            sweep=None;exh=None
            if a and f1 is not None and v1 is not None:
                ref=min(r[3] for r in one[-32:-2]) if s==1 else max(r[2] for r in one[-32:-2])
                extreme=min(r[3] for r in one[-2:]) if s==1 else max(r[2] for r in one[-2:])
                prev=flow(one[-2:-1])
                if prev is not None:
                    sweep=(.10<=s*(ref-extreme)/a<=1.25 and 0<=s*(p[4]-ref)/a<=.4
                           and wick(p,-s)>=.45 and v1>=1.5 and (s*f1>=.05 or s*(f1-prev)>=.20)
                           and 100*a/p[4]>=.22)
                a1=r12.atr(one[:-1]);f3,prev3=flow(one[-3:]),flow(one[-6:-3])
                if a1 and f3 is not None and prev3 is not None:
                    # Fade direction s = - impulse direction. Keep price
                    # expansion / exhaustion and flow reversal distinct from
                    # blindly inverting continuation.
                    effort=v1/(abs(p[4]-p[1])/a1+.05)
                    impulse=-s
                    exh=(impulse*(p[4]-one[-16][4])/a>=2.2 and effort>=2.8
                         and wick(p,impulse)>=.45 and s*f1>=.10 and s*(f3-prev3)>=.25)
            result('SWEEP_RECLAIM',s,sweep);result('EXHAUSTION',s,exh)
        if (cut+1)%(5*M):return out,coverage
        current=aggregate(one[-5:])
        fives=five+[current] if five and five[-1][0]==cut-5*M else []
        if not fives or len(fives)<21:
            for s in (1,-1):
                for rule in RULES[0:4]+('RUNNER_RECLAIM',):result(rule,s,None)
            return out,coverage
        a5=r12.atr(five);v5=rvol(fives[-21:]);a15=r12.atr(fifteen) if len(fifteen)>=15 else None
        if (cut+1)%(15*M)==0 and len(fifteen)>=110 and fifteen[-1][0]==cut-15*M:
            hist=fifteen+[aggregate(one[-15:])]
            # Same 96 trailing ATR observations; no future or shortened
            # median. Use Wilder ATR with fixed trailing 15-bar windows.
            atrs=[r12.atr(hist[i-14:i+1]) for i in range(len(hist)-97,len(hist)-1)]
            baseline=median(atrs);cur=r12.atr(hist);v15=rvol(hist[-21:])
            if baseline>0 and cur and v15 is not None and f15 is not None and f5 is not None:
                for s in (1,-1):
                    if cur/baseline<=.80 and 100*cur/p[4]>=.35 and 1.15<=v15<=2.50 and (s*f15>=.12 or s*(f5-f15)>=.18 or (abs(hist[-1][4]-hist[-1][1])<.6*cur and s*clv(hist[-1])>=.30)):
                        self.watch[symbol,s]=cut
        for s in (1,-1):
            flowrev=coil=early=None
            if a5 and None not in (f5,f15,f60,v5):
                body=s*(current[4]-current[1])/a5
                no_chase=abs(current[4]/current[1]-1)*100<=max(1,2.5*100*a5/current[4])
                flowrev=no_chase and s*f60<=-.05 and s*f5>=.20 and v5>=1.2 and body>=.30
                # Compression vs prior 20-bar median range, then flow wakes.
                typical=median(x[2]-x[3] for x in five[-20:])
                coil=(typical>0 and current[2]-current[3]<=typical and v5>=1.
                      and s*f5>=.15 and s*(f5-f15)>=.10 and no_chase)
            bound=max(r[2] for r in five[-12:]) if s==1 else min(r[3] for r in five[-12:])
            if a15 and f5 is not None and v5 is not None:
                early=(0<s*(p[4]-bound)/a15<=.65 and s*f5>=.20 and v5>=1.8
                       and s*clv(current)>=.40 and 100*a15/p[4]>=.35)
            result('FLOW_REVERSAL',s,flowrev);result('COIL_FLOW',s,coil);result('EARLY_BREAK',s,early)
            known=len(fifteen)>=110
            result('COILED_BREAK',s,early and 0<=cut-self.watch.get((symbol,s),-10**18)<=60*M if early is not None and known else None)
            # Runner variant: a causal retained breakout, retracement then
            # flow reacceleration; hourly beta uses 72 full historical returns.
            key=(symbol,s);runner=None
            leg=self.legs.get(key)
            if leg and a15:
                t,base,peak=leg
                if cut-t<=240*M:
                    peak=max(peak,current[2]) if s==1 else min(peak,current[3])
                    self.legs[key]=(t,base,peak)
                    length=s*(peak-base)
                    pb=s*(peak-p[4])/length if length>0 else -1
                    if pb>.618:del self.legs[key]
                    elif len(hourly)>=73 and len(btc_hourly)>=73 and f15 is not None and f5 is not None:
                        beta=hourly_beta(hourly,btc_hourly)
                        recent=ema([x[4] for x in fives],21)
                        runner=(beta is not None and length>=1.5*a15 and .15<=pb<=.50
                                and s*(p[4]-recent)>0 and s*(hourly[-1][4]-ema([x[4] for x in hourly],21))>0
                                and s*beta[1]>.5*beta[2] and s*f15>=.08 and s*(f5-f15)>0
                                and s*(p[4]-recent)<=.60*a15 and 100*a15/p[4]>=.40)
            if early:
                base=min(r[3] for r in five[-12:]) if s==1 else max(r[2] for r in five[-12:])
                peak=current[2] if s==1 else current[3]
                if not leg:self.legs[key]=(cut,base,peak)
            result('RUNNER_RECLAIM',s,runner)
        return out,coverage
