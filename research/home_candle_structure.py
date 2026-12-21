"""C7 causal candle/structure features over the SAME OHLCV history.
Pivots become visible only at confirmation close receipt, never pivot timestamp.
No production signal mutation, no order placement.
"""
from __future__ import annotations
from collections import defaultdict,Counter
import math
import numpy as np
from research.shadow_replay import Bar,Series,M

def aggregate(series,multiple):
    if multiple==1:return series
    step=multiple*M;groups=defaultdict(list)
    for bar in series.b:groups[(bar.close//step+1)*step-1].append(bar)
    out=[]
    for cut,rows in sorted(groups.items()):
        if len(rows)!=multiple or rows[0].close!=cut-(multiple-1)*M or rows[-1].close!=cut:continue
        if any(y.close-x.close!=M for x,y in zip(rows,rows[1:])):continue
        out.append(Bar(cut,max(x.receipt for x in rows),rows[0].o,max(x.h for x in rows),min(x.l for x in rows),rows[-1].c,sum(x.q for x in rows),sum(x.buy for x in rows)))
    return Series(out,step)

def confirmed_pivots(series,k):
    """Return (confirmation index, pivot index, kind); strict pivots, known receipts."""
    if k not in (2,3,5):raise ValueError("k must be 2/3/5")
    b=series.b;n=len(b)
    if n<2*k+1:return []
    lo=np.asarray([x.l for x in b]);hi=np.asarray([x.h for x in b]);r=np.asarray([x.receipt for x in b],np.int64)
    t=np.asarray([x.close for x in b],np.int64)
    sw=np.lib.stride_tricks.sliding_window_view
    a=sw(lo,2*k+1);z=sw(hi,2*k+1)
    low=(a[:,k]<a[:,:k].min(1))&(a[:,k]<a[:,k+1:].min(1))
    high=(z[:,k]>z[:,:k].max(1))&(z[:,k]>z[:,k+1:].max(1))
    j=np.arange(2*k,n)
    ok=(np.asarray(series.run)[j-2*k]>=2*k+1)&(sw(r,2*k+1).max(1)<=r[j])&(r[j]>t[j])&(r[j]-t[j]<=60000)
    result=[]
    for q in j[ok&low]:result.append((int(q),int(q-k),"LOW"))
    for q in j[ok&high]:result.append((int(q),int(q-k),"HIGH"))
    return sorted(result)

def patterns(symbol,series,asof,tf):
    b=series.b;n=len(b)
    if n<35:return []
    x=np.asarray([(v.o,v.h,v.l,v.c,v.q,v.buy) for v in b],float);o,h,l,c,q,buy=x.T
    t=np.asarray([v.close for v in b],np.int64);r=np.asarray([v.receipt for v in b],np.int64)
    runs=np.asarray(series.run);sw=np.lib.stride_tricks.sliding_window_view
    tr=np.maximum(h-l,np.maximum(abs(h-np.r_[o[0],c[:-1]]),abs(l-np.r_[o[0],c[:-1]])))
    a=np.full(n,np.nan);a[14:]=sw(tr,14)[:-1].mean(1)
    mean=np.full(n,np.nan);mean[20:]=sw(q,20)[:-1].mean(1)
    vol=np.divide(q,mean,out=np.full(n,np.nan),where=mean>0)
    flow=np.divide(2*buy-q,q,out=np.full(n,np.nan),where=q>0)
    rng=h-l;body=abs(c-o)
    lower=np.minimum(o,c)-l;upper=h-np.maximum(o,c)
    pos=np.divide(c-l,rng,out=np.full(n,np.nan),where=rng>0)
    d=np.diff(c,prepend=c[0]);gain=np.maximum(d,0);loss=np.maximum(-d,0)
    rsi=np.full(n,np.nan)
    g=sw(gain,14).mean(1);ls=sw(loss,14).mean(1)
    rsi[13:]=np.divide(100*g,g+ls,out=np.full(len(g),np.nan),where=g+ls>0)
    ok=np.zeros(n,bool);j=np.arange(30,n)
    ok[j]=(runs[j-30]>=31)&(sw(r,31).max(1)<=r[j])&(r[j]>t[j])&(r[j]-t[j]<=60000)&(r[j]<asof)&(a[j]>0)
    result=[]
    def emit(i,kind,side,**extra):
        if not ok[i]:return
        v=dict(symbol=symbol,rule=f"C7_{kind}_{tf}",timeframe=tf,decision=int(r[i]),cutoff=int(t[i]),direction=side,atr_pct=float(100*a[i]/c[i]),
               upper_wick_body=float(upper[i]/body[i]) if body[i]>0 else None,lower_wick_body=float(lower[i]/body[i]) if body[i]>0 else None,
               upper_wick_ratio=float(upper[i]/rng[i]) if rng[i]>0 else None,lower_wick_ratio=float(lower[i]/rng[i]) if rng[i]>0 else None,
               close_location=float(pos[i]) if np.isfinite(pos[i]) else None,wick_atr=float((lower[i] if side=="LONG" else upper[i])/a[i]),
               body_atr=float(body[i]/a[i]),rvol=float(vol[i]) if np.isfinite(vol[i]) else None,
               perp_flow=float(flow[i]) if np.isfinite(flow[i]) else None,rsi=float(rsi[i]) if np.isfinite(rsi[i]) else None,**extra)
        result.append(v)
    # Family 1/2/4, one feature family per side/timeframe. No textbook name grid.
    for i in j[ok[j]]:
        for side,sgn,tail,loc in (("LONG",1,lower[i],pos[i]),("SHORT",-1,upper[i],1-pos[i])):
            rejection=(rng[i]>0 and tail/rng[i]>=.45 and tail>=.5*a[i] and loc>=.65 and tail>=1.2*max(body[i],1e-12))
            if rejection:emit(i,"REJECTION",side,subtype="PIN_REJECTION",wick_body_ratio=float(tail/max(body[i],1e-12)))
            engulf=(sgn*(c[i]-o[i])>0 and sgn*(c[i-1]-o[i-1])<0 and body[i]>=1.0*body[i-1] and sgn*(o[i]-c[i-1])<=0 and sgn*(c[i]-o[i-1])>=0)
            three=(sgn*(c[i-2]-o[i-2])<0 and body[i-1]<=.5*body[i-2] and sgn*(c[i]-o[i])>0 and sgn*(c[i]-(o[i-2]+c[i-2])/2)>0 and vol[i]>=1.2)
            inside=h[i-1]<=h[i-2] and l[i-1]>=l[i-2]
            nr4=rng[i-1]<=min(rng[i-4:i]);nr7=rng[i-1]<=min(rng[i-7:i])
            br=(c[i]>h[i-2] if sgn==1 else c[i]<l[i-2])
            compression=(inside or nr4 or nr7) and br and sgn*(c[i]-o[i])>0
            if engulf or three or compression:
                emit(i,"MOMENTUM_REVERSAL",side,subtype="ENGULF" if engulf else "THREE_BAR" if three else "NR_INSIDE_BREAK",inside=bool(inside),nr4=bool(nr4),nr7=bool(nr7),three_bar=bool(three),body123_atr=(body[i-2:i+1]/a[i]).tolist(),engulf_ratio=float(body[i]/max(body[i-1],1e-12)))
            # Prior-window triangle / flag proxies; confirmation current close.
            first_h=max(h[i-20:i-10]);last_h=max(h[i-10:i]);first_l=min(l[i-20:i-10]);last_l=min(l[i-10:i])
            hs=(last_h-first_h)/a[i];ls=(last_l-first_l)/a[i]
            triangle=(abs(hs)<=.75 and ls>=.5) if sgn==1 else (abs(ls)<=.75 and hs<=-.5)
            impulse=sgn*(c[i-6]-c[i-11])>=2*a[i]
            flag=impulse and max(h[i-5:i])-min(l[i-5:i])<=2*a[i]
            breakout=(c[i]>last_h if sgn==1 else c[i]<last_l)
            if (triangle or flag) and breakout and sgn*(c[i]-o[i])>0:
                emit(i,"CONTINUATION",side,subtype="TRIANGLE" if triangle else "FLAG",upper_slope_atr=float(hs),lower_slope_atr=float(ls))
    # Family 3: pivots confirmed exactly k bars later, current/past only.
    for k in (2,3,5):
        piv=defaultdict(list)
        for j0,p0,kind in confirmed_pivots(series,k):piv[j0].append((p0,kind))
        prior={"LOW":None,"HIGH":None};pending={"LOW":None,"HIGH":None}
        for i in range(2*k,n):
            if not ok[i]:continue
            for p0,kind in piv.get(i,()):
                p1=prior[kind];prior[kind]=p0
                if p1 is None or not 5<=p0-p1<=60:continue
                # Full segment continuity and receipts known at confirmation.
                if runs[p1]<i-p1+1 or r[p1:i+1].max()>r[i]:continue
                sgn=1 if kind=="LOW" else -1;side="LONG" if sgn==1 else "SHORT"
                prices=l if sgn==1 else h;v1=prices[p1];v2=prices[p0]
                tolerance=abs(v2-v1)<=.5*a[i] or abs(v2/v1-1)<=.0075
                neck=max(h[p1:p0+1]) if sgn==1 else min(l[p1:p0+1])
                height=sgn*(neck-(min(v1,v2) if sgn==1 else max(v1,v2)))
                if not tolerance or height<a[i]:continue
                room=100*sgn*(neck/c[i]-1);target=neck+sgn*height
                delta=sgn*(flow[p0]-flow[p1]) if np.isfinite(flow[p0]+flow[p1]) else None
                rsid=sgn*(rsi[p0]-rsi[p1]) if np.isfinite(rsi[p0]+rsi[p1]) else None
                meta=dict(pivot1_close=int(t[p1]),pivot2_close=int(t[p0]),confirmed_close=int(t[i]),pivot_distance=int(p0-p1),
                          pivot_price_delta_atr=float(abs(v2-v1)/a[i]),neckline=float(neck),measured_target=float(target),
                          flow_divergence=float(delta) if delta is not None else None,rsi_divergence=float(rsid) if rsid is not None else None,
                          pivot_volume_ratio=float(q[p0]/q[p1]) if q[p1]>0 else None)
                pending[kind]=(i,i+30,neck,target,meta)
                # "EARLY" means confirmed second pivot but BEFORE neckline breakout.
                if room>=2.2:emit(i,f"EARLY_PIVOT2_K{k}",side,remaining_room_pct=float(room),**meta)
            for kind,pair in list(pending.items()):
                if pair is None:continue
                confirmed,expires,neck,target,meta=pair
                if i>expires:pending[kind]=None;continue
                sgn=1 if kind=="LOW" else -1;side="LONG" if sgn==1 else "SHORT"
                crossing=sgn*(c[i]-neck)>0 and sgn*(c[i-1]-neck)<=0
                remaining=100*sgn*(target/c[i]-1)
                if i>=confirmed and crossing:
                    if 0<sgn*(c[i]-neck)<=.5*a[i] and remaining>=2.2:
                        emit(i,f"NECKLINE_CONFIRMED_K{k}",side,remaining_room_pct=float(remaining),**meta)
                    pending[kind]=None
    return result

def add_c7(data,groups,asof,lower=-1):
    """Standalone C7 (all families) and baseline confirmation known by decision."""
    events=[];by=defaultdict(list);baseline=defaultdict(set)
    parents=list(groups.items())
    for key,rows in parents:
        for row in rows:
            if row[0] in data and lower<row[1]<asof and row[2] in ("LONG","SHORT") and (key[2].startswith(("C1_","C2_","C3_","C4_","C5_","C6_","R08"))):baseline[(row[0],row[1],row[2])].add(key[2])
    for symbol,series in data.items():
        for k in (1,5,15):
            seq=aggregate(series,k)
            for e in patterns(symbol,seq,asof,f"{k}m"):
                events.append(e);t=e["decision"];side=e["direction"]
                groups[("home_c7","home-candle-v1",e["rule"])].append((symbol,t,side,e["atr_pct"]))
                if lower<t<asof:by[(symbol,t//M+1,side)].append(t)
    # Preserve exact formula/version for comparison; confirmation must be observable
    # before original decision, not merely later in same minute.
    for (source,version,rule),rows in parents:
        confirmed=[row for row in rows if any(t<=row[1] for t in by.get((row[0],row[1]//M+1,row[2]),()))]
        if confirmed:groups[("home_c7_filter",version,rule+"|C7_CONFIRM")].extend(confirmed)
    return events,baseline,by
