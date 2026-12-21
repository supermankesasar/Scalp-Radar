"""HOME-only exploratory pattern & exit research. No orders or production writes.
All returns are price percentage points; 10x ROE is a linear margin scenario.
Uses immutable DETAIL, one candle/feature cache, existing recorded formula cohorts.
"""
from __future__ import annotations
import argparse,csv,hashlib,json,math,sys,time,zipfile
from pathlib import Path
from collections import Counter,defaultdict
from functools import lru_cache
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from research.shadow_replay import load_series,M
from research import lab_grid as lg, office_batch as ob
from research.matched_trial_audit import PeerPanel,block_test,by
from research.home_candle_structure import add_c7

HORIZONS=(5,15,30,60,120)
TPS=(2.,2.2,2.5,3.,5.,8.,10.,15.,20.,25.,30.)
SLS=(.75,1.,1.5,2.)
WINDOWS=(30,60,120,240)
WIDTHS=(2.8,3.5,4.5,6.)
ZONES=(.10,.20)
COSTS={"maker_maker":.04,"taker_taker":.10,"taker_slippage":.20,"maker_bnb_sensitivity":.036,"taker_bnb_sensitivity":.09}
# Model assumptions, not live exchange charges. Funding, tier and liquidation unknown.
LEVERAGE=10.;ROE_GOAL=20.;BLOCK=240*M;MIN_N=30
REP={(15,2.2,1.),(60,3.,1.5),(120,5.,2.)}
DIRS=("LONG","SHORT")

def roe(gross,cost=0.):return LEVERAGE*(np.asarray(gross)-cost)
def breakeven(tp,sl,cost):
    return (sl+cost)/(tp+sl) if tp+sl>0 and tp>cost else None
def wilson(k,n):
    if n<MIN_N:return (None,None,None)
    z=1.96;p=k/n;d=1+z*z/n;c=(p+z*z/(2*n))/d
    a=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return (p,max(0.,c-a),min(1.,c+a))
def first(x):
    a=x.argmax(axis=1)
    return np.where(x.any(axis=1),a,x.shape[1])

class Features:
    """Box windows exclude current bar; all past and current receipts must be known."""
    def __init__(self,series):
        self.b=series.b
        self.t=np.asarray([v.close for v in self.b],np.int64)
        self.r=np.asarray([v.receipt for v in self.b],np.int64)
        self.x=np.asarray([(v.o,v.h,v.l,v.c,v.q,v.buy) for v in self.b],np.float64)
        self.run=np.asarray(series.run)
        self._windows={}
    def window(self,n):
        if n in self._windows:return self._windows[n]
        size=len(self.t);o,h,l,c,q,buy=self.x.T
        out={k:np.full(size,np.nan) for k in ("high","low","width","er","drift","atr","rvol","flow","ret5","upper_touches","lower_touches","position","room_long","room_short")}
        regime=np.full(size,"UNKNOWN",dtype="U18")
        if size<=n:self._windows[n]=(out,regime);return out,regime
        sw=np.lib.stride_tricks.sliding_window_view
        i=np.arange(n,size);hw=sw(h,n)[:-1];lw=sw(l,n)[:-1];cw=sw(c,n)[:-1]
        high=hw.max(1);low=lw.min(1);span=high-low
        good=(self.run[i-n]>=n+1)&(sw(self.r,n)[:-1].max(1)<=self.r[i])&(self.r[i]>self.t[i])&(self.r[i]-self.t[i]<=60000)&(span>0)
        div=lambda a,b:np.divide(a,b,out=np.full(np.shape(a),np.nan),where=b>0)
        width=100*div(span,c[i]);er=div(abs(cw[:,-1]-cw[:,0]),abs(np.diff(cw,axis=1)).sum(1))
        er=np.nan_to_num(er,nan=0.);drift=div(cw[:,-1]-cw[:,0],span)
        tr=np.maximum(h-l,np.maximum(abs(h-np.r_[o[0],c[:-1]]),abs(l-np.r_[o[0],c[:-1]])))
        atr=100*div(sw(tr,14)[:-1].mean(1)[n-14:],c[i])
        ub=hw>=high[:,None]-.15*span[:,None];lb=lw<=low[:,None]+.15*span[:,None]
        def episodes(a):return a[:,0].astype(int)+(a[:,1:]&~a[:,:-1]).sum(1)
        u,lw_count=episodes(ub),episodes(lb)
        rvol=div(q[i],sw(q,n)[:-1].mean(1));flow=div(2*buy[i]-q[i],q[i])
        pos=div(c[i]-low,span)
        cols=(high,low,width,er,drift,atr,rvol,flow,100*(c[i]/c[i-5]-1),u,lw_count,pos,100*(high/c[i]-1),100*(1-low/c[i]))
        for k,v in zip(out,cols):out[k][i[good]]=v[good]
        # Liquidity proxy only: no spread assumption from candles.
        liquid=sw(q,n)[:-1].mean(1)>=1000
        shock=(100*(h[i]/o[i]-1)>5)|(100*(1-l[i]/o[i])>5)
        tidy=(er<=.35)&(abs(drift)<=.45)&(u>=2)&(lw_count>=2)
        rg=np.full(len(i),"CHAOTIC",dtype="U18")
        rg[tidy&(width<2.8)]="SIDEWAYS_NARROW"
        rg[tidy&(width>=2.8)]="SIDEWAYS_WIDE"
        rg[(er>=.40)&(drift>=.45)]="TRENDING_UP"
        rg[(er>=.40)&(drift<=-.45)]="TRENDING_DOWN"
        rg[~liquid]="LOW_LIQUIDITY";rg[shock]="EXTREME_SHOCK"
        regime[i[good]]=rg[good]
        self._windows[n]=(out,regime);return out,regime
    def at(self,decision,n=60):
        # Most recent whole-minute close; no substitution of stale data.
        t=decision//M*M-1
        j=np.searchsorted(self.t,t)
        if j==len(self.t) or self.t[j]!=t or self.r[j]>decision:return None,"UNKNOWN"
        cols,rg=self.window(n)
        return {k:float(v[j]) for k,v in cols.items()},str(rg[j])

