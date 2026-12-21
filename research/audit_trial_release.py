"""Reproducible read-only audit of existing trial reports and DETAIL archives.
Outputs are new trial artifacts only. No access to production database or network.
"""
from __future__ import annotations
import argparse,csv,json,math,zipfile
from collections import Counter,defaultdict
from pathlib import Path
import numpy as np
from research import office_batch as ob
from research.shadow_replay import load_series,M
from research import lab_grid as lg

KEY=("experiment_track","source","version","rule","original","direction","orientation","delay","horizon","exit")
BASE_RULES=("C1_COMPRESSION_BREAK_PROXY","C2_SWEEP_RECLAIM","C2_SWEEP_FLOW","C3_PERP_FLOW_PROXY_NOT_SPOT","C4_EXHAUSTION_PROXY","C5_R08_FRESH_LIQUID_EMA_GATE")
def read_grid(path):
    rows={}
    with path.open(encoding="utf8",newline="") as f:
        for r in csv.DictReader(f):
            if int(r["n"])<30 or not r.get("gross"):continue
            k=tuple(r[x] for x in KEY)
            if k in rows:raise ValueError("duplicate grid key")
            rows[k]=(float(r["gross"]),int(r["n"]),int(r["nonoverlap_n"]))
    return rows

def desc(vals):
    if not vals:return dict(configurations=0,positive=0,positive_ratio=None,median_gross=None,sum_retained_n=0,sum_nonoverlap_n=0,median_nonoverlap_n=None,min_nonoverlap_n=None,max_nonoverlap_n=None,median_retained_n=None)
    a=np.array(vals)
    return dict(configurations=len(a),positive=int((a[:,0]>0).sum()),positive_ratio=float((a[:,0]>0).mean()),
                median_gross=float(np.median(a[:,0])),sum_retained_n=int(a[:,1].sum()),sum_nonoverlap_n=int(a[:,2].sum()), median_nonoverlap_n=float(np.median(a[:,2])),min_nonoverlap_n=int(a[:,2].min()),max_nonoverlap_n=int(a[:,2].max()),median_retained_n=float(np.median(a[:,1])))
def denominator(paths):
    periods={name:read_grid(Path(path)) for name,path in paths.items()}
    out={}
    for name,d in periods.items():
        out[name]={}
        for rule in BASE_RULES:
            groups={k:v for k,v in d.items() if k[3]==rule}
            ori=[v for k,v in groups.items() if k[6]=="ORIGINAL"]
            inv=[v for k,v in groups.items() if k[6]=="INVERSE"]
            def pairkey(k):return k[:5]+k[7:] # hold original signal side and exit fixed
            a={pairkey(k):v for k,v in groups.items() if k[6]=="ORIGINAL"}
            b={pairkey(k):v for k,v in groups.items() if k[6]=="INVERSE"}
            keys=a.keys()&b.keys()
            out[name][rule]=dict(all=desc(list(groups.values())),original=desc(ori),inverse=desc(inv),
                matched_orientation_count=len(keys),original_better=sum(a[k][0]>b[k][0] for k in keys),inverse_better=sum(b[k][0]>a[k][0] for k in keys),
                median_original_minus_inverse=float(np.median([a[k][0]-b[k][0] for k in keys])) if keys else None)
    for names in (("19","21"),("18","19","21")):
        keys=set.intersection(*(set(periods[n]) for n in names))
        out["intersection_"+"_".join(names)]={"all":dict(denominator=len(keys),positive_all=sum(all(periods[n][k][0]>0 for n in names) for k in keys))}
        for rule in BASE_RULES:
            use=[k for k in keys if k[3]==rule]
            out["intersection_"+"_".join(names)][rule]=dict(denominator=len(use),positive_all=sum(all(periods[n][k][0]>0 for n in names) for k in use),
                positive_ratio=sum(all(periods[n][k][0]>0 for n in names) for k in use)/len(use) if use else None,per_period={n:desc([periods[n][k] for k in use]) for n in names})
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--grid",action="append",required=True,help="18=path (repeat 19,21)");p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    result=denominator(dict(x.split("=",1) for x in a.grid));a.output.write_text(json.dumps(result,indent=2),encoding="utf8")
