"""Frozen path/exit evaluation primitives. Percent values are percentage points.

R8 paths are versioned and independent of move_path.path5. Incomplete or
ambiguous observations are never treated as zero or successful fills.
"""
import argparse
import json
import math
import sqlite3
from pathlib import Path
from dataclasses import dataclass
from statistics import mean
from contextlib import closing

HORIZONS = (15, 30, 60, 120, 240, 480)
TARGETS = (3, 5, 8, 10, 15, 20)
ATR_TARGETS = (1.5, 3, 5, 8)
COSTS = (.10, .20, .35)
MINUTE = 60000
FIRST_LEGACY = "legacy_first_v1"
FIRST_R8 = "r8_ladder_atr_v1"
BEHAVIOR_LEGACY = "legacy_behavior_v1"
BEHAVIOR_R8 = "r8_behavior_v1"


@dataclass(frozen=True)
class Bar:
    open_ts: int
    o: float
    h: float
    l: float
    c: float

    def valid(self):
        return all(math.isfinite(x) and x>0 for x in (self.o,self.h,self.l,self.c)) and self.l <= min(self.o,self.c) <= max(self.o,self.c) <= self.h


def ceil_minute(ts):
    return ((ts + MINUTE - 1) // MINUTE) * MINUTE


def full_bars(bars, entry_ts, end_ts, step=MINUTE):
    start = ((entry_ts + step - 1) // step) * step
    seq = [b for b in bars if b.open_ts >= start and b.open_ts+step <= end_ts]
    if not seq or [b.open_ts for b in seq] != list(range(start, end_ts-step+1,step)) or not all(b.valid() for b in seq):
        return None
    return seq


def signed(value, price, direction):
    if direction not in ("LONG","SHORT") or price <= 0:
        raise ValueError("invalid entry")
    return (1 if direction == "LONG" else -1) * 100 * (value-price)/price


def extremes(bar, entry, side):
    a, b = signed(bar.h,entry,side), signed(bar.l,entry,side)
    return max(a,b), min(a,b)


def touch_ladder(path, price, direction, targets, barrier, step=MINUTE):
    if not path or barrier <= 0:
        raise ValueError("invalid path or barrier")
    out = {}
    for target in targets:
        first = None
        touched = False
        ambiguous = False
        favorable_ts = None
        for b in path:
            hi,lo = extremes(b,price,direction)
            tp,sl = hi>=target,lo<=-barrier
            if tp and favorable_ts is None:
                favorable_ts=b.open_ts
            touched |= tp
            # Track only collisions while the first-passage decision is open.
            if first is None and (tp or sl):
                ambiguous = tp and sl
                first = "ADVERSE_FIRST" if sl else "TARGET_FIRST"
        out[str(target)] = dict(touched=touched, first=first or "NEITHER",
                                ambiguous_same_bar=ambiguous, target_ts=favorable_ts)
    return out


def behavior_r8(mfe, end, closes, atr_pct):
    if atr_pct is None or atr_pct <= 0:
        return None
    if mfe >= atr_pct and max(closes,default=0) < .5*atr_pct:
        return "WICK_ONLY"
    if mfe > 0 and end >= .65*mfe:
        return "HELD"
    if mfe > 0 and 0 < end < .65*mfe:
        return "FADED"
    if mfe >= atr_pct and end <= 0:
        return "BRIEF"
    return "NO_STATE"


def path_stats(path, price, side, atr):
    hi_lo=[extremes(b,price,side) for b in path]
    mfe=max(0.,*(x[0] for x in hi_lo))
    mae=min(0.,*(x[1] for x in hi_lo))
    closes=[signed(b.c,price,side) for b in path]
    a=100*atr/price if atr is not None and atr>0 else None
    fixed=touch_ladder(path,price,side,TARGETS,3.)
    ab=min(5.,max(1.,1.5*a)) if a else None
    scaled=touch_ladder(path,price,side,TARGETS,ab) if ab else None
    native_raw=touch_ladder(path,price,side,[a*x for x in ATR_TARGETS],ab) if ab else None
    native={str(k):native_raw[str(a*k)] for k in ATR_TARGETS} if native_raw else None
    return dict(gross=closes[-1],mfe=mfe,mae=mae,mfe_atr=mfe/a if a else None,
                mae_atr=mae/a if a else None,atr_pct=a, fixed_3pct=fixed,
                atr_scaled=scaled,atr_targets=native,atr_barrier=ab,
                first_passage_schema_ver=FIRST_R8,
                fixed_comparator_schema_ver="r8_fixed_3pct_comparator_v1",
                outcome_behavior_ver=BEHAVIOR_R8,
                behavior=behavior_r8(mfe,closes[-1],closes,a))


def quote_path(bars, entry_ts, end_ts, price, side, atr, samples=()):
    """Strict skip of partial OHLC. Samples are timestamped exit-side quotes.

    Partial candle extremes are audit-only; never label fills from them.
    """
    seq=full_bars(bars,entry_ts,end_ts)
    if seq is None:
        return {"status":"INCOMPLETE"}
    stats=path_stats(seq,price,side,atr)
    start=ceil_minute(entry_ts)
    partial=[b for b in bars if b.open_ts < entry_ts < b.open_ts+MINUTE]
    if start==entry_ts:
        state="NO_PARTIAL_BAR"
    else:
        valid=[(t,p) for t,p in samples if entry_ts<t<start and math.isfinite(p) and p>0]
        state="QUOTE_SAMPLES_ONLY" if valid else "PARTIAL_BAR_UNRESOLVED"
        # Keep partial samples separate from full OHLC, not executable MFE.
        stats["partial_sample_returns"]=[signed(p,price,side) for t,p in sorted(valid)]
    stats["partial_min_ambiguous_count"]=int(any(
        extremes(b,price,side)[0]>=min(TARGETS) or extremes(b,price,side)[1]<=-3
        or (stats["atr_barrier"] is not None and extremes(b,price,side)[1]<=-stats["atr_barrier"])
        for b in partial if b.valid()))
    stats.update(status="OBSERVED_FULL_BARS",partial_status=state,first_full_open=start,full_bar_count=len(seq),last_full_close=seq[-1].open_ts+MINUTE-1)
    return stats


def time_stop(h):
    if h not in HORIZONS:
        raise ValueError("unknown horizon")
    return max(1,math.floor(.30*h+.5))


def exit_policy(path, price, side, atr, policy, horizon, exhaustion=(), step=MINUTE):
    """E0--E4, conservative gap stops and close-derived next-open updates.

    EXHAUSTION timestamps must be actual recorded decision times; no ex-post
    outcome label is accepted. E3 unavailable when coverage not supplied.
    """
    if policy=="E0_HOLD":
        return signed(path[-1].c,price,side)
    if policy not in ("E1_FIXED_TPSL","E2_PARTIAL_TRAIL","E3_EXH_PROTECT","E4_TIME_STOP"):
        raise ValueError("unknown policy")
    if not atr or atr<=0 or policy=="E3_EXH_PROTECT" and exhaustion is None:
        return None
    a=100*atr/price
    stop=-1.5*a
    best=0.
    rem=1.
    realized=0.
    peak=0.
    pending=False
    partial=policy!="E1_FIXED_TPSL"
    for i,b in enumerate(path):
        o=signed(b.o,price,side)
        if pending:
            return realized+rem*o
        hi,lo=extremes(b,price,side)
        # Known open adverse gap, then conservative same-bar SL before TP.
        if lo<=stop:
            return realized+rem*min(o,stop)
        if not partial and hi>=2.5*a:
            return 2.5*a
        if partial and rem==1. and hi>=2*a:
            realized+=a
            rem=.5
            # Do not use same candle low against a newly activated trail.
            stop=max(stop,.22)
        close=signed(b.c,price,side)
        best=max(best,close);peak=max(peak,hi)
        if rem<1:
            stop=max(stop,best-2.5*a)
        if policy=="E3_EXH_PROTECT" and close>=a and any(b.open_ts<=t<b.open_ts+step for t in exhaustion):
            pending=True
        if policy=="E4_TIME_STOP" and i+1==time_stop(horizon) and peak<.75*a:
            pending=True
    return realized+rem*signed(path[-1].c,price,side)


def classify(net, excess, n_ep, n_clusters, top3, *, discovery=True):
    """Never issue VALIDATED solely from an in-session statistic."""
    if net is None or excess is None:
        return {"profitability":None if net is None else ("NET_POS" if net>0 else "NET_NEG"),
                "relative_edge":None if excess is None else ("EXCESS_POS" if excess>0 else "EXCESS_FLAT_OR_NEG"),
                "validation":"SAMPLE_ONLY"}
    candidate=discovery and n_ep>=100 and n_clusters>=30 and top3 is not None and top3>0
    return {"profitability":"NET_POS" if net>0 else "NET_NEG",
            "relative_edge":"EXCESS_POS" if excess>0 else "EXCESS_FLAT_OR_NEG",
            "validation":"CANDIDATE" if candidate else "SAMPLE_ONLY"}


def shrunk_beta(coin_returns, market_returns, horizon):
    """Inputs are aligned prior-minute returns ending strictly before t0."""
    w=max(120,3*horizon)
    if len(coin_returns)!=w or len(market_returns)!=w or not all(math.isfinite(v) for v in (*coin_returns,*market_returns)):
        return None
    x,y=market_returns,coin_returns
    mx,my=mean(x),mean(y)
    cov=mean((a-mx)*(b-my) for a,b in zip(x,y))
    var=mean((a-mx)**2 for a in x)
    return min(2.5,max(.2,.7*cov/(var+1e-10)+.3))


def read_bars(db,symbol,start,end):
    rows=[]
    for ts,payload in db.execute("SELECT source_ts,payload FROM market_observations WHERE kind='kline_1m' AND symbol=? AND source_ts BETWEEN ? AND ? ORDER BY source_ts",(symbol,start,end)):
        try:
            r=json.loads(payload)
            if int(r[6])!=ts or int(r[0])+MINUTE-1!=ts:
                continue
            rows.append(Bar(int(r[0]),*(float(x) for x in r[1:5])))
        except (ValueError,TypeError,IndexError):
            continue
    return rows


def summarize(items,rule,side,h,lane,cohort):
    valid=[x for x in items if x.get("gross") is not None]
    def avg(key):
        vals=[x[key] for x in valid if x.get(key) is not None]
        return mean(vals) if vals else None
    gross=avg("gross")
    n=len(valid)
    ladder={}
    for field,targets in (("fixed_3pct",TARGETS),("atr_scaled",TARGETS),("atr_targets",ATR_TARGETS)):
        out={}
        for t in targets:
            k=str(t)
            values=[x[field][k] for x in valid if x.get(field)]
            denom=len(values)
            out[k]=dict(eligible=denom,touched=sum(v["touched"] for v in values),
                        first_before_adverse=sum(v["first"]=="TARGET_FIRST" for v in values),
                        ambiguous_same_bar_pct=100*sum(v["ambiguous_same_bar"] for v in values)/denom if denom else None,
                        partial_min_ambiguous_count=sum(x.get("partial_min_ambiguous_count",0) for x in valid))
        if field!="atr_targets":
            out["conditional"]={f"{hi}|{lo}":out[str(hi)]["first_before_adverse"]/out[str(lo)]["first_before_adverse"]
                    if out[str(lo)]["first_before_adverse"] else None for lo,hi in ((3,8),(8,15),(15,20))}
        ladder[field]=out
    policies={}
    for policy in ("E0_HOLD","E1_FIXED_TPSL","E2_PARTIAL_TRAIL","E3_EXH_PROTECT","E4_TIME_STOP"):
        rows=[(x,x["policies"][policy]) for x in valid if x.get("policies",{}).get(policy) is not None]
        v=[y for x,y in rows]
        den=sum(x["mfe"] for x,y in rows)
        capture=[y/x["mfe"] for x,y in rows if x["mfe"]>=.5]
        policies[policy]=dict(observed=len(v),gross=mean(v) if v else None,
            net={str(c):mean(v)-c if v else None for c in COSTS},
            giveback=mean(x["mfe"]-y for x,y in rows) if rows else None,
            capture_ratio_mfe_ge_0_5=mean(capture) if capture else None,
            capture_ratio_sum=sum(v)/den if den>0 else None)
    return dict(rule=rule,direction=side,horizon=h,lane=lane,cohort=cohort,
                planned=len(items),observed=n,gross=gross,
                net={str(c):gross-c if gross is not None else None for c in COSTS},
                mfe=avg("mfe"),mae=avg("mae"),mfe_atr=avg("mfe_atr"),mae_atr=avg("mae_atr"),
                entry_to_aligned_drift=avg("entry_to_aligned_drift"),ladder=ladder,policies=policies,
                classification=classify(None if gross is None else gross-.20,None,0,0,None))


def probe_entry(probe,t0,side):
    """Only timestamp-valid probe statuses may contribute a BOOK path.
    R7_T0 remains diagnostic; its exchange source time was not captured.
    """
    delay,due,stamp,source=(probe["delay_s"],probe["due_ts"],
                            probe["sample_ts"],probe["source_ts"])
    bid,ask=probe["bid"],probe["ask"]
    valid=(delay in (0,15,30,60) and due==t0+delay*1000
           and stamp is not None and due<=stamp<=due+5000
           and all(isinstance(x,(int,float)) and math.isfinite(x) for x in (bid,ask))
           and 0<bid<=ask and
           ((delay==0 and stamp==t0 and probe["status"]=="R7_T0") or
            (delay>0 and probe["status"]=="OK" and source is not None
             and 0<=stamp-source<=5000)))
    return (stamp,ask if side=="LONG" else bid) if valid else (None,None)


def contribution_exclusions(items,k):
    """Rank full symbol contribution within one non-overlapping cohort."""
    totals={}
    for item in items:
        if item.get("gross") is not None:
            symbol=item["symbol"]
            totals[symbol]=totals.get(symbol,0.)+item["gross"]-.20
    ranked=sorted(totals,key=lambda symbol:(-totals[symbol],symbol))
    return set(ranked[:k])


def evaluate(production,research):
    """R8 diagnostic replay. Actual entry and aligned latency are separate."""
    from collections import defaultdict
    with closing(sqlite3.connect(Path(production).resolve().as_uri()+"?mode=ro",uri=True)) as prod, closing(sqlite3.connect(Path(research).resolve().as_uri()+"?mode=ro",uri=True)) as r8:
        r8.row_factory=sqlite3.Row
        groups=defaultdict(list)
        for r in r8.execute("SELECT * FROM r8_raw_triggers ORDER BY ts_ms"):
            side=r["direction"]
            t0=r["ts_ms"]
            atr=r["atr15m"]
            entries=[]
            if r["lane"]=="PATH":
                entries.append(("PATH",(t0//MINUTE+1)*MINUTE,None))
            else:
                for probe in r8.execute("SELECT * FROM r8_quote_probes WHERE trigger_id=? ORDER BY delay_s",(r["trigger_id"],)):
                    stamp,price=probe_entry(probe,t0,side)
                    entries.append((f'BOOK_{probe["delay_s"]}s',stamp,price))
            start=t0//MINUTE*MINUTE
            aligned=ceil_minute(t0+60000)
            bars=read_bars(prod,r["symbol"],start,aligned+(max(HORIZONS)+1)*MINUTE-1)
            samples=[(x[0],x[1] if side=="LONG" else x[2]) for x in r8.execute(
                "SELECT sample_ts,bid,ask FROM r8_quote_samples WHERE trigger_id=? ORDER BY sample_ts",(r["trigger_id"],))]
            for lane,entry,price in entries:
                for h in HORIZONS:
                    key=(r["family"],side,h,lane)
                    item=dict(symbol=r["symbol"],ts=t0,gross=None)
                    if entry is None or (lane!="PATH" and price is None):
                        groups[key].append(item)
                        if lane!="PATH":groups[(r["family"],side,h,lane+"_ALIGNED")].append(dict(item))
                        continue
                    clean_start=ceil_minute(entry)
                    path=full_bars(bars,entry,entry+h*MINUTE)
                    if path is None:
                        groups[key].append(item)
                        if lane!="PATH":groups[(r["family"],side,h,lane+"_ALIGNED")].append(dict(item))
                        continue
                    if lane=="PATH":
                        price=path[0].o
                        stats=path_stats(path,price,side,atr)
                    else:
                        stats=quote_path(bars,entry,entry+h*MINUTE,price,side,atr,samples)
                    item.update(stats)
                    # A partial entry interval is unresolved for stop/TP order.
                    item["policies"]={p:exit_policy(path,price,side,atr,p,h,exhaustion=None)
                                     if lane=="PATH" or entry==clean_start or p=="E0_HOLD" else None
                                     for p in ("E0_HOLD","E1_FIXED_TPSL","E2_PARTIAL_TRAIL","E3_EXH_PROTECT","E4_TIME_STOP")}
                    groups[key].append(item)
                    if lane!="PATH":
                        ap=full_bars(bars,aligned,aligned+h*MINUTE)
                        aitem=dict(symbol=r["symbol"],ts=t0,gross=None)
                        if ap is not None and entry<=aligned:
                            # Clean, identical observation window. Entry-to-aligned
                            # drift is kept separate; stops before aligned start unknown.
                            aitem.update(path_stats(ap,ap[0].o,side,atr))
                            aitem["entry_to_aligned_drift"]=signed(ap[0].o,price,side)
                        groups[(r["family"],side,h,lane+"_ALIGNED")].append(aitem)
        report=[]
        for (rule,side,h,lane),items in sorted(groups.items()):
            report.append(summarize(items,rule,side,h,lane,"RAW"))
            chosen=[];until={}
            for x in items:
                if x["ts"]>=until.get(x["symbol"],-1):
                    chosen.append(x);until[x["symbol"]]=x["ts"]+max(HORIZONS)*MINUTE
            report.append(summarize(chosen,rule,side,h,lane,"NONOVERLAP_8H"))
            for k in (1,3):
                excluded=contribution_exclusions(chosen,k)
                block=summarize([x for x in chosen if x["symbol"] not in excluded],rule,side,h,lane,f"NONOVERLAP_TOP{k}_SYMBOL_NET020_EXCLUDED")
                block["excludedSymbols"]=sorted(excluded)
                report.append(block)
        return {"version":"R8 v1.0-frozen","scope":"PARTIAL_PATH_DIAGNOSTIC",
                "first_passage_schema_ver":FIRST_R8,"outcome_behavior_ver":BEHAVIOR_R8,
                "rows":report,
                "unavailable":["matched control","market alpha","lifecycle transitions","E3 transition coverage","independent validation"],
                "notes":["BOOK outcomes full clean minutes only, not verified execution fills","R7 capture currently CRYPTO only","funding not available for this diagnostic"]}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--production",required=True)
    p.add_argument("--research",required=True)
    p.add_argument("--output",required=True)
    a=p.parse_args()
    output=Path(a.output).resolve()
    if output.exists() or output in (Path(a.production).resolve(),Path(a.research).resolve()):
        p.error("refuse overwrite; choose new report path")
    output.write_text(json.dumps(evaluate(a.production,a.research),indent=2,allow_nan=False),encoding="utf-8")


if __name__=="__main__":
    main()
