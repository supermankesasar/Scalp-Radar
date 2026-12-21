"""Offline follow-up audit; no production access. Returns are percent points, GROSS_NO_FEE."""
from __future__ import annotations
import argparse,csv,json,math
from pathlib import Path
from collections import defaultdict
import numpy as np
from research.audit_trial_release import read_grid
from research.matched_trial_audit import FAMILIES,PARTITIONS,by
# Fixed geometry-only reps. Omitted near-neighbours are NOT declared significant.
REP_H=(15,30,120)
REP_EXIT=("TP3_SL1","TP3_SL1.5","TP8_SL1","TP8_SL1.5","TP15_SL1","TP15_SL1.5","TRAIL3_0.5","ATR1M_2.5_1.5_MIN3")
DIRS=("LONG","SHORT")
ORIS=("ORIGINAL","INVERSE")
RULES=tuple(FAMILIES)
KEY=("rule","original","orientation","direction","delay","horizon","exit")
def med(a):return float(np.median(a)) if len(a) else None
def dist(a):
    return dict(n=len(a),positive=sum(x>0 for x in a),p10=float(np.percentile(a,10)) if len(a) else None,median=med(a),p90=float(np.percentile(a,90)) if len(a) else None)
def frac(n,d):return n/d if d else None
def eligible(r):return int(r["raw_trim_n"])>=30
def paired(r):return int(r["matched_n"])>=30 and int(r["blocks"])>=4
def collect(rows):
    good=[r for r in rows if eligible(r)]
    m=[r for r in good if int(r["matched_n"])>=30]
    tested=[r for r in m if paired(r)]
    n=sum(int(r["raw_trim_n"]) for r in good);a=sum(int(r["ambiguous_n"]) for r in good)
    clean=[r for r in good if int(r["clean_n"])>=30]
    return dict(planned=len(rows),eligible=len(good),gross=dist([float(r["raw_trim_gross"]) for r in good]),
      median_nonoverlap=med([int(r["raw_nonoverlap_n"]) for r in good]),median_trim_n=med([int(r["raw_trim_n"]) for r in good]),
      ambiguous_n=a,retained_config_observations=n,ambiguous_rate=frac(a,n),
      clean_eligible=len(clean),median_clean_gross_same_config=med([float(r["clean_gross"]) for r in clean]),median_original_gross_same_config=med([float(r["raw_trim_gross"]) for r in clean]),
      median_clean_minus_original=med([float(r["clean_gross"])-float(r["raw_trim_gross"]) for r in clean]),
      matched_n30=len(m),median_matched_n=med([int(r["matched_n"]) for r in m]),matched_excess=dist([float(r["excess"]) for r in m]),
      matched_testable=len(tested),testable_excess=dist([float(r["excess"]) for r in tested]))
