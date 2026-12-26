"""Offline Binance USD-M archive replay. No production I/O or orders.
Existing C1-C4/C7 rules and exit functions; no synthetic R08 or real receipt claims.
Run from an isolated checkout of the trial source; input/output under trial/backfill.
"""
from __future__ import annotations
import argparse, csv, hashlib, io, json, math, time, zipfile, heapq, multiprocessing
from functools import lru_cache
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta, datetime, timezone
from itertools import repeat
from pathlib import Path
import numpy as np
from research import office_batch as ob
from research.home_candle_structure import add_c7
from research.home_pattern_lab import barrier, partial, signed
from research.shadow_replay import Bar, Series, M
from research.matched_trial_audit import by

H=(5,15,30,60,120)
DELAYS=(0,1,3)
TPS=(1.5,2.2,2.5,3.,5.,8.,10.,15.,20.)
COST=(.10,.20,.30)
BLOCK=240
BASE_RULES=("C1_COMPRESSION_BREAK_PROXY","C2_SWEEP_RECLAIM","C2_SWEEP_FLOW","C3_PERP_FLOW_PROXY_NOT_SPOT","C4_EXHAUSTION_PROXY")
C7_RULES=tuple("C7_"+r+"_"+tf for tf in ("1m","5m","15m") for r in ("REJECTION","MOMENTUM_REVERSAL","CONTINUATION",*(f"{p}_K{k}" for p in ("EARLY_PIVOT2","NECKLINE_CONFIRMED") for k in (2,3,5))))
RULES=BASE_RULES+C7_RULES+tuple(r+"|C7_CONFIRM" for r in BASE_RULES)+("C2_REJECTED_FLOW_DIAGNOSTIC",)
# Indicator time and modeled receipt = first millisecond after close. Preserve
# the existing trial's strictly subsequent minute-open entry, plus 0/1/3m delay.
def day_min(d):return (d-date(1970,1,1)).days*1440

def read_day(path,day):
    raw=path.read_bytes()
    meta=json.loads(path.with_suffix(".json").read_text(encoding="utf8"))
    if hashlib.sha256(raw).hexdigest()!=meta["sha256"]:raise ValueError("checksum mismatch")
    out=np.full((1440,6),np.nan,dtype=np.float64)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if len(z.namelist())!=1:raise ValueError("expected one CSV")
        with z.open(z.namelist()[0]) as f:
            for j,r in enumerate(csv.reader(io.TextIOWrapper(f,encoding="utf-8-sig"))):
                if j==0 and r[0].lower() in ("open_time","opentime"):continue
                t=int(r[0]);i=t//M-day_min(day)
                if t%M or not 0<=i<1440 or int(r[6])!=t+M-1 or np.isfinite(out[i,0]):raise ValueError("bad/duplicate timestamp")
                o,h,l,c,q,buy=(float(r[k]) for k in (1,2,3,4,7,10))
                if not all(map(math.isfinite,(o,h,l,c,q,buy))) or not 0<l<=min(o,c)<=max(o,c)<=h or not 0<=buy<=q:raise ValueError("invalid OHLCV/taker")
                out[i]=(o,h,l,c,q,buy)
    return out

def rolling_features(x):
    """Same prior 30m volume/ATR matching covariates as PeerPanel, no future."""
    r=np.full((len(x),2),np.nan,dtype=np.float32)
    if len(x)<31:return r
    o,h,l,c,q,buy=x.T
    tr=np.maximum(h[1:]-l[1:],np.maximum(abs(h[1:]-c[:-1]),abs(l[1:]-c[:-1])))
    sw=np.lib.stride_tricks.sliding_window_view
    risk=sw(tr,30).mean(1)/c[30:];vol=sw(q[1:],30).sum(1)
    ok=np.isfinite(risk+vol)&(risk>0)&(vol>0)&sw(np.isfinite(o),31).all(1)
    inds=np.arange(30,len(x))[ok]
    r[inds,0]=np.log(vol[ok]);r[inds,1]=np.log(risk[ok])
    return r

