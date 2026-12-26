"""Read a DETAIL ZIP with R8 capture. All returns in percentage points."""
import argparse
import bisect
import hashlib
import json
import math
import sqlite3
import sys
import tempfile
import zipfile
from collections import Counter, defaultdict
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from statistics import median, mean

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from research.shadow_replay import load_series, atr, flow, er, effort, wick, rvol, direction_regime, M
from r8_shadow import RULES, DIRECTIONS, manifest, unpack_coverage, COVERAGE_VERSION
from eval_r8 import HORIZONS, shrunk_beta, Bar, exit_policy, signed

def peers(panel,symbol,eligible):
    """Select before consulting any outcome. Quintile, tertile, prior sign."""
    if symbol not in panel or len(panel)<15:return []
    # Compute cutpoints once per matching call.
    cuts=[]
    for i,n in ((0,5),(1,3)):
        a=sorted(v[i] for v in panel.values())
        cuts.append([a[len(a)*j//n] for j in range(1,n)])
    def bucket(v):
        return (bisect.bisect_right(cuts[0],v[0]),bisect.bisect_right(cuts[1],v[1]),v[2])
    wanted=bucket(panel[symbol])
    return sorted(s for s in eligible if s!=symbol and s in panel and bucket(panel[s])==wanted)

def coverage(db,minute):
    row=db.execute("""SELECT c.manifest_hash,c.tuple_count,c.blob_zlib,m.schema_version,
        m.symbols_json,m.directions_json,m.families_json FROM r8_coverage_compact c
        JOIN r8_coverage_manifests m USING(manifest_hash) WHERE minute_ts=?""",(minute,)).fetchone()
    if row is None:return None
    digest,n,blob,version,sj,dj,fj=row
    symbols=json.loads(sj)
    if version!=COVERAGE_VERSION or manifest(symbols)!=(digest,sj,dj,fj) or n!=len(symbols)*2*len(RULES):
        raise ValueError("coverage manifest mismatch")
    codes=unpack_coverage(blob,n)
    return symbols,{(s,d,f):codes[i] for i,(s,d,f) in enumerate(
        (s,d,f) for s in symbols for d in DIRECTIONS for f in RULES)}

def attribution(data,db,asof,turnover=None):
    one,five,fifteen=data
    @lru_cache(maxsize=4)
    def universe(t):
        return coverage(db,t)
    @lru_cache(maxsize=3)
    def features(t):
        syms,_=universe(t)
        result={}
        for s in syms:
            if s not in one or s not in five or s not in fifteen:continue
            a=one[s].past(t,31,skip=1)
            b=fifteen[s].past(t,15,skip=1)
            q=five[s].past(t,288,skip=1)
            volume=sum(x.q for x in q) if q else None
            if volume is None and turnover:
                series=turnover.get(s,[])
                i=bisect.bisect_left(series,(t,))-1
                if i>=0 and 0<t-series[i][0]<=5*M:volume=series[i][1]
            if not a or not b or not volume:continue
            risk=atr(b)
            if risk and risk>0:
                result[s]=(100*risk/b[-1].c,volume,
                           int(a[-1].c>a[0].c)-int(a[-1].c<a[0].c))
        return result
    @lru_cache(maxsize=2000)
    def market_minute(t):
        # Coverage at each historical minute avoids back-casting today's universe.
        row=db.execute('SELECT symbols_json FROM r8_coverage_compact JOIN r8_coverage_manifests USING(manifest_hash) WHERE minute_ts=?',(t,)).fetchone()
        if not row:return None
        symbols=json.loads(row[0])
        values=[]
        for s in symbols:
            if s not in one:continue
            seq=one[s].past(t,2,skip=1)
            if seq:values.append(seq[1].c/seq[0].c-1)
        return median(values) if len(values)>=max(5,.6*len(symbols)) else None
    def beta(s,t,h):
        w=max(120,3*h)
        p=one[s].past(t,w+1,skip=1)
        if not p:return None
        y=[b.c/a.c-1 for a,b in zip(p,p[1:])]
        x=[market_minute(b.close+M+1) for b in p[1:]]
        if None in x:return None
        return shrunk_beta(y,x,h)
    @lru_cache(maxsize=16)
    def outcomes(t,h):
        syms,_=universe(t)
        out={}
        for s in syms:
            path=one[s].path(t+M,h) if s in one else None
            if path and all(b.receipt<=asof for b in path):
                out[s]=100*(path[-1].c/path[0].o-1)
        return out
    result=[]
    for r in db.execute("SELECT * FROM r8_raw_triggers ORDER BY cutoff,ts_ms,trigger_id"):
        t=r["cutoff"]+1
        s,d,f=r["symbol"],r["direction"],r["family"]
        cov=universe(t)
        lane=r["lane"]
        k=0 if lane=="PATH" else 1
        base=dict(trigger=r["trigger_id"],symbol=s,direction=d,family=f,lane=lane,minute=t,
                  regime=direction_regime(one.get("BTCUSDT"),t),validation="SAMPLE_ONLY")
        if not cov or not t<=r["ts_ms"]<t+M or lane not in ("PATH","BOOK") or cov[1].get((s,d,f),(2,2))[k]!=1:
            result.append(dict(base,status="COVERAGE_UNVERIFIED"));continue
        eligible=[p for p in cov[0] if cov[1][p,d,f][k]==0]
        selected=peers(features(t),s,eligible)
        sign=1 if d=="LONG" else -1
        for h in HORIZONS:
            row=dict(base,horizon=h,eligible=len(eligible),selected=len(selected),
                     benchmark="PATH" if not k else "RECONSTRUCTED_PATH_FOR_BOOK",
                     entry=t+M)
            result.append(row)
            if t+(h+1)*M>asof:
                row["status"]="PENDING";continue
            ret=outcomes(t,h)
            if s not in ret:
                row["status"]="MISSING_PATH";continue
            gross=sign*ret[s]
            values=[ret[p] for p in selected if p in ret]
            excess=gross-sign*median(values) if len(values)>=5 and len(values)==len(selected) else None
            b=beta(s,t,h)
            market=median(ret.values()) if len(ret)>=max(5,.6*len(cov[0])) else None
            row.update(status="OBSERVED",gross=gross,matchedN=len(values),
                       grossMatchedExcess=excess,beta=b,
                       grossBetaAlpha=gross-sign*b*market if b is not None and market is not None else None,
                       net={str(c):gross-c for c in (.1,.2,.35)})
    return result

def read_capture(z,folder):
    index=json.loads(z.read("detail/manifest.json"))
    info=index.get("researchR8",{})
    if info.get("status") not in ("ok","partial"):raise ValueError("R8 capture unavailable")
    member=z.getinfo("detail/research_r8.sqlite")
    if member.file_size>128*1024*1024:raise ValueError("capture exceeds export bound")
    raw=z.read(member)
    if hashlib.sha256(raw).hexdigest()!=info["sha256"]:raise ValueError("invalid capture checksum")
    p=Path(folder)/"capture.sqlite"
    p.write_bytes(raw)
    return p,index["snapshotMs"]

def file_hash(p):
    digest=hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):digest.update(chunk)
    return digest.hexdigest()

def run(z,*,local_snapshot=None):
    with tempfile.TemporaryDirectory() as folder:
        if local_snapshot is None:
            p,now=read_capture(z,folder)
        else:
            # Only a caller-supplied local derived file, never a path from ZIP.
            meta=json.loads(z.read('detail/manifest.json'))
            p=Path(local_snapshot).resolve()
            if file_hash(p)!=meta['researchR8']['sha256']:raise ValueError('local snapshot digest mismatch')
            now=meta['snapshotMs']
        data=[load_series(z,tf,n*M) for tf,n in (("1m",1),("5m",5),("15m",15))]
        with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True)) as db:
            db.row_factory=sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")
            turnover=defaultdict(list)
            if "detail/technical.csv" in z.namelist():
                from research.shadow_replay import records
                for row in records(z,"technical"):
                    try:
                        v=float(row["turnover24h"])
                        t=int(row["recordedMs"])
                        if math.isfinite(v) and v>0 and 0<t-int(row["closeMs"])<=5*M:
                            turnover[row["symbol"]].append((t,v))
                    except (TypeError,ValueError,KeyError):continue
                for seq in turnover.values():seq.sort()
            rows=attribution(data,db,now,turnover)
            from research.r8_lifecycle import reconstruct
            episodes=reconstruct(data,db,now)
            return dict(lifecycleReconstruction=episodes,schema="r8-panel-v1",snapshotMs=now,rows=rows,
                        counts=dict(Counter(r["status"] for r in rows)),
                        matched=sum(r.get("grossMatchedExcess") is not None for r in rows),
                        notes=["BOOK comparisons use PATH proxies, never quote fills.",
                               "Conservative one-bar lag for features. 24h turnover from closed 5m bars or a prior fresh technical snapshot.",
                               "Missing warmup, coverage, outcomes or beta remain null. No promotion."])

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("zip");p.add_argument("--output",required=True)
    a=p.parse_args()
    with zipfile.ZipFile(a.zip) as z:report=run(z)
    with open(a.output,"x",encoding="utf8") as f:json.dump(report,f,allow_nan=False)
