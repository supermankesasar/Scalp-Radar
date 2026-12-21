"""Read-only batch shadow research from immutable DETAIL exports, research only.

Requires numpy. No scanner connection, no orders, no database writes. Groups
are recorded decisions, not rebuilt predicates. Independent period windows
are NOT independent market samples; do not promote from this discovery.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, os, sys, time, zipfile, tempfile, warnings
from pathlib import Path
from collections import defaultdict, Counter
from functools import lru_cache
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research import lab_grid as lg
from research.shadow_replay import load_series, records, direction_regime, M

H=np.array([5,15,30,60,120,240,480])
DELAYS=(0,1,3)
TPS=(.5,1.,2.,3.,5.,8.,10.,15.,20.)
SLS=(.5,1.,1.5,3.)
FIX=[(t,s) for t in TPS for s in SLS]+[(1.2,.8)]
NAMES=["HOLD"]+[f"TP{t:g}_SL{s:g}" for t,s in FIX]+["TRAIL1_0.5","TRAIL2_1","ATR1M_2.5_1.5","ATR1M_3_2"]
# Non-ATR outcomes shared across all delays, two ATR columns per delay.
P=len(NAMES); BASE=P-2; K=BASE+2*len(DELAYS); MAX=int(H[-1]); COSTS=(.10,.20,.35)

def configure(path):
    # Immutable within a batch; worker reloads settings for each new export.
    global H,DELAYS,TPS,SLS,FIX,NAMES,P,BASE,K,MAX
    obj=json.loads(Path(path).read_text(encoding="utf-8-sig"))
    def subset(key, default, allowed, limit):
        x=obj.get(key,list(default))
        if not isinstance(x,list) or not 1<=len(x)<=limit or len(set(x))!=len(x) or any(type(v) not in (int,float) or not allowed(v) for v in x):
            raise ValueError("invalid "+key)
        return tuple(sorted(x))
    H=np.array(subset("horizons",H.tolist(),lambda v:type(v) is int and v in (5,15,30,60,120,240,480),7))
    DELAYS=subset("entryDelays",DELAYS,lambda v:type(v) is int and 0<=v<=5,6)
    TPS=subset("targetsPct",TPS,lambda v:np.isfinite(v) and .1<=v<=30,12)
    SLS=subset("stopsPct",SLS,lambda v:np.isfinite(v) and .1<=v<=10,8)
    FIX=list(dict.fromkeys([(t,s) for t in TPS for s in SLS]+[(1.2,.8)]))
    NAMES=["HOLD"]+[f"TP{t:g}_SL{s:g}" for t,s in FIX]+["TRAIL1_0.5","TRAIL2_1","ATR1M_2.5_1.5","ATR1M_3_2"]
    P=len(NAMES);BASE=P-2;K=BASE+2*len(DELAYS);MAX=int(H[-1])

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

def trail(op,hi,lo,close,receipts,opens,tp,sl):
    # Receipt-gated close updates cannot tighten against the same bar's wick.
    n=len(op); updates=np.full((n,MAX+1),-np.inf,np.float32)
    # Relative future bar open; ceil(receipt/minute) then subtract entry minute.
    activation=np.maximum(np.arange(MAX)[None,:]+1, (receipts+M-1)//M-opens[:,None]//M)
    i,j=np.where((close>=tp)&(activation>=0)&(activation<MAX))
    np.maximum.at(updates,(i,activation[i,j]),close[i,j]-sl)
    stop=np.maximum.accumulate(updates[:,:MAX],axis=1)
    np.maximum(stop,-sl,out=stop)
    si=first(lo<=stop); ti=np.full(n,MAX,dtype=np.int16)
    return gross_at(op,hi,lo,close,stop,si,ti,tp)

def precompute(series, anchors, asof):
    """Vectorized all policies from each unique future price path."""
    n=len(anchors); cube=np.full((n,2,len(H),K),np.nan,np.float32)
    mfe=np.full((n,2,len(H)),np.nan,np.float32); mae=mfe.copy()
    b=series.b; idx=np.array([series.idx.get(int(t)+M-1,-1) for t in anchors],np.int32)
    # Fixed chunks cap allocation even for long archives.
    values=np.array([(x.o,x.h,x.l,x.c) for x in b],np.float64)
    rec=np.array([x.receipt for x in b],np.int64); runs=np.array(series.run)
    if not len(b):return cube,mfe,mae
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
            result[:,:,0]=close[:,H-1]
            mfe[off:end,side]=np.maximum(0,np.maximum.accumulate(hi,axis=1)[:,H-1])
            mae[off:end,side]=np.minimum(0,np.minimum.accumulate(lo,axis=1)[:,H-1])
            target={t:first(hi>=t) for t in set(TPS+(1.2,))}
            stop={s:first(lo<=-s) for s in set(SLS+(.8,))}
            for k,(t,s) in enumerate(FIX,1):
                result[:,:,k]=gross_at(op,hi,lo,close,np.full(len(a),-s),stop[s],target[t],t)
            result[:,:,BASE-2]=trail(op,hi,lo,close,received,a,1.,.5)
            result[:,:,BASE-1]=trail(op,hi,lo,close,received,a,2.,1.)
            for di,risk in enumerate(atrs):
                for pi,(t,s) in enumerate(((2.5,1.5),(3.,2.))):
                    tp=risk*t; sl=risk*s
                    rr=gross_at(op,hi,lo,close,-sl,first(lo<=-sl[:,None]),first(hi>=tp[:,None]),tp)
                    result[:,:,BASE+2*di+pi]=np.where(np.isfinite(risk[:,None]),rr,np.nan)
            result[~valid]=np.nan
            mfe[off:end,side][~valid]=np.nan;mae[off:end,side][~valid]=np.nan
    return cube,mfe,mae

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

def summarize(gross, mfe, mae, syms, anchors, control, nsyms, h, ix=None):
    valid=np.isfinite(gross)
    if ix is None:ix=choose_nonoverlap(syms,anchors,valid,h)
    if not len(ix):return None
    raw_n=int(valid.sum()); x=gross[ix]; sym=syms[ix]; tm=anchors[ix]
    scores=np.bincount(sym,weights=x-.2,minlength=nsyms)
    present=np.unique(sym); best=present[np.lexsort((present,-scores[present]))[:3]]
    mask=~np.isin(sym,best); q=x[mask]; qs=sym[mask]; qt=tm[mask]; n=len(q)
    out={"raw_n":raw_n,"nonoverlap_n":len(ix),"n":n,"symbols":len(np.unique(qs)),
         "clusters15m":len(np.unique(qt//(15*M))),"raw_net020":float(np.mean(gross[valid])-.2),
         "nonoverlap_net020":float(np.mean(x)-.2)}
    if not n:return out
    out.update(mfe=float(np.mean(mfe[ix][mask])),mae=float(np.mean(mae[ix][mask])))
    ctrl=control[ix][mask]; ok=np.isfinite(ctrl)
    out["market_n"]=int(ok.sum())
    out["gross_excess_vs_market_hold"]=float(np.mean(q[ok]-ctrl[ok])) if ok.any() else None
    for cost in COSTS:
        net=q-cost;win=net[net>0];loss=net[net<0];tag=str(round(cost*100)).zfill(2)
        out.update({f"net{tag}":float(net.mean()),f"win{tag}":float(len(win)/n),f"up{tag}":float(win.mean()) if len(win) else None,f"down{tag}":float(loss.mean()) if len(loss) else None})
    out["rr020"]=out["up20"]/-out["down20"] if out["up20"] is not None and out["down20"] else None
    return out

def run(source, outdir, lower, regimes=False):
    t0=time.monotonic(); source=Path(source)
    with zipfile.ZipFile(source) as z:
        manifest=json.loads(z.read("detail/manifest.json")); asof=int(manifest["snapshotMs"])
        data=load_series(z,"1m",M); groups,rejected=lg.signals(z);extra_signals(z,groups,rejected)
        sections=list(manifest["sections"])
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
    if not groups:return
    symbols=sorted(data); sid={s:i for i,s in enumerate(symbols)}
    requested=defaultdict(set)
    for v in groups.values():
        for s,t,*_ in v:
            for d in DELAYS:requested[s].add((t//M+1+d)*M)
    start=min(min(a) for a in requested.values()); stop=max(max(a) for a in requested.values())
    market,market_n=broad_market(data,start,stop,asof)
    # One price-path cache per period, not one replay per rule.
    offsets={}; ordered={}; total=sum(len(a) for a in requested.values())
    with tempfile.TemporaryDirectory(prefix="office-grid-",dir=outdir) as d:
        arr=np.memmap(Path(d)/"gross.bin",dtype="float32",mode="w+",shape=(total,2,len(H),K))
        me=np.memmap(Path(d)/"mfe.bin",dtype="float32",mode="w+",shape=(total,2,len(H)))
        ma=np.memmap(Path(d)/"mae.bin",dtype="float32",mode="w+",shape=me.shape)
        cursor=0
        for i,(s,a) in enumerate(sorted(requested.items())):
            a=np.array(sorted(a),np.int64); n=len(a);ordered[s]=a;offsets[s]=cursor
            arr[cursor:cursor+n],me[cursor:cursor+n],ma[cursor:cursor+n]=precompute(data[s],a,asof)
            cursor+=n
            if (i+1)%150==0:print(source.name,"paths",i+1,"/",len(requested),flush=True)
        dest=outdir/(source.stem+"-batch.csv")
        fields=["source","version","rule","original","direction","orientation","delay","horizon","exit","raw_n","nonoverlap_n","n","symbols","clusters15m","raw_net020","nonoverlap_net020","mfe","mae","market_n","gross_excess_vs_market_hold"]+[f"{a}{b}" for b in ("10","20","35") for a in ("net","win","up","down")]+["rr020"]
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
                                gs=arr[loc,side,hi][:,policy_idx]; mf=me[loc,side,hi]; mm=ma[loc,side,hi]
                                ctrl=sign*market[(a-start)//M,hi]
                                counts["planned"]+=len(NAMES)
                                # Reuse same non-overlap path geometry in robust statistics.
                                ix_base=choose_nonoverlap(syms,a,np.isfinite(gs[:,0]),int(h))
                                ix_atr=choose_nonoverlap(syms,a,np.isfinite(gs[:,-1]),int(h))
                                for pi,name in enumerate(NAMES):
                                    s=summarize(gs[:,pi],mf,mm,syms,a,ctrl,len(symbols),int(h),ix_base if pi<BASE else ix_atr)
                                    if s is None:counts["no_observed"]+=1;continue
                                    counts["observed"]+=1
                                    if s["n"]>=30:
                                        counts["n30"]+=1
                                        if s["net20"]>0:counts["positive20"]+=1
                                        if s["net35"]>0:counts["positive35"]+=1
                                    writer.writerow(dict(source=origin,version=version,rule=rule,original=original,direction=("LONG","SHORT")[side],orientation=orient,delay=delay,horizon=h,exit=name,**s))
            f.flush()
        del arr,me,ma
    report=dict(input=source.name,sha256=hashlib.sha256(source.read_bytes()).hexdigest(),lowerExclusiveMs=lower,snapshotMs=asof,
                seconds=round(time.monotonic()-t0,2),symbols=len(data),signals=sum(len(v) for v in groups.values()),formulaGroups=len(groups),grid=dict(counts),rejected=dict(rejected),sections=sections,
                policyNames=NAMES,horizons=H.tolist(),delays=DELAYS,regimeStrata=regimes,notes=["All results discovery; no calibrated win probability.",
                "Same-symbol full-horizon non-overlap; exclude top 3 contributing symbols at 0.20pp.",
                "Broad same-time market HOLD comparator, not frozen R8 NO_TRIGGER matched alpha; non-HOLD policies not like-for-like.",
                "ATR is a new causal 1m prior-volatility variant, not original formula ATR.",
                "Legacy R112 archive version unverified, capped R11 exports; R10 exact entry unavailable without full ledger.",
                "No P&L or automatic orders. Original/inverse separate. Periods use disjoint decision windows when --separate-periods."])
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
