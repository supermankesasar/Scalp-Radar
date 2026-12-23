"""Offline replay of recorded candidates, not a new signal generator.
Single DETAIL archive/price series per run. No writes to scanner databases.
Configs are immutable per report; change the config between runs.
"""
import argparse
import hashlib
import json
import math
import sys
import os
import tempfile
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
from functools import lru_cache

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from research.shadow_replay import load_series, records, direction_regime, M
from eval_r8 import signed, Bar, extremes

HORIZONS=(5,15,30,60,120,240,480)
DEFAULT={"horizons":list(HORIZONS),"entryDelaysMinutes":[0,1],
         "orientations":["ORIGINAL","INVERSE"],
         "exits":[{"name":"HOLD","kind":"HOLD"},
                  {"name":"FIXED_1.2_0.8","kind":"FIXED","tp":1.2,"sl":0.8},
                  {"name":"FIXED_3_1","kind":"FIXED","tp":3,"sl":1},
                  {"name":"ATR_2.5_1.5","kind":"ATR","tp":2.5,"sl":1.5},
                  {"name":"TRAIL_2_1","kind":"TRAIL","tp":2,"sl":1}],
         "costs":[0.10,0.20,0.35]}
VERSION="lab-recorded-grid-v1"


def config(path=None):
    obj=json.loads(Path(path).read_text(encoding="utf-8")) if path else DEFAULT
    if set(obj)!=set(DEFAULT):raise ValueError("unknown or missing config fields")
    for key,allowed in (("horizons",HORIZONS),("entryDelaysMinutes",range(0,6)),
                        ("orientations",("ORIGINAL","INVERSE"))):
        values=obj[key]
        if not isinstance(values,list) or not values or len(set(values))!=len(values) or any(v not in allowed for v in values):
            raise ValueError("invalid "+key)
    if not isinstance(obj["costs"],list) or not obj["costs"] or len(obj["costs"])>10 or any(type(x) not in (int,float) or not math.isfinite(x) or not 0<=x<=2 for x in obj["costs"]):
        raise ValueError("invalid costs (percentage points)")
    names=set()
    if not isinstance(obj["exits"],list) or not 1<=len(obj["exits"])<=16:raise ValueError("invalid exits")
    for e in obj["exits"]:
        kind=e.get("kind")
        if kind not in ("HOLD","FIXED","ATR","TRAIL") or set(e)!=({"kind","name"} if kind=="HOLD" else {"kind","name","tp","sl"}) or not isinstance(e["name"],str) or not e["name"] or e["name"] in names:
            raise ValueError("invalid exit specification")
        if kind!="HOLD" and any(type(e[k]) not in (int,float) or not math.isfinite(e[k]) or not 0<e[k]<=30 for k in ("tp","sl")):raise ValueError("invalid stop/target")
        names.add(e["name"])
    return obj


def side(value):
    return {"UP":"LONG","DOWN":"SHORT","LONG":"LONG","SHORT":"SHORT"}.get(value)


def positive(value):
    try:
        v=float(value)
        return v if math.isfinite(v) and v>0 else None
    except (ValueError,TypeError):return None


def signals(z):
    groups=defaultdict(list); rejected=Counter(); seen=set()
    def add(source,version,rule,symbol,decision,direction,atr_pct=None):
        direction=side(direction)
        if not direction or not symbol or not rule or not isinstance(version,str) or not version or version.upper()=="UNKNOWN":
            rejected[source+":missing_identity"]+=1;return
        ident=(source,version,rule,symbol,decision,direction)
        if ident in seen:return
        seen.add(ident)
        groups[(source,version,rule)].append((symbol,decision,direction,atr_pct))
    available=set(z.namelist())
    event_versions={}
    if "detail/technical.csv" in available:
        for r in records(z,"technical"):
            try:
                t,cut=int(r["recordedMs"]),int(r["closeMs"])
                # Invalid clocks and late technical snapshots do not become fresh signals.
                if not 0<t-cut<=300000:
                    rejected["technical:stale_or_invalid_clock"]+=1;continue
                tags=json.loads(r["researchCandidates"] or "[]")
                if not isinstance(tags,list):raise ValueError("tags")
                for tag in tags:
                    if isinstance(tag,dict):
                        add("technical",tag.get("version"),tag.get("id"),r["symbol"],t,
                            tag.get("direction"),positive(r.get("atr5mPct")))
                        if tag.get("id") and tag.get("version"):
                            key=(r["symbol"],cut,tag["id"],side(tag.get("direction")))
                            prior=event_versions.get(key)
                            if prior is None or t<prior[0]:event_versions[key]=(t,tag["version"],positive(r.get("atr5mPct")))
            except (ValueError,TypeError,KeyError):rejected["technical:invalid_row"]+=1
    if "detail/events.csv" in available:
        for r in records(z,"events"):
            try:
                t,cut=int(r["started_at"]),int(r["baseline_time"])
                known=event_versions.get((r["symbol"],cut,r["filter_id"],side(r["direction"])))
                if cut>=t or known is None or known[0]>t:
                    rejected["events:missing_causal_version"]+=1;continue
                add("events",known[1],r["filter_id"],r["symbol"],t,r["direction"],known[2])
            except (ValueError,TypeError,KeyError):rejected["events:invalid_row"]+=1
    if "detail/lab_r10.csv" in available:
        for r in records(z,"lab_r10"):
            try:
                t,cut=int(r["decision"]),int(r["cutoff"])
                if cut>t or r["source"] not in ("1m","5m"):raise ValueError("clock/source")
                tags=json.loads(r["tags"])
                if not isinstance(tags,list):raise ValueError("tags")
                for tag in tags:
                    if isinstance(tag,dict):
                        add("r10_ledger:"+r["source"],tag.get("version"),tag.get("id"),r["symbol"],t,
                            r["direction"],positive(r["atrPct"]))
            except (ValueError,TypeError,KeyError):rejected["r10:invalid_row"]+=1
    for name in ("lab_r11","lab_r111","lab_r112"):
        if "detail/"+name+".csv" not in available:continue
        for r in records(z,name):
            try:
                t,cut=int(r["decision"]),int(r["cutoff"])
                if cut>t:raise ValueError("clock")
                add(name,r["version"],r["rule"],r["symbol"],t,r["direction"],positive(r["atrPct"]))
            except (ValueError,TypeError,KeyError):rejected[name+":invalid_row"]+=1
    if "detail/r12.csv" in available:
        unique=set()
        for r in records(z,"r12"):
            try:
                if r["id"] in unique:continue
                unique.add(r["id"])
                t,cut=int(r["decision"]),int(r["cutoff"])
                if cut>t:raise ValueError("clock")
                # Ledger entry ATR is in price units, not percent. Do not
                # convert using future/path-open price; without a known
                # decision reference it is unavailable in this generic grid.
                add("r12_ledger",r.get("version"),r["rule"],r["symbol"],t,r["direction"])
            except (ValueError,KeyError,TypeError):rejected["r12:invalid_row"]+=1
    return groups,rejected