def range_groups(symbol,F,asof,groups,coverage):
    o,h,l,c,q,buy=F.x.T
    for n in WINDOWS:
        cols,reg=F.window(n)
        for label,num in zip(*np.unique(reg,return_counts=True)):coverage[f"window{n}:{label}"]+=int(num)
        for width in WIDTHS:
            for zone in ZONES:
                for direction,sign in (("LONG",1),("SHORT",-1)):
                    pos=cols["position"];lo=cols["low"];hi=cols["high"]
                    tail=np.divide((np.minimum(o,c)-l) if sign==1 else (h-np.maximum(o,c)),h-l,out=np.zeros(len(o)),where=h>l)
                    room=cols["room_long"] if sign==1 else cols["room_short"]
                    edge=(pos>=0)&(pos<=zone) if sign==1 else (pos<=1)&(pos>=1-zone)
                    reclaim=(l<lo)&(c>=lo) if sign==1 else (h>hi)&(c<=hi)
                    reject=(tail>=.30)&(sign*(c-o)>0)
                    base=(reg=="SIDEWAYS_WIDE")&(cols["width"]>=width)&(room>=2.2)&edge&reject&(F.r<asof)
                    # Original setup geometry preserved when testing inverse.
                    for variant,mask in (("RAW",base),("SWEEP_CONFIRM",base&reclaim)):
                        rule=f"C6_{variant}_W{n}_R{width:g}_Z{zone:g}"
                        for j in np.flatnonzero(mask):
                            groups[("home_ohlcv","home-range-v1",rule)].append((symbol,int(F.r[j]),direction,float(cols["atr"][j]),float(lo[j]),float(hi[j]),n))