def build_cache(root,out,days=14):
    manifest=json.loads((root/"active-usdt.json").read_text(encoding="utf8"))
    status=json.loads((root/f"status-{days}.json").read_text(encoding="utf8"))
    symbols=sorted(set(manifest["symbols"]))
    if len(symbols)!=status["symbols"] or any(not s.replace("_","").isalnum() for s in symbols):raise ValueError("universe mismatch or unsafe symbol")
    start=date.fromisoformat(status["start"]);end=date.fromisoformat(status["end"])
    n=(end-start).days+1
    if n!=days:raise ValueError("range mismatch")
    a=np.lib.format.open_memmap(out/"bars.npy",mode="w+",dtype=np.float64,shape=(len(symbols),n*1440,6))
    f=np.lib.format.open_memmap(out/"match.npy",mode="w+",dtype=np.float32,shape=(n*1440,len(symbols),2))
    coverage=Counter();missing=Counter(); byday=Counter();errors=[];metrics=funding=complete=0
    for k,s in enumerate(symbols):
        a[k]=np.nan
        funding+=(root/"funding"/f"{s}-{days}.json").is_file()
        for d in range(n):
            day=start+timedelta(days=d);name=f"{s}-1m-{day}.zip"
            path=root/"klines"/s/name
            metrics+=(root/"metrics"/s/f"{s}-metrics-{day}.zip").is_file()
            if not path.exists():missing[str(day)]+=1;continue
            try:x=read_day(path,day)
            except (OSError,ValueError,KeyError,IndexError,zipfile.BadZipFile) as e:
                errors.append([name,str(e)]);continue
            a[k,d*1440:(d+1)*1440]=x
            rows=int(np.isfinite(x[:,0]).sum())
            coverage[s]+=rows;byday[str(day)]+=rows;complete+=rows==1440
        f[:,k]=rolling_features(a[k])
        if (k+1)%50==0:print("Verified archives",k+1,"/",len(symbols),flush=True)
    a.flush();f.flush();del a,f
    if not sum(coverage.values()):raise ValueError("no validated candles")
    # Freeze split before results: early discovery, earlier retrospective holdout,
    # and Dec18+ overlap with previously inspected OFFICE/HOME archives.
    split1=day_min(date(2026,12,13))-day_min(start)
    split2=day_min(date(2026,12,18))-day_min(start)
    if not 0<split1<split2<n*1440:raise ValueError("date range does not include fixed folds")
    folds=(("DISCOVERY",0,split1),("HOLDOUT_EARLIER",split1,split2),("OVERLAP_DIAGNOSTIC",split2,n*1440))
    report=dict(symbols=len(symbols),start=str(start),end=str(end),candles=sum(coverage.values()),rowsByDate=dict(byday),missingSymbolDays=dict(missing),invalidArchives=errors,
        completeSymbolDays=complete,
        metricsArchiveFiles=metrics,fundingCacheFiles=funding,coverageBySymbol=dict(coverage),folds=folds)
    return symbols,day_min(start),folds,report

def selected(anchors,valid,lo,hi,h):
    """Earliest non-overlapping anchors per symbol and fold, full path required."""
    keep=[];until=lo
    for i in np.flatnonzero(valid&(anchors>=lo)&(anchors+h<=hi)):
        a=int(anchors[i])
        if a>=until:keep.append(i);until=a+h
    return np.asarray(keep,dtype=np.int64)

def paths(matrix,s,anchors,h):
    anchors=np.asarray(anchors,dtype=np.int64)
    n=len(matrix[0]);idx=anchors[:,None]+np.arange(h)
    valid=(anchors>=0)&(anchors+h<=n)
    safe=np.clip(idx,0,n-1);x=matrix[s,safe,:4];valid&=np.isfinite(x).all(axis=(1,2))
    with np.errstate(invalid="ignore",divide="ignore"):p=100*(x/x[:,0:1,0:1]-1)
    return p,valid