def prepare_path(path,direction):
    price=path[0].o
    bars=[Bar(b.close-M+1,b.o,b.h,b.l,b.c) for b in path]
    hi_lo=[extremes(b,price,direction) for b in bars]
    return price,bars,hi_lo,max(0.,*(x[0] for x in hi_lo)),min(0.,*(x[1] for x in hi_lo))


def outcome(path, direction, exit_spec, atr_pct, prepared=None):
    price,bars,hi_lo,mfe,mae=prepared if prepared is not None else prepare_path(path,direction)
    kind=exit_spec["kind"]
    if kind=="HOLD":return signed(bars[-1].c,price,direction),mfe,mae
    if kind=="ATR" and atr_pct is None:return None
    unit=atr_pct if kind=="ATR" else 1.
    tp,sl=exit_spec["tp"]*unit,exit_spec["sl"]*unit
    stop=-sl;pending=[]
    for i,(b,(hi,lo)) in enumerate(zip(bars,hi_lo)):
        if pending:
            active=[level for receipt,level in pending if receipt<=b.open_ts]
            if active:stop=max(stop,*active)
            pending=[(receipt,level) for receipt,level in pending if receipt>b.open_ts]
        op=signed(b.o,price,direction)
        if lo<=stop:return min(op,stop),mfe,mae
        if kind!="TRAIL" and hi>=tp:return tp,mfe,mae
        if kind=="TRAIL":
            # Close-based updates activate only when close receipt precedes
            # a later bar open; never tighten against that same bar's wick.
            close=signed(b.c,price,direction)
            if close>=tp:
                pending.append((path[i].receipt,close-sl))
    return signed(bars[-1].c,price,direction),mfe,mae