class PricePanel:
    """Shared native arrays, then vectorized paths assembled once per group/delay."""
    def __init__(self,data,asof):
        self.data=data;self.asof=asof;self.features={};self.sid={s:i for i,s in enumerate(sorted(data))}
    def feature(self,s):
        if s not in self.features:self.features[s]=Features(self.data[s])
        return self.features[s]
    def bundle(self,rows,delay=0,maxh=120):
        n=len(rows);arr=np.full((n,maxh,4),np.nan,np.float32);raw=np.full((n,maxh,2),np.nan,np.float32)
        rec=np.full((n,maxh),np.iinfo(np.int64).max,np.int64)
        ready=np.zeros((n,maxh),bool);base=np.full(n,np.nan);anchors=np.array([(r[1]//M+1+delay)*M for r in rows],np.int64)
        group=defaultdict(list)
        for i,r in enumerate(rows):group[r[0]].append(i)
        for s,rr in group.items():
            F=self.feature(s);data=self.data[s];rr=np.asarray(rr)
            idx=np.asarray([data.idx.get(int(anchors[k])+M-1,-1) for k in rr])
            safe=np.maximum(0,idx)
            mat=np.minimum(safe[:,None]+np.arange(maxh),len(F.t)-1)
            v=F.x[mat];p=v[:,0,0];base[rr]=p
            arr[rr]=100*(v[:,:,:4]/p[:,None,None]-1)
            raw[rr]=v[:,:,4:6];rec[rr]=F.r[mat]
            ready[rr]=(idx[:,None]>=0)&(F.run[safe,None]>np.arange(maxh))&(np.maximum.accumulate(F.r[mat],axis=1)<=self.asof)&(anchors[rr,None]+(np.arange(maxh)+1)*M-1<self.asof)
        return arr,raw,rec,ready,base,anchors

def signed(arr,side):
    if side==1:return tuple(arr[:,:,j] for j in (0,1,2,3))
    return tuple(-arr[:,:,j] for j in (0,2,1,3))

def barrier(path,tp,sl,h):
    op,hi,lo,cl=(v[:,:h] for v in path);n=len(op)
    tp=np.broadcast_to(np.asarray(tp),(n,));sl=np.broadcast_to(np.asarray(sl),(n,))
    ti=first(hi>=tp[:,None]);si=first(lo<=-sl[:,None])
    x=np.arange(n);k=np.minimum(np.minimum(ti,si),h-1)
    gross=np.where(si< h,np.minimum(op[x,k],-sl),cl[:,-1])
    gross=np.where((ti<si)&(ti<h),tp,gross)
    state=np.where((si==ti)&(si<h),4,np.where((si<=ti)&(si<h),3,np.where(ti<h,2,1)))
    valid=np.isfinite(tp)&np.isfinite(sl)&(tp>0)&(sl>0)
    return np.where(valid,gross,np.nan),np.where(valid,state,0)

def partial(path,receipts,anchors,tp1,tp2,sl,h,fraction=.5,be=.20,trail=1.,details=False):
    """SL-first at TP1; contingent TP2 and BE/trail activate only after TP1 receipt.
    Each close update goes into a receipt-indexed event slot. No same-bar trail."""
    op,hi,lo,cl=(v[:,:h] for v in path);n=len(op)
    tp1=np.broadcast_to(np.asarray(tp1),(n,));tp2=np.broadcast_to(np.asarray(tp2),(n,));sl=np.broadcast_to(np.asarray(sl),(n,));trail=np.broadcast_to(np.asarray(trail),(n,))
    result=np.zeros(n);active=np.ones(n,bool);runner=np.zeros(n,bool);state=np.ones(n,np.uint8)
    stop=-sl.copy();activate=np.full(n,np.iinfo(np.int64).max,np.int64)
    updates=np.full((n,h),-np.inf,np.float32)
    for j in range(h):
        start=anchors+j*M
        stop=np.maximum(stop,updates[:,j])
        armed=runner&(activate<=start)
        hitSL=active&(lo[:,j]<=stop)
        target=np.where(runner,tp2,tp1)
        hitTP=active&(~runner|armed)&(hi[:,j]>=target)
        both=hitSL&hitTP
        fill=np.minimum(op[:,j],stop)
        result[hitSL]=np.where(runner[hitSL],fraction*tp1[hitSL]+(1-fraction)*fill[hitSL],fill[hitSL])
        state[hitSL]=np.where(both[hitSL],4,3);active[hitSL]=False
        finish=active&runner&hitTP
        result[finish]=fraction*tp1[finish]+(1-fraction)*tp2[finish];state[finish]=2;active[finish]=False
        fresh=active&~runner&hitTP
        runner[fresh]=True;activate[fresh]=receipts[fresh,j]
        # The original SL remains until receipt-gated update; cannot tighten against
        # same-bar wick; delayed close cannot leak through a newer receipt.
        due=np.full(n,h,dtype=np.int64)
        eligible=active&runner
        due[eligible]=np.maximum(j+1,(np.maximum(receipts[eligible,j],activate[eligible])-anchors[eligible]+M-1)//M)
        upd=active&runner&(due<h)
        k=np.flatnonzero(upd)
        if len(k):np.maximum.at(updates,(k,due[k].astype(int)),np.maximum(be,cl[k,j]-trail[k]))
    result[active]=np.where(runner[active],fraction*tp1[active]+(1-fraction)*cl[active,-1],cl[active,-1])
    valid=np.isfinite(tp1)&~np.isnan(tp2)&np.isfinite(sl)&np.isfinite(trail)&(trail>0)&(tp1>0)&(tp2>tp1)&(sl>0)
    values=(np.where(valid,result,np.nan),np.where(valid,state,0))
    return (*values,runner&valid) if details else values

def box_breakout_exit(path,raw,rec,anchors,tp,sl,bound,h):
    """Adverse box close with 1.5x prior 5-bar volume; receipt-gated next open."""
    op,hi,lo,cl=(v[:,:h] for v in path);n=len(op)
    tp=np.broadcast_to(np.asarray(tp),(n,));sl=np.broadcast_to(np.asarray(sl),(n,));bound=np.asarray(bound)
    x,state=barrier(path,tp,sl,h)
    end=np.minimum(first(hi>=tp[:,None]),first(lo<=-sl[:,None]))
    for j in range(5,h-1):
        mean=raw[:,j-5:j,0].mean(1)
        known=(rec[:,j-5:j]<=rec[:,j,None]).all(1)
        ok=np.isfinite(x)&known&(mean>0)&(raw[:,j,0]>=1.5*mean)&(cl[:,j]<-bound)
        when=np.maximum(j+1,(rec[:,j]-anchors+M-1)//M)
        m=ok&(when<h)&(when<end)
        if m.any():
            k=np.flatnonzero(m);x[k]=op[k,when[k].astype(int)];state[k]=6;end[k]=when[k]
    return x,state

def structure_exit(path,raw,rec,anchors,tp,sl,h,initial_rvol):
    """Close-confirmed, volume-associated reversal; execute at first later known open."""
    op,hi,lo,cl=(v[:,:h] for v in path)
    x,state=barrier(path,tp,sl,h)
    ti=first(hi>=tp);si=first(lo<=-sl);end=np.minimum(ti,si)
    flow=np.divide(2*raw[:,:h,1]-raw[:,:h,0],raw[:,:h,0],out=np.full_like(raw[:,:h,0],np.nan),where=raw[:,:h,0]>0)
    # Relative candle quote notional versus previous 5 known path bars, not future.
    for j in range(5,h-1):
        mean=raw[:,j-5:j,0].mean(axis=1)
        ok=(mean>0)&(raw[:,j,0]>=1.5*mean)&(cl[:,j]<cl[:,j-1])&(cl[:,j]<cl[:,j-2])&(flow[:,j]*initial_rvol<-.15)
        # For shorts initial_rvol is -1, hence flow confirmation flips.
        when=np.maximum(j+1,(rec[:,j]-anchors+M-1)//M)
        m=ok&(when<h)&(when<end)
        if m.any():
            k=np.flatnonzero(m);x[k]=op[k,when[k].astype(int)];state[k]=6;end[k]=when[k]
    return x,state

def nonoverlap(rows,anchors,valid,h,sid):
    ids=np.asarray([sid[r[0]] for r in rows],np.int64)
    return ob.choose_nonoverlap(ids,anchors,valid,h)

def metrics(x,state,mfe,mae,anchors,sl=None,tp=None):
    n=len(x)
    if not n:return {"n":0,"eligible":False}
    pos=x[x>0];neg=x[x<0];net=x-COSTS["taker_slippage"]
    order=np.argsort(anchors,kind="stable")
    # Diagnostic unweighted additive price/R scenario, not real portfolio equity.
    equity=np.r_[0.,np.cumsum(roe(net[order]))]
    trim=lambda q:float(np.mean(np.sort(x)[:max(1,n-int(math.ceil(q*n)))]))
    return {"n":n,"eligible":n>=MIN_N,"gross":float(np.mean(x)),
            "price_move_pct_gross":float(np.mean(x)),"roe_10x_gross_pct":float(np.mean(roe(x))),
            "roe_10x_net_est_pct":float(np.mean(roe(x,COSTS["taker_slippage"]))),
            **{"roe_net_"+k:float(np.mean(roe(x,v))) for k,v in COSTS.items()},
            "win_rate":float(np.mean(x>0)),"net_positive_rate":float(np.mean(net>0)),
            "goal_20roe_rate":float(np.mean(roe(net)>=ROE_GOAL)),
            "profit_factor":float(pos.sum()/-neg.sum()) if len(neg) else None,
            "net_profit_factor":float(net[net>0].sum()/-net[net<0].sum()) if np.any(net<0) else None,
            "actual_rr":float(pos.mean()/-neg.mean()) if len(pos) and len(neg) else None,
            "median_mfe":float(np.median(mfe)),"median_mae":float(np.median(mae)),
            "trim_top1_gross":trim(.01),"trim_top5_gross":trim(.05),
            "ambiguous_rate":float(np.mean(state==4)),
            "liquidation_risk_flag_rate":float(np.mean(mae<=-8.)), # full path stress proxy, not actual liquidation
            "additive_roe_drawdown_diagnostic":float(np.max(np.maximum.accumulate(equity)-equity)),
            "r_drawdown_diagnostic":float(np.max(np.maximum.accumulate(equity)-equity)/(LEVERAGE*sl)) if sl is not None else None,
            "break_even_win_rate":breakeven(tp,sl,COSTS["taker_slippage"]) if tp is not None and sl is not None else None}

def continuation(path,raw,rec,anchors,h,first_tp,higher):
    op,hi,lo,cl=(v[:,:h] for v in path);n=len(op)
    t1=first(hi>=first_tp);reach=t1<h
    idx=np.minimum(t1,h-1);i=np.arange(n)
    # If TP2 already touched on TP1 candle, intrabar sequence is not inferred.
    same=reach&((hi[i,idx]>=higher)|(lo[i,idx]<=0))
    # Subsequent observation starts at the first open after TP1's close receipt.
    next_open=np.maximum(idx+1,(rec[i,idx]-anchors+M-1)//M)
    after=np.arange(h)[None,:]>=next_open[:,None]
    good=reach&~same&(next_open<h)
    t2=first(after&(hi>=higher));rev=first(after&(lo<=0))
    win=good&(t2<rev)&(t2<h);reverse=good&(rev<=t2)&(rev<h)
    amb=good&(t2==rev)&(rev<h)
    # Condition at TP1 close, available only at its receipt. Never entry feature.
    volume=raw[i,idx,0];buy=raw[i,idx,1]
    flow=np.divide(2*buy-volume,volume,out=np.full(n,np.nan),where=volume>0)
    tail=hi-first_tp;draw=lo-first_tp
    mfe=np.max(np.where(after,tail,-np.inf),axis=1);mae=np.min(np.where(after,draw,np.inf),axis=1)
    volume_ratio=np.full(n,np.nan)
    k=np.flatnonzero(reach&(idx>=5))
    if len(k):
        prev=idx[k,None]-np.arange(5,0,-1)
        known=(rec[k[:,None],prev]<=rec[k,idx[k],None]).all(1)
        mean=raw[k[:,None],prev,0].mean(1)
        use=known&(mean>0);volume_ratio[k[use]]=volume[k[use]]/mean[use]
    return dict(reach=reach,same=same,good=good,win=win,reverse=reverse,amb=amb,t1=t1,t2=t2,flow=flow,mfe=mfe,mae=mae,rvol=volume_ratio)

def regimes_at(panel,symbols,times):
    ans=np.full(len(times),"UNKNOWN",dtype="U18");by=defaultdict(list)
    for j,s in enumerate(symbols):
        if s in panel.data:by[s].append(j)
    for s,ix in by.items():
        f=panel.feature(s);_,reg=f.window(60);ix=np.asarray(ix)
        tt=(times[ix]//M)*M-1;loc=np.searchsorted(f.t,tt);safe=np.minimum(loc,len(f.t)-1)
        ok=(loc<len(f.t))&(f.t[safe]==tt)&(f.r[safe]<=times[ix])
        ans[ix[ok]]=reg[safe[ok]]
    return ans

def continuation_rows(path,raw,rec,anchors,h,panel=None,rows=None,room=None):
    for t in (2.,2.2,2.5,3.,5.):
        for higher in (3.,5.,8.,10.,15.,20.,25.,30.):
            if higher<=t:continue
            d=continuation(path,raw,rec,anchors,h,t,higher)
            masks=[("ALL",np.ones(len(anchors),bool)),("FLOW_BUY",d["flow"]>=.10),("FLOW_SELL",d["flow"]<=-.10),
                   ("FLOW_NEUTRAL",(d["flow"]>-.10)&(d["flow"]<.10)),("FLOW_MISSING",~np.isfinite(d["flow"])),
                   ("RVOL_HIGH",d["rvol"]>=1.5),("RVOL_LOW",d["rvol"]<1.5),("RVOL_MISSING",~np.isfinite(d["rvol"]))]
            if room is not None:
                remaining=np.asarray(room)-t
                masks.extend((("ROOM_LT2_2",remaining<2.2),("ROOM_GE2_2",remaining>=2.2),("ROOM_UNKNOWN",~np.isfinite(remaining))))
            if panel is not None:
                times=rec[np.arange(len(anchors)),np.minimum(d["t1"],h-1)]
                btc=regimes_at(panel,["BTCUSDT"]*len(times),times)
                coin=regimes_at(panel,[x[0] for x in rows],times)
                masks.extend(("BTC_"+str(v),btc==v) for v in np.unique(btc))
                masks.extend(("TP1_COIN_"+str(v),coin==v) for v in np.unique(coin))
            for label,mask in masks:
                good=d["good"]&mask;n=int(good.sum());k=int((d["win"]&mask).sum());rv=int((d["reverse"]&mask).sum());p,lo,hi=wilson(k,n)
                yield dict(tp1=t,tp2=higher,tp1_condition=label,tp1_hits=int((d["reach"]&mask).sum()),
                           tp1_samebar_excluded=int((d["same"]&mask).sum()),n=n,continuation=k,reverse=rv,censored=n-k-rv,
                           samebar_slfirst=int((d["amb"]&mask).sum()),probability_empirical=p,wilson_low=lo,wilson_high=hi,
                           median_remaining_mfe=float(np.median(d["mfe"][good])) if n else None,
                           median_remaining_mae=float(np.median(d["mae"][good])) if n else None,
                           median_tp2_minutes=float(np.median((d["t2"]-d["t1"])[d["win"]&mask])) if k else None,
                           confidence="EXPLORATORY_UNCALIBRATED" if n>=MIN_N else "INSUFFICIENT_SAMPLE",
                           action="WAIT_VALIDATION")

def peer_outcomes(panel,peers,rows,delay,side,h,tp,sl,runner_fraction=None):
    # Fixed geometry representatives only: known prior ATR/volume, same side/time/exit.
    p=np.full((len(rows),3),np.nan,np.float32);rr=[];idx=[]
    for i,r in enumerate(rows):
        for j,s in enumerate(peers.match(r[0],r[1])):
            rr.append((s,r[1],r[2],None));idx.append((i,j))
    if rr:
        arr,_,rec,valid,_,anchors=panel.bundle(rr,delay,maxh=h)
        if runner_fraction is None:
            x,_=barrier(signed(arr,side),tp,sl,h)
        else:
            x,_=partial(signed(arr,side),rec,anchors,tp,np.inf,sl,h,fraction=runner_fraction)
        x[~valid[:,h-1]]=np.nan
        for (i,j),v in zip(idx,x):p[i,j]=v
    return np.median(p,axis=1)

def family(rule):
    if "|C7_CONFIRM" in rule:return "C7_FILTER"
    if rule.startswith("C6_"):return "C6"
    if rule.startswith("C7_"):return "C7"
    if rule[:2] in ("C1","C2","C3","C4","C5"):return rule[:2]
    return rule.split("_")[0]

class Sink:
    """Streaming CSV output: avoid holding a large grid in RAM."""
    def __init__(self,path):
        self.f=path.open("x",newline="",encoding="utf8");self.writer=None;self.n=0;self.eligible=0
    def add(self,row):
        if self.writer is None:self.writer=csv.DictWriter(self.f,list(row));self.writer.writeheader()
        self.writer.writerow(row);self.n+=1;self.eligible+=int(row.get("eligible",False))
    def close(self):self.f.close()

def write_rows(path,rr):
    # Streaming rows into CSV, fixed schema inferred from first row.
    rr=iter(rr);firstrow=next(rr,None)
    if firstrow is None:path.write_text("",encoding="utf8");return
    with path.open("x",newline="",encoding="utf8") as f:
        w=csv.DictWriter(f,list(firstrow));w.writeheader();w.writerow(firstrow);w.writerows(rr)

def premove(panel,asof,lower):
    """Pre-actionable-shock label. Current bar feature only, shock next available
    entry minute (not a bar already opened by time receipt is known)."""
    counts=defaultdict(Counter)
    for s in panel.data:
        F=panel.feature(s);cols,reg=F.window(30)
        for i in np.flatnonzero((reg!="UNKNOWN")&(F.r>lower)&(F.r<asof)):
            t=(F.r[i]//M+1)*M;j=panel.data[s].idx.get(t+M-1)
            if j is None or F.r[j]>asof or F.t[j]>=asof or F.r[i]>=t:continue
            o,h,l,c,q,buy=F.x[j];up=100*(h/o-1)>5;down=100*(1-l/o)>5
            shock="DUAL" if up and down else "UP" if up else "DOWN" if down else "NO_SHOCK"
            for field,threshold in (("rvol",2.),("flow",.20),("ret5",.5),("atr",.5),("er",.4)):
                v=cols[field][i];label="MISSING" if not np.isfinite(v) else "HIGH" if v>=threshold else "LOW" if v<=-threshold else "MID"
                counts[(field,label,reg[i])][shock]+=1
    return [dict(feature=f,bin=b,regime=r,n=sum(v.values()),up=v["UP"],down=v["DOWN"],dual=v["DUAL"],no_shock=v["NO_SHOCK"],
                 coverage="OHLCV_ONLY: OI, funding, book, spot require causal joined observation") for (f,b,r),v in sorted(counts.items())]

def recall_keys(baseline,c7by):
    exact={(s,t,d) for (s,minute,d),times in c7by.items() for t in times}
    yield "EXACT_DECISION_MS",set(baseline),exact
    yield "NEXT_OPEN_MINUTE",{(s,t//M+1,d) for s,t,d in baseline},set(c7by)

def incremental_recall(panel,baseline,c7by,lower,asof):
    for basis,old,new in recall_keys(baseline,c7by):
        yield from recall_panel(panel,old,new,lower,asof,basis)

def recall_panel(panel,baseline,c7by,lower,asof,basis):
    """Unique actionable entry-minute/symbol/side union. Fixed 2.2/1.0
    same-sample net hurdle; not recall over all unobserved market opportunities."""
    keys=sorted(set(baseline)|set(c7by))
    for original in DIRS:
        kk=[k for k in keys if k[2]==original and (basis!="EXACT_DECISION_MS" or lower<k[1]<asof)]
        if not kk:continue
        rows=[(s,minute if basis=="EXACT_DECISION_MS" else (minute-1)*M,di,None) for s,minute,di in kk]
        old=np.asarray([k in baseline for k in kk]);new=np.asarray([k in c7by for k in kk])
        arr,raw,rec,valid,base,a=panel.bundle(rows,0)
        for ori,side in (("ORIGINAL",1 if original=="LONG" else -1),("INVERSE",-1 if original=="LONG" else 1)):
            path=signed(arr,side)
            for h in HORIZONS:
                keep=nonoverlap(rows,a,valid[:,h-1],h,panel.sid)
                if not len(keep):continue
                p=tuple(v[keep] for v in path);x,state=barrier(p,2.2,1.,h)
                win=roe(x,COSTS["taker_slippage"])>=ROE_GOAL-1e-6
                o=old[keep];n=new[keep];total=int(win.sum());only=int((win&n&~o).sum())
                yield dict(match_basis=basis,original=original,orientation=ori,direction="LONG" if side==1 else "SHORT",horizon=h,
                           union_nonoverlap=len(keep),profitable_union=total,baseline_only=int((win&o&~n).sum()),
                           both=int((win&o&n).sum()),c7_only=only,c7_only_setups=int((n&~o).sum()),
                           incremental_share_of_captured_profitable=only/total if total>=MIN_N else None,
                           status="EXPLORATORY" if total>=MIN_N else "INSUFFICIENT_SAMPLE",policy="TP2.2_SL1_NET_EST_10X")

def market_context(data,start,end):
    """Descriptive common period; require start/end within 5m and >=70% native bars."""
    returns=[];btc=None
    for s,series in data.items():
        rows=[v for v in series.b if start<=v.close<end and v.receipt<=end]
        if len(rows)<2 or rows[0].close-start>5*M or end-rows[-1].close>5*M:continue
        if len(rows)<.70*(end-start)/M:continue
        move=100*(rows[-1].c/rows[0].o-1)
        if not np.isfinite(move):continue
        returns.append(move)
        if s=="BTCUSDT":
            r=np.asarray([math.log(y.c/x.c)*100 for x,y in zip(rows,rows[1:]) if y.close-x.close==M])
            btc={"return_pct":move,"one_minute_log_return_sd_pct":float(np.std(r)) if len(r) else None,"observed":len(rows)}
    return {"startMs":start,"endMs":end,"coins_with_coverage":len(returns),"market_median_return_pct":float(np.median(returns)) if returns else None,"btc":btc}

def evaluate(source,outdir,lower=-1,delays=(0,1,3)):
    start=time.monotonic();outdir=Path(outdir)
    with zipfile.ZipFile(source) as z:
        manifest=json.loads(z.read("detail/manifest.json"));asof=int(manifest["snapshotMs"])
        data=load_series(z,"1m",M);groups,rejected=lg.signals(z);ob.extra_signals(z,groups,rejected)
        ob.challenger_signals(data,groups,rejected,asof);ob.r08_meta_gate(z,groups,rejected)
        ob.extreme_signals(data,groups,rejected,asof)
    if not data:raise ValueError("No observed 1m candles; continue collection")
    panel=PricePanel(data,asof);coverage=Counter()
    # Box generation and all signals share native features; explicit WAIT when no box.
    for s in data:range_groups(s,panel.feature(s),asof,groups,coverage)
    c7events,baseline,c7by=add_c7(data,groups,asof,lower)
    stem=Path(source).stem
    with (outdir/(stem+"-home-c7-events.jsonl")).open("x",encoding="utf8") as f:
        for e in c7events:
            if lower<e["decision"]<asof:f.write(json.dumps(e,allow_nan=False,separators=(",",":"))+"\n")
    # Archive windows may overlap; restrict decisions to later snapshot and purge split.
    first_ms=max(lower,min(F.b[0].close for F in data.values()))
    split=first_ms+(asof-first_ms)//2
    peers=PeerPanel(data);ptest=[];cohorts=Counter();planned=Counter()
    stem=Path(source).stem
    score=Sink(outdir/(stem+"-home-scorecard.csv"));cont=Sink(outdir/(stem+"-home-continuation.csv"))
    for identity,rr in sorted(groups.items()):
        source_name,version,rule=identity
        unique={}
        for row in rr:
            if row[0] in data and lower<row[1]<asof and row[2] in DIRS:unique.setdefault(tuple(row[:3]),row)
        rows=list(unique.values())
        if not rows:continue
        # Stratify recorded formulas by causal per-coin regime. Unknown kept, not imputed.
        strata=defaultdict(list)
        for r in rows:
            F=panel.feature(r[0]);feat,reg=F.at(r[1],r[6] if len(r)>6 else 60)
            strata[(r[2],reg)].append(r)
        for (original,reg),rows in strata.items():
            cohorts[f"{rule}|{original}|{reg}"]+=len(rows)
            if 0 in delays:planned[family(rule)]+=2*(len(REP)+3*len(HORIZONS))
            if len(rows)<MIN_N:
                coverage["subthreshold:raw_cohort"]+=1;continue
            for delay in delays:
                arr,raw,receipt,valid,base,anchors=panel.bundle(rows,delay)
                for orientation,side in (("ORIGINAL",1 if original=="LONG" else -1),("INVERSE",-1 if original=="LONG" else 1)):
                    path=signed(arr,side);direction="LONG" if side==1 else "SHORT"
                    # ATR known at decision (not inferred from future entry open).
                    risk=np.asarray([r[3] if r[3] is not None else (panel.feature(r[0]).at(r[1])[0] or {}).get("atr",np.nan) for r in rows],float)
                    lo=np.asarray([r[4] if len(r)>6 else np.nan for r in rows]);hi=np.asarray([r[5] if len(r)>6 else np.nan for r in rows])
                    box_tp=100*(hi/base-1) if side==1 else 100*(1-lo/base)
                    box_sl=100*(1-lo/base) if side==1 else 100*(hi/base-1)
                    for h in HORIZONS:
                        # Full horizon must be observed for all policies; maturities not cherry picked.
                        for fold,fold_valid in (("DISCOVERY",anchors+h*M<=split),("HOLDOUT",anchors>=split)):
                            ok=valid[:,h-1]&fold_valid
                            keep=nonoverlap(rows,anchors,ok,h,panel.sid)
                            if len(keep)<MIN_N:
                                coverage[f"subthreshold:{fold}:{h}"]+=1;continue
                            p=tuple(v[keep] for v in path);q=raw[keep];rc=receipt[keep];a=anchors[keep];mfe=np.max(p[1][:,:h],axis=1);mae=np.min(p[2][:,:h],axis=1)
                            context=dict(formula=rule,source=source_name,version=version,regime=reg,original=original,orientation=orientation,direction=direction,delay=delay,horizon=h,fold=fold)
                            def record(policy,x,state,tp=None,sl=None,matched=None,runner=None,comparison=None,fraction=None,hurdle=None):
                                v=np.isfinite(x);met=metrics(x[v],state[v],mfe[v],mae[v],a[v],sl,tp)
                                if not met["n"]:return
                                # Uniform field set, missing matched explicitly null.
                                test_id=hashlib.sha256(json.dumps([context,policy],sort_keys=True).encode()).hexdigest()[:24]
                                out=dict(**context,policy=policy,**met,matched_n=0,matched_alpha=None,matched_blocks=0,p_value=None,test_id=test_id,forward_status="NOT_PROMOTED",
                                    runner_activated_rate=None,runner_stop_after_activation_rate=None,runner_profitable_after_activation_rate=None,runner_leg_net_positive_rate=None,runner_leg_BE_or_loss_rate=None,
                                    same_sample_fixed_tp2_2_roe=None,same_sample_net_roe_delta=None,same_sample_fixed_net_pf=None,paired_win_rate=None,paired_loss_rate=None)
                                if runner is not None:
                                    act=runner[v];den=int(act.sum())
                                    out["runner_activated_rate"]=float(act.mean())
                                    if den:
                                        out["runner_stop_after_activation_rate"]=float(np.mean(np.isin(state[v][act],(3,4))))
                                        out["runner_profitable_after_activation_rate"]=float(np.mean(x[v][act]>COSTS["taker_slippage"]))
                                        if fraction is not None and hurdle is not None:
                                            hv=np.broadcast_to(np.asarray(hurdle),x.shape)[v][act]
                                            leg=(x[v][act]-fraction*hv)/(1-fraction)
                                            out["runner_leg_net_positive_rate"]=float(np.mean(leg>COSTS["taker_slippage"]+1e-6))
                                            out["runner_leg_BE_or_loss_rate"]=float(np.mean(leg<=COSTS["taker_slippage"]+1e-6))
                                if comparison is not None:
                                    cmp=comparison[v];out["paired_win_rate"]=float(np.mean(x[v]>cmp+1e-6));out["paired_loss_rate"]=float(np.mean(x[v]<cmp-1e-6));net=cmp-COSTS["taker_slippage"]
                                    out["same_sample_fixed_tp2_2_roe"]=float(np.mean(roe(cmp,COSTS["taker_slippage"])))
                                    out["same_sample_net_roe_delta"]=float(np.mean(roe(x[v]-cmp)))
                                    out["same_sample_fixed_net_pf"]=float(net[net>0].sum()/-net[net<0].sum()) if np.any(net<0) else None
                                if matched is not None:
                                    mk=v&np.isfinite(matched)&((a+h*M-1)//BLOCK==a//BLOCK)
                                    diff=x[mk]-matched[mk];blocks,bm,pv=block_test(diff,a[mk],h)
                                    out.update(matched_n=int(mk.sum()),matched_alpha=float(np.mean(diff)) if mk.any() else None,matched_blocks=blocks,p_value=pv)
                                    if fold=="HOLDOUT":ptest.append((test_id,family(rule),pv if mk.sum()>=MIN_N and blocks>=4 else 1.,dict(**context,policy=policy,matched_n=int(mk.sum()),matched_alpha=out["matched_alpha"],blocks=blocks)))
                                score.add(out)
                            # Evaluate all fixed targets and stops across same cohort.
                            for tp in TPS:
                                if tp>20 and h<60:continue
                                for sl in SLS:
                                    x,state=barrier(p,tp,sl,h);matched=None
                                    # Predeclared representative subset avoids correlated-grid winner selection.
                                    if ((h,tp,sl) in REP or (tp,sl)==(2.2,1.5)) and delay==0 and fold=="HOLDOUT":
                                        matched=peer_outcomes(panel,peers,[rows[k] for k in keep],delay,side,h,tp,sl)
                                    record(f"TP{tp:g}_SL{sl:g}",x,state,tp,sl,matched)
                            # Causal ATR and bounded actual-price box levels, not future learning.
                            for multiple in (2,3,4,6):
                                tp=np.maximum(2.2,multiple*risk[keep]);sl=np.minimum(2.,1.5*risk[keep])
                                x,state=barrier(p,tp,sl,h);record(f"ATR_TP{multiple}_SL1.5_CAP2",x,state)
                            if rule.startswith("C6_"):
                                for portion in (.50,.70,.85,1.):
                                    # Distance from actual next-open to opposite boundary; invalid late entry flagged.
                                    tp=box_tp[keep]*portion
                                    for buffer in (.25,.5):
                                        sl=box_sl[keep]+buffer*risk[keep]
                                        eligible=(tp>=2.2)&(sl>0)&(sl<=2.)
                                        x,state=barrier(p,np.where(eligible,tp,np.nan),sl,h)
                                        record(f"BOX_{portion:g}_ATRBUF{buffer:g}_CAP2",x,state)
                                    for buffer in (.5,1.):
                                        sl=box_sl[keep]+buffer;okbox=(tp>=2.2)&(sl>0)&(sl<=2.)
                                        x,state=barrier(p,np.where(okbox,tp,np.nan),sl,h)
                                        record(f"BOX_{portion:g}_FIXBUF{buffer:g}_CAP2",x,state)
                                stop=box_sl[keep]+.5*risk[keep];target=box_tp[keep]*.85
                                okbox=(target>=2.2)&(stop>0)&(stop<=2.)
                                x,state=box_breakout_exit(p,q,rc,a,np.where(okbox,target,np.nan),stop,box_sl[keep],h)
                                record("BOX_BREAKOUT_VOLUME_EXIT",x,state)
                            # All full and partial runner variants on identical retained samples.
                            # 2.2% is a hurdle, not a maximum. INF = uncapped trail.
                            benchmark,_=barrier(p,2.2,1.5,h)
                            paired=delay==0 and fold=="HOLDOUT"
                            # Exit timing is independent of position fraction: simulate once,
                            # then weight TP1 and remaining-leg return, exactly once.
                            for tp1 in (2.2,2.5,3.):
                                for tp2 in (3.,5.,8.,10.,15.,20.,25.,30.,np.inf):
                                    if tp2<=tp1 or (20<tp2<np.inf and h<60):continue
                                    full,state,act=partial(p,rc,a,tp1,tp2,1.5,h,fraction=0.,details=True)
                                    for f in (0.,.33,.50,.70):
                                        x=np.where(act,f*tp1+(1-f)*full,full);name=("FULL_RUNNER" if f==0 else f"PART{f:g}")
                                        control=None
                                        if paired and tp1==2.2 and np.isinf(tp2) and f in (0.,.50):
                                            control=peer_outcomes(panel,peers,[rows[k] for k in keep],delay,side,h,2.2,1.5,runner_fraction=f)
                                        record(f"{name}_TP1_{tp1:g}_RUN{tp2:g}_BE0.2_TRAIL1",x,state,matched=control,runner=act,comparison=benchmark,fraction=f,hurdle=tp1)
                                atrtrail=np.maximum(.25,1.5*risk[keep]);full,state,act=partial(p,rc,a,tp1,np.inf,1.5,h,fraction=0.,trail=atrtrail,details=True)
                                for f in (0.,.33,.50,.70):
                                    x=np.where(act,f*tp1+(1-f)*full,full);name=("FULL_RUNNER" if f==0 else f"PART{f:g}")
                                    record(f"{name}_TP1_{tp1:g}_UNCAPPED_ATR_TRAIL1.5",x,state,runner=act,comparison=benchmark,fraction=f,hurdle=tp1)
                            if rule.startswith("C6_"):
                                t1=box_tp[keep]*.60;t2=box_tp[keep];sl=box_sl[keep]+.5*risk[keep]
                                valid_box=(t1>=2.2)&(sl>0)&(sl<=2.)
                                full,state,act=partial(p,rc,a,np.where(valid_box,t1,np.nan),t2,sl,h,fraction=0.,details=True)
                                for f in (0.,.33,.50,.70):
                                    x=np.where(act,f*t1+(1-f)*full,full)
                                    record(f"BOX_RUNNER_PART{f:g}_HURDLE60PCT",x,state,runner=act,comparison=benchmark,fraction=f,hurdle=t1)
                            x,state=structure_exit(p,q,rc,a,3.,1.5,h,side);record("EARLY_STRUCTURE_PROXY_TP3_SL1.5",x,state,3.,1.5)
                            # Diagnostic matrix only at representative delay; separate fold and orientation.
                            if delay==0:
                                for row in continuation_rows(p,q,rc,a,h,panel,[rows[k] for k in keep],box_tp[keep]):cont.add(dict(**context,**row))
    score.close();cont.close()
    # Family and global BY across the fixed representative universe; unobserved
    # configurations are counted as p=1 in denominators, not silently dropped.
    bucket=defaultdict(list)
    for key,f,p,ctx in ptest:bucket[f].append((key,p))
    all_pairs=[(key,p) for key,f,p,ctx in ptest]
    global_q=by(all_pairs,sum(planned.values())) if all_pairs else {}
    fq={}
    for f,pairs in bucket.items():fq.update(by(pairs,planned[f]))
    corrected=[dict(test_id=key,family=f,**ctx,p_value=p,q_family=fq[key],q_global=global_q[key],
                    passes=max(fq[key],global_q[key])<=.05) for key,f,p,ctx in ptest]
    write_rows(outdir/(stem+"-home-matched-by.csv"),corrected)
    write_rows(outdir/(stem+"-home-premove.csv"),premove(panel,asof,lower))
    write_rows(outdir/(stem+"-home-c7-incremental.csv"),incremental_recall(panel,baseline,c7by,lower,asof))
    report=dict(profile="HOME",snapshotMs=asof,splitMs=split,lowerExclusiveMs=lower,archive=Path(source).name,
                sha256=hashlib.sha256(Path(source).read_bytes()).hexdigest(),elapsedSec=round(time.monotonic()-start,2),
                status="RESEARCH_ONLY",results=score.n,eligible=score.eligible,continuation_rows=cont.n,
                holdout_matched_reps=len(ptest),planned_matched_reps=sum(planned.values()),BY_pass=sum(r["passes"] for r in corrected),
                cost_assumptions_pct=COSTS,return_basis=["GROSS_NO_FEE","NET_EST_10X"],regime_coverage=dict(coverage),
                cohorts=dict(cohorts),rejected=dict(rejected),market_context={"discovery":market_context(data,first_ms,split),"holdout":market_context(data,split,asof)},c7_events=sum(lower<e["decision"]<asof for e in c7events),feature_present_mask={"native_ohlcv":True,"perp_candle_flow":True,"spot":False,"oi":False,"funding":False,"book":False},
                caveats=["Home database independent. Chronological split is not independent forward validation.",
                         "Range edges use prior-only boxes; narrow/low-liquidity/chaotic bars do not trigger C6. WAIT/AVOID coverage is descriptive.",
                         "Fee scenarios only, no funding/MMR or realized liquidation model. Full path MAE risk proxy.",
                         "No automatic orders or formula promotion. Matched inference uses predeclared fixed and uncapped runner representatives; q values join via test_id in home-matched-by.csv; reported empirical continuation is not calibrated.",
                         "Spot metadata exported separately, unavailable feature joins not imputed. No claim of all indicator parity."])
    (outdir/(stem+"-home-summary.json")).write_text(json.dumps(report,indent=2),encoding="utf8")
    print(json.dumps({k:v for k,v in report.items() if k not in ("cohorts","regime_coverage","rejected")}),flush=True)
    return report

def main():
    p=argparse.ArgumentParser();p.add_argument("archives",nargs="+",type=Path);p.add_argument("--output",required=True,type=Path);p.add_argument("--lower-ms",type=int,default=-1);p.add_argument("--delays",default="0,1,3");a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=True)
    def stamp(f):
        with zipfile.ZipFile(f) as z:return json.loads(z.read("detail/manifest.json"))["snapshotMs"]
    lower=a.lower_ms;delays=tuple(int(x) for x in a.delays.split(","))
    if any(x not in (0,1,3) for x in delays):raise ValueError("delays 0,1,3 only")
    for f in sorted(a.archives,key=stamp):
        evaluate(f,a.output,lower,delays);lower=stamp(f)
if __name__=="__main__":main()
