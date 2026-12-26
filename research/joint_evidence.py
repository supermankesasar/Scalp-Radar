"""One offline decision pass over historical and recorded data. No scanner imports or orders."""
from __future__ import annotations
import argparse
import csv
import json
import math
import multiprocessing
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

from research import historical_replay as hist
from research import office_evidence as office

KEY = ("formula","original_direction","orientation","direction","delay","horizon","policy")
FOLDS = ("DISCOVERY","HOLDOUT_EARLIER","OVERLAP_DIAGNOSTIC")
NET = "net_roe10x_020"
TRIM = "net20_roe_ex_top3"


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def key(r):
    return tuple(str(r[k]) for k in KEY)


def num(r,name):
    if not r or r.get(name) in ("",None):
        return -math.inf
    a=float(r[name])
    if not math.isfinite(a):
        raise ValueError("Non-finite result: "+name)
    return a


def screen(r, q):
    return (num(r,"n")>=100 and num(r,"n_ex_top3")>=100 and num(r,NET)>0
            and num(r,TRIM)>0 and num(r,"pf_net20")>1 and num(r,"matched_n")>=100
            and num(r,"matched_blocks")>=4 and num(r,"block_ci_low")>0
            and num(r,"excess_pct")>0 and 0<=num(r,q)<=.05)


def validate_history(folder):
    """A missing day stays missing. An incomplete or inconsistent score is an error."""
    summary=read(folder/"summary.json")
    cov=read(folder/"coverage.json")
    if (summary.get("status")!="COMPLETE_RESEARCH_ONLY" or summary.get("dataset")!=cov
            or summary.get("data_origin")!="BINANCE_ARCHIVE_MODELED_RECEIPT"):
        raise ValueError("Historical replay metadata mismatch")
    roster=cov["coverageBySymbol"]
    with (folder/"progress.jsonl").open(encoding="utf-8-sig") as f:
        log=[json.loads(line) for line in f if line.strip()]
    if (len(log)!=cov["symbols"] or len(roster)!=len(log)
        or {r["symbol"] for r in log}!=set(roster)
        or any(int(r["completed"])!=j for j,r in enumerate(log,1))):
        raise ValueError("Historical symbol roster is incomplete")
    days={date.fromisoformat(d):n for d,n in cov["rowsByDate"].items() if n}
    start,end=map(date.fromisoformat,(cov["start"],cov["end"]))
    split=[0,(date(2026,12,13)-start).days*1440,(date(2026,12,18)-start).days*1440,
           ((end-start).days+1)*1440]
    if (not days or sum(days.values())!=cov["candles"] or sum(roster.values())!=cov["candles"]
        or any(not start<=d<=end or not 0<n<=1440*len(log) for d,n in days.items())
        or cov["folds"]!=[[f,split[i],split[i+1]] for i,f in enumerate(FOLDS)]):
        raise ValueError("Check daily coverage and historical folds")
    table=defaultdict(dict)
    p=folder/"scorecard.csv"
    planned=len(hist.RULES)*4*sum(3 if h<30 else 5 for h in hist.H)
    if summary["planned_matched_tests"]!=planned:
        raise ValueError("Incompatible multiple-testing plan")
    tests=[]
    with p.open(encoding="utf-8-sig",newline="") as f:
        for r in csv.DictReader(f):
            k=key(r)
            fold=r["fold"]
            delay,h=int(r["delay"]),int(r["horizon"])
            valid_policy={p[0] for p in hist.policy_defs(h,delay)}
            if (fold not in FOLDS or fold in table[k] or k[0] not in hist.RULES or
                    delay not in hist.DELAYS or h not in hist.H or k[-1] not in valid_policy
                    or k[1] not in ("LONG","SHORT") or k[3] not in ("LONG","SHORT")
                    or k[2]!=("ORIGINAL" if k[1]==k[3] else "INVERSE")
                    or not 0<=int(r["matched_n"])<=int(r["n"]) or not 0<=int(r["n_ex_top3"])<=int(r["n"])):
                raise ValueError("Invalid or duplicate configuration "+repr(k))
            for cost in (10,20,30):
                if not math.isclose(num(r,f"net_roe10x_{cost:03}"),10*(num(r,"gross_pct")-cost/100),abs_tol=1e-8):
                    raise ValueError("Fee arithmetic mismatch")
            if fold==FOLDS[1] and delay==0 and hist.matched_policy(k[-1]):
                if r["p_value"] and not 0<=num(r,"p_value")<=1:
                    raise ValueError("Invalid p value")
                tests.append((k,float(r["p_value"] or 1)))
            elif r["q_global"]:
                raise ValueError("Unexpected adjusted test")
            table[k][fold]=r
    if not table or sum(map(len,table.values()))!=summary["evaluated_rows"]:
        raise ValueError("Truncated historical replay")
    for k,q in hist.by(tests,planned).items():
        if not math.isclose(q,num(table[k][FOLDS[1]],"q_global"),abs_tol=1e-10):
            raise ValueError("Adjusted test mismatch")
    gooddays=sum(n==len(log)*1440 for n in days.values())
    report=dict(origin=summary["data_origin"],scoreSHA256=office.checksum(p),rows=summary["evaluated_rows"],
                symbols=len(log),candles=cov["candles"],daysWithData=len(days),fullDays=gooddays,
                fullCalendarBlocks=6*gooddays,actualFirstUTC=str(min(days)),actualLastUTC=str(max(days)),
                missing=cov["missingSymbolDays"],invalid=len(cov["invalidArchives"]),
                matchedPlan=planned,matchedCells=len(tests),
                rosterCompleteOnObservedDays=(not cov["invalidArchives"] and gooddays==len(days)),
                limitations=summary.get("limitations",[]))
    return report,table


