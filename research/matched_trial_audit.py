"""Read-only matched peer audit; trial hypotheses only. No production I/O.
Explicit primary point: peer excess for every predeclared unsliced configuration.
Use same-policy contemporaneous peers; never label them confirmed no-trigger.
"""
from __future__ import annotations
import argparse,csv,json,math,time,zipfile
from collections import Counter,defaultdict
from functools import lru_cache
from pathlib import Path
import numpy as np
from research import office_batch as ob
from research import lab_grid as lg
from research.shadow_replay import load_series,M

BLOCK=240*M
MIN_N=30
MIN_BLOCKS=4
FAMILIES={"C1_COMPRESSION_BREAK_PROXY":"C1","C2_SWEEP_RECLAIM":"C2","C2_SWEEP_FLOW":"C2",
          "C3_PERP_FLOW_PROXY_NOT_SPOT":"C3","C4_EXHAUSTION_PROXY":"C4","C5_R08_FRESH_LIQUID_EMA_GATE":"C5",
          "R08_MULTI_CORE":"R08"}
PARTITIONS={"C2_REJECTED_FLOW":("C2_SWEEP_RECLAIM","C2_SWEEP_FLOW"),
            "R08_REJECTED_C5":("R08_MULTI_CORE","C5_R08_FRESH_LIQUID_EMA_GATE")}
FIELDS=["period","rule","family","original","orientation","direction","delay","horizon","exit",
        "raw_n","raw_nonoverlap_n","raw_gross","raw_trim_n","raw_trim_gross",
        "ambiguous_n","clean_n","clean_gross","matched_n","blocks","paired_gross","peer_gross","excess","block_mean_excess","p_one_sided"]
def identity(row):return row[:3]
def collections_from(z,data,asof):
    groups,rejected=lg.signals(z);ob.challenger_signals(data,groups,rejected,asof);gate=ob.r08_meta_gate(z,groups,rejected)
    out={r:{} for r in FAMILIES}
    for (source,version,rule),rows in groups.items():
        if rule not in out:continue
        if rule=="R08_MULTI_CORE" and (source!="technical" or version!="r08-multi-v1"):continue
        if rule.startswith("C") and version!=ob.CHALLENGER_VERSION:continue
        for row in rows:
            if row[0] in data and 0<row[1]<asof:out[rule][identity(row)]=row
    partition={}
    for reject,(base,kept) in PARTITIONS.items():
        a,b=set(out[base]),set(out[kept])
        if b-a:raise ValueError(f"Non-subset partition: {kept}: {len(b-a)}")
        out[reject]={k:out[base][k] for k in a-b}
        partition[reject]={"baseline":len(a),"retained":len(b),"rejected":len(a-b),"rejected_fraction":len(a-b)/len(a) if a else None,
                           "by_original":{side:{"baseline":sum(k[2]==side for k in a),"retained":sum(k[2]==side for k in b),"rejected":sum(k[2]==side for k in a-b)} for side in ("LONG","SHORT")}}
    return {k:list(v.values()) for k,v in out.items()},partition,gate