def nearest(features,s,decision_index):
    # Exact decision timestamp; 30m trailing quote volume and normalized true
    # range, identical calipers to existing PeerPanel. Three other symbols.
    if not 0<=decision_index<len(features):return ()
    x=features[decision_index];a=x[s]
    if not np.isfinite(a).all():return ()
    d=np.abs(x-a);ok=(d[:,0]<=math.log(3))&(d[:,1]<=math.log(2));ok[s]=False
    ids=np.flatnonzero(ok)
    if len(ids)<3:return ()
    rank=d[ids,0]/math.log(3)+d[ids,1]/math.log(2)
    return tuple(map(int,ids[np.argsort(rank,kind="stable")[:3]]))

def policy_defs(h,delay):
    # Wide TP ladder at baseline entry; representative delay contrasts only.
    tps=TPS if delay==0 else (1.5,2.2,3.)
    yield ("HOLD",None,None)
    for tp in tps:yield (f"TP{tp:g}_SL1.5",tp,None)
    if h>=30:
        for frac in ((0.,.33,.50,.70) if delay==0 else (0.,.50)):
            yield (f"RUNNER_TP2.2_PART{frac:g}_BE0.2_TRAIL1",None,frac)

def result(p,side,anchors,h,tp,fraction):
    z=signed(p,side)
    if tp is not None:
        v,st=barrier(z,tp,1.5,h);return v,st,np.zeros(len(v),bool)
    if fraction is None:
        v=z[3][:,h-1];return v,np.ones(len(v),np.uint8),np.zeros(len(v),bool)
    rec=(anchors[:,None]+np.arange(1,h+1))*M
    return partial(z,rec,anchors*M,2.2,np.inf,1.5,h,fraction=fraction,details=True)

def matched_policy(label):return label in ("HOLD","TP1.5_SL1.5","TP2.2_SL1.5","RUNNER_TP2.2_PART0_BE0.2_TRAIL1","RUNNER_TP2.2_PART0.5_BE0.2_TRAIL1")