def verdict(k,folds,o,clean):
    d,h,_=(folds.get(f) for f in FOLDS)
    if "REJECTED" in k[0] or k[-1]=="TP1.5_SL1.5":
        return "DIAGNOSTIC"
    if not d or not h or min(num(x,"n") for x in (d,h))<100:
        return "PARKIR_SAMPLE"
    if num(h,NET)<=0:
        return "STOP_COST"
    if num(d,NET)<=0 or any(num(x,TRIM)<=0 for x in (d,h)):
        return "PARKIR_STABILITY"
    if clean and screen(h,"q_global") and screen(o,"q_office"):
        return "REVIEW_ONLY"
    return "PARKIR_CONTROL"


def joint(out,history,table,info,rows,r8):
    # Multiple ledgers can describe the same decision. Never sum their samples.
    lookup={}
    compares={"challenger_ohlcv":"gemini-proxy-v1","diagnostic":"gemini-proxy-v1",
              "home_c7":"home-candle-v1","home_c7_filter":"gemini-proxy-v1"}
    for r in rows:
        if r["formula"] in hist.RULES and compares.get(r["source"])==r["version"]:
            k=key(r)
            if k in lookup:
                raise ValueError("Ambiguous OFFICE match")
            lookup[k]=r
    end=(hist.day_min(date.fromisoformat(history["actualLastUTC"]))+1440)
    later=info["decisionMinuteFirst"]>=end
    clean=info["sessionVerified"] and later and history["rosterCompleteOnObservedDays"]
    counts=Counter()
    actions=Counter()
    families=defaultdict(Counter)
    with (out/"decisions.csv").open("x",encoding="utf8",newline="") as f:
        w=csv.writer(f)
        columns=("n",NET,TRIM,"pf_net20","matched_n","matched_blocks","excess_pct","block_ci_low","block_ci_high")
        w.writerow([*KEY,"decision","holdout_q","office_q"]+
                   [p+"_"+v for p in (*FOLDS,"OFFICE") for v in columns])
        for k,folds in sorted(table.items()):
            d,h,a=(folds.get(fold,{}) for fold in FOLDS)
            o=lookup.get(k,{})
            decision=verdict(k,folds,o,clean)
            actions[decision]+=1
            def allpos(rs,v):
                return all(num(x,v)>0 for x in rs)
            flags=dict(holdout=bool(h),holdoutGross=num(h,"gross_pct")>0,
                       holdout10=num(h,"net_roe10x_010")>0,holdout20=num(h,NET)>0,
                       holdout30=num(h,"net_roe10x_030")>0,
                       holdout20AndTrim=allpos([h],NET) and allpos([h],TRIM),
                       holdoutAdjusted=0<=num(h,"q_global")<=.05,
                       both20=allpos([d,h],NET),both20AndTrim=allpos([d,h],NET) and allpos([d,h],TRIM),
                       commonHistory=all((d,h,a)),commonOffice=all((d,h,a,o)),
                       three20=allpos([d,h,a],NET),four20=allpos([d,h,a,o],NET),
                       four20AndOfficeTrim=allpos([d,h,a,o],NET) and num(o,TRIM)>0,
                       four20AndAllTrim=allpos([d,h,a,o],NET) and allpos([d,h,a,o],TRIM))
            counts.update(flags)
            families[k[0]].update(flags)
            w.writerow([*k,decision,h.get("q_global"),o.get("q_office")]+[r.get(v) for r in (d,h,a,o) for v in columns])
    counts["officeOnly"]=len(rows)-len(lookup.keys() & table.keys())
    # All ledger-only decisions are kept, including failures. Never synthesize archive equivalents.
    with (out/"office-decisions.csv").open("x",encoding="utf8",newline="") as f:
        w=csv.writer(f)
        w.writerow(["source","version",*KEY,"officeDecision","alsoHistorical","n",NET,TRIM,
                    "pf_net20","matched_n","matched_blocks","excess_pct","q_office"])
        for r in rows:
            status=("DIAGNOSTIC" if "REJECTED" in r["formula"] or r["policy"]=="TP1.5_SL1.5"
                    else "PARKIR_SAMPLE" if r["n"]<100 else "STOP_COST" if r[NET]<=0
                    else "PARKIR_STABILITY" if num(r,TRIM)<=0 else "PARKIR_CONTROL"
                    if not screen(r,"q_office") else "PARKIR_REPLICATION")
            w.writerow([r["source"],r["version"],*key(r),status,key(r) in table and lookup.get(key(r)) is r,
                        r["n"],r[NET],r[TRIM],r["pf_net20"],r["matched_n"],r["matched_blocks"],
                        r["excess_pct"],r["q_office"]])
    info.update(officeAfterArchive=later,positive20=sum(r[NET]>0 for r in rows),
                correctedCells=sum(r["q_office"] is not None for r in rows),
                passCount=sum(screen(r,"q_office") for r in rows))
    result=dict(status="RESEARCH_ONLY",promotions=0,history=history,office=info,r8=r8,
                configurations=dict(counts),byFormula={k:dict(v) for k,v in families.items()},
                disposition=dict(actions),
                note="Same-key comparison, never pooled. No automatic GO. OFFICE-only rows remain exploratory. "
                     "Fees in price percentage points. No funding, liquidation or book-fill simulation.")
    (out/"decision.json").write_text(json.dumps(result,indent=2,allow_nan=False),encoding="utf8")
    with zipfile.ZipFile(out/"JOINT.zip","x",compression=zipfile.ZIP_DEFLATED,compresslevel=4) as z:
        for p in sorted(out.iterdir()):
            if p.suffix in (".json",".csv"):
                z.write(p,p.name)
    print("COMPLETE",out/"JOINT.zip",dict(actions),flush=True)
    return result


