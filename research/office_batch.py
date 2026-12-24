"""Read-only batch shadow research from immutable DETAIL exports, research only.

Requires numpy. No scanner connection, no orders, no database writes. Groups
are recorded decisions, not rebuilt predicates. Independent period windows
are NOT independent market samples; do not promote from this discovery.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, os, sys, time, zipfile, tempfile, warnings, shutil
from pathlib import Path
from collections import defaultdict, Counter
from functools import lru_cache
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research import lab_grid as lg
from research.shadow_replay import load_series, records, direction_regime, M

# Fast intraday discovery profile; older launcher settings are safely intersected.
GRID_VERSION="gross-vol5-v3"
CHALLENGER_VERSION="gemini-proxy-v1"
RETURN_BASIS="GROSS_NO_FEE"
HORIZON_LIMIT=(5,15,30,60,120)
TARGET_DEFAULT=(3.,5.,8.,10.,15.,20.)
H=np.array(HORIZON_LIMIT)
DELAYS=(0,1,3)
TPS=TARGET_DEFAULT
SLS=(.5,1.,1.5,3.)
TRAILS=((3.,.5),(5.,1.))
ATR_POLICIES=((2.5,1.5),(3.,2.))
FIX=[(t,s) for t in TPS for s in SLS]
NAMES=["HOLD"]+[f"TP{t:g}_SL{s:g}" for t,s in FIX]+[f"TRAIL{t:g}_{s:g}" for t,s in TRAILS]+[f"ATR1M_{t:g}_{s:g}_MIN3" for t,s in ATR_POLICIES]
# Non-ATR outcomes shared across all delays; two ATR policies per delay.
P=len(NAMES); BASE=P-2; K=BASE+2*len(DELAYS); MAX=int(H[-1])
VOL_THRESHOLD=5.
VOL_WINDOWS=(5,15,30)
VOL_MAX_RECEIPT_DELAY=60_000

def configure(path):
    # Immutable within a batch; old persisted config cannot restore sub-3% targets
    # or long horizons. Report the effective profile, not the original config.
    global H,DELAYS,TPS,SLS,FIX,NAMES,P,BASE,K,MAX
    obj=json.loads(Path(path).read_text(encoding="utf-8-sig"))
    def subset(key, default, allowed, limit, restrict=None):
        x=obj.get(key,list(default))
        if not isinstance(x,list) or not 1<=len(x)<=limit or any(type(v) not in (int,float) or not allowed(v) for v in x) or len(set(x))!=len(x):
            raise ValueError("invalid "+key)
        result=tuple(sorted(v for v in x if restrict is None or restrict(v)))
        if not result:
            print(f"{key}: obsolete settings excluded; using fast profile defaults",flush=True)
            return tuple(default)
        return result
    H=np.array(subset("horizons",HORIZON_LIMIT,lambda v:type(v) is int and v in (*HORIZON_LIMIT,240,480),7,lambda v:v in HORIZON_LIMIT))
    DELAYS=subset("entryDelays",(0,1,3),lambda v:type(v) is int and 0<=v<=5,6)
    TPS=subset("targetsPct",TARGET_DEFAULT,lambda v:np.isfinite(v) and .1<=v<=30,12,lambda v:v>=3.)
    SLS=subset("stopsPct",(.5,1.,1.5,3.),lambda v:np.isfinite(v) and .1<=v<=10,8)
    FIX=[(t,s) for t in TPS for s in SLS]
    NAMES=["HOLD"]+[f"TP{t:g}_SL{s:g}" for t,s in FIX]+[f"TRAIL{t:g}_{s:g}" for t,s in TRAILS]+[f"ATR1M_{t:g}_{s:g}_MIN3" for t,s in ATR_POLICIES]
    P=len(NAMES);BASE=P-2;K=BASE+2*len(DELAYS);MAX=int(H[-1])

def extreme_signals(data,groups,rejected,asof):
    """Causal 1m body/extension shocks and opposite shocks within 15m.
    Only observed, closed candles; direction never infers wick order.
    Delayed receipts are counted but not given a fresh entry.
    A second shock is the earliest permissible whipsaw decision.
    """
    events=[]
    for symbol,series in data.items():
        prior={"LONG":None,"SHORT":None}
        for b in sorted(series.b,key=lambda x:(x.receipt,x.close)):
            if b.receipt>asof or b.close>=asof:continue
            if not (np.isfinite([b.o,b.h,b.l,b.c]).all() and b.o>0 and b.l>0 and b.l<=min(b.o,b.c)<=max(b.o,b.c)<=b.h):
                rejected["vol5:invalid_ohlc"]+=1;continue
            # Compare prices directly so exact 5% is not rounded up by division.
            up=b.h>b.o*1.05+abs(b.o)*1e-12
            down=b.l<b.o*.95-abs(b.o)*1e-12
            if not (up or down):continue
            if b.receipt<=b.close or b.receipt-b.close>VOL_MAX_RECEIPT_DELAY:
                rejected["vol5:stale_or_invalid_clock"]+=1;continue
            t=b.receipt
            def add(rule,direction):
                groups[("volatility_1m",GRID_VERSION,rule)].append((symbol,t,direction,None))
                events.append(dict(symbol=symbol,rule=rule,direction=direction,close_ms=b.close,decision_ms=t,
                                   receipt_lag_ms=t-b.close,open=b.o,high=b.h,low=b.l,close=b.c,
                                   up_pct=100*(b.h/b.o-1),down_pct=100*(b.l/b.o-1),body_pct=100*(b.c/b.o-1)))
            for direction,hit,opposite in (("LONG",up,"SHORT"),("SHORT",down,"LONG")):
                if not hit:continue
                add("WICK_GT5",direction)
                if (direction=="LONG" and b.c>b.o*1.05+abs(b.o)*1e-12) or (direction=="SHORT" and b.c<b.o*.95-abs(b.o)*1e-12):
                    add("BODY_GT5",direction)
                if up and down:add("DUAL_WICK_GT5_AMBIGUOUS",direction)
                tail=(b.h-max(b.o,b.c)) if direction=="LONG" else (min(b.o,b.c)-b.l)
                if tail>b.o*.05+abs(b.o)*1e-12:add("TRUE_WICK_GT5",direction)
                prev=prior[opposite]
                if prev is not None:
                    for window in VOL_WINDOWS:
                        if 0<b.close-prev<=window*M:add(f"OPPOSITE_SHOCK_WITHIN{window}M",direction)
            for direction,hit in (("LONG",up),("SHORT",down)):
                if hit:prior[direction]=max(b.close,prior[direction] or b.close)
    return events

def challenger_signals(data,groups,rejected,asof):
    """Causal candle-only challengers. New hypothesis versions, not R08 reconstructions.
    Only closed contiguous 1m data known by decision receipt. No missing OI/spot/
    order-book input is imputed. C3 below is explicitly a perp-flow proxy.
    All candidates reuse the same price-path cache as recorded signal cohorts.
    """
    counts=Counter()
    for symbol,series in data.items():
        b=series.b
        if len(b)<31:continue
        x=np.asarray([(v.o,v.h,v.l,v.c,v.q,v.buy) for v in b],dtype=np.float64)
        o,h,l,c,q,buy=x.T
        close=np.asarray([v.close for v in b],dtype=np.int64)
        recv=np.asarray([v.receipt for v in b],dtype=np.int64)
        runs=np.asarray(series.run)
        # Prior-window lookups end at i-1. All current and prior receipts
        # must have arrived by the decision at the current candle receipt.
        def roll(a,n,fn):
            return fn(np.lib.stride_tricks.sliding_window_view(a,n),axis=1)[:-1]
        def valid(n):
            i=np.arange(n,len(b))
            rmax=roll(recv,n,np.max)
            return i, (runs[i-n]>=n+1)&(rmax<=recv[i])&(recv[i]>close[i])&(recv[i]-close[i]<=VOL_MAX_RECEIPT_DELAY)&(recv[i]<asof)&(close[i]<asof)
        def emit(i,mask,rule,direction):
            for j in i[mask]:
                groups[("challenger_ohlcv",CHALLENGER_VERSION,rule)].append((symbol,int(recv[j]),direction,None))
                counts[rule+":"+direction]+=1
        i,ok=valid(30)
        counts["eligible_30m"]+=int(ok.sum())
        hi30=roll(h,30,np.max);lo30=roll(l,30,np.min)
        tr=np.maximum(h-l,np.maximum(abs(h-np.r_[o[0],c[:-1]]),abs(l-np.r_[o[0],c[:-1]])))
        risk=roll(tr,30,np.mean)
        qmean=roll(q,30,np.mean);qsd=roll(q,30,np.std)
        z=np.divide(q[i]-qmean,qsd,out=np.full(len(i),np.nan),where=qsd>0)
        flow=np.divide(2*buy[i]-q[i],q[i],out=np.full(len(i),np.nan),where=q[i]>0)
        body=(c[i]-o[i])/o[i]
        top=h[i]-np.maximum(o[i],c[i]);bottom=np.minimum(o[i],c[i])-l[i]
        # C2 and explicit false-breakout/exhaustion: closed-bar reclaim, never
        # assumed tick ordering. Baseline and flow-confirmed variants separate.
        for direction,side,sweep,tail in (
            ("LONG",1,(l[i]<lo30)&(c[i]>lo30),bottom),
            ("SHORT",-1,(h[i]>hi30)&(c[i]<hi30),top)):
            hit=ok&(risk>0)&sweep&((tail>=1.5*risk)|(tail>o[i]*.025))
            emit(i,hit,"C2_SWEEP_RECLAIM",direction)
            emit(i,hit&(side*flow>=.10),"C2_SWEEP_FLOW",direction)
            # C4 is an OHLCV exhaustion proxy, not RSI/MACD/liquidation parity.
            prior=side*(c[i-4]-c[i-1])
            fade=ok&(risk>0)&(prior>=3.5*risk)&(side*body>0)&(tail>=risk)&(side*flow>=0)
            emit(i,fade,"C4_EXHAUSTION_PROXY",direction)
            # C3 proxy uses observed perpetual taker flow, not unobserved spot.
            breakout=(c[i]>hi30) if side==1 else (c[i]<lo30)
            momentum=ok&(risk>0)&breakout&(z>=2)&(side*flow>=.25)&(side*body>0)&(abs(body)<=.015)
            emit(i,momentum,"C3_PERP_FLOW_PROXY_NOT_SPOT",direction)
        if len(b)<121:continue
        i,ok=valid(120)
        counts["eligible_120m"]+=int(ok.sum())
        hi120=roll(h,120,np.max);lo120=roll(l,120,np.min)
        hi15=roll(h,15,np.max)[105:];lo15=roll(l,15,np.min)[105:]
        # Compression: 15m prior range <=25% of trailing 120m range.
        compression=(hi120>lo120)&((hi15-lo15)<=.25*(hi120-lo120))
        qmean=roll(q,30,np.mean)[90:];qsd=roll(q,30,np.std)[90:]
        z=np.divide(q[i]-qmean,qsd,out=np.full(len(i),np.nan),where=qsd>0)
        flow=np.divide(2*buy[i]-q[i],q[i],out=np.full(len(i),np.nan),where=q[i]>0)
        body=(c[i]-o[i])/o[i]
        for direction,side,breakout in (("LONG",1,c[i]>hi15),("SHORT",-1,c[i]<lo15)):
            emit(i,ok&compression&breakout&(z>=2.5)&(side*flow>=.15)&(side*body>0)&(abs(body)<=.015),
                 "C1_COMPRESSION_BREAK_PROXY",direction)
    return dict(counts)

def r08_meta_gate(z,groups,rejected):
    """C5 recorded R08 core subset; require explicit fresh technical metadata.
    Price-to-EMA distance proxy is not production anti-chase parity.
    """
    counts=Counter();seen=set()
    if "detail/technical.csv" not in z.namelist():return dict(counts)
    for r in records(z,"technical"):
        try:
            t,cut=int(r["recordedMs"]),int(r["closeMs"])
            tags=json.loads(r["researchCandidates"] or "[]")
            for tag in tags:
                if not isinstance(tag,dict) or tag.get("id")!="R08_MULTI_CORE":continue
                side=lg.side(tag.get("direction"));key=(r["symbol"],t,side)
                if not side or key in seen:continue
                seen.add(key);counts["baseline"]+=1
                atr=float(r["atr5mPct"]);turnover=float(r["turnover24h"]);ema=float(r["ema15mDistancePct"])
                if not np.isfinite([atr,turnover,ema]).all() or atr<=0:
                    counts["unavailable"]+=1;continue
                if not 0<t-cut<=60000 or turnover<5_000_000 or abs(ema)>3*atr:
                    counts["avoided"]+=1;continue
                groups[("challenger_recorded_gate",CHALLENGER_VERSION,"C5_R08_FRESH_LIQUID_EMA_GATE")].append((r["symbol"],t,side,atr))
                counts["accepted"]+=1
        except (ValueError,TypeError,KeyError):
            counts["unavailable"]+=1
    return dict(counts)

def origin_label(raw,explicit=None):
    """Transport/provenance only, never classify old REST by elapsed time."""
    if explicit in ("LIVE_WS","REST_POLL","RECOVERY_BACKFILL"):return explicit
    return {"websocket":"LIVE_WS","websocket_held":"LIVE_WS","archive":"RECOVERY_BACKFILL"}.get(raw)

def pipeline_audit(z,outdir,stem):
    """Trial-only log, not a main instrumentation or DB migration.
    Archived first receipt is a proxy, not necessarily the receipt consumed
    by the scanner; unknown provenance or invalid joins remain null.
    """
    if not {"detail/technical.csv","detail/candles_5m.csv"}<=set(z.namelist()):
        return {"status":"missing technical or candle archive"}
    import bisect
    receipts={}
    for r in records(z,"candles_5m"):
        try:
            key=(r["symbol"],int(r["closeMs"]));t=int(r["receivedMs"])
            if t>key[1]:receipts[key]=min(t,receipts.get(key,t))
        except (ValueError,TypeError,KeyError):continue
    cycles=[]
    if "scan_live_cycles.csv" in z.namelist():
        import io
        with z.open("scan_live_cycles.csv") as f:
            for r in csv.DictReader(io.TextIOWrapper(f,"utf8")):
                try:
                    a,b=int(r["started_at"]),int(r["finished_at"]);payload=json.loads(r["payload"])
                    if a<=b:cycles.append((a,b,payload))
                except (ValueError,TypeError,KeyError):continue
    cycles.sort(key=lambda x:x[0]);starts=[c[0] for c in cycles]
    def stats(values):
        if not values:return {"n":0}
        a=np.asarray(values,dtype=float)
        return dict(n=len(values),p50_ms=float(np.percentile(a,50)),p95_ms=float(np.percentile(a,95)),p99_ms=float(np.percentile(a,99)))
    counts=Counter();metrics=defaultdict(list)
    cols=["symbol","close_ms","recorded_ms","candle_source","data_origin","origin_status","archive_received_ms","ingest_lag_ms","compute_lag_ms","total_lag_ms","lag_basis","cycle_started_ms","cycle_start_lag_ms","cycle_to_decision_ms"]
    with (outdir/(stem+"-pipeline-lag.csv")).open("x",encoding="utf8",newline="") as f:
        w=csv.DictWriter(f,cols);w.writeheader()
        for r in records(z,"technical"):
            try:t,cut=int(r["recordedMs"]),int(r["closeMs"]);sym=r["symbol"]
            except (ValueError,TypeError,KeyError):counts["invalid_row"]+=1;continue
            raw=r.get("candleSource");origin=origin_label(raw,r.get("data_origin"))
            recv=receipts.get((sym,cut));ok=recv is not None and cut<recv<=t
            total=t-cut if t>cut else None
            ingest=recv-cut if ok else None;compute=t-recv if ok else None
            j=bisect.bisect_right(starts,t)-1
            start=cycles[j][0] if j>=0 and cycles[j][0]<=t<=cycles[j][1] else None
            cstart=start-cut if start is not None and start>=cut else None
            cwork=t-start if start is not None else None
            label=origin or "UNKNOWN"
            counts["rows"]+=1;counts["origin:"+label]+=1;counts["receipt_join_valid" if ok else "receipt_join_unavailable"]+=1
            for key,value in (("total",total),("ingest",ingest),("compute",compute),("cycle_start",cstart),("cycle_to_decision",cwork)):
                if value is not None:metrics[key].append(value);metrics[label+":"+key].append(value)
            w.writerow(dict(symbol=sym,close_ms=cut,recorded_ms=t,candle_source=raw,data_origin=origin,
                            origin_status="mapped" if origin else "ambiguous_legacy_rest" if raw=="rest" else "not_recorded",
                            archive_received_ms=recv if ok else None,ingest_lag_ms=ingest,compute_lag_ms=compute,total_lag_ms=total,
                            lag_basis="ARCHIVE_RECEIPT_PROXY" if ok else "UNAVAILABLE",cycle_started_ms=start,cycle_start_lag_ms=cstart,cycle_to_decision_ms=cwork))
    phase=defaultdict(list);computed=[]
    for a,b,p in cycles:
        if not p.get("computed"):continue
        computed.append(b-a)
        for k in ("cacheCheckMs","computeWallMs","dbLockWaitMs","dbBatchMs","researchStageMs","contextSumMs"):
            v=p.get("phaseMetrics",{}).get(k)
            if isinstance(v,(int,float)) and np.isfinite(v):phase[k].append(v)
    report=dict(status="ARCHIVE_PROXY_ONLY",counts=dict(counts),lag={k:stats(v) for k,v in metrics.items()},
                cyclesWithCompute=len(computed),cycleDuration=stats(computed),phase={k:stats(v) for k,v in phase.items()},
                note="Recorded is the frozen decision time, not SQLite commit. Archive receipt may differ from scanner receipt; compute residual is not isolated CPU time. Unknown legacy REST remains null; cycle context sums are not wall time.")
    (outdir/(stem+"-pipeline-summary.json")).write_text(json.dumps(report,indent=2),encoding="utf8")
    return report

def extra_signals(z, groups, rejected):
    """Older DETAIL exposes capped event histories, not new full ledgers."""
    seen=set()
    for name,source in (("r11_events.csv","legacy_r11"),("r111_events.csv","legacy_r111"),("r112_joined.csv","legacy_r112")):
        if name not in z.namelist(): continue
        with z.open(name) as f:
            import io
            for r in csv.DictReader(io.TextIOWrapper(f,"utf-8")):
                try:
                    payload=json.loads(r["payload"] or "{}")
                    if payload.get("state")!="READY": continue
                    t=int(r["decision"]); cut=int(r["cutoff"])
                    if not cut<=t or int(payload.get("decisionAt",-1))!=t or not cut<=int(payload.get("readyAt",-1))<=t:
                        rejected[source+":clock"]+=1;continue
                    side=lg.side(r["direction"])
                    if side!=lg.side(payload.get("direction")):rejected[source+":side"]+=1;continue
                    version=r.get("version") or "UNVERIFIED_R112_ARCHIVE"
                    rule=(payload.get("setup") or r.get("cohort") or "READY")
                    k=(source,version,rule,r["symbol"],t,side)
                    if k in seen:continue
                    seen.add(k);groups[k[:3]].append((r["symbol"],t,side,lg.positive(payload.get("readyAtr"))))
                except (KeyError,ValueError,TypeError):rejected[source+":invalid"]+=1

def first(mask):
    # argmax alone incorrectly returns zero when there is no hit.
    return np.where(mask.any(axis=1),mask.argmax(axis=1),MAX).astype(np.int16)

def gross_at(op,hi,lo,close,stop,si,ti,tp):
    ix=np.minimum(si,ti); out=np.take_along_axis(op,np.minimum(ix,MAX-1)[:,None],1)[:,0]
    st=stop if np.ndim(stop)==1 else np.take_along_axis(stop,np.minimum(ix,MAX-1)[:,None],1)[:,0]
    fill=np.where(si<=ti,np.minimum(out,st),tp)
    return np.where(ix[:,None]<H[None,:],fill[:,None],close[:,H-1])

def barrier_state(si,ti):
    """0 missing; 1 time; 2 TP; 3 SL; 4 same-bar ambiguity (SL-first)."""
    ix=np.minimum(si,ti)
    hit=np.where(si==ti,4,np.where(si<ti,3,2)).astype(np.uint8)
    return np.where(ix[:,None]<H[None,:],hit[:,None],1).astype(np.uint8)

def trail(op,hi,lo,close,receipts,opens,tp,sl,with_state=False):
    # Receipt-gated close updates cannot tighten against the same bar's wick.
    n=len(op); updates=np.full((n,MAX+1),-np.inf,np.float32)
    # Relative future bar open; ceil(receipt/minute) then subtract entry minute.
    activation=np.maximum(np.arange(MAX)[None,:]+1, (receipts+M-1)//M-opens[:,None]//M)
    i,j=np.where((close>=tp)&(activation>=0)&(activation<MAX))
    np.maximum.at(updates,(i,activation[i,j]),close[i,j]-sl)
    stop=np.maximum.accumulate(updates[:,:MAX],axis=1)
    np.maximum(stop,-sl,out=stop)
    si=first(lo<=stop); ti=np.full(n,MAX,dtype=np.int16)
    gross=gross_at(op,hi,lo,close,stop,si,ti,tp)
    if with_state:return gross,np.where(si[:,None]<H[None,:],5,1).astype(np.uint8)
    return gross

def precompute(series, anchors, asof, with_state=False):
    """Vectorized all policies from each unique future price path."""
    n=len(anchors); cube=np.full((n,2,len(H),K),np.nan,np.float32)
    mfe=np.full((n,2,len(H)),np.nan,np.float32); mae=mfe.copy()
    states=np.zeros(cube.shape,np.uint8) if with_state else None
    b=series.b; idx=np.array([series.idx.get(int(t)+M-1,-1) for t in anchors],np.int32)
    # Fixed chunks cap allocation even for long archives.
    values=np.array([(x.o,x.h,x.l,x.c) for x in b],np.float64)
    rec=np.array([x.receipt for x in b],np.int64); runs=np.array(series.run)
    if not len(b):return (cube,mfe,mae,states) if with_state else (cube,mfe,mae)
    tr=np.full(len(b),np.nan)
    tr[1:]=np.maximum.reduce([values[1:,1]-values[1:,2],abs(values[1:,1]-values[:-1,3]),abs(values[1:,2]-values[:-1,3])])
    for off in range(0,n,384):
        end=min(n,off+384); a=anchors[off:end]; ii=idx[off:end]
        safe=np.maximum(ii,0)
        mat=np.minimum(safe[:,None]+np.arange(MAX),len(b)-1)
        received=rec[mat]; v=values[mat]
        valid=(ii[:,None]>=0)&(runs[safe,None]>=H)&(a[:,None]+H*M-1<asof)&(np.maximum.accumulate(received,axis=1)[:,H-1]<=asof)
        base=v[:,0,0]
        prices=(100*(v/base[:,None,None]-1)).astype(np.float32)
        atrs=[]
        for d in DELAYS:
            # At decision floor, strictly earlier closed minute with one-bar lag.
            decision=a-(1+d)*M
            past=np.array([series.idx.get(int(t)-M-1,-1) for t in decision])
            ai=np.maximum(past-14,0)
            inds=np.minimum(ai[:,None]+np.arange(15),len(b)-1)
            ok=(past>=14)&(runs[ai]>=15)&(rec[inds].max(axis=1)<=decision)
            risk=np.where(ok,np.sum(tr[inds[:,1:]],axis=1)/14/values[np.maximum(past,0),3]*100,np.nan).astype(np.float32)
            atrs.append(risk)
        for side in (0,1):
            op=prices[:,:,0] if side==0 else -prices[:,:,0]
            hi=prices[:,:,1] if side==0 else -prices[:,:,2]
            lo=prices[:,:,2] if side==0 else -prices[:,:,1]
            close=prices[:,:,3] if side==0 else -prices[:,:,3]
            result=cube[off:end,side]
            state=states[off:end,side] if with_state else None
            result[:,:,0]=close[:,H-1]
            if with_state:state[:,:,0]=1
            mfe[off:end,side]=np.maximum(0,np.maximum.accumulate(hi,axis=1)[:,H-1])
            mae[off:end,side]=np.minimum(0,np.minimum.accumulate(lo,axis=1)[:,H-1])
            target={t:first(hi>=t) for t in set(TPS)}
            stop={s:first(lo<=-s) for s in set(SLS)}
            for k,(t,s) in enumerate(FIX,1):
                result[:,:,k]=gross_at(op,hi,lo,close,np.full(len(a),-s),stop[s],target[t],t)
                if with_state:state[:,:,k]=barrier_state(stop[s],target[t])
            for pi,(t,s) in enumerate(TRAILS):
                if with_state:
                    result[:,:,BASE-2+pi],state[:,:,BASE-2+pi]=trail(op,hi,lo,close,received,a,t,s,True)
                else:result[:,:,BASE-2+pi]=trail(op,hi,lo,close,received,a,t,s)
            for di,risk in enumerate(atrs):
                for pi,(t,s) in enumerate(ATR_POLICIES):
                    tp=np.maximum(3.,risk*t); sl=risk*s
                    si,ti=first(lo<=-sl[:,None]),first(hi>=tp[:,None])
                    rr=gross_at(op,hi,lo,close,-sl,si,ti,tp)
                    risk_ok=np.isfinite(risk[:,None])&(risk[:,None]>0)
                    result[:,:,BASE+2*di+pi]=np.where(risk_ok,rr,np.nan)
                    if with_state:state[:,:,BASE+2*di+pi]=np.where(risk_ok,barrier_state(si,ti),0)
            result[~valid]=np.nan
            if with_state:state[~valid]=0
            mfe[off:end,side][~valid]=np.nan;mae[off:end,side][~valid]=np.nan
    return (cube,mfe,mae,states) if with_state else (cube,mfe,mae)

def broad_market(data, start, stop, asof):
    """Same-anchor directional market median HOLD, NOT a NO_TRIGGER match.
    For exit policies it is deliberately labeled HOLD comparator, not alpha.
    """
    width=(stop-start)//M+1
    mat=np.full((len(data),width,len(H)),np.nan,np.float32)
    for si,series in enumerate(data.values()):
        o=np.array([b.o for b in series.b]); c=np.array([b.c for b in series.b])
        t=np.array([b.close-M+1 for b in series.b],np.int64); r=np.array([b.receipt for b in series.b],np.int64)
        ix=np.where((t>=start)&(t<=stop))[0]; runs=np.array(series.run)
        for hi,h in enumerate(H):
            j=ix[(runs[ix]>=h)&(t[ix]+h*M-1<asof)]
            if not len(j):continue
            # Receipt cutoff all bars, using sliding_max of received.
            mx=np.lib.stride_tricks.sliding_window_view(r,int(h)).max(axis=1)
            j=j[mx[j]<=asof]
            mat[si,(t[j]-start)//M,hi]=100*(c[j+h-1]/o[j]-1)
    count=np.isfinite(mat).sum(axis=0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore",RuntimeWarning); med=np.nanmedian(mat,axis=0)
    return np.where(count>=20,med,np.nan),count

def choose_nonoverlap(ids,anchors,valid,h):
    # stable sort by symbol and chronological entry. Invalid paths cannot block.
    ix=np.flatnonzero(valid); ix=ix[np.lexsort((anchors[ix],ids[ix]))]
    keep=[]; previous=-1; until=-1
    for i in ix:
        s=ids[i]; t=anchors[i]
        if s!=previous:previous=s;until=-1
        if t>=until:keep.append(i);until=t+h*M
    return np.array(keep,np.int64)

def summarize(gross, mfe, mae, syms, anchors, control, nsyms, h, ix=None,states=None):
    valid=np.isfinite(gross)
    if ix is None:ix=choose_nonoverlap(syms,anchors,valid,h)
    if not len(ix):return None
    raw_n=int(valid.sum()); x=gross[ix]; sym=syms[ix]; tm=anchors[ix]
    scores=np.bincount(sym,weights=x,minlength=nsyms)
    present=np.unique(sym); best=present[np.lexsort((present,-scores[present]))[:3]]
    mask=~np.isin(sym,best); q=x[mask]; qs=sym[mask]; qt=tm[mask]; n=len(q)
    out={"raw_n":raw_n,"nonoverlap_n":len(ix),"n":n,"symbols":len(np.unique(qs)),
         "clusters15m":len(np.unique(qt//(15*M))),"raw_gross":float(np.mean(gross[valid])),
         "nonoverlap_gross":float(np.mean(x))}
    if not n:return out
    out.update(mfe=float(np.mean(mfe[ix][mask])),mae=float(np.mean(mae[ix][mask])))
    ctrl=control[ix][mask]; ok=np.isfinite(ctrl)
    out["market_n"]=int(ok.sum())
    out["gross_excess_vs_market_hold"]=float(np.mean(q[ok]-ctrl[ok])) if ok.any() else None
    win=q[q>0];loss=q[q<0]
    out.update(gross=float(q.mean()),win=float(len(win)/n),up=float(win.mean()) if len(win) else None,
               down=float(loss.mean()) if len(loss) else None,
               path_mfe3_rate=float(np.mean(mfe[ix][mask]>=3.)))
    out["rr"]=out["up"]/-out["down"] if out["up"] is not None and out["down"] else None
    if states is not None:
        codes=states[ix][mask]
        clean=q[codes!=4]
        out["clean_n"]=len(clean)
        out["clean_gross"]=float(clean.mean()) if len(clean) else None
        for code,name in ((1,"time_exit_rate"),(2,"tp_hit_rate"),(3,"sl_only_rate"),(4,"ambiguous_same_bar_rate"),(5,"trailing_stop_rate")):
            out[name]=float(np.mean(codes==code))
    return out

# R12 companion: no change to the immutable DETAIL or main exporter.
SPOT_KEYS=("spotMoneyFlow","spotCvdZ","spotPerpCvdZ")
SPOT_CONTEXT=("tfi","ret5","ret1","ret15","cvdZ","moneyFlow","candleMoneyFlow","spreadPct","atr5m","receiptAt","decisionAt","cutoff","price","spotDataStatus")
def decode_r12_payload(payload):
    """Known feature BLOB is zlib; events are JSON. Bound decompressed size."""
    import zlib
    if payload is None:return None,"null_payload"
    try:
        if isinstance(payload,(bytes,bytearray,memoryview)):
            raw=bytes(payload)
            if len(raw)>1_048_576:raise ValueError("payload too large")
            if raw.lstrip().startswith((b"{",b"[",b'"')):
                payload=raw.decode("utf8");codec="json_bytes"
            else:
                dec=zlib.decompressobj();raw=dec.decompress(raw,1_048_577)
                if len(raw)>1_048_576 or not dec.eof:raise ValueError("truncated/oversized zlib")
                payload=raw.decode("utf8");codec="zlib_json"
        else:codec="json_text"
        if len(payload)>1_048_576:raise ValueError("payload too large")
        obj=json.loads(payload)
        if isinstance(obj,str):obj=json.loads(obj);codec+="_double"
        if not isinstance(obj,(dict,list)):return None,"invalid_shape"
        return obj,codec
    except (ValueError,TypeError,UnicodeError,zlib.error,RecursionError):return None,"decode_error"

def spot_numeric(obj):
    # Booleans, strings and empty dictionaries are not numeric measurements.
    if isinstance(obj,bool):return False
    if isinstance(obj,(int,float)):
        try:return bool(np.isfinite(obj))
        except (TypeError,OverflowError):return False
    if isinstance(obj,dict):return any(spot_numeric(v) for v in obj.values())
    if isinstance(obj,list):return any(spot_numeric(v) for v in obj)
    return False

def spot_projection(obj,is_feature):
    # Known contractual path only is eligible for future C3; other nested keys
    # are recorded for diagnosis, never silently treated as causal features.
    root=obj.get("features") if is_feature and isinstance(obj,dict) else obj
    root=root if isinstance(root,dict) else {}
    values={k:root[k] for k in SPOT_KEYS if k in root}
    paths=[]
    def walk(x,path,depth):
        if depth>32:return
        if isinstance(x,dict):
            for k,v in x.items():
                if k in SPOT_KEYS:paths.append((path+"."+k,spot_numeric(v)))
                walk(v,path+"."+k,depth+1)
        elif isinstance(x,list):
            for i,v in enumerate(x):walk(v,path+f"[{i}]",depth+1)
    walk(obj,"$",0)
    return values,{k:root[k] for k in SPOT_CONTEXT if k in root},paths

def local_spot_db(outdir):
    # Only the existing canonical installed layout. Never search C: or create DB.
    dest=Path(outdir).resolve();results=dest.parent;trial=results.parent;root=trial.parent
    if results.name.lower()!="results" or trial.name.lower()!="trial" or root.name.lower()!="scalpradar":return None
    p=root/"database"/"signals.sqlite3"
    if (root/"main"/"app.py").is_file() and p.is_file():return p.resolve()
    return None

def export_spot_companion(dbpath,outdir,stem,manifest,detail_hash,*,scan_limit=150000,byte_limit=20*1024**2,seconds=20):
    """Read-only bounded projection of feature samples and event spot payload.
    Each SELECT is short, no transaction across batches, no checkpoint/DDL.
    Output is linked to DETAIL cutoff/hash and auto-included in RESEARCH-BATCH.
    """
    import sqlite3
    from contextlib import closing
    outdir=Path(outdir);dbpath=Path(dbpath).resolve()
    report={"schema":"r12-spot-companion-v1","detailSHA256":detail_hash,
            "snapshotMs":int(manifest["snapshotMs"]),"lowerExclusiveMs":manifest["sections"].get("candles_1m",{}).get("fromExclusiveMs"),
            "source":"read-only bounded rowid scan, NOT complete raw feature export",
            "spotFields":list(SPOT_KEYS),"contextFields":list(SPOT_CONTEXT),"tables":{}}
    low=report["lowerExclusiveMs"];low=int(low) if low is not None else -1;high=report["snapshotMs"]
    for table in ("r12_feature_samples","r12_events"):
        counts=Counter();versions=defaultdict(Counter);by_symbol=defaultdict(Counter);reasons=Counter();recent=Counter();status="complete";size=0;last=None;seen=0
        path=outdir/(stem+"-"+table+"-spot.jsonl")
        deadline=time.monotonic()+seconds
        try:
            with closing(sqlite3.connect(dbpath.as_uri()+"?mode=ro",uri=True,timeout=1,isolation_level=None)) as db:
                db.row_factory=sqlite3.Row
                db.execute("PRAGMA query_only=ON");db.execute("PRAGMA busy_timeout=1000")
                db.set_progress_handler(lambda:int(time.monotonic()>deadline),2000)
                if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                    status="table_missing"
                else:
                    with path.open("xb") as f:
                        while seen<scan_limit and time.monotonic()<deadline:
                            where="" if last is None else " WHERE rowid<?"
                            args=() if last is None else (last,)
                            query="SELECT rowid AS _rid,* FROM "+table+where+" ORDER BY rowid DESC LIMIT ?"
                            batch=db.execute(query,(*args,min(500,scan_limit-seen))).fetchall()
                            if not batch:break
                            for row in batch:
                                last=row["_rid"];seen+=1;item=dict(row);item.pop("_rid")
                                cutoff=int(item["cutoff"]);decision=item.get("decision")
                                if not low<cutoff<high or (decision is not None and int(decision)>high):
                                    counts["outside_detail_window"]+=1;continue
                                raw=item.pop("payload",None)
                                obj,codec=decode_r12_payload(raw);values,context,paths=spot_projection(obj,table=="r12_feature_samples")
                                numeric=any(spot_numeric(v) for v in values.values())
                                known_paths={("$.features." if table=="r12_feature_samples" else "$.")+k for k in SPOT_KEYS}
                                item.update(codec=codec,spot=values,context=context,otherSpotPaths=[p for p in paths if p[0] not in known_paths])
                                encoded=(json.dumps(item,separators=(",",":"),allow_nan=False,default=str)+"\n").encode("utf8")
                                if size+len(encoded)>byte_limit:status="byte_cap";break
                                f.write(encoded);size+=len(encoded)
                                counts["exported"]+=1;counts[codec]+=1
                                category="nonnull_numeric" if numeric else "present_no_numeric" if values else "missing_keys"
                                counts[category]+=1;versions[str(item.get("version"))][category]+=1;by_symbol[str(item.get("symbol"))][category]+=1
                                if any(nonnull for _,nonnull in paths):counts["any_nested_numeric"]+=1
                                for k in SPOT_KEYS:
                                    if k in values:counts[k+"_present"]+=1
                                    if spot_numeric(values.get(k)):counts[k+"_numeric"]+=1
                                if counts["exported"]<=1000:recent[category]+=1;recent[codec]+=1
                                reasons[str(item.get("reason",item.get("state","unknown")))]+=1
                            if status!="complete":break
                        else:status="scan_cap" if seen>=scan_limit else "time_cap"
        except (sqlite3.Error,OSError,ValueError,TypeError,RecursionError) as exc:
            status="partial_error";counts["error"]=str(exc)[:240]
        report["tables"][table]=dict(status=status,scanned_rows=seen,bytes=size,counts=dict(counts),recent_exported_1000=dict(recent),by_version={k:dict(v) for k,v in versions.items()},by_reason=dict(reasons),by_symbol={k:dict(v) for k,v in by_symbol.items()})
    (outdir/(stem+"-r12-spot-summary.json")).write_text(json.dumps(report,indent=2),encoding="utf8")
    return report


def capture_market_health(dbpath,outdir,stem,cut):
    """Only existing loopback API; no Binance connection or collector.
    Runtime time differs from immutable replay cutoff. Fail open for research.
    """
    import urllib.request
    import sqlite3
    from contextlib import closing
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    client=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    result={"schema":"market-data-health-v1","snapshotMs":cut,"runtimeReadMs":int(time.time()*1000),
            "source":"existing collector loopback only","endpoints":{},"storage":{}}
    for path in ("radar/r12","websocket","rest-budget","runtime"):
        try:
            with client.open("http://127.0.0.1:8765/api/"+path,timeout=2) as response:
                raw=response.read(2*1024**2+1)
                if len(raw)>2*1024**2:raise ValueError("response cap")
                o=json.loads(raw)
                result["endpoints"][path]=o.get("spot",{"status":"not available"}) if path=="radar/r12" else o
        except (OSError,ValueError) as exc:
            result["endpoints"][path]={"status":"unavailable","error":str(exc)[:160]}
    try:
        with closing(sqlite3.connect(Path(dbpath).resolve().as_uri()+"?mode=ro",uri=True,timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            end=time.monotonic()+8
            db.set_progress_handler(lambda:int(time.monotonic()>end),5000)
            for kind in ("kline_1m","spot_kline_1m","oi","mark_funding"):
                rows={}
                for s,n,lo,hi,rc,lag,late in db.execute("""SELECT symbol,count(*),min(source_ts),max(source_ts),max(received_at),
                       avg(received_at-source_ts),sum(received_at-source_ts>15000) FROM market_observations
                       WHERE kind=? AND source_ts>? AND source_ts<? AND received_at<=? GROUP BY symbol""",(kind,cut-24*60*M,cut,cut)):
                    rows[s]={"n":n,"firstClose":lo,"lastClose":hi,"lastReceipt":rc,"ageMs":cut-hi,
                             "meanStoredReceiptLagMs":lag,"after15s":late,"internalMissingMinutes":max(0,(hi-lo)//M+1-n) if kind.endswith("kline_1m") else None}
                result["storage"][kind]=rows
            # A flat JSONL member of the existing compressed batch, not a second
            # persistent database. Cap and disclose; original DB stays intact.
            if result["storage"].get("spot_kline_1m"):
                limit=20*1024**2;size=0;n=0;state="complete"
                with (Path(outdir)/(stem+"-spot-kline-1m.jsonl")).open("x",encoding="utf8") as f:
                    for symbol,t,receipt,payload in db.execute("""SELECT symbol,source_ts,received_at,payload FROM market_observations
                              WHERE kind='spot_kline_1m' AND source_ts>? AND source_ts<? AND received_at<=?
                              ORDER BY source_ts DESC""",(cut-24*60*M,cut,cut)):
                        line=json.dumps(dict(symbol=symbol,closeMs=t,receivedMs=receipt,payload=lg.mtf_decode(payload)),separators=(",",":"))+"\n"
                        b=len(line.encode("utf8"))
                        if size+b>limit:state="byte_cap";break
                        f.write(line);size+=b;n+=1
                result["spotArchive"]={"status":state,"rows":n,"bytes":size,"note":"Existing RESEARCH-BATCH ZIP compression only; not a complete DB backup."}
    except sqlite3.Error as exc:result["storageError"]=str(exc)[:160]
    result["note"]="Stored receipt lag includes recovery/bootstrap; not exchange latency. Missing rows are not zero volume."
    (Path(outdir)/(stem+"-market-data-health.json")).write_text(json.dumps(result,indent=2),encoding="utf8")
    return result


def mtf_metrics(gross,syms,anchors,h,ctrl,ix=None):
    """Closed-position equal isolated symbol sleeve stress metrics, not account P&L."""
    if ix is None:ix=choose_nonoverlap(syms,anchors,np.isfinite(gross),h)
    result={"signals":len(gross),"eligible":int(np.isfinite(gross).sum()),"n":len(ix)}
    if not len(ix):return result
    x=gross[ix].astype(float); ids=syms[ix]; times=anchors[ix]
    total=np.bincount(ids,weights=x)
    top=sorted(set(ids),key=lambda i:(-total[i],i))[:3]
    trim=~np.isin(ids,top)
    result.update(gross=float(x.mean()),gross_win=float(np.mean(x>0)),n_after3=int(trim.sum()),
                  symbols=len(set(ids)),blocks4h=len(set(times//(240*M))),
                  gross_after3=float(x[trim].mean()) if trim.any() else None)
    ok=np.isfinite(ctrl[ix]);result["market_n"]=int(ok.sum())
    result["excess_vs_market_hold"]=float(np.mean(x[ok]-ctrl[ix][ok])) if ok.any() else None
    for cost,tag in ((.10,"010"),(.20,"020"),(.30,"030")):
        net=x-cost
        result["net_roe10_"+tag]=float(10*net.mean())
        result["net_win_"+tag]=float(np.mean(net>0))
        loss=-net[net<0].sum()
        result["pf_"+tag]=float(net[net>0].sum()/loss) if loss>0 else None
        result["net_after3_roe10_"+tag]=float(10*net[trim].mean()) if trim.any() else None
    # 10% margin in a 10x position = 1x exposure of each independent
    # sleeve. Full-horizon non-overlap, closed-return drawdown only.
    dd=0.
    for sleeve in np.split(x,np.flatnonzero(np.diff(ids))+1):
        r=(sleeve-.20)/100.
        equity=np.r_[1.,np.cumprod(np.maximum(0.,1+r))]
        dd=max(dd,float(100*np.max(1-equity/np.maximum.accumulate(equity))))
    result["worst_symbol_sleeve_closed_dd020_pct"]=dd
    return result


def screen_mtf(path):
    """Compact evidence, one batch only. No promotion from overlapping windows."""
    groups=defaultdict(Counter)
    with path.open(encoding='utf8',newline='') as f:
        for row in csv.DictReader(f):
            key=(row['orientation'],row['direction'],int(row['horizon']),row['exit'])
            g=groups[key];g['tested']+=1
            if int(row['n'])<100:continue
            g['n100']+=1
            if int(row.get('blocks4h') or 0)<4:continue
            g['fourOccupiedBlocks']+=1
            for tag in ('010','020','030'):
                if float(row['net_roe10_'+tag])>0:g['positive'+tag]+=1
            if float(row['net_roe10_020'])<=0 or float(row.get('pf_020') or 0)<=1:continue
            g['positiveWithPF']+=1
            if int(row['n_after3'])<30 or float(row.get('net_after3_roe10_020') or 0)<=0:continue
            g['surviveTop3']+=1
            if row['exit']=='HOLD' and int(row['market_n'])==int(row['n']) and float(row.get('excess_vs_market_hold') or 0)>0:
                g['positiveBroadExcess']+=1
    return dict(status='NOT_PROMOTED',scope='rolling exploratory; occupied blocks may overlap across batches; broad HOLD only, no calibrated probabilities',
                groups=[dict(orientation=o,direction=d,horizon=h,exit=e,**g) for (o,d,h,e),g in sorted(groups.items())])

def _known_at_split(data,ordered,offsets,total,split):
    """Count bars received before fitting. No OHLC/return recomputation."""
    known=np.zeros((total,len(H)),dtype=bool)
    for s,times in ordered.items():
        series=data[s]
        if not series.b:continue
        late=np.r_[0,np.cumsum([b.receipt>=split for b in series.b])]
        first=np.searchsorted(series.t,times+M-1)
        for j,h in enumerate(H):
            ix=np.flatnonzero((times+h*M<=split)&(first+h<=len(series.b)))
            # A finite HOLD from precompute additionally requires a contiguous path.
            known[offsets[s]+ix,j]=late[first[ix]+h]==late[first[ix]]
    return known


def _block_sign(x):
    """Exact sign test and order-statistic interval for median block excess.
    Conditional on independent block signs. Ties count against superiority.
    """
    from math import comb
    n=len(x)
    if not n:return None,None
    vals=sorted(x)
    k=sum(v>0 for v in x)
    p=sum(comb(n,i) for i in range(k,n+1))/2**n
    tail=0;ci=None
    for j in range(n//2):
        tail+=comb(n,j)
        if 2*tail/2**n>.05:break
        ci=[vals[j],vals[-1-j]]
    return p,ci


def _validate_hold(x,syms,a,decision,h,ctrl,known,split,asof):
    """Fixed chronological split. No fit, threshold or rule selection on test labels."""
    valid=np.isfinite(x)
    train=choose_nonoverlap(syms,a,valid&known&(a+h*M<=split),h)
    test=choose_nonoverlap(syms,a,valid&(decision>=split+120*M)&(a+h*M<=asof),h)
    block=240*M
    y=x[test].astype(float)
    n=len(test)
    good=np.isfinite(ctrl[test])
    excess=y[good]-ctrl[test][good]
    b=a[test][good]//block
    # Exclude paths straddling a UTC block boundary from block inference.
    within=a[test][good]+h*M<=(b+1)*block
    means=[float(excess[within&(b==i)].mean()) for i in np.unique(b[within])]
    p,ci=_block_sign(means)
    r=dict(train_n=len(train),train_blocks=len(np.unique(a[train]//block)),holdout_n=n,
           market_n=len(excess),gross_excess_pp=float(excess.mean()) if len(excess) else None,
           block_n=len(means),block_sample_n=int(within.sum()),block_median_ci95_pp=ci,
           block_excess_pp=means,p_sign=p,forecast=None,brier=None,calibration_gap=None)
    if n:
        r.update(gross_pp=float(y.mean()),gross_win=float(np.mean(y>0)))
        for cost,tag in ((.10,'010'),(.20,'020'),(.30,'030')):
            net=y-cost
            loss=-net[net<0].sum()
            r['net_roe10_'+tag]=float(net.mean()*10)
            r['net_win_'+tag]=float(np.mean(net>0))
            r['pf_'+tag]=float(net[net>0].sum()/loss) if loss>0 else None
    if len(train)>=100 and r['train_blocks']>=2:
        f=(int(np.sum(x[train].astype(float)>.20))+1)/(len(train)+2)
        r['forecast']=f
        if n:
            actual=(y>.20).astype(float)
            r.update(brier=float(np.mean((actual-f)**2)),calibration_gap=float(actual.mean()-f))
    r['sufficient']=(r['forecast'] is not None and n>=100 and len(excess)==n
                     and len(means)>=4 and ci is not None)
    return r


def completed_blocks(x,syms,a,ctrl,h,begin,asof):
    """Only whole UTC windows inside the input. No cross-block trade."""
    width=240*M
    block=a//width
    eligible=(np.isfinite(x)&(block*width>=begin)&((block+1)*width<=asof)
              &(a+h*M<=(block+1)*width))
    keep=choose_nonoverlap(syms,a,eligible,h)
    result=[]
    for b in np.unique(block[keep]):
        ix=keep[block[keep]==b]
        y=x[ix].astype(float)
        net=y-.20
        matched=np.isfinite(ctrl[ix])
        result.append(dict(utc=int(b*width),n=len(ix),wins=int((net>0).sum()),
            gain=float(net[net>0].sum()),loss=-float(net[net<0].sum()),
            matched=int(matched.sum()),excess=float((y[matched]-ctrl[ix][matched]).sum())))
    return result


def fixed_review(reports):
    """Freeze first seen source for each block, including absent rules.
    One scheduled review after 12 training + 24 held-out populated blocks.
    """
    width=240*M
    blocks={}
    for doc in sorted(reports,key=lambda d:d['snapshotMs']):
        buckets=defaultdict(dict)
        for row in doc['rows']:
            key=(row['rule'],row['orientation'],row['direction'],row['horizon'])
            for summary in row.get('completed',[]):
                b=summary['utc']
                if b%width or b<doc['beginMs'] or b+width>doc['snapshotMs']:continue
                buckets[b][key]=summary
        for b,rows in buckets.items():blocks.setdefault(b,(doc['snapshotMs'],rows))
    train=sorted(blocks)[:12]
    # Fit using data available before the latest training export, not backdated.
    cutoff=max((blocks[b][0] for b in train),default=0)+120*M
    test=[b for b in sorted(blocks) if b>=cutoff][:24] if len(train)==12 else []
    out=dict(schema='office-chronological-v1',status='COLLECTING',trainingBlocks=train,
             testBlocks=test,firstSource={str(b):blocks[b][0] for b in train+test},
             targetTrain=12,targetTest=24,rows=[],
             scope='First snapshot per occupied UTC 4h window. No cross-block trades. Windows can be dependent or incomplete. One diagnostic look. No auto-promotion.')
    if len(test)<24:return out
    out['status']='REVIEW_ONLY'
    # Family is frozen on training data. No late additions based on test profit.
    keys=sorted(set().union(*(blocks[b][1].keys() for b in train)))
    for key in keys:
        def samples(seq):return [blocks[b][1][key] for b in seq if key in blocks[b][1]]
        tr=samples(train);te=samples(test)
        nt=sum(x['n'] for x in tr);n=sum(x['n'] for x in te)
        r=dict(zip(('rule','orientation','direction','horizon'),key))
        r.update(trainN=nt,n=n,testOccupied=len(te),screen='INSUFFICIENT',p=1.,q=None)
        out['rows'].append(r)
        if not n or nt<100 or len(tr)<2:continue
        p=(1+sum(x['wins'] for x in tr))/(nt+2)
        obs=sum(x['wins'] for x in te)/n
        matched=sum(x['matched'] for x in te)
        gain=sum(x['gain'] for x in te);loss=sum(x['loss'] for x in te)
        r.update(trainFrequency=p,observed=obs,gap=obs-p,brier=obs*(1-p)**2+(1-obs)*p*p,
                 netROE10_020=10*(gain-loss)/n,pf020=gain/loss if loss else None,matched=matched)
        if matched!=n or n<100:continue
        means=[x['excess']/x['n'] for x in te]
        raw,ci=_block_sign(means)
        if ci is None:continue
        r.update(p=raw,medianBlockCI95=ci,screen='FAIL',
                 grossExcess=sum(x['excess'] for x in te)/matched)
    m=len(keys);harm=sum(1/i for i in range(1,m+1));q=1.
    ranked=sorted(out['rows'],key=lambda r:r['p'])
    for i in range(m,0,-1):
        r=ranked[i-1]
        q=min(q,r['p']*m*harm/i)
        if r['screen']=='INSUFFICIENT':continue
        r['q']=q
        if (q<=.05 and r['netROE10_020']>0 and (r['pf020'] or 0)>1 and
                r['medianBlockCI95'][0]>0 and r['grossExcess']>0):
            r['screen']='REVIEW_ONLY'
    out['counts']=dict(Counter(r['screen'] for r in out['rows']))
    return out


def history_review(folder,current):
    """Only completed OFFICE batches in this installation with same code."""
    def previous():
        if folder.parent.name=='results' and folder.parent.parent.name.lower()=='trial':
            for d in sorted(folder.parent.glob('20*')):
                if d==folder or not d.is_dir() or d.is_symlink():continue
                try:
                    status=json.loads((d/'batch-status.json').read_bytes())
                    if status['status']!='complete' or status['snapshotMs']>=current['snapshotMs']:continue
                    path=next(d.glob('*-mtf-validation.json'))
                    if path.stat().st_size>16_000_000:continue
                    doc=json.loads(path.read_bytes())
                    doc['rows']=[{k:r[k] for k in ('rule','orientation','direction','horizon','completed')}
                                 for r in doc['rows'] if r.get('completed')]
                    if (doc.get('protocol')==current['protocol'] and doc['snapshotMs']==status['snapshotMs']
                            and doc.get('site')=='OFFICE'):yield doc
                except (ValueError,KeyError,OSError,StopIteration,TypeError):continue
        yield current
    # Restrict history memory even after months of rolling snapshots.
    reports=[]
    for doc in previous():
        reports.append(doc)
        if len(reports)>=40 and len(reports)%10==0:
            review=fixed_review(reports)
            if review['status']=='REVIEW_ONLY':return review
    return fixed_review(reports)

def mtf_validation(data,groups,arr,ordered,offsets,sid,market,start,lower,asof):
    """One diagnostic per existing delay-zero HOLD rule, orientation and horizon."""
    begin=max(lower,asof-1440*M,min(s.t[0]-M+1 for s in data.values() if s.t))
    split=(begin+asof)//2
    known=_known_at_split(data,ordered,offsets,len(arr),split)
    results=[]
    for (_,_,rule),items in sorted(groups.items()):
        for oi,original in enumerate(('LONG','SHORT')):
            rows=[r for r in items if r[2]==original]
            if not rows:continue
            syms=np.array([sid[r[0]] for r in rows])
            decision=np.array([r[1] for r in rows],np.int64)
            a=(decision//M+1)*M
            loc=np.array([offsets[r[0]]+np.searchsorted(ordered[r[0]],t) for r,t in zip(rows,a)])
            for orientation,si in (('ORIGINAL',oi),('INVERSE',1-oi)):
                for j,h in enumerate(H):
                    ctrl=(1 if si==0 else -1)*market[(a-start)//M,j]
                    r=_validate_hold(arr[loc,si,j,0],syms,a,decision,int(h),ctrl,known[loc,j],split,asof)
                    r['completed']=completed_blocks(arr[loc,si,j,0],syms,a,ctrl,int(h),begin,asof)
                    results.append(dict(rule=rule,original=original,direction=('LONG','SHORT')[si],
                                        orientation=orientation,horizon=int(h),**r))
    # Single BY family including untestable rows at p=1, no selection by profit.
    m=len(results)
    harmonic=sum(1/k for k in range(1,m+1))
    ranked=sorted(results,key=lambda r:r['p_sign'] if r['sufficient'] else 1.)
    q=1.
    for k in range(m,0,-1):
        row=ranked[k-1]
        if row['sufficient']:
            q=min(q,row['p_sign']*m*harmonic/k)
            row['q_by']=q
            ok=(q<=.05 and row['block_median_ci95_pp'][0]>0 and row['gross_excess_pp']>0
                and row['net_roe10_020']>0 and (row['pf_020'] or 0)>1)
            row['screen']='REVIEW_ONLY' if ok else 'FAIL'
        else:row.update(q_by=None,screen='INSUFFICIENT')
    return dict(status='NOT_PROMOTED',schema='mtf-hold-validation-v1',delay=0,exit='HOLD',
        beginMs=begin,splitMs=split,holdoutDecisionFromMs=split+120*M,snapshotMs=asof,
        counts=dict(Counter(r['screen'] for r in results)),
        notes=['Rolling batch only. No independent confirmation across overlapping exports.',
               '50/50 clock split. Training receipts strictly before split. 120m embargo. Full horizon non-overlap per symbol.',
               'Forecast is Laplace-smoothed training frequency for net 0.20% win, not a calibrated individual score. Gap = observed minus forecast.',
               'Net ROE = 10 x (gross pp - round-trip cost pp). PF undefined without losses.',
               'Same-entry-minute signed broad market median HOLD (>=20 instruments), not R8 matched alpha.',
               'Sign test on occupied 4h UTC mean excess blocks excluding cross-boundary paths. Independence unverified. Median CI null if too few blocks.',
               'BY family all observed rule, orientation, side and horizon combinations. Insufficient tests enter at p=1.'],
        rows=results)


def write_mtf_scorecard(path,groups,arr,me,ma,state,ordered,offsets,sid,market,start):
    """Uses exactly the same already computed full exit grid and entry paths.
    Compact comparison for all horizons; keep the detailed legacy grid intact.
    """
    fields=["rule","original","direction","orientation","delay","horizon","exit",
            "signals","eligible","n","n_after3","symbols","blocks4h","gross","gross_win",
            "gross_after3","market_n","excess_vs_market_hold","mfe","mae","ambiguous",
            "worst_symbol_sleeve_closed_dd020_pct"]+[prefix+tag for tag in ("010","020","030") for prefix in ("net_roe10_","net_win_","pf_","net_after3_roe10_")]
    count=0
    # Compare hold, existing TP ladder at 1.5% stop plus trails, without
    # inflating the legacy multi-delay/parameter/regime grid.
    policies=[(i,n) for i,n in enumerate(NAMES[:BASE]) if n=="HOLD" or n.endswith("_SL1.5") or n.startswith("TRAIL")]
    with path.open("x",newline="",encoding="utf8") as f:
        w=csv.DictWriter(f,fields);w.writeheader()
        for (_,_,rule),items in sorted(groups.items()):
            for original,oi in (("LONG",0),("SHORT",1)):
                rows=[r for r in items if r[2]==original]
                if not rows:continue
                syms=np.asarray([sid[r[0]] for r in rows]);a=np.asarray([(r[1]//M+1)*M for r in rows],dtype=np.int64)
                loc=np.asarray([offsets[r[0]]+np.searchsorted(ordered[r[0]],t) for r,t in zip(rows,a)])
                for orientation,si in (("ORIGINAL",oi),("INVERSE",1-oi)):
                    for hi,h in enumerate(H):
                        ctrl=(1 if si==0 else -1)*market[(a-start)//M,hi]
                        valid=np.isfinite(arr[loc,si,hi,0])
                        keep=choose_nonoverlap(syms,a,valid,int(h))
                        for pi,policy in policies:
                            # Market HOLD benchmark is only like-for-like for HOLD.
                            stats=mtf_metrics(arr[loc,si,hi,pi],syms,a,int(h),ctrl if policy=="HOLD" else np.full(len(a),np.nan),ix=keep)
                            if len(keep):
                                stats.update(mfe=float(me[loc[keep],si,hi].mean()),mae=float(ma[loc[keep],si,hi].mean()),
                                             ambiguous=float(np.mean(state[loc[keep],si,hi,pi]==4)))
                            w.writerow(dict(rule=rule,original=original,direction=("LONG","SHORT")[si],
                                            orientation=orientation,delay=0,horizon=int(h),exit=policy,**stats));count+=1
    return count


def run(source, outdir, lower, regimes=False):
    t0=time.monotonic(); source=Path(source)
    with zipfile.ZipFile(source) as z:
        manifest=json.loads(z.read("detail/manifest.json")); asof=int(manifest["snapshotMs"])
        data=load_series(z,"1m",M); groups,rejected=lg.signals(z);extra_signals(z,groups,rejected)
        sections=list(manifest["sections"]);meta_counts=r08_meta_gate(z,groups,rejected)
        pipeline=pipeline_audit(z,outdir,source.stem)
        # Existing live trial owns this one batch; no other worker/collector.
        try:
            mtf,mtf_report=lg.mtf_office(z,data,local_spot_db(outdir),lower,asof)
        except (OSError,ValueError,RuntimeError,KeyError) as exc:
            mtf={};mtf_report={"schema":lg.MTF_VERSION,"status":"failed","error":str(exc)[:240],"snapshotMs":asof}
        mtf_path=outdir/(source.stem+"-mtf-status.json")
        mtf_report["scorecardStatus"]="pending" if mtf else "unavailable"
        mtf_path.write_text(json.dumps(mtf_report,indent=2),encoding="utf8")
        print("MTF",mtf_report["status"],"groups",len(mtf),flush=True)
    # Only an installed trial sees the live DB; cloud replays remain archive-only.
    spot_db=local_spot_db(outdir)
    if spot_db is not None:
        try:
            export_spot_companion(spot_db,outdir,source.stem,manifest,hashlib.sha256(source.read_bytes()).hexdigest())
        except (OSError,ValueError,RuntimeError) as exc:
            print("R12 spot companion unavailable:",str(exc)[:240],flush=True)
        try:capture_market_health(spot_db,outdir,source.stem,asof)
        except (OSError,ValueError,RuntimeError) as exc:
            print("Market health unavailable:",str(exc)[:240],flush=True)
    volatility=extreme_signals(data,groups,rejected,asof)
    challenger_counts=challenger_signals(data,groups,rejected,asof)
    vol_path=outdir/(source.stem+"-volatility.csv")
    with vol_path.open("x",newline="",encoding="utf8") as f:
        columns=["symbol","rule","direction","close_ms","decision_ms","receipt_lag_ms","open","high","low","close","up_pct","down_pct","body_pct"]
        writer=csv.DictWriter(f,columns);writer.writeheader()
        for event in volatility:
            if lower<event["decision_ms"]<asof:writer.writerow(event)
    groups={k:[r for r in v if lower<r[1]<asof and r[0] in data] for k,v in groups.items()}
    groups={k:v for k,v in groups.items() if v}
    if regimes:
        @lru_cache(maxsize=32768)
        def regime(t):return direction_regime(data.get("BTCUSDT"),t)
        for k,items in list(groups.items()):
            by=defaultdict(list)
            for item in items:by[regime(item[1])].append(item)
            for r,v in by.items():groups[(k[0],k[1],k[2]+"|REGIME="+r)]=v
    print(source.name, "loaded",len(data), "symbols",sum(len(v) for v in groups.values()), "signals",len(groups),"groups",flush=True)
    if not groups and not mtf:return
    symbols=sorted(data); sid={s:i for i,s in enumerate(symbols)}
    requested=defaultdict(set)
    for v in groups.values():
        for s,t,*_ in v:
            for d in DELAYS:requested[s].add((t//M+1+d)*M)
    for v in mtf.values():
        for s,t,*_ in v:requested[s].add((t//M+1)*M)
    start=min(min(a) for a in requested.values()); stop=max(max(a) for a in requested.values())
    market,market_n=broad_market(data,start,stop,asof)
    # One price-path cache per period, not one replay per rule.
    offsets={}; ordered={}; total=sum(len(a) for a in requested.values())
    # Cache size is known in advance; do not compete with the collector
    # for the final free gigabytes of D:. No cleanup of history on failure.
    cache_bytes=total*2*len(H)*(K*5+8)
    if shutil.disk_usage(outdir).free<cache_bytes+2*1024**3:
        raise RuntimeError("Insufficient free space for trial cache; collector history retained")
    with tempfile.TemporaryDirectory(prefix="office-grid-",dir=outdir) as d:
        arr=np.memmap(Path(d)/"gross.bin",dtype="float32",mode="w+",shape=(total,2,len(H),K))
        me=np.memmap(Path(d)/"mfe.bin",dtype="float32",mode="w+",shape=(total,2,len(H)))
        ma=np.memmap(Path(d)/"mae.bin",dtype="float32",mode="w+",shape=me.shape)
        state=np.memmap(Path(d)/"state.bin",dtype="uint8",mode="w+",shape=arr.shape)
        cursor=0
        for i,(s,a) in enumerate(sorted(requested.items())):
            a=np.array(sorted(a),np.int64); n=len(a);ordered[s]=a;offsets[s]=cursor
            arr[cursor:cursor+n],me[cursor:cursor+n],ma[cursor:cursor+n],state[cursor:cursor+n]=precompute(data[s],a,asof,True)
            cursor+=n
            if (i+1)%150==0:print(source.name,"paths",i+1,"/",len(requested),flush=True)
        dest=outdir/(source.stem+"-batch.csv")
        fields=["experiment_track","return_basis","source","version","rule","original","direction","orientation","delay","horizon","exit","raw_n","nonoverlap_n","n","symbols","clusters15m","raw_gross","nonoverlap_gross","mfe","mae","market_n","gross_excess_vs_market_hold","gross","win","up","down","rr","path_mfe3_rate","time_exit_rate","tp_hit_rate","sl_only_rate","ambiguous_same_bar_rate","trailing_stop_rate","clean_n","clean_gross"]
        counts=Counter()
        with dest.open("x",newline="",encoding="utf8") as f:
            writer=csv.DictWriter(f,fields);writer.writeheader()
            for (origin,version,rule),items in sorted(groups.items()):
                for original,ori_idx in (("LONG",0),("SHORT",1)):
                    rows=[x for x in items if x[2]==original]
                    if not rows:continue
                    syms=np.array([sid[x[0]] for x in rows]); t=np.array([x[1] for x in rows],np.int64)
                    for di,delay in enumerate(DELAYS):
                        a=(t//M+1+delay)*M
                        loc=np.array([offsets[x[0]]+np.searchsorted(ordered[x[0]],q) for x,q in zip(rows,a)])
                        policy_idx=list(range(BASE))+[BASE+2*di,BASE+2*di+1]
                        for orient,side in (("ORIGINAL",ori_idx),("INVERSE",1-ori_idx)):
                            sign=1 if side==0 else -1
                            for hi,h in enumerate(H):
                                gs=arr[loc,side,hi][:,policy_idx]; codes=state[loc,side,hi][:,policy_idx]; mf=me[loc,side,hi]; mm=ma[loc,side,hi]
                                ctrl=sign*market[(a-start)//M,hi]
                                counts["planned"]+=len(NAMES)
                                # Reuse same non-overlap path geometry in robust statistics.
                                ix_base=choose_nonoverlap(syms,a,np.isfinite(gs[:,0]),int(h))
                                ix_atr=choose_nonoverlap(syms,a,np.isfinite(gs[:,-1]),int(h))
                                for pi,name in enumerate(NAMES):
                                    s=summarize(gs[:,pi],mf,mm,syms,a,ctrl,len(symbols),int(h),ix_base if pi<BASE else ix_atr,states=codes[:,pi])
                                    if s is None:counts["no_observed"]+=1;continue
                                    counts["observed"]+=1
                                    if s["n"]>=30:
                                        counts["n30"]+=1
                                        if s["gross"]>0:counts["positive_gross"]+=1
                                    writer.writerow(dict(experiment_track=("challenger_raw_ohlcv" if origin=="challenger_ohlcv" else "challenger_recorded_subset" if origin=="challenger_recorded_gate" else "raw_volatility" if origin=="volatility_1m" else "recorded_replay"),return_basis=RETURN_BASIS,source=origin,version=version,rule=rule,original=original,direction=("LONG","SHORT")[side],orientation=orient,delay=delay,horizon=h,exit=name,**s))
            f.flush()
        if mtf:
            try:
                mtf_report["scorecardRows"]=write_mtf_scorecard(outdir/(source.stem+"-mtf-scorecard.csv"),mtf,arr,me,ma,state,ordered,offsets,sid,market,start)
                summary=screen_mtf(outdir/(source.stem+"-mtf-scorecard.csv"))
                (outdir/(source.stem+"-mtf-screen.json")).write_text(json.dumps(summary,indent=2),encoding="utf8")
                mtf_report["scorecardStatus"]="evaluated"
            except (OSError,ValueError,RuntimeError,KeyError) as exc:
                mtf_report["scorecardStatus"]="failed";mtf_report["error"]=str(exc)[:240]
            try:
                validation=mtf_validation(data,mtf,arr,ordered,offsets,sid,market,start,lower,asof)
                protocol=hashlib.sha256()
                for mod in (__file__,lg.__file__,sys.modules[load_series.__module__].__file__):
                    protocol.update(Path(mod).read_bytes())
                protocol.update(repr(list(map(int,H))).encode())
                validation.update(protocol=protocol.hexdigest(),site="OFFICE" if (outdir.parent.name=="results" and outdir.parent.parent.name.lower()=="trial") else "REPLAY")
                validation["multiBatch"]=history_review(outdir,validation)
                (outdir/(source.stem+"-mtf-validation.json")).write_text(
                    json.dumps(validation,allow_nan=False,separators=(',',':')),encoding='utf8')
                mtf_report["validationCounts"]=validation["counts"]
                mtf_report["validationStatus"]=validation["status"]
            except (OSError,ValueError,TypeError,RuntimeError,KeyError,IndexError) as exc:
                mtf_report["validationStatus"]="failed";mtf_report["validationError"]=str(exc)[:240]
            mtf_path.write_text(json.dumps(mtf_report,indent=2),encoding="utf8")
        del arr,me,ma,state
    report=dict(schema=GRID_VERSION,mtf=mtf_report,pipelineAudit=pipeline["status"],costSimulation=False,minimumTargetPct=3.,volatilityThresholdPct=VOL_THRESHOLD,volatilityWindowMinutes=VOL_WINDOWS,returnBasis=RETURN_BASIS,challengerCounts=challenger_counts,metaGateCounts=meta_counts,volatilityEvents=sum(lower<e["decision_ms"]<asof for e in volatility),input=source.name,sha256=hashlib.sha256(source.read_bytes()).hexdigest(),lowerExclusiveMs=lower,snapshotMs=asof,
                seconds=round(time.monotonic()-t0,2),pathCacheBytes=cache_bytes,uniqueEntryPaths=total,symbols=len(data),signals=sum(len(v) for v in groups.values()),formulaGroups=len(groups),grid=dict(counts),rejected=dict(rejected),sections=sections,
                policyNames=NAMES,horizons=H.tolist(),delays=DELAYS,targetsPct=TPS,stopsPct=SLS,regimeStrata=regimes,notes=["All results discovery; no calibrated win probability. Challenger raw OHLCV proxies are not exact Gemini formulas or live-forward evidence. Spot/OI/book/funding not imputed. C5 is recorded-subset meta gate.",
                "Gross returns only, no simulated cost. Same-symbol horizon non-overlap; exclude top 3 contributing symbols by gross contribution.",
                "Broad same-time market HOLD comparator, not frozen R8 NO_TRIGGER matched alpha; non-HOLD policies not like-for-like.",
                "ATR is a causal prior-volatility variant with 3% target floor, not original formula ATR. HOLD is comparator, stops/time exits can realize less than 3%. path_mfe3_rate measures full-path reach; tp_hit_rate and same-bar ambiguity count realized barriers. Ambiguity treated as SL-first.",
                "Legacy R112 archive version unverified, capped R11 exports; R10 exact entry unavailable without full ledger.",
                "Volatility cohorts use strict >5% 1m open-to-extreme/body and true tail, opposite observed shocks within 5/15/30m; dual wicks ambiguous. No P&L or automatic orders. Original/inverse separate. Periods use disjoint decision windows when --separate-periods."])
    (outdir/(source.stem+"-batch.json")).write_text(json.dumps(report,indent=2))
    print(json.dumps(report,ensure_ascii=False),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("archives",nargs="+",type=Path);p.add_argument("--output",required=True,type=Path);p.add_argument("--separate-periods",action="store_true");p.add_argument("--lower-ms",type=int,default=-1);p.add_argument("--regimes",action="store_true",help="include separate causal BULL/BEAR/RANGE/UNKNOWN cohorts");p.add_argument("--config",type=Path);a=p.parse_args()
    if a.config:configure(a.config)
    a.output.mkdir(parents=True,exist_ok=True)
    def stamp(file):
        with zipfile.ZipFile(file) as z:return json.loads(z.read("detail/manifest.json"))["snapshotMs"]
    lower=a.lower_ms
    for file in sorted(a.archives,key=stamp):
        run(file,a.output,lower,a.regimes)
        if a.separate_periods:lower=stamp(file)
if __name__=="__main__":main()