def run(grids,matched):
    periods={name:read_grid(Path(path)) for name,path in grids.items()}
    out={"return_basis":"GROSS_NO_FEE","selection":"30 after same-symbol full-horizon nonoverlap and three best contributors removed","intersection":{}}
    for names in (("19","21"),("18","19","21")):
        commons=set.intersection(*(set(periods[n]) for n in names));N=len(commons)
        marginal={n:sum(periods[n][k][0]>0 for k in commons)/N for n in names}
        whole={n:sum(x[0]>0 for x in periods[n].values())/len(periods[n]) for n in names}
        together=sum(all(periods[n][k][0]>0 for n in names) for k in commons)
        transitions={}
        for i,x in enumerate(names):
            for y in names[i+1:]:
                a=np.array([periods[x][k][0]>0 for k in commons]);b=np.array([periods[y][k][0]>0 for k in commons])
                transitions[x+"_"+y]=dict(pp=int((a&b).sum()),pn=int((a&~b).sum()),np=int((~a&b).sum()),nn=int((~a&~b).sum()),phi=float(np.corrcoef(a,b)[0,1]))
        out["intersection"]["_".join(names)]=dict(n=N,positive_all=together,observed=together/N,marginals_common=marginal,independence_common=math.prod(marginal.values()),marginals_whole=whole,independence_whole=math.prod(whole.values()),minimum_n_each={n:min(periods[n][k][1] for k in commons) for n in names},transitions=transitions)
    out["periods"]={}
    for period,path in matched.items():
        with Path(path).open() as f:rows=list(csv.DictReader(f))
        table={tuple(r[k] for k in KEY):r for r in rows}
        result={"sides":[],"ambiguity":[],"filter_contrasts":[],"matched_BY":[],"orientation_duels":[]}
        for rule in RULES:
            for ori in ORIS:
                for direction in ("ALL",)+DIRS:
                    selected=[r for r in rows if r["rule"]==rule and r["orientation"]==ori and (direction=="ALL" or r["direction"]==direction)]
                    result["sides"].append(dict(rule=rule,orientation=ori,direction=direction,**collect(selected)))
                    for h in (5,15,30,60,120):
                        for scope in ("ALL_POLICIES","BARRIERS"):
                            ss=[r for r in selected if int(r["horizon"])==h and (scope=="ALL_POLICIES" or r["exit"].startswith(("TP","ATR")))]
                            result["ambiguity"].append(dict(rule=rule,orientation=ori,direction=direction,horizon=h,scope=scope,**collect(ss)))
                rr=[r for r in rows if r["rule"]==rule and r["orientation"]==ori]
            aa=[r for r in rows if r["rule"]==rule and r["orientation"]=="ORIGINAL" and eligible(r)]
            dif=[]
            for r in aa:
                k=(rule,r["original"],"INVERSE","SHORT" if r["direction"]=="LONG" else "LONG",r["delay"],r["horizon"],r["exit"])
                q=table.get(k)
                if q and eligible(q):dif.append(float(r["raw_trim_gross"])-float(q["raw_trim_gross"]))
            result["orientation_duels"].append(dict(rule=rule,n=len(dif),original_better=sum(x>0 for x in dif),inverse_better=sum(x<0 for x in dif),median_difference=med(dif)))
        for reject,(base,kept) in PARTITIONS.items():
            for ori in ORIS:
                for direction in ("ALL",)+DIRS:
                    triples=[]
                    for k,r in table.items():
                        if r["rule"]!=base or r["orientation"]!=ori or (direction!="ALL" and r["direction"]!=direction) or not eligible(r):continue
                        a=table.get((kept,)+k[1:]);b=table.get((reject,)+k[1:])
                        if a and b and eligible(a) and eligible(b):triples.append([float(x["raw_trim_gross"]) for x in (r,a,b)])
                    arr=np.asarray(triples).reshape((-1,3));d=arr[:,1]-arr[:,2]
                    result["filter_contrasts"].append(dict(base=base,kept=kept,orientation=ori,direction=direction,n=len(arr),median_baseline=med(arr[:,0]),median_kept=med(arr[:,1]),median_rejected=med(arr[:,2]),kept_better=int((d>0).sum()),median_kept_minus_rejected=med(d)))
        # Fixed single representative per predeclared geometry cluster; include
        # missing representatives as p=1. No selection by observed gross/p.
        buckets=defaultdict(list);alltests=[];lookup={}
        for rule,fam in FAMILIES.items():
            for ori in ORIS:
                for direction in DIRS:
                    original=direction if ori=="ORIGINAL" else ("SHORT" if direction=="LONG" else "LONG")
                    for h in REP_H:
                        for ex in REP_EXIT:
                            k=(rule,original,ori,direction,"0",str(h),ex)
                            r=table.get(k);p=float(r["p_one_sided"]) if r and paired(r) else 1.
                            pair=(k,p);buckets[fam,ori,direction].append(pair);alltests.append(pair);lookup[k]=r
        globalq=by(alltests,len(alltests))
        for (fam,ori,direction),tests in buckets.items():
            q=by(tests,len(tests));rs=[lookup[k] for k,p in tests if lookup[k] and paired(lookup[k])]
            result["matched_BY"].append(dict(family=fam,orientation=ori,direction=direction,planned=len(tests),testable=len(rs),excess=dist([float(r["excess"]) for r in rs]),median_matched_n=med([int(r["matched_n"]) for r in rs]),min_p=min(p for k,p in tests),min_q=min(q.values()),family_pass=sum(q[k]<=.05 for k,p in tests),global_pass=sum(globalq[k]<=.05 for k,p in tests)))
        result["global_BY"]=dict(planned=len(alltests),min_q=min(globalq.values()),passes=sum(v<=.05 for v in globalq.values()))
        out["periods"][period]=result
    return out
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--grid",action="append",required=True);p.add_argument("--matched",action="append",required=True);p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    obj=run(dict(x.split("=",1) for x in a.grid),dict(x.split("=",1) for x in a.matched))
    a.output.write_text(json.dumps(obj,indent=2),encoding="utf8")