def choose_full(trial,snap):
    for index in sorted((trial/"exports").glob("FULL-*/INDEX.json"),reverse=True):
        if index.parent.name.startswith("FULL-"):
            try:
                office.full_files(index,snap)
            except (ValueError,OSError):
                continue
            return index
    return None


def run(trial,rebuild=False,workers=4,days=14,full=None,recheck=False,detail=None):
    trial=trial.resolve(strict=True)
    if trial.name.lower()!="trial":
        raise ValueError("Use the OFFICE trial folder")
    marker=trial/"site.json"
    if marker.exists() and read(marker).get("site")!="OFFICE":
        raise ValueError("Refusing non-OFFICE node")
    root=trial/"backfill"
    if root.resolve()!=root or (trial/"joint").resolve()!=trial/"joint":
        raise ValueError("Output path redirects outside the trial folder")
    detail=detail or office.latest(trial)
    if (not detail.resolve().is_relative_to(trial) or not detail.parent.resolve().is_relative_to(trial)
            or not (detail.parent/"R8").resolve().is_relative_to(trial)):
        raise ValueError("Use an OFFICE archive inside trial")
    snap=office.archive_info(detail)[0]
    full=full or choose_full(trial,snap)
    if full:
        if not full.resolve().is_relative_to(trial):
            raise ValueError("Use an index in the trial folder")
        office.full_files(full,snap)
    old=sorted(root.glob("replay-*/summary.json"))
    out=trial/"joint"/datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    out.mkdir(parents=True)
    print("OFFICE",detail.name,"technical",full or "DETAIL only",flush=True)
    # Heavy CSV decoding and frozen attribution should not contend for the Python GIL.
    with ProcessPoolExecutor(max_workers=2,mp_context=multiprocessing.get_context("spawn")) as pool:
        replay=pool.submit(hist.run,root,workers,days) if rebuild or not old else None
        if not replay:
            history,table=validate_history(old[-1].parent)
        frozen=pool.submit(office.r8_check,detail,full if recheck else None)
        info,rows=office.run(detail,out,full)
        if replay:
            history,table=validate_history(replay.result())
        r8=frozen.result()
    return joint(out,history,table,info,rows,r8)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial",type=Path,required=True)
    parser.add_argument("--full-index",type=Path)
    parser.add_argument("--detail",type=Path)
    parser.add_argument("--rebuild",action="store_true",help="Recompute from local kline cache")
    parser.add_argument("--workers",type=int,default=4)
    parser.add_argument("--days",type=int,choices=(14,30),default=14,help="For rebuild only")
    parser.add_argument("--recheck-r8",action="store_true",help="Repeat frozen attribution if zero matches and a bounded export copy is present")
    a=parser.parse_args()
    run(a.trial,a.rebuild,a.workers,a.days,a.full_index,a.recheck_r8,a.detail)
