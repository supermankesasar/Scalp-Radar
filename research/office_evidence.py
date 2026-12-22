"""One frozen OFFICE window. Shared clock, price paths and controls; no scanner DB access."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from research import historical_replay as hist
from research import home_pattern_lab as lab
from research import office_batch as ob
from research.home_candle_structure import add_c7
from research.lab_grid import side
from research.matched_trial_audit import PeerPanel, by
from research.shadow_replay import M, load_series, records


def checksum(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(2**20), b""):
            h.update(block)
    return h.hexdigest()


def archive_info(path):
    with zipfile.ZipFile(path) as z:
        m = json.loads(z.read("detail/manifest.json"))
        runtime = json.loads(z.read("manifest.json")).get("runtimeSnapshot", {})
        return int(m["snapshotMs"]), runtime, m


def latest(trial):
    # Only completed local scanner batches; never mix arbitrary HOME/manual folders.
    items = []
    for p in (trial / "results").glob("*/batch-status.json"):
        try:
            batch = json.loads(p.read_text(encoding="utf-8-sig"))
            if (batch.get("site") == "HOME" or batch["status"] != "complete"
                    or batch.get("failures")):
                continue
            for z in p.parent.glob("*DETAIL*.zip"):
                if z.is_file():
                    items.append((int(batch["snapshotMs"]), z))
        except (KeyError, ValueError, OSError):
            continue
    if not items:
        raise FileNotFoundError("No completed OFFICE DETAIL under trial/results")
    snap, path = max(items)
    if archive_info(path)[0] != snap:
        raise ValueError("Mismatch between batch and DETAIL cutoff")
    return path


def full_files(index, snapshot):
    doc = json.loads(index.read_text(encoding="utf-8-sig"))
    if (doc.get("schema") != "complete-evidence-v1" or doc.get("status") != "complete"
            or doc.get("to_inclusive_ms") != snapshot):
        raise ValueError("FULL and DETAIL must have the same cutoff")
    return doc


def full_technical(index, snapshot):
    doc = full_files(index, snapshot)
    parts = [p for p in doc["archives"] if p["name"].startswith("01-TECHNICAL-")]
    if not parts or len({p["name"] for p in parts}) != len(parts):
        raise ValueError("Missing/duplicate FULL technical parts")
    for part in parts:
        if Path(part["name"]).name != part["name"]:
            raise ValueError("Invalid part name")
        with zipfile.ZipFile(index.parent / part["name"]) as z:
            for info in part["members"]:
                raw = z.read(info["file"])
                if hashlib.sha256(raw).hexdigest() != info["sha256"]:
                    raise ValueError("FULL technical member checksum mismatch")
                reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
                count = 0
                for row in reader:
                    count += 1
                    yield row
                if count != info["rows"]:
                    raise ValueError("FULL technical row count mismatch")


def read_groups(z, snapshot, start, tech, counts):
    # Identity includes source and version. Ignore any outcome columns and scores.
    groups = defaultdict(list)
    allowed = set()
    technical = {}
    seen = set()
    for r in tech:
        s, t, cut = r["symbol"], int(r["recordedMs"]), int(r["closeMs"])
        if not start <= t <= snapshot or not 0 < t-cut <= 300000:
            continue
        if (r.get("contractType"), r.get("underlyingType")) != ("PERPETUAL", "COIN"):
            continue
        allowed.add(s)
        for tag in json.loads(r["researchCandidates"] or "[]"):
            rule, version, d = tag.get("id"), tag.get("version"), side(tag.get("direction"))
            if not rule or not d or not version or version.upper() == "UNKNOWN":
                counts["invalid_tag"] += 1
                continue
            key = (s, cut, d, rule, version)
            if key in seen:
                continue
            seen.add(key)
            groups["technical", version, rule].append((s,t,d,None))
            if rule != "R08_MULTI_CORE" or version != "r08-multi-v1":
                continue
            technical[s, cut, d] = t
            try:
                atr, turnover, ema = (float(r[k]) for k in ("atr5mPct","turnover24h","ema15mDistancePct"))
                if not all(map(math.isfinite,(atr,turnover,ema))) or atr <= 0:
                    raise ValueError()
            except (KeyError,ValueError,TypeError):
                counts["C5_missing_inputs"] += 1
                continue
            ok = t-cut <= M and turnover >= 5_000_000 and abs(ema) <= 3*atr
            name = "C5_R08_FRESH_LIQUID_EMA_GATE" if ok else "R08_REJECTED_C5"
            groups["recorded_gate", ob.CHALLENGER_VERSION, name].append((s,t,d,atr))
            counts[name] += 1
    counts["R08_core"] = len(technical)
    if not allowed:
        raise ValueError("Missing crypto instrument metadata")
    for section in ("events","lab_r10","lab_r11","lab_r111","lab_r112","r12"):
        if "detail/"+section+".csv" not in z.namelist():
            counts["missing_"+section] += 1
            continue
        prev = None
        for r in records(z,section):
            s,d = r["symbol"],side(r["direction"])
            if s not in allowed or not d:
                continue
            is_event = section=="events"
            t,cut = (int(r[k]) for k in (("started_at","baseline_time") if is_event else ("decision","cutoff")))
            if not start <= t <= snapshot or t<=cut:
                counts[section+"_invalid_or_outside"] += 1
                continue
            if is_event:
                if r["filter_id"] == "R08_MULTI_CORE" and technical.get((s,cut,d),t+1)<=t:
                    groups["events","r08-multi-v1","R08_MULTI_CORE"].append((s,t,d,None))
                continue
            if section=="r12":
                if r["id"]==prev:
                    continue
                prev = r["id"]
            if section=="lab_r10":
                if r["source"] not in ("1m","5m"):
                    continue
                tags = [(x.get("version"), x.get("id")) for x in json.loads(r["tags"] or "[]")]
                source = section+":"+r["source"]
            else:
                tags = [(r.get("version"),r["rule"])]
                source = section
            for version,rule in tags:
                if rule and version and version.upper()!="UNKNOWN":
                    groups[source,version,rule].append((s,t,d,None))
                else:
                    counts[section+"_missing_version"] += 1
    return groups,allowed


def collect(detail, full=None):
    snapshot, runtime, m = archive_info(detail)
    start = int(runtime.get("sessionStartMs") or 0)
    if not start or start>=snapshot:
        raise ValueError("Session clock missing or invalid")
    counts = Counter()
    if full:
        info=full_files(full,snapshot)
        recorded=m["sections"]["technical"]
        if info["from_inclusive_ms"]>max(start,recorded["earliestMs"]):
            raise ValueError("FULL technical starts after eligible DETAIL observations")
    with zipfile.ZipFile(detail) as z:
        tech = full_technical(full,snapshot) if full else records(z,"technical")
        groups, allowed = read_groups(z,snapshot,start,tech,counts)
        data = load_series(z,"1m",M)
    data = {s:sr for s,sr in data.items() if s in allowed and sr.b}
    if not data:
        raise ValueError("No eligible candles")
    print("OFFICE",len(data),"symbols,",len(groups),"recorded cohorts",flush=True)
    # Run candle challengers on observed receipts. Do not model receipt as immediate.
    # Independent per-symbol generation bounds memory even for dense C7 events.
    confirm = defaultdict(list)
    for key, rows in groups.items():
        if (key[0],key[2]) in (("technical","R08_MULTI_CORE"),("recorded_gate","C5_R08_FRESH_LIQUID_EMA_GATE")):
            for row in rows:
                confirm[row[0]].append((key, row))
    for s,sr in data.items():
        local = defaultdict(list)
        for key,row in confirm[s]:
            local[key].append(row)
        ob.challenger_signals({s:sr},local,counts,snapshot)
        ob.extreme_signals({s:sr},local,counts,snapshot)
        lab.range_groups(s,lab.Features(sr),snapshot,local,counts)
        add_c7({s:sr},local,snapshot,start-1)
        for key,items in local.items():
            if key[0] in ("technical","recorded_gate"):
                continue  # Already in the ledger, only the C7 intersection is new.
            groups[key].extend(r[:4] for r in items if start<=r[1]<=snapshot)
    for d in ("LONG","SHORT"):
        base,kept = (set((r[0],r[1]) for r in groups["challenger_ohlcv",ob.CHALLENGER_VERSION,k] if r[2]==d)
                     for k in ("C2_SWEEP_RECLAIM","C2_SWEEP_FLOW"))
        if not kept<=base:
            raise ValueError("C2 flow is not a subset")
        groups["diagnostic",ob.CHALLENGER_VERSION,"C2_REJECTED_FLOW_DIAGNOSTIC"].extend(
            (s,t,d,None) for s,t in base-kept)
    report = dict(archive=detail.name,sha256=checksum(detail),snapshotMs=snapshot,
                  sessionStartMs=start,sessionVerified=runtime.get("matchingProcessStart") is True,
                  tech="FULL" if full else m["sections"]["technical"].get("profile","DETAIL"),
                  symbols=len(data),candles=sum(len(x.b) for x in data.values()),
                  counts=dict(counts),sourceSections={k:v.get("status") for k,v in m["sections"].items()})
    return data, groups, report


def to_arrays(data,groups,now):
    peers = PeerPanel(data)
    ns = len(peers.symbols)
    width = len(peers.ready)
    if width>3000:
        raise ValueError("Expected one rolling DETAIL")
    prices = np.full((ns,width,4),np.nan)
    receipts = np.full((ns,width),np.iinfo(np.int64).max,dtype=np.int64)
    for s,sr in data.items():
        row=peers.sid[s]
        idx=np.asarray(sr.t)//M-peers.start
        prices[row,idx]=[(b.o,b.h,b.l,b.c) for b in sr.b]
        receipts[row,idx]=[b.receipt for b in sr.b]
    events={}
    for key in list(groups):
        rr=groups.pop(key)
        for direction in ("LONG","SHORT"):
            # Earliest decision per symbol and actionable minute, not per outcome row.
            ids={}
            for s,t,d,*_ in rr:
                if d==direction and s in peers.sid and t<now:
                    minute=t//M+1-peers.start
                    if 0<=minute<width:
                        i=peers.sid[s]*width+minute
                        if i not in ids or t<ids[i]:ids[i]=t
            if ids:
                ii=np.asarray(sorted(ids),dtype=np.int64)
                events[(*key,direction)]=(ii,np.array([ids[i] for i in ii],np.int64))
    return peers,prices,receipts,events


def shared_outcomes(prices,rec,start,h,now):
    """One computation per symbol, entry minute, direction and horizon for every family."""
    ns,width=rec.shape
    total=width*ns
    policies=list(hist.policy_defs(h,0))
    values=np.full((2,len(policies),total),np.nan,np.float64)
    ties=np.zeros(values.shape,bool)
    good=np.isfinite(prices[:,:,0]) & (rec<=now)
    # No prefix from before entry and no substitutions at gaps or the right boundary.
    valid=np.zeros_like(good)
    if width>=h:
        valid[:,:width-h+1]=np.lib.stride_tricks.sliding_window_view(good,h,axis=1).all(axis=2)
    pos=np.flatnonzero(valid.ravel())
    x=prices.reshape(-1,4)
    for i in range(0,len(pos),5000):
        k=pos[i:i+5000]
        idx=k[:,None]+np.arange(h)
        bars=x[idx]
        changes=100*(bars/bars[:,0:1,0:1]-1)
        for j,sign in enumerate((1,-1)):
            path=lab.signed(changes,sign)
            full=act=st=None
            for p,(label,tp,fraction) in enumerate(policies):
                if label=="HOLD":
                    values[j,p,k]=path[3][:,-1]
                    continue
                if tp is not None:
                    v,state=lab.barrier(path,tp,1.5,h)
                else:
                    if full is None:
                        full,state=lab.barrier(path,2.2,1.5,h)
                        eligible=state==2
                        st=state.copy()
                        act=np.zeros(len(k),bool)
                        if eligible.any():
                            sub=tuple(a[eligible] for a in path)
                            full[eligible],st[eligible],act[eligible]=lab.partial(
                                sub,rec.ravel()[idx[eligible]],(start+k[eligible]%width)*M,2.2,np.inf,
                                1.5,h,fraction=0.,details=True)
                    v=np.where(act,fraction*2.2+(1-fraction)*full,full)
                    state=st
                values[j,p,k]=v
                ties[j,p,k]=state==4
    return values,ties,[v[0] for v in policies]


def retained(idx,valid,width,h,delay):
    a=idx+delay
    ok=(a//width==idx//width)&(a<len(valid))
    ok[ok] &= valid[a[ok]]
    # Sorted unique entry indices. Symbols occupy disjoint ranges of 'width'.
    keep=[]
    until=-1
    for k in np.flatnonzero(ok):
        if a[k]>=until:
            keep.append(k)
            until=a[k]+h
    return np.asarray(keep,np.int64)


def matched_ids(peers,k,t,width,cache):
    key=(int(k),int(t))
    if key not in cache:
        names=peers.match(peers.symbols[k//width],int(t))
        cache[key]=tuple(peers.sid[s]*width+k%width for s in names) if len(names)==3 else (-1,-1,-1)
    return cache[key]


def compare(v,peer,anchors,h):
    b=anchors//240
    use=np.isfinite(peer)&(b==(anchors+h-1)//240)
    x=v[use]-peer[use]
    counts=Counter(map(int,b[use]))
    block={k:(float(x[b[use]==k].sum()),n) for k,n in counts.items()}
    mean,lo,hi,p=hist.inference(block) if len(x)>=30 else (None,)*4
    return dict(matched_n=len(x),matched_blocks=len(block),excess_pct=float(x.mean()) if len(x) else None,
                block_mean_excess=mean,block_ci_low=lo,block_ci_high=hi,p_value=p)


def metrics(v,syms,ties):
    net=v-.20
    present=np.unique(syms)
    contrib=np.bincount(syms,weights=v)
    top=present[np.lexsort((present,-contrib[present]))[:3]]
    trim=net[~np.isin(syms,top)]
    return dict(n=len(v),symbols=len(present),gross_pct=float(v.mean()),
                net_roe10x_010=float(10*(v.mean()-.1)),net_roe10x_020=float(10*net.mean()),
                net_roe10x_030=float(10*(v.mean()-.3)),net20_win_rate=float(np.mean(net>0)),
                goal20_net20_rate=float(np.mean(net>=2.)),
                mean_win_roe10x_020=float(net[net>0].mean()*10) if (net>0).any() else None,
                mean_loss_roe10x_020=float(net[net<0].mean()*10) if (net<0).any() else None,
                pf_net20=float(net[net>0].sum()/-net[net<0].sum()) if np.any(net<0) else None,
                n_ex_top3=len(trim),net20_roe_ex_top3=float(10*trim.mean()) if len(trim) else None,
                ambiguous_rate=float(ties.mean()))


def run(detail,out,full=None):
    data,groups,report=collect(detail,full)
    now=report["snapshotMs"]
    peers,prices,receipts,events=to_arrays(data,groups,now)
    del data,groups
    # For gate attribution, freeze the parent non-overlap schedule FIRST.
    # Separate strategy rows still use their own earliest eligible schedule.
    partition = []
    gates = {}
    for name,child in (("R08_MULTI_CORE","C5_R08_FRESH_LIQUID_EMA_GATE"),
                       ("C2_SWEEP_RECLAIM","C2_SWEEP_FLOW")):
        for d in ("LONG","SHORT"):
            kids=[x[0] for k,x in events.items() if k[2:]==(child,d) and k[0] in ("recorded_gate","challenger_ohlcv")]
            if len(kids)==1 and not (name=="R08_MULTI_CORE" and report["counts"].get("C5_missing_inputs")):
                gates[name,d]=kids[0]
    width=prices.shape[1]
    matches={}
    score=[]
    # Test every represented exit from the archive profile on common samples.
    for h in hist.H:
        print("OFFICE shared paths",h,"minutes",flush=True)
        values,ties,names=shared_outcomes(prices,receipts,peers.start,h,now)
        valid=np.isfinite(values[0,0])
        for (source,version,rule,original),(idx,ts) in sorted(events.items()):
            for delay in hist.DELAYS:
                keep=retained(idx,valid,width,h,delay)
                if not len(keep):continue
                k=idx[keep]+delay
                anchors=k%width+peers.start
                syms=k//width
                ids=None
                if delay==0:
                    ids=np.array([matched_ids(peers,i,t,width,matches) for i,t in zip(k,ts[keep])],np.int64)
                gate = gates.get((rule,original)) if source in ("technical","challenger_ohlcv") and delay==0 else None
                accepted = None if gate is None else np.isin(k,gate)
                for j,direction in enumerate(("LONG","SHORT")):
                    ori="ORIGINAL" if original==direction else "INVERSE"
                    for label,_,_ in hist.policy_defs(h,delay):
                        p=names.index(label)
                        v=values[j,p,k]
                        row=dict(source=source,version=version,formula=rule,original_direction=original,
                                 orientation=ori,direction=direction,delay=delay,horizon=h,policy=label,
                                 **metrics(v,syms,ties[j,p,k]),matched_n=0,matched_blocks=0,
                                 excess_pct=None,block_mean_excess=None,block_ci_low=None,block_ci_high=None,
                                 p_value=None,q_office=None)
                        if ids is not None and (hist.matched_policy(label) or label in ("TP3_SL1.5","TP2.5_SL1.5")):
                            peer=values[j,p,ids].mean(1)
                            peer[ids[:,0]<0]=np.nan
                            row.update(compare(v,peer,anchors,h))
                        if accepted is not None and label in ("TP3_SL1.5","TP2.2_SL1.5","HOLD"):
                            for subset,mask in (("kept",accepted),("dropped",~accepted)):
                                if mask.any():
                                    part={k:row[k] for k in ("formula","original_direction","orientation","direction","horizon","policy")}
                                    part.update(subset=subset,parent_n=len(k),**metrics(v[mask],syms[mask],ties[j,p,k][mask]))
                                    part.update(compare(v[mask],peer[mask],anchors[mask],h))
                                    partition.append(part)
                        score.append(row)
        del values,ties
    tests=[(i,r["p_value"] if r["p_value"] is not None else 1.) for i,r in enumerate(score)
           if r["delay"]==0 and (hist.matched_policy(r["policy"]) or r["policy"] in ("TP3_SL1.5","TP2.5_SL1.5"))]
    planned=len(events)*2*sum(5 if h<30 else 7 for h in hist.H)
    for i,q in by(tests,planned).items():
        score[i]["q_office"]=q
    report.update(observedConfigurations=len(score),plannedMatchedComparisons=planned,
                  sourceVersions=sorted({s+"@"+v for s,v,_,_ in events}),
                  scope="Single rolling session. Research only, no independent validation. BOOK tags use next open proxy.")
    if not score:raise ValueError("No complete paths")
    with (out/"office-scorecard.csv").open("x",newline="",encoding="utf8") as f:
        w=csv.DictWriter(f,fieldnames=list(score[0]))
        w.writeheader()
        w.writerows(score)
    if partition:
        with (out/"gate-attribution.csv").open("x",newline="",encoding="utf8") as f:
            w=csv.DictWriter(f,fieldnames=list(partition[0]))
            w.writeheader()
            w.writerows(partition)
    report["fullIndexSha256"]=checksum(full) if full else None
    report["decisionMinuteFirst"]=int(min(ts.min() for _,ts in events.values())//M)
    report["decisionMinuteLast"]=int(max(ts.max() for _,ts in events.values())//M)
    (out/"office.json").write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf8")
    peers.match.cache_clear()
    return report,score


def r8_check(detail, full=None):
    """Keep the existing frozen panel separate. Only inspect a bounded export copy."""
    from contextlib import closing
    import sqlite3
    folder = detail.parent / "R8"
    path = folder / "r8-panel.json"
    if not path.is_file():
        return dict(status="NO_PANEL")
    panel = json.loads(path.read_text(encoding="utf8"))
    snap, _, _ = archive_info(detail)
    if panel.get("schema") != "r8-panel-v1" or panel.get("snapshotMs") != snap:
        raise ValueError("R8 panel and DETAIL do not agree")
    rows = panel["rows"]
    report = dict(status="SEPARATE_FROZEN_RESEARCH", counts=panel["counts"],
                  matched=panel["matched"], panelSHA256=checksum(path),
                  lifecycleSeries=len(panel.get("lifecycleReconstruction",[])),
                  exitAvailable=(folder/"r8-exit.json").is_file() and (folder/"r8-exit.json").stat().st_size>0,
                  swing="UNVERIFIED")
    if report["exitAvailable"]:
        exits = json.loads((folder/"r8-exit.json").read_text(encoding="utf8"))
        if exits.get("version") != "R8 v1.0-frozen":
            raise ValueError("Unexpected exit contract")
        check = [r for r in exits["rows"] if r["cohort"]=="NONOVERLAP_TOP3_SYMBOL_NET020_EXCLUDED"
                 and r["lane"]=="PATH" and r["observed"]>=100 and r["horizon"]<=120]
        report.update(exitScope=exits["scope"],exitRows=len(exits["rows"]),
                      exitPath100Trim3To120=len(check),exitPositive020=sum(r["net"]["0.2"]>0 for r in check))
    copy = folder / "research_r8.sqlite"
    if full and not report["matched"] and copy.is_file():
        # Never point to the scanner database. Require the local, immutable export.
        if copy.is_symlink() or copy.resolve().parent != folder.resolve() or Path(str(copy)+"-wal").exists() and Path(str(copy)+"-wal").stat().st_size:
            raise ValueError("R8 export copy must be closed and checkpointed")
        from research import r8_panel
        turnover = defaultdict(list)
        for r in full_technical(full,snap):
            try:
                v,t = float(r["turnover24h"]),int(r["recordedMs"])
                if math.isfinite(v) and v>0 and 0<t-int(r["closeMs"])<=5*M and t<=snap:
                    turnover[r["symbol"]].append((t,v))
            except (KeyError,ValueError,TypeError):
                continue
        for seq in turnover.values():
            seq.sort()
        print("R8 recheck with same-cutoff FULL turnover",flush=True)
        with zipfile.ZipFile(detail) as z:
            data = [load_series(z,tf,n*M) for tf,n in (("1m",1),("5m",5),("15m",15))]
        with closing(sqlite3.connect(copy.resolve().as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            extra = r8_panel.attribution(data,db,snap,turnover)
        if len(rows)!=len(extra) or any(any(a.get(k)!=b.get(k) for k in ("trigger","horizon","status","gross")) for a,b in zip(rows,extra)):
            raise ValueError("Frozen observations changed")
        report.update(fullMatched=sum(r.get("grossMatchedExcess") is not None for r in extra),
                      fullWithPeers=sum(bool(r.get("selected")) for r in extra),
                      boundedCopySHA256=checksum(copy))
        rows = extra
    report["alphaPresent"]=sum(r.get("grossBetaAlpha") is not None for r in rows)
    # The frozen panel can have a different sample than the exit report.
    # Match 8h spacing on the trigger clock, before checking outcome availability.
    groups = defaultdict(list)
    for r in rows:
        if r.get("horizon"):
            groups[r["family"],r["direction"],r["lane"],r["horizon"]].append(r)
    report["panelByRule"]=[]
    for (rule,direction,lane,h),items in sorted(groups.items()):
        until={}
        selected=[]
        for r in sorted(items,key=lambda z:z["minute"]):
            if r["minute"]<until.get(r["symbol"],-1):
                continue
            until[r["symbol"]]=r["minute"]+480*M
            if r["status"]=="OBSERVED":
                selected.append(r)
        def avg(field):
            seq=[v[field] for v in selected if v.get(field) is not None]
            return len(seq),sum(seq)/len(seq) if seq else None
        n,gross=avg("gross")
        pairs,excess=avg("grossMatchedExcess")
        beta,alpha=avg("grossBetaAlpha")
        report["panelByRule"].append(dict(formula=rule,direction=direction,lane=lane,horizon=h,
            n=n,gross_pct=gross,matched_n=pairs,excess_pct=excess,beta_n=beta,alpha_pct=alpha))
    report["panelScope"]="8h spacing on minute cutoff per symbol within family, direction and lane. BOOK is a PATH proxy. No pool with exit or OFFICE."

    return report
