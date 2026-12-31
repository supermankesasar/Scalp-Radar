"""Offline paired research. Run from repository root with python -m research.entry_audit."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import json
import os
from pathlib import Path
import sqlite3
from statistics import median, mean
import time

from candle_recovery import valid_kline
from scan_math import indicator_value, price_zones, research_frame
from scanner import episodes as ep, experimental as exp
from scanner.screening_history import evaluation_revision, sr_levels, viable, MINUTE
from stream_engine import TF

GRID = 30*MINUTE


def capture(root, destination):
    """Release the SQLite read lock after each short range. No feed or DB writes."""
    market, ledger = [sqlite3.connect((root/(name+".sqlite3")).resolve().as_uri()+"?mode=ro",uri=True,timeout=.3)
                      for name in ("market","signals")]
    ledger.row_factory = sqlite3.Row
    now = int(time.time()*1000)
    end = (now-31*MINUTE)//GRID*GRID
    start = end-7*GRID
    symbols = defaultdict(list)
    try:
        for t in range(start,end+1,GRID):
            for rev, in ledger.execute("SELECT id FROM screening_formulas").fetchall():
                rows = ledger.execute("""SELECT * FROM screening_results WHERE revision=? AND timeframe='AVG'
                    AND observed_at BETWEEN ? AND ? AND candle_time=? AND entry_at=? AND due_at=?""",
                    (rev,t,t+MINUTE-1,t-1,t+MINUTE,t+16*MINUTE)).fetchall()
                for r in rows:
                    symbols[r["symbol"]].append(dict(r))
        with gzip.open(destination,"xt",compresslevel=1) as out:
            for s, records in sorted(symbols.items()):
                windows = {}
                for tf in exp.FRAMES:
                    windows[tf] = market.execute("""SELECT received_at,payload FROM market_observations
                     WHERE kind=? AND symbol=? AND source_ts BETWEEN ? AND ? AND source_ts<received_at
                     AND received_at<=? ORDER BY source_ts""",
                     ("kline_"+tf,s,start-99*TF[tf]-1,end+(61*MINUTE if tf=="1m" else 0),now)).fetchall()
                out.write(ep.encode([s,records,windows])+"\n")
    finally:
        market.close()
        ledger.close()


def reconstruct(path, counts, universe=None):
    config = json.loads(exp.CONFIG.read_text(encoding="utf8"))
    config.update(active="scalp-01",experimental="scalp-02",evaluation={"targetPct":3.0,"stopPct":1.5,"horizons":{"1m":1,"5m":5,"15m":15,"AVG":15}})
    formulas = [exp.load_formula(selection=k,data=config) for k in ("active","experimental")]
    versions = {evaluation_revision(f):f for f in formulas}
    with gzip.open(path,"rt") as stream:
        for line in stream:
            symbol, records, raw = json.loads(line)
            windows = {k:[(t,json.loads(b)) for t,b in v] for k,v in raw.items()}
            minute = {int(b[0]):(t,b) for t,b in windows["1m"] if valid_kline(b,MINUTE)}
            groups = defaultdict(dict)
            for r in records:
                if r["revision"] in versions:
                    groups[r["candle_time"],r["observed_at"],r["entry_at"],r["due_at"]][r["revision"]] = r
            for (cut, decision, entry, due), saved in groups.items():
                c = counts[cut+1]
                for revision in saved:
                    c[revision[:8]] += 1
                if len(saved) != 2:
                    c["unmatched"] += 1
                    continue
                c["matched"] += 1
                if universe is not None and symbol not in universe:
                    c["excluded"] += 1
                    continue
                bars = {tf:[b for t,b in rows if t<=decision and b[6]<=cut] for tf,rows in windows.items()}
                prepared = exp.prepare_frames(bars,decision)
                if not prepared:
                    c["gap_features"] += 1
                    continue
                cache = {tf:{} for tf in exp.FRAMES}
                rows = [exp.score_prepared(symbol,prepared,decision,f,cache) for f in formulas]
                if any("final" not in r or round(r["final"],5) != saved[rev]["score"]
                       for r,rev in zip(rows,versions)):
                    c["mismatch"] += 1
                    continue
                c["parity"] += 1
                future = {k:bar for k,(t,bar) in minute.items() if entry<=k<entry+60*MINUTE}
                if any(entry+i*MINUTE not in future for i in range(30)):
                    c["gap_outcome"] += 1
                    continue
                known = max(minute[entry+i*MINUTE][0] for i in range(30))
                reference = prepared["1m"][-1]["close"]
                atr = indicator_value(prepared["5m"],"ATR",[14],cache["5m"])
                if any(r["direction"]=="NEUTRAL" for r in rows):
                    c["neutral"] += 1
                    continue
                c["usable"] += 1
                # Offline control deliberately evaluates all matched windows, once per symbol.
                zones = dict(reference=reference,atr=atr,**price_zones(prepared,reference,atr))
                m5 = prepared["5m"]
                def flow(end):
                    bars = m5[end-3:end]
                    q = sum(b["quoteVolume"] for b in bars)
                    return 2*sum(b["takerBuyQuote"] for b in bars)/q-1 if q else None
                obv = indicator_value(m5,"OBV",[3],cache["5m"])
                before = indicator_value(m5[:-1],"OBV",[3],{})
                diagnostics = dict(impulse=abs(m5[-1]["close"]-m5[-2]["close"])/atr,
                                   obv=obv,prevObv=before,taker=flow(len(m5)),prevTaker=flow(len(m5)-1))
                for row,rev in zip(rows,versions):
                    scores = {k:f["score"] for k,f in row["mtfScore"]["frames"].items()}
                    shadow = {tf:research_frame(bars,versions[rev]["slots"],cache[tf])
                              for tf,bars in prepared.items()}
                    if None in shadow.values():
                        c["invalid_shadow"] += 1
                        continue
                    for variant, frames in (("",scores),("-v2",shadow)):
                        avg = mean(frames.values())
                        side = "UP" if avg > 50 else "DOWN" if avg < 50 else "NEUTRAL"
                        if side == "NEUTRAL":
                            c["neutral_shadow"] += 1
                            continue
                        aligned = all((v-50)*(avg-50)>0 for v in frames.values())
                        trial = dict(row,direction=side,final=avg,status="ALIGNED" if aligned else "MIXED")
                        result = ep.path_result(future,entry,side,3,1.5,30)
                        legacy = result["checkpoints"]["15"]["state"]
                        if legacy == "PENDING":
                            legacy = "TIMEOUT"
                        if not variant and (legacy != saved[rev]["state"] or result["entry"] != saved[rev]["entry_price"]):
                            c["legacy_disagreement"] += 1
                        x = ep.inputs(trial,atr/reference*100,None)
                        yield dict(x,**result["checkpoints"]["30"], formula=row["mtfScore"]["version"]+variant,
                                   decision=decision,symbol=symbol,entry=entry,known=known,bars=future,
                                   old=legacy,scores=frames,avg=avg,zones=zones,**diagnostics)


def performance(rows, profiles, start, finish):
    for r in rows:
        if not start <= r["cutoff"]+1 <= finish:
            continue
        g = ep.select(r,profiles.get(r["formula"]),r["decision"],replay=True)
        eligible = not g["reasons"]
        large = r["mfe"] >= 3-1e-9 or r["mae"] <= -3+1e-9
        detected = eligible and r["mfe"] >= 3-1e-9
        plan = ep.dynamic(g,r,r["zones"])
        def outcome(tp,sl):
            return ep.path_result(r["bars"],r["entry"],r["side"],tp,sl,30)["state"]
        tp, sl = sr_levels(r["zones"],r["side"])
        entry = float(r["bars"][r["entry"]][1])
        sr = "NO_SETUP"
        if tp is not None:
            sr = (outcome(abs(tp/entry-1)*100,abs(sl/entry-1)*100)
                  if viable(entry,r["side"],tp,sl,r["zones"]["atr"]) else "ENTRY_GAP")
        dyn = "WAIT" if plan["reasons"] else outcome(plan["target"],plan["stop"])
        yield dict(r, sr=sr, dynamic=dyn, veto=",".join(plan["reasons"]), risk90=g.get("risk90"),
                   wick90=g.get("wick90"), blocks=g.get("blocks"), history=g.get("n"),
                   target=plan["target"],stop=plan["stop"],obstacle=plan.get("obstacle"), gate=",".join(g["reasons"]) or "ELIGIBLE", eligible=eligible, large=large,
                   detected=detected, forecast=g.get("estimate"))


def summary(rows):
    count = Counter(r["state"] for r in rows)
    eligible = [r for r in rows if r["eligible"]]
    hits = [r["hitMinute"] for r in rows if r["state"]=="TARGET"]
    return dict(n=len(rows),**{k:count[k] for k in ("TARGET","STOP","TIMEOUT","AMBIGUOUS")},
                targetMinute=median(hits) if hits else None, large=sum(r["large"] for r in rows),
                detected=sum(r["detected"] for r in rows),eligible=len(eligible),
                ret=round(mean(r["closePct"] for r in rows),5),mfe=round(mean(r["mfe"] for r in rows),5),
                mae=round(mean(r["mae"] for r in rows),5))


def grouped_report(results, profiles, destination):
    """One row per slice. Reuse identical entries and native paths; slices overlap."""
    groups = defaultdict(list)
    for r in results:
        f = r["formula"]
        band = "lower_ATR" if r["atr"] < profiles[f]["thresholds"]["atr"] else "higher_ATR"
        labels = ["all",str(r["cutoff"]+1), "side_"+r["side"],"regime_"+r["regime"],band,
                  "impulse_ge_1" if r["impulse"]>=1 else "impulse_lt_1"]
        if r["eligible"]:
            labels += ["eligible", "dynamic_"+(r["veto"] or "accepted")]
        else:
            labels += ["rejected"]+["reason_"+reason for reason in r["gate"].split(",")]
        for label in labels:
            groups[f,"AVG",label].append(r)
        for tf,value in r["scores"].items():
            if value == 50:
                continue
            side = "UP" if value > 50 else "DOWN"
            out = ep.path_result(r["bars"],r["entry"],side,3,1.5,30)["checkpoints"]["30"]
            trial = dict(r,**out,avg=value,side=side)
            for label in ("all",band,"side_"+side):
                groups[f,tf,label].append(trial)
        if r["sr"] in ("TARGET","STOP","AMBIGUOUS","TIMEOUT"):
            groups[f,"AVG","sr_subset"].append(r)
        if r["dynamic"] != "WAIT" and r["sr"] in ("TARGET","STOP","AMBIGUOUS","TIMEOUT"):
            groups[f,"AVG","all_three"].append(r)
    with destination.open("w",encoding="utf8",newline="") as stream:
        writer = None
        for (f,tf,label), rows in sorted(groups.items()):
            scores = sorted(r["avg"] for r in rows)
            stats = summary(rows)
            if tf != "AVG":
                for k in ("detected","eligible"):
                    stats[k] = None
            metrics = dict(formula=f,tf=tf,subset=label,**stats,
                           p10=round(scores[len(rows)//10],3),p50=round(median(scores),3),
                           p90=round(scores[9*len(rows)//10],3),
                           recovered=sum(r["recoveryMinute"] is not None for r in rows))
            for policy in ("old","sr","dynamic"):
                counts = Counter(r[policy] for r in rows)
                for state in ("TARGET","STOP","TIMEOUT","AMBIGUOUS","WAIT","NO_SETUP","ENTRY_GAP"):
                    metrics[policy+"_"+state] = counts[state] if tf=="AVG" else None
            if writer is None:
                writer = csv.DictWriter(stream,list(metrics),lineterminator="\n")
                writer.writeheader()
            writer.writerow(metrics)


def audit(path, output, universe=None, reference=None):
    counts = defaultdict(Counter)
    rows = list(reconstruct(path,counts,universe))
    if not rows:
        raise ValueError("No complete paired samples")
    end = max(counts)
    start = end-2*GRID
    print("coverage",dict(sorted(counts.items())))
    if any(c["legacy_disagreement"] or c["mismatch"] for c in counts.values()):
        raise ValueError("Legacy outcomes or score mismatch, inspect coverage before comparing")
    training = defaultdict(list)
    for r in rows:
        if r["known"] < start and r["cutoff"] < start-GRID-1:
            training[r["formula"]].append(r)
    profiles = reference or {f:ep.fit(v,start-1) for f,v in training.items()}
    output.with_suffix(".json").write_text(ep.encode(profiles),encoding="utf8")
    results = list(performance(rows,profiles,start,end))
    if not results:
        raise ValueError("No matched holdout observations")
    grouped_report(results,profiles,output.with_suffix(".groups.csv"))
    with output.with_suffix(".csv").open("w",newline="",encoding="utf8") as file:
        writer = csv.DictWriter(file,[k for k in results[0] if k not in ("bars","scores","zones")]+list(exp.FRAMES))
        writer.writeheader()
        for r in results:
            writer.writerow({**{k:v for k,v in r.items() if k in writer.fieldnames},**r["scores"]})
    for f,profile in profiles.items():
        group = [r for r in results if r["formula"]==f]
        if not group:
            continue
        print(f,profile["n"],profile["thresholds"])
        print("15",Counter(r["old"] for r in group),"30",summary(group))
        print("gate",Counter(k for r in group for k in r["gate"].split(",")),
              Counter(r["state"] for r in group if r["eligible"]))
        print("sr",Counter(r["sr"] for r in group),"dynamic",Counter(r["dynamic"] for r in group))
    return results,counts,profiles


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("sample",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--capture",type=Path,help="read-only compact database directory")
    parser.add_argument("--reference",type=Path)
    parser.add_argument("--metadata",type=Path)
    args = parser.parse_args()
    os.environ["SCANNER_COMPACT"] = "1"
    if args.capture:
        capture(args.capture,args.sample)
    allowed = None
    if args.metadata:
        from market_archive import signal_symbols
        allowed = signal_symbols(json.loads(args.metadata.read_text(encoding="utf8")), include_gold=False)
    audit(args.sample,args.output,allowed,json.loads(args.reference.read_text()) if args.reference else None)
