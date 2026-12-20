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


if __name__=="__main__":main()