def stats(rows,costs):
    n=len(rows)
    if not n:return {"n":0,"probabilityCalibrated":None}
    gross=[r[2][0] for r in rows]
    def cost_stats(c):
        wins=[x-c for x in gross if x>c]
        losses=[x-c for x in gross if x<c]
        upside=mean(wins) if wins else None
        downside=mean(losses) if losses else None
        return dict(expectancy=mean(gross)-c,empiricalNetWinRate=len(wins)/n,
                    expectedUpside=upside,expectedDownside=downside,
                    realizedRewardRisk=upside/(-downside) if upside is not None and downside is not None else None)
    return {"n":n,"symbols":len({r[0] for r in rows}),
            "clusters15m":len({r[1]//(15*M) for r in rows}),
            "meanGross":mean(gross),"meanMFE":mean(r[2][1] for r in rows),
            "meanMAE":mean(r[2][2] for r in rows),
            "costs":{str(c):cost_stats(c) for c in costs},
            "regimes":dict(Counter(r[3] for r in rows)),
            "probabilityCalibrated":None}


def robust(rows,h,costs):
    episodes=[];locks={}
    for r in sorted(rows,key=lambda x:(x[1],x[0])):
        if r[1]<locks.get(r[0],-1):continue
        locks[r[0]]=r[1]+h*M;episodes.append(r)
    totals=defaultdict(float)
    for r in episodes:totals[r[0]]+=r[2][0]-.20
    ranked=sorted(totals,key=lambda s:(-totals[s],s))
    return {"raw":stats(rows,costs),"nonoverlap":stats(episodes,costs),
            "exTop3":stats([r for r in episodes if r[0] not in ranked[:3]],costs),
            "excludedSymbols":ranked[:3],"validation":"SAMPLE_ONLY"}


def run(z,cfg):
    manifest=json.loads(z.read("detail/manifest.json"))
    asof=int(manifest["snapshotMs"])
    data=load_series(z,"1m",M)
    groups,rejected=signals(z)
    @lru_cache(maxsize=8192)
    def regime(t):return direction_regime(data.get("BTCUSDT"),t)
    output=[]
    # Process one source/version/rule and one configuration at a time:
    # no 7,000 x 12,000 in-memory Cartesian product.
    for (source,version,rule),items in sorted(groups.items()):
        for orientation in cfg["orientations"]:
            for delay in cfg["entryDelaysMinutes"]:
                for h in cfg["horizons"]:
                    # Reuse the same complete path for each exit.
                    for direction in ("LONG","SHORT"):
                        rows={e["name"]:[] for e in cfg["exits"]}
                        counts=Counter()
                        for symbol,t,original,atr_pct in items:
                            actual=original if orientation=="ORIGINAL" else ("SHORT" if original=="LONG" else "LONG")
                            if direction!=actual:continue
                            counts["planned"]+=1
                            anchor=(t//M+1+delay)*M
                            if anchor+h*M-1>=asof:
                                counts["pending"]+=1;continue
                            path=data[symbol].path(anchor,h) if symbol in data else None
                            if not path or any(b.receipt>asof for b in path):
                                counts["missing_path"]+=1;continue
                            counts["observed_path"]+=1
                            prepared=prepare_path(path,direction)
                            for e in cfg["exits"]:
                                result=outcome(path,direction,e,atr_pct,prepared)
                                if result is not None:
                                    rows[e["name"]].append((symbol,anchor,result,regime(t)))
                        for e in cfg["exits"]:
                            output.append(dict(source=source,version=version,rule=rule,direction=direction,
                                orientation=orientation,entryDelayMinutes=delay,horizon=h,exit=e,
                                counts=dict(counts),**robust(rows[e["name"]],h,cfg["costs"])))
    return {"schema":VERSION,"snapshotMs":asof,"config":cfg,"groups":output,
            "inputSections":manifest.get("sections"),"rejected":dict(rejected),
            "coverage":"recorded versioned event/technical and available R10/R11/R111/R112/R12/R7 ledgers; not full predicate re-evaluation",
            "unavailable":["exact R8 matched control/alpha","funding","independent replication",
                           "calibration","predicates not captured in recorded ledgers or absent export sections",
                           "spread/order-book fills","live forward DB ingestion"],
            "notes":["No automated orders. Original and inverse are separate hypotheses.",
                     "Full-horizon path MFE/MAE are opportunity metrics, not realized post-exit excursions.",
                     "Cost sensitivity is assumed round-trip percentage points, not actual fees/funding.",
                     "No multiple-testing adjusted inference; discovery only. No production promotion."]}


def execute(source,directory,cfg):
    digest=hashlib.sha256()
    with source.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):digest.update(chunk)
    config_hash=hashlib.sha256(json.dumps(cfg,sort_keys=True).encode()).hexdigest()
    destination=directory/("lab-"+digest.hexdigest()[:20]+"-"+config_hash[:16]+".json")
    if destination.exists():return destination
    with zipfile.ZipFile(source) as z:
        report=run(z,cfg)
    report.update(inputSha256=digest.hexdigest(),configSha256=config_hash)
    # Exclusive publication; never replace an earlier run.
    fd,tmp=tempfile.mkstemp(prefix="lab-",suffix=".partial",dir=directory)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(report,f,allow_nan=False,separators=(",",":"))
        if os.name=="nt":os.rename(tmp,destination)
        else:os.link(tmp,destination)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    return destination


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path,help="immutable DETAIL.zip, or export directory with --watch")
    p.add_argument("--watch",action="store_true",help="poll complete exports; reload config between runs")
    p.add_argument("--poll-seconds",type=int,default=30)
    p.add_argument("--config",type=Path)
    p.add_argument("--output-dir",type=Path,required=True)
    a=p.parse_args()
    a.output_dir.mkdir(parents=True,exist_ok=True)
    if not a.watch:
        print(execute(a.source,a.output_dir,config(a.config)))
        return
    if not a.source.is_dir() or a.poll_seconds<10:p.error("--watch requires a directory and poll >=10 seconds")
    seen={};done=set()
    while True:
        try:
            cfg=config(a.config)
            fingerprint=hashlib.sha256(json.dumps(cfg,sort_keys=True).encode()).hexdigest()
            files=sorted(a.source.glob("scalp-radar-DETAIL-*.zip"))
            for source in files:
                stat=source.stat()
                signature=(stat.st_size,stat.st_mtime_ns)
                # Require unchanged metadata across polls; never open an in-progress export.
                key=(str(source),signature,fingerprint)
                if seen.get(source)!=signature:
                    seen[source]=signature;continue
                if key in done:continue
                try:
                    print(execute(source,a.output_dir,cfg),flush=True)
                    done.add(key)
                except (OSError,ValueError,KeyError,zipfile.BadZipFile) as exc:
                    print("Lab input unavailable:",source.name,str(exc)[:180],flush=True)
            # Bound bookkeeping to existing exports.
            seen={p:v for p,v in seen.items() if p in files}
            done={k for k in done if Path(k[0]) in seen and k[1]==seen[Path(k[0])] and k[2]==fingerprint}
        except (OSError,ValueError,TypeError) as exc:
            print("Lab config/input unavailable:",str(exc)[:180],flush=True)
        time.sleep(a.poll_seconds)


# Integrated OFFICE multi-timeframe shadow study. This is an allowlisted
# trial module; never used by the collector or the production signal engine.
MTF_VERSION = "office-mtf-v1"
MTF_ORIGIN = "mtf_shadow"


def mtf_aggregate(series, minutes):
    """Only complete UTC buckets; preserve latest actual input receipt."""
    from research.shadow_replay import Series, Bar
    step=minutes*M
    buckets=defaultdict(list)
    for b in series.b:
        buckets[(b.close//step+1)*step-1].append(b)
    return Series([Bar(t,max(x.receipt for x in v),v[0].o,max(x.h for x in v),
                       min(x.l for x in v),v[-1].c,sum(x.q for x in v),sum(x.buy for x in v))
                   for t,v in buckets.items()
                   if len(v)==minutes and v[0].close==t-(minutes-1)*M and v[-1].close==t],
                  step)


def mtf_decode(payload):
    import zlib
    try:
        if isinstance(payload,(bytes,bytearray)):
            if not payload.lstrip().startswith((b"{",b"[")):
                d=zlib.decompressobj()
                payload=d.decompress(payload,1_048_577)
                if not d.eof or len(payload)>1_048_576:return None
        x=json.loads(payload)
        return json.loads(x) if isinstance(x,str) else x
    except (ValueError,TypeError,UnicodeError,zlib.error,RecursionError):return None


def mtf_number(value):
    try:
        x=float(value)
        return x if math.isfinite(x) else float("nan")
    except (ValueError,TypeError,OverflowError):return float("nan")


def mtf_native(db,symbol,minutes,start,cut,*,kind=None):
    from research.shadow_replay import Series, Bar
    step=minutes*M
    rows=[]
    for t,receipt,p in db.execute("""SELECT source_ts,received_at,payload FROM market_observations
        WHERE kind=? AND symbol=? AND source_ts>=? AND source_ts<? AND received_at<=?
        ORDER BY source_ts""",(kind or f"kline_{'1h' if minutes==60 else str(minutes)+'m'}",symbol,start,cut,cut)):
        x=mtf_decode(p)
        if not isinstance(x,list) or len(x)<11:continue
        try:
            o,h,l,c,q,buy=(float(x[i]) for i in (1,2,3,4,7,10))
            if int(x[6])!=t or int(x[0])!=t-step+1 or (t+1)%step or receipt<=t:continue
            if all(map(math.isfinite,(o,h,l,c,q,buy))) and 0<l<=min(o,c)<=max(o,c)<=h and 0<=buy<=q:
                rows.append(Bar(t,receipt,o,h,l,c,q,buy))
        except (ValueError,TypeError,OverflowError):continue
    return Series(rows,step)


def mtf_indicators(series):
    """SMA-seeded EMA, Wilder RSI14; reset at gaps; receipt-gated warmup."""
    import numpy as np
    from types import SimpleNamespace
    b=series.b; n=len(b)
    t=np.asarray(series.t,dtype=np.int64)
    r=np.asarray([x.receipt for x in b],dtype=np.int64)
    v=np.asarray([(x.o,x.h,x.l,x.c,x.q,x.buy) for x in b],dtype=float).reshape(-1,6)
    o,h,l,c,q,buy=v.T
    keys=("rsi","rv","atr","line","hist","slope","hd","alt_hist")
    a={k:np.full(n,np.nan) for k in keys}
    ready=np.zeros(n,dtype=np.int64)
    warm=np.zeros(n,dtype=bool)
    boundaries=np.r_[0,np.flatnonzero(np.diff(t)!=series.step)+1,n]
    def ema(x,k,wilder=False):
        y=np.full(len(x),np.nan);acc=0.;count=0;state=0.;w=1/k if wilder else 2/(k+1)
        for i,value in enumerate(x):
            if not math.isfinite(value):count=0;acc=0.;continue
            count+=1
            if count<=k:
                acc+=value
                if count==k:state=acc/k;y[i]=state
            else:
                state+=(value-state)*w;y[i]=state
        return y
    for lo,hi in zip(boundaries[:-1],boundaries[1:]):
        if hi<=lo:continue
        p=c[lo:hi]; qv=q[lo:hi]; d=np.r_[np.nan,np.diff(p)]
        gain=ema(np.maximum(d,0),14,True);loss=ema(np.maximum(-d,0),14,True)
        a["rsi"][lo:hi]=np.divide(100*gain,gain+loss,out=np.full(len(p),np.nan),where=gain+loss>0)
        line=ema(p,5)-ema(p,13);hist=line-ema(line,4)
        alt=ema(p,12)-ema(p,26);alt=alt-ema(alt,9)
        for k,y in (("line",line),("hist",hist),("slope",np.r_[np.nan,np.diff(line)]),
                    ("hd",np.r_[np.nan,np.diff(hist)]),("alt_hist",alt)):a[k][lo:hi]=y
        tr=np.maximum(h[lo:hi]-l[lo:hi],np.maximum(abs(h[lo:hi]-np.r_[p[0],p[:-1]]),abs(l[lo:hi]-np.r_[p[0],p[:-1]])))
        a["atr"][lo+1:hi]=ema(tr,14,True)[:-1]
        if hi-lo>20:
            med=np.median(np.lib.stride_tricks.sliding_window_view(qv,20),axis=1)[:-1]
            a["rv"][lo+20:hi]=np.divide(qv[20:],med,out=np.full(len(med),np.nan),where=med>0)
        ready[lo:hi]=np.maximum.accumulate(r[lo:hi])
        if hi-lo>=35:warm[lo+34:hi]=True
    live=warm&(ready==r)&(r>t)&(r-t<=M)
    flow=np.divide(2*buy-q,q,out=np.full(n,np.nan),where=q>0)
    return SimpleNamespace(t=t,r=r,ready=ready,warm=warm,live=live,o=o,h=h,l=l,c=c,q=q,flow=flow,
                           ret=100*(c/o-1),**a)


def mtf_context(x,decision,minutes):
    """Latest completed, actually received context. Never use stale/future HTF."""
    import numpy as np
    # ready is monotonic within segments, not necessarily across a gap. Search
    # by close time, then check every required receipt through the warmup.
    j=int(np.searchsorted(x.t,decision,side="left"))-1
    while j>=0 and x.ready[j]>decision:j-=1
    if j<0 or not x.warm[j] or decision-x.t[j]>(minutes+2)*M:return None
    if not np.isfinite([x.slope[j],x.rsi[j]]).all():return None
    return j


def mtf_zone(rsi,direction):
    if direction==1:
        return "5_20" if 5<=rsi<=20 else "20_30" if 20<rsi<=30 else None
    return "82_99" if 82<=rsi<=99 else "70_80" if 70<=rsi<=80 else None


def mtf_thresholds(turn,major):
    fixed=100000. if major else 10000.
    raw=(.0005*turn,.002*turn)
    return {"RAW_DYNAMIC":raw,"FIXED_USD":(fixed,5*fixed),
            "BOUNDED":(min(fixed,max(fixed/10,raw[0])),min(5*fixed,max(fixed/2,raw[1])))}


def mtf_micro(db,symbol,start,cut,one):
    """Use original stored maxima, not total candle volume as a whale trade."""
    import bisect
    tech=[]
    for t,r,p in db.execute("""SELECT candle_time,recorded_at,payload FROM research_snapshots
        WHERE symbol=? AND candle_time>=? AND candle_time<? AND recorded_at<=?""",
                             (symbol,start-15*M,cut,cut)):
        x=mtf_decode(p)
        if isinstance(x,dict):
            turn=mtf_number(x.get("turnover24h"))
            if t<r and turn>0:tech.append((r,turn))
    tech.sort(); times=[x[0] for x in tech]
    result={}
    counts=Counter()
    for t,r,p in db.execute("""SELECT candle_time,observed_at,payload FROM ws_minute_snapshots
        WHERE symbol=? AND candle_time>=? AND candle_time<? AND observed_at<=?""",(symbol,start,cut,cut)):
        counts["micro_rows"]+=1
        i=one.idx.get(t);x=mtf_decode(p)
        if i is None or not isinstance(x,dict) or not isinstance(x.get("micro"),dict):continue
        x=x["micro"];b=one.b[i]
        buy,sell,quote,cvd=(mtf_number(x.get(k)) for k in ("bigBuy","bigSell","tradeQuote","cvdQuote"))
        if not (0<r-t<=M and 0<b.receipt-t<=M and max(r,b.receipt)<=cut and b.q>0):continue
        if not (all(map(math.isfinite,(buy,sell,quote,cvd))) and min(buy,sell)>=0 and quote>0 and
                max(buy,sell)<=quote*1.02 and abs(cvd)<=quote*1.02 and abs(b.q-quote)<=.02*b.q):continue
        counts["micro_quote_time_valid"]+=1
        j=bisect.bisect_left(times,t-M+1)-1
        if j<0 or t-M+1-times[j]>10*M:continue
        result[t]=(max(r,b.receipt),buy,sell,cvd,tech[j][1])
        counts["micro_with_prior_turnover"]+=1
    return result,counts


def rvol_pulse(rows):
    from statistics import median
    for i,threshold in ((20,2.4),(21,1.8),(22,1.8)):
        baseline=median(b.q for b in rows[i-20:i])
        if baseline<=0 or rows[i].q/baseline<threshold:return 0
    move=rows[-1].c-rows[-3].o
    return 1 if move>0 else -1 if move<0 else 0


def futures_rvol(one,begin,cut):
    """Universe baseline, NOT the availability-matched baseline."""
    out=[];eligible=0
    for i in range(22,len(one.b)):
        t=one.t[i]
        if not begin<t<cut or one.run[i-22]<23:continue
        rows=one.b[i-22:i+1]
        if any(not 0<b.receipt-b.close<=15000 for b in rows):continue
        decision=max(b.receipt for b in rows)
        if not begin<decision<cut:continue
        eligible+=1
        direction=rvol_pulse(rows)
        if direction:out.append((decision,direction))
    return out,eligible


def rvol_matched_report(data,groups,crypto,cut):
    """Exact 1m entry-time peer, before-outcome match on past liquidity,
    volatility and trend. Only universe baseline; paired comparison requires
    common Spot availability. Reused controls and time clustering are descriptive.
    """
    from statistics import median,mean
    from math import log
    from functools import lru_cache
    @lru_cache(maxsize=8)
    def minute_features(t):
        features={}
        for s in crypto & data.keys():
            one=data[s];i=one.idx.get(t)
            if i is None or i<22 or one.run[i-22]<23:continue
            rows=one.b[i-22:i+1]
            if any(not 0<b.receipt-b.close<=15000 for b in rows):continue
            hist=rows[:20];q=median(b.q for b in hist)
            vol=mean((b.h-b.l)/b.c for b in hist)
            if q<=0 or vol<=0:continue
            features[s]=(max(b.receipt for b in rows),log(q),log(vol),hist[-1].c>=hist[0].o,rvol_pulse(rows))
        return features
    all_rows=[]; counts=Counter()
    for (_,_,name),items in groups.items():
        if name!="RVOL_FUTURES_UNIVERSE_BASE":continue
        for s,decision,d,_ in sorted(items,key=lambda x:(x[1],x[0])):
            t=decision//M*M-1
            feats=minute_features(t);x=feats.get(s);counts["signals"]+=1
            if not x:continue
            options=[(abs(v[1]-x[1])+abs(v[2]-x[2]),peer)
                     for peer,v in feats.items() if peer!=s and v[0]<=decision and v[4]==0 and v[3]==x[3]
                     and abs(v[1]-x[1])<=log(2) and abs(v[2]-x[2])<=log(2)]
            if not options:continue
            c=min(options)[1];counts["matched"]+=1
            anchor=(decision//M+1)*M
            all_rows.append((s,c,anchor,1 if d=="LONG" else -1))
    stats=[]
    for h in (5,15,30,60,120):
        for side in (1,-1):
            vals=[];last={};blocks=set();peers=set()
            for s,c,a,d in all_rows:
                if d!=side or a<last.get(s,0):continue
                p=data[s].path(a,h);q=data[c].path(a,h)
                if not p or not q or max(b.receipt for b in p+q)>cut:continue
                a_ret=100*d*(p[-1].c/p[0].o-1);c_ret=100*d*(q[-1].c/q[0].o-1)
                vals.append((a_ret,c_ret));last[s]=a+h*M;blocks.add(a//(240*M));peers.add(c)
            if vals:
                n=len(vals);g=mean(a for a,b in vals);control=mean(b for a,b in vals)
                stats.append(dict(horizon=h,direction="LONG" if side==1 else "SHORT",n=n,blocks4h=len(blocks),peerSymbols=len(peers),
                                  gross=g,controlGross=control,excess=g-control,net010=g-.10,net020=g-.20,
                                  winGross=sum(a>0 for a,b in vals)/n,falsePositiveNet020=sum(a<=.20 for a,b in vals)/n))
    return {"method":"same entry timestamp, non-trigger peer; prior 20 bars median quote and mean range within factor 2, prior trend sign equal; closest log distance; peer receipts <= signal decision",
            "counts":dict(counts),"rows":stats,"limitations":"HOLD only; same-period exploratory; controls may be reused; no independent confidence interval, no paired-Spot cohort matched result yet"}


def paired_rvol(one,spot,begin,cut):
    """Same 23 contiguous final bars on each market; entry after both receipts.
    Previous 20 closed quote-volume median per bar, 2.4x then 2 x 1.8x.
    Exact common universe; no zero imputation, backfilled receipt or identity claim.
    """
    groups=defaultdict(list);eligible=0
    for t in spot.t:
        if not begin<t<cut:continue
        fi=one.idx.get(t);si=spot.idx[t]
        if fi is None or min(fi,si)<22:continue
        f=one.b[fi-22:fi+1];s=spot.b[si-22:si+1]
        if one.run[fi-22]<23 or spot.run[si-22]<23:continue
        if any(not 0<b.receipt-b.close<=15000 for b in f+s):continue
        decision=max(b.receipt for b in f+s)
        if not begin<decision<cut:continue
        eligible+=1
        a,b=rvol_pulse(f),rvol_pulse(s)
        def add(name,d):groups[name].append((decision,d))
        if a:
            add("PAIR_RVOL_FUTURES_BASE",a)
            add("PAIR_RVOL_BOTH_ALIGNED" if b==a else "PAIR_RVOL_BOTH_OPPOSED" if b==-a else "PAIR_RVOL_NO_SPOT_PULSE",a)
            fd=sum(2*r.buy-r.q for r in f[-3:]);sd=sum(2*r.buy-r.q for r in s[-3:])
            if fd and sd:add("PAIR_RVOL_FLOW_ALIGNED" if fd*sd>0 else "PAIR_RVOL_FLOW_OPPOSED",a)
        if b:add("PAIR_RVOL_SPOT_ONLY",b)
    return groups,eligible


def mtf_office(z,data,dbpath,lower,cut,*,read_seconds=120):
    """One pass per symbol. Same archive cutoff, bounded read-only supplement.
    Return cohorts for the existing shared price-path cache, not a second replay.
    """
    import sqlite3
    import numpy as np
    from move_path import classify
    groups=defaultdict(list);coverage=Counter();volume=defaultdict(lambda:[0,0.,0,0.,0.])
    errors=Counter();db=None;paired_coverage={};paired_counts=Counter()
    # Stable archive instrument classification (not inferred from ticker name).
    crypto=set()
    for r in records(z,"technical") if "detail/technical.csv" in z.namelist() else ():
        if classify(r.get("symbol"),r.get("contractType"),r.get("underlyingType"))=="CRYPTO":crypto.add(r["symbol"])
    frames={m:load_series(z,tag,m*M) if "detail/candles_"+tag+".csv" in z.namelist() else {}
            for m,tag in ((5,"5m"),(15,"15m"),(60,"1h"))}
    deadline=time.monotonic()+read_seconds
    if dbpath:
        try:
            db=sqlite3.connect(Path(dbpath).resolve().as_uri()+"?mode=ro",uri=True,timeout=1.)
            db.execute("PRAGMA query_only=ON")
            db.set_progress_handler(lambda:int(time.monotonic()>deadline),10000)
        except sqlite3.Error as exc:
            errors["db_open:"+type(exc).__name__]+=1
            if db:db.close()
            db=None
    begin=max(lower,cut-24*60*M)
    def add(s,t,side,name):
        if begin<t<cut:groups[(MTF_ORIGIN,MTF_VERSION,name)].append((s,int(t),"LONG" if side==1 else "SHORT",None))
    try:
        for s in sorted(crypto & data.keys()):
            one=data[s]
            if not one.b:continue
            coverage["symbols"]+=1
            all_futures,n=futures_rvol(one,begin,cut)
            coverage["futures_rvol_windows"]+=n
            for t,d in all_futures:add(s,t,d,"RVOL_FUTURES_UNIVERSE_BASE")
            paired_counts["RVOL_FUTURES_UNIVERSE_BASE"]+=len(all_futures)
            if db is not None and time.monotonic()<deadline:
                try:
                    spot=mtf_native(db,s,1,max(one.t[0],begin-23*M),cut,kind="spot_kline_1m")
                    cohorts,eligible=paired_rvol(one,spot,begin,cut)
                    paired_coverage[s]={"spotBars":len(spot.b),"futuresBars":len(one.b),"pairedWindows":eligible}
                    for name,items in cohorts.items():
                        for t,d in items:add(s,t,d,name)
                        paired_counts[name]+=len(items)
                except sqlite3.Error as exc:errors["paired:"+type(exc).__name__]+=1
            series={1:one};start=max(begin,one.t[0])
            for m in (5,15,60):
                # Native archive priority; fill absent history by whole 1m
                # buckets. Never overwrite observed native receipt with backfill.
                combined={b.close:b for b in mtf_aggregate(one,m).b}
                native=frames[m].get(s)
                if native is not None:combined.update((b.close,b) for b in native.b if b.receipt<=cut)
                if db is not None and time.monotonic()<deadline:
                    try:
                        native=mtf_native(db,s,m,start-96*60*M if m==60 else start-24*60*M,cut)
                        coverage[f"native_db_{m}m"]+=len(native.b)
                        for b in native.b:combined[b.close]=b
                    except sqlite3.Error as exc:errors[f"native_{m}m:"+type(exc).__name__]+=1
                from research.shadow_replay import Series
                series[m]=Series([b for b in combined.values() if b.receipt<=cut and b.close<cut],m*M)
                coverage[f"bars_{m}m"]+=len(series[m].b)
            x={m:mtf_indicators(a) for m,a in series.items()}
            for m,a in x.items():
                eligible=a.live&(a.r>begin)&(a.r<cut)
                coverage[f"fresh_warm_{m}m"]+=int(eligible.sum())
                for j in np.flatnonzero(eligible & np.isfinite(a.rv) & np.isfinite(a.rsi)):
                    for side in (1,-1):
                        band=mtf_zone(a.rsi[j],side)
                        if band:
                            phase="TURN_BACK" if (a.rsi[j]-a.rsi[j-1])*side>0 else "DEEPER_OR_FLAT"
                            row=volume[(m,band,phase)]
                            row[0]+=1;row[1]+=float(a.rv[j]);row[2]+=int(a.rv[j]>=2);row[3]+=float(a.flow[j]) if np.isfinite(a.flow[j]) else 0.;row[4]+=int(np.isfinite(a.flow[j]))
                        if a.rv[j]>=2 and a.atr[j]>0 and side*a.flow[j]>=.2:
                            if abs(a.c[j]-a.o[j])<=.2*a.atr[j] and m in (15,60):
                                add(s,a.r[j],side,f"VOLUME_ABSORPTION_PROXY_{m}M")
                            if side*(a.c[j]-a.o[j])>=.5*a.atr[j]:
                                add(s,a.r[j],side,f"PRICE_WITH_VOLUME_{m}M")
                if m not in (1,5) or len(a.t)<35:continue
                for side in (1,-1):
                    h=a.hist;hd=a.hd
                    cross=(side*h>0)&(side*np.r_[np.nan,h[:-1]]<=0)
                    turn=(side*h<0)&(side*hd>0)&(side*np.r_[np.nan,hd[:-1]]<=0)
                    weak=(side*h<0)&(side*hd>0)&(side*np.r_[np.nan,hd[:-1]]>0)&(side*np.r_[np.nan,np.nan,hd[:-2]][:len(h)]<=0)
                    alt=(side*a.alt_hist>0)&(side*np.r_[np.nan,a.alt_hist[:-1]]<=0)
                    for mode,mask in (("CROSS_5_13_4",cross),("HIST_TURN",turn),("WEAKEN_2",weak),("CROSS_12_26_9",alt)):
                        for j in np.flatnonzero(eligible&mask):
                            t=int(a.r[j]);base=f"MACD_{m}M_{mode}"
                            # 5m triggers are evaluated at next 1m executable open too.
                            add(s,t,side,base+"_UNGATED")
                            ctx={k:mtf_context(x[k],t,k) for k in (5,15,60)}
                            for k in (15,60):
                                i=ctx[k]
                                if i is not None and side*x[k].slope[i]>0:add(s,t,side,base+f"_ALIGN_{k}M")
                            i15,i60=ctx[15],ctx[60]
                            if i15 is None or i60 is None:continue
                            aligned=side*x[15].slope[i15]>0 and side*x[60].slope[i60]>0
                            against=side*x[15].slope[i15]<0 and side*x[60].slope[i60]<0
                            if aligned:
                                add(s,t,side,base+"_ALIGN_BOTH")
                                if ctx[5] is not None and side*x[5].slope[ctx[5]]>0:add(s,t,side,base+"_ALIGN_BOTH_5M")
                            for band in ("5_20","20_30","70_80","82_99"):
                                # RSI sources remain distinct; the local extreme
                                # within last five bars is known at trigger time.
                                local=any(mtf_zone(v,side)==band for v in a.rsi[max(0,j-4):j+1])
                                high=any(mtf_zone(x[k].rsi[ctx[k]],side)==band for k in (15,60))
                                if aligned and local:add(s,t,side,base+"_ALIGN_RSI_ENTRY_"+band)
                                if against and high:add(s,t,side,base+"_COUNTER_RSI_HTF_"+band)
            if db is None or time.monotonic()>=deadline:continue
            try:micro,c=mtf_micro(db,s,start,cut,one);coverage.update(c);coverage["micro_symbols_read"]+=1
            except sqlite3.Error as exc:errors["micro:"+type(exc).__name__]+=1;continue
            for m in (1,5,15,60):
                a=x[m]
                for j in np.flatnonzero(a.live & (a.r>begin) & (a.r<cut)):
                    t=a.t[j];slots=[micro.get(int(t)-k*M) for k in range(m)]
                    if any(v is None for v in slots):continue
                    received=max(int(a.r[j]),*(v[0] for v in slots))
                    if received>=cut or received-t>M:continue
                    coverage[f"micro_complete_{m}m"]+=1
                    side=1 if max(v[1] for v in slots)>max(v[2] for v in slots) else -1
                    if max(v[1] for v in slots)==max(v[2] for v in slots):continue
                    net=sum(v[3] for v in slots)
                    if side*net<=0:continue
                    amount=max(v[1] if side==1 else v[2] for v in slots)
                    for schema,(sh,wh) in mtf_thresholds(slots[-1][4],s in {"BTCUSDT","ETHUSDT","SOLUSDT"}).items():
                        if amount<sh:continue
                        tier="WHALE" if amount>=wh else "SHARK"
                        coverage[f"{m}m_{schema}_{tier}"]+=1
                        response="WITH" if side*a.ret[j]>=.05 else "AGAINST" if side*a.ret[j]<=-.05 else "FLAT"
                        add(s,received,side,f"BIG_{m}M_{schema}_{tier}_{response}")
                        if m not in (1,5) or schema!="BOUNDED":continue
                        for k in (15,60):
                            i=mtf_context(x[k],received,k)
                            if i is None:continue
                            band=mtf_zone(x[k].rsi[i],-side)
                            if band:add(s,received,side,f"BIG_{m}M_{tier}_{response}_RSI_{k}M_{band}")
    finally:
        if db is not None:db.close()
    # A single budget can expire; mark incomplete coverage, never report zero
    # as complete absence. No main writes, no external feeds.
    rvol_control=rvol_matched_report(data,groups,crypto,cut)
    report=dict(schema=MTF_VERSION,snapshotMs=cut,lowerExclusiveMs=begin,
                status="evaluated" if groups else "no_observed",
                dataSource="DETAIL+bounded_live_readonly" if dbpath else "DETAIL_ONLY",
                supplementStatus=("partial" if errors or time.monotonic()>=deadline else "read_attempted") if dbpath else "unavailable",
                pairedRvol={"status":"exploratory" if any(v["pairedWindows"] for v in paired_coverage.values()) else "DATA_UNAVAILABLE",
                            "definition":"1m quote volume / median previous 20; 2.4 then 1.8, 1.8; direction from 3 bar price change; exact mapping only",
                            "bySymbol":paired_coverage,"signals":dict(paired_counts),"futuresUniverseWindows":coverage["futures_rvol_windows"],"futuresMatchedControl":rvol_control,
                            "limitations":"Common available universe, same futures exit paths, exact-time broad-market HOLD comparator only; no matched regime/independent validation; OI/funding conditional tests not performed."},
                coverage=dict(coverage),readErrors=dict(errors),cryptoMetadataSymbols=len(crypto),
                volumeRsi=[dict(tf=m,band=b,phase=p,n=v[0],meanRelativeVolume=v[1]/v[0],highVolumeRate=v[2]/v[0],
                                meanTakerImbalance=v[3]/v[4] if v[4] else None)
                           for (m,b,p),v in sorted(volume.items())],
                groups={k[2]:len(v) for k,v in groups.items()},
                unavailable=["iceberg/spoof/TWAP verified identity: tick/depth sequence absent",
                             "holder share: supply/address ownership absent","independent confirmation; rolling replay overlaps"],
                notes=["Candle and stored aggressive trade maxima proxies, not trader identity or true capital inflow.",
                       "MACD direction = line slope. No probability claim. 35 contiguous bars; prior receipts required.",
                       "Volume = quote turnover relative to prior 20 completed bars; thresholds fixed for this version.",
                       "Native and reconstructed whole buckets may coexist; DB reads bounded by DETAIL cutoff and receipt; not an atomic historical DB copy."])
    return groups,report


if __name__=="__main__":main()