class PeerPanel:
    def __init__(self,data):
        self.symbols=sorted(data);self.sid={s:i for i,s in enumerate(self.symbols)}
        self.start=min(b.b[0].close//M for b in data.values())
        width=max(b.b[-1].close//M for b in data.values())-self.start+1
        self.vol=np.full((width,len(self.symbols)),np.nan,np.float32);self.atr=self.vol.copy()
        self.ready=np.full(self.vol.shape,np.iinfo(np.int64).max,np.int64)
        for j,s in enumerate(self.symbols):
            sr=data[s];b=sr.b
            if len(b)<31:continue
            x=np.array([(v.h,v.l,v.c,v.q) for v in b]);h,l,c,q=x.T
            tr=np.maximum(h[1:]-l[1:],np.maximum(abs(h[1:]-c[:-1]),abs(l[1:]-c[:-1])))
            roll=lambda a:np.lib.stride_tricks.sliding_window_view(a,30)
            i=np.arange(30,len(b)); rec=np.asarray([v.receipt for v in b]);rmax=np.lib.stride_tricks.sliding_window_view(rec,31).max(axis=1)
            risk=roll(tr).mean(axis=1)/c[i];volume=roll(q[1:]).sum(axis=1)
            valid=(np.asarray(sr.run)[i-30]>=31)&(risk>0)&(volume>0)&np.isfinite(risk)&np.isfinite(volume)
            t=np.array([b[x].close//M for x in i[valid]])-self.start
            self.vol[t,j]=np.log(volume[valid]);self.atr[t,j]=np.log(risk[valid]);self.ready[t,j]=rmax[valid]
    @lru_cache(maxsize=150000)
    def match(self,s,t):
        # end of immediately preceding minute; no future receipts. Fixed calipers,
        # same quote-volume/volatility context; 3 nearest other peers by log distance.
        i=t//M-1-self.start;j=self.sid[s]
        if not 0<=i<len(self.vol) or self.ready[i,j]>t:return ()
        if not np.isfinite(self.vol[i,j]+self.atr[i,j]):return ()
        dv=np.abs(self.vol[i]-self.vol[i,j]);da=np.abs(self.atr[i]-self.atr[i,j])
        use=(self.ready[i]<=t)&(dv<=math.log(3))&(da<=math.log(2));use[j]=False
        k=np.flatnonzero(use)
        if len(k)<3:return ()
        ordered=k[np.lexsort((k,dv[k]/math.log(3)+da[k]/math.log(2)))]
        return tuple(self.symbols[x] for x in ordered[:3])

@lru_cache(maxsize=16)
def signs(n):
    return 2*((np.arange(1<<n)[:,None]>>np.arange(n)[None,:])&1)-1
def block_test(x,anchor,h):
    # Purge paths crossing UTC 4h block boundaries. Equal weight block means.
    valid=((anchor+h*M-1)//BLOCK==anchor//BLOCK)
    x=x[valid];anchor=anchor[valid]
    block,inv=np.unique(anchor//BLOCK,return_inverse=True)
    n=len(block)
    if len(x)<MIN_N or n<MIN_BLOCKS:return n,None,1.
    means=np.bincount(inv,weights=x)/np.bincount(inv)
    if n>16:return n,float(means.mean()),1. # explicit untested, no huge enumeration
    p=float(np.mean(signs(n)@means>=means.sum()-1e-12))
    return n,float(means.mean()),p

def evaluate(archive,period,dest):
    start=time.monotonic()
    with zipfile.ZipFile(archive) as z:
        manifest=json.loads(z.read("detail/manifest.json"));asof=manifest["snapshotMs"]
        data=load_series(z,"1m",M)
        groups,partitions,gate=collections_from(z,data,asof)
    panel=PeerPanel(data);matches={}
    requested=defaultdict(set)
    for rows in groups.values():
        for s,t,_,_ in rows:
            if (s,t) not in matches:matches[s,t]=panel.match(s,t)
            for d in ob.DELAYS:
                a=(t//M+1+d)*M;requested[s].add(a)
                for peer in matches[s,t]:requested[peer].add(a)
    print(period,"matched decisions",sum(bool(x) for x in matches.values()),"/",len(matches),"paths",sum(map(len,requested.values())),flush=True)
    cache={};states={};lookup={}
    for s,aa in requested.items():
        a=np.array(sorted(aa),np.int64);lookup[s]={t:i for i,t in enumerate(a)}
        cache[s],_,_,states[s]=ob.precompute(data[s],a,asof,True)
    total=Counter()
    with dest.open("x",encoding="utf8",newline="") as f:
        w=csv.DictWriter(f,FIELDS);w.writeheader()
        for rule,rr in groups.items():
            for side_idx,original in enumerate(("LONG","SHORT")):
                rows=[r for r in rr if r[2]==original]
                if not rows:continue
                syms=np.array([panel.sid[r[0]] for r in rows]);t=np.array([r[1] for r in rows],np.int64)
                for di,delay in enumerate(ob.DELAYS):
                    a=(t//M+1+delay)*M;ix=list(range(ob.BASE))+[ob.BASE+2*di,ob.BASE+2*di+1]
                    own=np.stack([cache[r[0]][lookup[r[0]][int(aa)]] for r,aa in zip(rows,a)])[...,ix]
                    own_state=np.stack([states[r[0]][lookup[r[0]][int(aa)]] for r,aa in zip(rows,a)])[...,ix]
                    peer=np.full((len(rows),2,len(ob.H),len(ix)),np.nan,np.float32)
                    for k,(r,aa) in enumerate(zip(rows,a)):
                        ss=matches[r[0],r[1]]
                        if len(ss)==3:
                            candidate=np.stack([cache[s][lookup[s][int(aa)]] for s in ss])[...,ix]
                            peer[k]=np.median(candidate,axis=0) # any missing peer => nan
                    for orient,side in (("ORIGINAL",side_idx),("INVERSE",1-side_idx)):
                        direction=("LONG","SHORT")[side]
                        for hi,h in enumerate(ob.H):
                            # HOLD and ATR geometry reused; risk-valid pairs fixed by cohort.
                            for pi,name in enumerate(ob.NAMES):
                                x=own[:,side,hi,pi];y=peer[:,side,hi,pi]
                                raw_ix=ob.choose_nonoverlap(syms,a,np.isfinite(x),int(h))
                                raw=ob.summarize(x,np.zeros_like(x),np.zeros_like(x),syms,a,np.zeros_like(x),len(panel.symbols),int(h),raw_ix)
                                if raw is None:raw={}
                                # Same frozen nonoverlap and top-three trim as primary,
                                # only remove ambiguous outcomes AFTER selection.
                                sym=syms[raw_ix];present=np.unique(sym)
                                scores=np.bincount(sym,weights=x[raw_ix],minlength=len(panel.symbols))
                                best=present[np.lexsort((present,-scores[present]))[:3]]
                                trimmed=raw_ix[~np.isin(sym,best)]
                                ambiguous=own_state[trimmed,side,hi,pi]==4
                                clean=x[trimmed[~ambiguous]]
                                # Predeclared 4h blocks, full-horizon nonoverlap, no top-three
                                # outcome-based trimming for hypothesis test. Missing pairs excluded.
                                valid=np.isfinite(x)&np.isfinite(y)&((a+int(h)*M-1)//BLOCK==a//BLOCK)
                                keep=ob.choose_nonoverlap(syms,a,valid,int(h));delta=x[keep]-y[keep]
                                nblock,bmean,p=block_test(delta,a[keep],int(h))
                                mean=lambda xx:float(np.mean(xx)) if len(xx) else None
                                family=FAMILIES.get(rule,"partition_descriptive")
                                r=dict(period=period,rule=rule,family=family,original=original,orientation=orient,direction=direction,
                                    delay=delay,horizon=int(h),exit=name,raw_n=raw.get("raw_n",0),raw_nonoverlap_n=len(raw_ix),raw_gross=mean(x[raw_ix]),
                                    raw_trim_n=raw.get("n",0),raw_trim_gross=raw.get("gross"),
                                    ambiguous_n=int(ambiguous.sum()),clean_n=len(clean),clean_gross=mean(clean),
                                    matched_n=len(keep),blocks=nblock,paired_gross=mean(x[keep]),peer_gross=mean(y[keep]),excess=mean(delta),
                                    block_mean_excess=bmean,p_one_sided=p if family!="partition_descriptive" else None)
                                w.writerow(r);total[family]+=1
            print(period,rule,len(rr),flush=True)
    report=dict(period=period,archive=str(Path(archive).name),seconds=round(time.monotonic()-start,2),snapshot=asof,
                candle_window=manifest["sections"]["candles_1m"].get("fromExclusiveMs"),partitions=partitions,metaGate=gate,
                decisions=len(matches),matchedDecisions=sum(bool(x) for x in matches.values()),tested_rows=dict(total),
                scope="three contemporaneous peers, prior 30m volume and ATR calipers, same-side same-exit; peers not verified no-trigger. 4h block permutation exploratory only.")
    dest.with_suffix(".json").write_text(json.dumps(report,indent=2),encoding="utf8")
    return report

def by(pairs,m):
    # Benjamini-Yekutieli (conservative arbitrary dependence). Missing tests
    # count as p=1; m includes all predeclared settings, not only observed.
    ordered=sorted(pairs,key=lambda x:x[1]);scale=m*sum(1/i for i in range(1,m+1));out={};last=1.
    for j,(k,p) in reversed(list(enumerate(ordered,1))):
        last=min(last,p*scale/j,1.);out[k]=last
    return out

def compare(paths,dest):
    tables={}
    for p in paths:
        with p.open() as f:
            rr=list(csv.DictReader(f));name=rr[0]["period"]
            tables[name]={tuple(r[k] for k in ("rule","original","orientation","direction","delay","horizon","exit")):r for r in rr}
    if len(tables)!=2:raise ValueError("Need two periods")
    a,b=tables.values();groups=defaultdict(list);rows=[]
    for k in a.keys()&b.keys():
        r,s=a[k],b[k];fam=r["family"]
        if fam=="partition_descriptive":continue
        p=max(float(r["p_one_sided"]),float(s["p_one_sided"]))
        groups[fam].append((k,p))
    count=Counter(FAMILIES.values())
    results={}
    for fam,pp in groups.items():
        m=count[fam]*2*2*len(ob.DELAYS)*len(ob.H)*len(ob.NAMES)
        q=by(pp,m)
        valid=[k for k,p in pp if int(a[k]["matched_n"])>=MIN_N and int(b[k]["matched_n"])>=MIN_N and int(a[k]["blocks"])>=MIN_BLOCKS and int(b[k]["blocks"])>=MIN_BLOCKS]
        positive=[k for k in valid if float(a[k]["excess"])>0 and float(b[k]["excess"])>0]
        passed=[k for k in positive if q[k]<=.05]
        results[fam]=dict(planned=m,common=len(pp),paired_eligible_both=len(valid),positive_excess_both=len(positive),BY_significant=len(passed),min_q=min(q.values(),default=1.))
    single={};contrasts={}
    for period,table in tables.items():
        single[period]={};contrasts[period]={}
        for fam,nrule in count.items():
            rows=[(k,r) for k,r in table.items() if r["family"]==fam]
            m=nrule*2*2*len(ob.DELAYS)*len(ob.H)*len(ob.NAMES)
            q=by([(k,float(r["p_one_sided"])) for k,r in rows],m)
            valid=[k for k,r in rows if int(r["matched_n"])>=MIN_N and int(r["blocks"])>=MIN_BLOCKS]
            single[period][fam]=dict(planned=m,eligible=len(valid),BY_significant=sum(q[k]<=.05 for k in valid),min_q=min(q.values(),default=1.))
        for reject,(base,retained) in PARTITIONS.items():
            def side(rule):
                return {k[1:]:float(r["raw_trim_gross"]) for k,r in table.items() if k[0]==rule and int(r["raw_trim_n"])>=30 and r["raw_trim_gross"]}
            a0,b0=side(retained),side(reject);kk=a0.keys()&b0.keys()
            if kk:
                kept=np.array([a0[k] for k in kk]);dropped=np.array([b0[k] for k in kk])
                contrasts[period][retained]=dict(denominator=len(kk),retained_better=int((kept>dropped).sum()),median_retained=float(np.median(kept)),
                    median_rejected=float(np.median(dropped)),median_paired_delta=float(np.median(kept-dropped)))
    out=dict(two_period_intersection_union_BY=results,per_period_BY=single,filter_contrasts=contrasts)
    dest.write_text(json.dumps(out,indent=2),encoding="utf8")
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--archive",type=Path);p.add_argument("--period");p.add_argument("--output",type=Path,required=True);p.add_argument("--compare",nargs=2,type=Path)
    a=p.parse_args()
    if a.compare:print(json.dumps(compare(a.compare,a.output),indent=2))
    else:print(json.dumps(evaluate(a.archive,a.period,a.output),indent=2))