# Sufficient statistics; per-symbol contribution kept for exact top-three exclusion.
def stats(v,st,act,mfe,mae,a,peer,h,start_min):
    finite=np.isfinite(v);v=v[finite];st=st[finite];act=act[finite];mfe=mfe[finite];mae=mae[finite];a=a[finite]
    if not len(v):return None
    n=len(v);neg=v[v<0]
    # Count, sum, squared sum, wins, gross positive/negative sums, MFE/MAE,
    # tie, runner activation, net20 positive/negative and net win counts.
    net=v-.2
    sums=[n,float(v.sum()),float(v@v),int((v>0).sum()),float(v[v>0].sum()),float(-neg.sum()),
          float(mfe.sum()),float(mae.sum()),int((st==4).sum()),int(act.sum()),float(net[net>0].sum()),float(-net[net<0].sum()),int((net>0).sum()),int((net>=2.).sum()),int((act&(net>0)).sum())]
    blocks=set(map(int,(a+start_min)//BLOCK));matched={}
    if peer is not None:
        peer=peer[finite];blocks0=(a+start_min)//BLOCK
        ok=np.isfinite(peer)&((a+start_min+h-1)//BLOCK==blocks0)
        diff=v[ok]-peer[ok]
        for b in np.unique(blocks0[ok]):
            mask=blocks0[ok]==b;matched[int(b)]=[float(diff[mask].sum()),int(mask.sum()),float(v[ok][mask].sum()),float(peer[ok][mask].sum())]
    return sums,blocks,matched

A=F=SYMS=START=FOLDS=None
def init_worker(bars,features,symbols,start,folds):
    global A,F,SYMS,START,FOLDS
    A=np.load(bars,mmap_mode="r");F=np.load(features,mmap_mode="r");SYMS=symbols;START=start;FOLDS=folds

def work(s):
    x=A[s];present=np.flatnonzero(np.isfinite(x[:,0]));symbol=SYMS[s]
    if len(present)<31:return symbol,{},{}
    sr=Series([Bar((START+int(i)+1)*M-1,(START+int(i)+1)*M,*map(float,x[i])) for i in present],M)
    asof=(START+len(x))*M
    groups=defaultdict(list);rejected=Counter()
    ob.challenger_signals({symbol:sr},groups,rejected,asof)
    add_c7({symbol:sr},groups,asof)
    rules=defaultdict(set)
    for (_,_,rule),rows in groups.items():
        if rule in RULES:rules[rule].update((int(r[1]),r[2]) for r in rows)
    rules["C2_REJECTED_FLOW_DIAGNOSTIC"]=rules["C2_SWEEP_RECLAIM"]-rules["C2_SWEEP_FLOW"]
    output={};cohorts={}
    matches={}
    for rule,events in sorted(rules.items()):
        for orig,sgn in (("LONG",1),("SHORT",-1)):
            t=np.asarray(sorted(t for t,d in events if d==orig),dtype=np.int64)
            if not len(t):continue
            cohorts[rule+"|"+orig]=len(t);dec=t//M-1-START
            for delay in DELAYS:
                anchor=t//M+1+delay-START
                allp,valid120=paths(A,s,anchor,120)
                # Do not discard valid short-horizon outcomes near gaps/end.
                validbars=np.isfinite(allp).all(2)
                for h in H:
                    valid=(anchor>=0)&(anchor+h<=len(x))&validbars[:,:h].all(1)
                    for fold,lo,hi in FOLDS:
                        keep=selected(anchor,valid,lo,hi,h)
                        if not len(keep):continue
                        p=allp[keep,:h];a=anchor[keep]
                        pp=None;pv=None
                        if delay==0:
                            # Build all three exact-timestamp peer paths once;
                            # no future information enters peer selection.
                            ids=[]
                            for d in dec[keep]:
                                d=int(d)
                                if d not in matches:matches[d]=nearest(F,s,d)
                                ids.append(matches[d])
                            pp=np.full((len(a),3,h,4),np.nan);pv=np.zeros(len(a),bool)
                            keys=np.array([k for k,v in enumerate(ids) if len(v)==3],dtype=np.int64)
                            if len(keys):
                                pins=np.asarray([ids[k] for k in keys],dtype=np.int64)
                                idx=a[keys,None]+np.arange(h)
                                xx=A[pins[:,:,None],idx[:,None,:],:4]
                                good=np.isfinite(xx).all(axis=(1,2,3))
                                kk=keys[good];xx=xx[good]
                                pp[kk]=100*(xx/xx[:,:,0:1,0:1]-1);pv[kk]=True
                        for ori,side in (("ORIGINAL",sgn),("INVERSE",-sgn)):
                            z=signed(p,side);mfe=z[1].max(1);mae=z[2].min(1)
                            full=peerfull=None
                            for label,tp,frac in policy_defs(h,delay):
                                if frac is None:
                                    v,st,act=result(p,side,a+START,h,tp,frac)
                                else:
                                    if full is None:full=result(p,side,a+START,h,None,0.)
                                    v,st,act=full
                                    v=np.where(act,frac*2.2+(1-frac)*v,v)
                                peer=None
                                if pp is not None and matched_policy(label):
                                    peer=np.full(len(a),np.nan);k=np.flatnonzero(pv)
                                    if len(k):
                                        if frac is None:
                                            vv,_,_=result(pp[k].reshape(-1,h,4),side,np.repeat(a[k]+START,3),h,tp,frac)
                                        else:
                                            if peerfull is None:peerfull=result(pp[k].reshape(-1,h,4),side,np.repeat(a[k]+START,3),h,None,0.)
                                            vv,_,pa=peerfull
                                            vv=np.where(pa,frac*2.2+(1-frac)*vv,vv)
                                        peer[k]=vv.reshape(-1,3).mean(1)
                                row=stats(v,st,act,mfe,mae,a,peer,h,START)
                                if row:
                                    key=(rule,orig,ori,"LONG" if side==1 else "SHORT",delay,h,fold,label)
                                    output[key]=row
    return symbol,cohorts,output

def merge(total,s,rows):
    for key,(v,blocks,matched) in rows.items():
        if key not in total:total[key]=[np.zeros(len(v)),set(),{},[],0]
        a,b,m,top,ns=total[key];a+=v;b.update(blocks);total[key][4]+=1
        item=(v[1],v[0],s)
        if len(top)<3:heapq.heappush(top,item)
        elif item>top[0]:heapq.heapreplace(top,item)
        for k,val in matched.items():
            if k not in m:m[k]=np.zeros(4)
            m[k]+=val

@lru_cache(maxsize=32)
def sign_matrix(n):
    if n<=16:
        return (2*((np.arange(1<<n,dtype=np.int32)[:,None]>>np.arange(n,dtype=np.int32)[None,:])&1)-1).astype(np.int8)
    return np.random.default_rng(42).choice(np.array([-1,1],np.int8),size=(8192,n))

def inference(m):
    n=len(m)
    if n<4:return None,None,None,None
    means=np.asarray([v[0]/v[1] for _,v in sorted(m.items())]);mu=float(means.mean());se=float(means.std(ddof=1)/math.sqrt(n))
    # Conservative approximate Student-t critical value by degrees of freedom.
    critical=3.1825 if n==4 else 2.7765 if n==5 else 2.571 if n<=7 else 2.365 if n<=10 else 2.262 if n<=15 else 2.145 if n<=30 else 2.045
    signs=sign_matrix(n)
    exceed=int(np.sum(np.einsum("ij,j->i",signs,means)>=means.sum()-1e-12))
    p=exceed/len(signs) if n<=16 else (1+exceed)/(len(signs)+1)
    return mu,mu-critical*se,mu+critical*se,p

FIELDS=("formula","original_direction","orientation","direction","delay","horizon","fold","policy")
def score(total):
    rows=[];tests=[]
    for k,(s,blocks,m,top,ns) in sorted(total.items()):
        n,g,sq,win,pos,neg,mfe,mae,tie,act,np20,nn20,nw20,goal,runwin=s
        tn=sum(v[1] for v in top);tg=sum(v[0] for v in top)
        mat=sum((v for v in m.values()),np.zeros(4));mn=int(mat[1])
        mu,low,high,p=inference(m) if mn>=30 else (None,None,None,None)
        row=dict(zip(FIELDS,k));row.update(n=int(n),symbols=ns,blocks=len(blocks),gross_pct=g/n,
            net_roe10x_010=10*(g/n-.1),net_roe10x_020=10*(g/n-.2),net_roe10x_030=10*(g/n-.3),
            gross_win_rate=win/n,net20_win_rate=nw20/n,pf_gross=pos/neg if neg else None,pf_net20=np20/nn20 if nn20 else None,
            mfe_mean=mfe/n,mae_mean=mae/n,ambiguous_rate=tie/n,runner_activation_rate=act/n,
            runner_net_positive_given_activation=runwin/act if act else None,goal20_net20_rate=goal/n,
            gross_ex_top3=(g-tg)/(n-tn) if n>tn else None,net20_roe_ex_top3=10*((g-tg)/(n-tn)-.2) if n>tn else None,n_ex_top3=int(n-tn),matched_n=mn,
            matched_blocks=len(m),matched_gross=mat[2]/mn if mn else None,control_gross=mat[3]/mn if mn else None,
            excess_pct=mat[0]/mn if mn else None,block_mean_excess=mu,block_ci_low=low,block_ci_high=high,p_value=p,q_global=None)
        if k[6]=="HOLDOUT_EARLIER" and k[4]==0 and matched_policy(k[7]):
            tests.append((len(rows),p if p is not None else 1.))
        rows.append(row)
    # Fixed full hypothesis denominator, including unobserved cells.
    planned=len(RULES)*4*sum(3 if h<30 else 5 for h in H)
    if tests:
        q=by(tests,planned)
        for i,_ in tests:rows[i]["q_global"]=q[i]
    return rows,planned

def run(root,workers=4,days=14):
    root=Path(root).resolve(strict=True)
    if root.name.lower()!="backfill" or root.parent.name.lower()!="trial":raise ValueError("Use isolated trial/backfill directory")
    out=root/("replay-"+datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f"));out.mkdir()
    symbols,start,folds,cov=build_cache(root,out,days)
    (out/"coverage.json").write_text(json.dumps(cov,indent=2,ensure_ascii=False),encoding="utf8")
    total={};cohorts=Counter();begin=time.monotonic()
    args=(str(out/"bars.npy"),str(out/"match.npy"),symbols,start,folds)
    with ProcessPoolExecutor(max_workers=workers,initializer=init_worker,initargs=args,mp_context=multiprocessing.get_context("spawn")) as pool, (out/"progress.jsonl").open("w",encoding="utf8") as log:
        for j,(s,counts,rows) in enumerate(pool.map(work,range(len(symbols)),chunksize=1),1):
            merge(total,s,rows);cohorts.update(counts)
            log.write(json.dumps(dict(symbol=s,completed=j,groups=len(rows)))+"\n");log.flush()
            if j%10==0 or j==len(symbols):print("Replay",j,"/",len(symbols),"symbols",flush=True)
    rows,planned=score(total)
    if rows:
        with (out/"scorecard.csv").open("w",encoding="utf8",newline="") as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    # Avoid calling retrospective holdout independent; no automatic GO or promotion.
    candidates=[r for r in rows if r["fold"]=="HOLDOUT_EARLIER" and r["n"]>=100 and r["matched_n"]>=100 and r["net_roe10x_020"]>0 and (r["pf_net20"] or 0)>1 and r["block_ci_low"] is not None and r["block_ci_low"]>0 and r["q_global"] is not None and r["q_global"]<=.05]
    candidates.sort(key=lambda r:r["block_ci_low"],reverse=True)
    summary=dict(status="COMPLETE_RESEARCH_ONLY",data_origin="BINANCE_ARCHIVE_MODELED_RECEIPT",dataset=cov,
        evaluated_rows=len(rows),rules=len({k.rsplit("|",1)[0] for k in cohorts}),rule_direction_cohorts=len(cohorts),raw_signals=dict(cohorts),planned_matched_tests=planned,
        positive_net20_holdout_rows=int(sum(r["fold"]=="HOLDOUT_EARLIER" and r["net_roe10x_020"]>0 for r in rows)),
        statistical_screen_rows=len(candidates),top_diagnostic=candidates[:10],elapsed_seconds=time.monotonic()-begin,
        limitations=["Active universe survivorship bias. Historical receipts modeled at close+1ms; not live latency parity.",
        "R08/C5 and ledger R7/R8/R10/R11/R12 not reconstructed. C6 parked; spot/orderbook unavailable. OI/funding files counted but not used by candle-only rules.",
        "No new formula. Fixed SL1.5/TP ladder; delay 1/3 reduced ladder; runner uses TP1 2.2 and uncapped trail at horizons 30/60/120; full production grid not replayed.",
        "Matched three peers same timestamp, volatility/volume calipers; delay 0 representative policies only. 4h-block sign-flip/approximate CI assume block exchangeability, exploratory, not independent forward evidence. With >16 blocks Monte Carlo p-value floor is 1/8193, limiting power under BY.",
        "Discovery Dec8–12, earlier retrospective holdout Dec13–17, overlap diagnostic Dec18 onward. Fees estimates only, no funding/actual liquidation. No candidate promotion."])
    (out/"summary.json").write_text(json.dumps(summary,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf8")
    for p in ("bars.npy","match.npy"):(out/p).unlink()
    print("COMPLETE",out,flush=True);return out

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);p.add_argument("--workers",type=int,default=4);p.add_argument("--days",type=int,choices=(14,30),default=14)
    args=p.parse_args()
    if not 1<=args.workers<=8:raise ValueError("workers 1..8")
    run(args.root,args.workers,args.days)
