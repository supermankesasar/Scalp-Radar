"""ScalpRadar standalone multi-volume evidence export; standard library only.

Source databases opened mode=ro/query_only; no scanner stop, migrations or writes.
All rows in the requested filters exported; no budget sampling, no nested ZIP.
Time cutoffs bound stored observations, not a historical transactional snapshot.
"""
from __future__ import annotations
import argparse, base64, csv, datetime as dt, hashlib, io, json, math, os
from contextlib import closing
from pathlib import Path
import sqlite3, sys, zipfile, zlib

VERSION = "complete-evidence-v1"
LIMIT = 180_000_000
CHUNK = 8_000_000
WIB = dt.timezone(dt.timedelta(hours=7))
TECH = ("price pct5m pct15m pct60m pct24h turnover24h longScore shortScore "
        "potentialUp potentialDown atr5mPct trend1h trend4h rsi15m relVolume5m "
        "ema15mDistancePct vwapBias vwapDistanceATR oi15mPct volumePhase "
        "candleSource liveFilter promotionReasons contractType underlyingType "
        "oiAvailable trigger15mPct trigger60mPct researchCandidates").split()
FEATURES = "ema21_5 ema21_15 ema9_5 rsi5 macd5 vwap".split()
MULTI = "flow5 flow15 flow60 volumeZ tradeZ avgTradeSizeZ atrRatio rangeATR bodyATR".split()
MICRO = ("tradeQuote cvdQuote flow imbalance weightedObiQuote ofiQuote "
         "bidDepthQuote5 askDepthQuote5 spreadPct liqBuy liqSell vpin").split()
SPOT = ("spotMoneyFlow", "spotCvdZ", "spotPerpCvdZ")
BAR = "openMs open high low close volume closeMs quoteVolume trades takerBuyVolume takerBuyQuote takerIgnored".split()

def stamp(value):
    v = dt.datetime.fromisoformat(value)
    if v.tzinfo is None: v = v.replace(tzinfo=WIB)
    return int(v.timestamp() * 1000)

def qi(s): return '"' + s.replace('"', '""') + '"'
def js(v): return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
def text(v):
    if isinstance(v, (dict,list)): return js(v)
    if isinstance(v, bytes): return "base64:" + base64.b64encode(v).decode("ascii")
    return v

def payload(value):
    """Preserve undecodable values; never manufacture a zero."""
    if value is None: return "null", None, None
    if isinstance(value, bytes):
        for name, decoder in (("zlib_json", zlib.decompress), ("utf8_json", lambda x:x)):
            try:
                data=decoder(value).decode("utf8")
                return name, data, json.loads(data)
            except (ValueError, UnicodeError, zlib.error): pass
        return "base64", base64.b64encode(value).decode("ascii"), None
    try:
        return "json_text", value, json.loads(value)
    except (TypeError, ValueError): return "text", str(value), None

def as_dict(v): return v if isinstance(v,dict) else {}
def numeric(v):
    if isinstance(v,bool):return False
    if isinstance(v,(int,float)):return math.isfinite(v)
    if isinstance(v,dict):return any(numeric(x) for x in v.values())
    if isinstance(v,list):return any(numeric(x) for x in v)
    return False
def open_ro(path):
    if not path.is_file() or path.stat().st_size < 100:
        raise FileNotFoundError(f"SQLite source missing/incomplete: {path}")
    db=sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=15)
    db.execute("PRAGMA query_only=ON")
    return db

def tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
def columns(db,t): return [r[1] for r in db.execute("PRAGMA table_info("+qi(t)+")")]

class Packs:
    def __init__(self, folder, name, context, max_bytes=LIMIT, chunk_bytes=CHUNK):
        self.folder=folder;self.name=name;self.context=context;self.limit=max_bytes;self.chunk=min(chunk_bytes,max_bytes//4)
        self.z=None;self.part=0;self.members=[];self.archives=[];self.path=None
    def start(self):
        self.part+=1;self.path=self.folder/f"{self.name}-part{self.part:03d}.zip"
        self.z=zipfile.ZipFile(str(self.path)+".partial","w",zipfile.ZIP_DEFLATED,compresslevel=4,allowZip64=True)
        self.members=[]
    def seal(self):
        if self.z is None:return
        self.z.writestr("manifest.json",js(dict(self.context,category=self.name,part=self.part,members=self.members)))
        self.z.close();self.z=None
        tmp=Path(str(self.path)+".partial")
        if tmp.stat().st_size>=self.limit:raise RuntimeError(f"Unexpected oversized archive: {tmp}")
        tmp.rename(self.path)
        self.archives.append({"name":self.path.name,"bytes":self.path.stat().st_size,"members":self.members})
        print(f"  {self.path.name}: {self.path.stat().st_size/1e6:.2f} MB",flush=True)
    def member(self,name,data,rows,extra=None):
        # Worst-case bound (deflate can slightly expand; reserve central directory/manifest).
        if len(data)+262144>=self.limit:raise ValueError("individual chunk exceeds package capacity")
        if self.z is None:self.start()
        if self.z.fp.tell()+len(data)+262144>=self.limit or len(self.members)>=128:
            self.seal();self.start()
        self.z.writestr(name,data)
        self.members.append(dict(file=name,rows=rows,uncompressed_bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),**(extra or {})))
    def csv(self,name,header,rows):
        # Every CSV chunk has its own header; concatenate by member number after dropping repeated headers.
        buf=io.StringIO(newline="");w=csv.writer(buf,lineterminator="\n")
        w.writerow(header);n=total=part=0
        def flush():
            nonlocal n,part
            part+=1
            self.member(f"{name}-{part:05d}.csv",buf.getvalue().encode("utf8"),n)
            buf.seek(0);buf.truncate();w.writerow(header);n=0
        for row in rows:
            w.writerow([text(v) for v in row]);n+=1;total+=1
            if buf.tell()>=self.chunk//2:flush()
        if n or not part:flush()
        print(f"  {name}: {total:,} rows",flush=True)
        return total
    def close(self): self.seal();return self.archives

def tech_rows(db,start,end):
    for s,t,cut,p in db.execute("SELECT symbol,recorded_at,candle_time,payload FROM research_snapshots WHERE recorded_at>=? AND recorded_at<=? AND candle_time<=?",(start,end,end)):
        codec,raw,o=payload(p);o=as_dict(o);f=as_dict(o.get("researchFeatures"));multi=as_dict(f.get("multi"))
        yield (s,t,cut,*[o.get(k) for k in TECH],*[f.get(k) for k in FEATURES],*[multi.get(k) for k in MULTI],codec,raw)

def micro_rows(db,start,end):
    for s,cut,t,p in db.execute("SELECT symbol,candle_time,observed_at,payload FROM ws_minute_snapshots WHERE candle_time>=? AND candle_time<=? AND observed_at<=?",(start,end,end)):
        codec,raw,o=payload(p);o=as_dict(o);m=as_dict(o.get("micro"))
        yield (s,cut,t,o.get("close"),o.get("lagMs"),*[m.get(k) for k in MICRO],codec,raw)

def raw_table(db,t,where,args,pack,name=None,spot_summary=None):
    cols=columns(db,t);cur=db.execute("SELECT * FROM "+qi(t)+" WHERE "+where,args)
    schema=db.execute("SELECT sql FROM sqlite_master WHERE name=? AND type='table'",(t,)).fetchone()[0]
    pack.member((name or t)+"-schema.json",js({"table":t,"sql":schema,"columns":cols,"filter":where,"args":args}).encode("utf8"),0)
    p=cols.index("payload") if "payload" in cols else None
    header=cols.copy()
    if p is not None:header[p:p+1]=["payload_codec","payload"]
    def records():
        for row in cur:
            if p is None:yield row;continue
            codec,raw,o=payload(row[p])
            if spot_summary is not None:
                spot_summary["rows"]+=1
                spot_summary["codecs"][codec]=spot_summary["codecs"].get(codec,0)+1
                obj=as_dict(o)
                if isinstance(obj.get("features"),dict):obj=obj["features"]
                for k in SPOT:
                    if k in obj:spot_summary["present"][k]+=1
                    if numeric(obj.get(k)):spot_summary["nonnull"][k]+=1
            yield (*row[:p],codec,raw,*row[p+1:])
    return pack.csv(name or t,header,records())

def export(root,start,end,max_bytes=LIMIT,output=None,open_folder=False,groups=None):
    root=Path(root).resolve()
    source=root/"database"/"signals.sqlite3";r8=source.with_name("research_r8.sqlite")
    if not source.is_file():raise FileNotFoundError(source)
    out=Path(output) if output else root/"trial"/"exports"/("FULL-"+dt.datetime.now(WIB).strftime("%Y%m%d-%H%M%S-%f"))
    out=out.resolve()
    if not out.is_relative_to(root/"trial"):raise ValueError("Output must be under trial")
    out.mkdir(parents=True,exist_ok=False)
    context={"schema":VERSION,"from_inclusive_ms":start,"to_inclusive_ms":end,"timezone":"Asia/Jakarta",
             "source":str(source),"scope":"read-only stored observation cutoff; not a reconstructed as-of database; mutable rows may reflect later state",
             "max_archive_bytes":max_bytes,"null_csv":"empty; original payload preserved with codec; BLOB fallback base64"}
    manifest=dict(context,status="in_progress",archives=[],tables={},missing=[],errors=[])
    def checkpoint():
        tmp=out/"INDEX.json.tmp";tmp.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf8");tmp.replace(out/"INDEX.json")
    def pack(name):return Packs(out,name,context,max_bytes)
    def finish(p):manifest["archives"].extend(p.close());checkpoint()
    selected=set(groups or ("technical","micro","r12_features","r12_events","market","ledgers","r8"))
    checkpoint()
    try:
        p=pack("00-METADATA")
        for rel in ("database/candle-recovery-session.json","database/r10-heartbeat.json","trial/site.json","trial/updates/active.json","trial/home-release.json"):
            f=root/rel
            if f.is_file():
                data=f.read_bytes()
                if len(data)<=min(10_000_000,max_bytes//2):p.member(rel.replace("/","-"),data,0,{"current_runtime_metadata":True})
                else:manifest["missing"].append(rel+" (metadata exceeds per-file budget)")
        finish(p)
        with closing(open_ro(source)) as db:
            available=tables(db)
            def missing(t):
                if t not in available:
                    manifest["missing"].append(t);return True
                return False
            if "technical" in selected:
                p=pack("01-TECHNICAL")
                if not missing("research_snapshots"):
                    manifest["tables"]["research_snapshots"]=p.csv("technical",["symbol","recordedMs","closeMs",*TECH,*FEATURES,*MULTI,"payload_codec","payload"],tech_rows(db,start,end))
                finish(p)
            if "micro" in selected:
                p=pack("02-MICRO")
                if not missing("ws_minute_snapshots"):
                    manifest["tables"]["ws_minute_snapshots"]=p.csv("micro_1m",["symbol","closeMs","observedMs","close","lagMs",*MICRO,"payload_codec","payload"],micro_rows(db,start,end))
                finish(p)
            for group,t,label in (("r12_features","r12_feature_samples","03-R12-FEATURES"),("r12_events","r12_events","04-R12-EVENTS")):
                if group not in selected:continue
                p=pack(label)
                if not missing(t):
                    summary={"rows":0,"codecs":{},"present":{k:0 for k in SPOT},"nonnull":{k:0 for k in SPOT}}
                    manifest["tables"][t]=raw_table(db,t,"cutoff>=? AND cutoff<=? AND (decision IS NULL OR decision<=?)",(start,end,end),p,spot_summary=summary)
                    summary["definition"]="field contains at least one finite numeric value (including nested flow objects); null, empty and boolean do not count"
                    summary["nonnull_pct"]={k:100*v/summary["rows"] if summary["rows"] else None for k,v in summary["nonnull"].items()}
                    p.member("spot-summary.json",js(summary).encode("utf8"),0)
                finish(p)
            if "market" in selected:
                p=pack("05-MARKET")
                if not missing("market_observations"):
                    kinds=[r[0] for r in db.execute("SELECT DISTINCT kind FROM market_observations")]
                    for kind in kinds:
                        # Preserve all original market fields (OHLCV, taker volume, OI, funding, ratios, any sidecars).
                        hours={"kline_1m":2,"kline_5m":24,"kline_15m":36,"kline_1h":72,"kline_4h":168,"kline_1d":720}.get(kind,2)
                        cursor=db.execute("SELECT symbol,source_ts,received_at,payload FROM market_observations WHERE kind=? AND source_ts>=? AND source_ts<=? AND received_at<=?",(kind,start-hours*3600000,end,end))
                        manifest.setdefault("market_warmup_hours",{})[kind]=hours
                        if kind.startswith("kline_"):
                            def bars():
                                for s,ts,rec,v in cursor:
                                    codec,raw,o=payload(v);a=o if isinstance(o,list) else []
                                    yield (s,ts,rec,*[a[i] if i<len(a) else None for i in (0,1,2,3,4,5,7,8,9,10)],codec,raw)
                            hdr=["symbol","closeMs","receivedMs","openMs","open","high","low","close","volume","quoteVolume","trades","takerBuyVolume","takerBuyQuote","payload_codec","payload"]
                            rows=bars()
                        else:
                            hdr=["symbol","source_ts","received_at","payload_codec","payload"]
                            rows=((s,ts,rec,*payload(v)[:2]) for s,ts,rec,v in cursor)
                        safe="".join(c if c.isalnum() or c in "_-" else "_" for c in kind)
                        manifest["tables"]["market:"+kind]=p.csv(safe,hdr,rows)
                finish(p)
            if "ledgers" in selected:
                p=pack("06-LEDGERS")
                # Include all recorded research tables relevant to the window. Child outcomes may be updated after cutoff;
                # use evaluation/exit timestamps when present. No future state used as a feature.
                explicit={"events":"started_at","scan_live_cycles":"started_at","research_candidates":"observed_at","research_archive":"candle_time","ws_candidates":"observed_at"}
                prefixes=("r7_","r10_","r11_","r111_","r112_","r12_","adaptive_depth","spot_","ws_","research_")
                skip={"research_snapshots","ws_minute_snapshots","r12_feature_samples","r12_events","scan_research_queue"}
                for t in sorted(available):
                    if t in skip or not(t in explicit or t.startswith(prefixes)):continue
                    cols=columns(db,t)
                    clock=explicit.get(t) or next((x for x in ("cutoff","candle_time","source_ts","observed_at","recorded_at","minute_ts","ts_ms","started_at","evaluated_at","evaluated","exit_at") if x in cols),None)
                    if t in ("r12_outcomes","r10_outcomes","research_outcomes","ws_outcomes"):
                        parent,key,parentclock={"r12_outcomes":("r12_entries","entry_id","cutoff"),"r10_outcomes":("r10_setups","setup_id","cutoff"),"research_outcomes":("research_candidates","candidate_id","observed_at"),"ws_outcomes":("ws_candidates","candidate_id","observed_at")}[t]
                        if parent not in available:manifest["missing"].append(parent);continue
                        where=f"{qi(key)} IN (SELECT id FROM {qi(parent)} WHERE {qi(parentclock)}>=? AND {qi(parentclock)}<=?)"
                        args=(start,end);clock=None
                    elif t=="r10_meta":
                        where="1=1";args=()
                    elif clock:
                        where=qi(clock)+">=? AND "+qi(clock)+"<=?";args=(start,end)
                    else:manifest["missing"].append(t+" (no recognized time column)");continue
                    for c in ("decision","evaluated","evaluated_at","exit_at"):
                        if c in cols and c!=clock:where+=" AND ("+qi(c)+" IS NULL OR "+qi(c)+"<=?)";args+= (end,)
                    manifest["tables"][t]=raw_table(db,t,where,args,p)
                finish(p)
        if "r8" in selected:
            if not r8.is_file():manifest["missing"].append("research_r8.sqlite")
            else:
                if r8.samefile(source):raise ValueError("R8 aliases production database")
                print("  R8: copying a consistent standalone SQLite snapshot (read-only source)",flush=True)
                target=out/"research_r8.sqlite.partial"
                src=open_ro(r8);dst=sqlite3.connect(target)
                try:src.backup(dst,pages=1024,sleep=.05)
                finally:dst.close();src.close()
                with closing(sqlite3.connect(target.resolve().as_uri()+"?mode=ro",uri=True)) as check:
                    if check.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("R8 snapshot quick_check failed")
                    manifest["r8_tables"]={t:check.execute("SELECT count(*) FROM "+qi(t)).fetchone()[0] for t in tables(check)}
                p=pack("07-R8")
                # Small R8 files are directly usable; large ones use ordered binary slices.
                h=hashlib.sha256();offset=0;part=0;size=target.stat().st_size
                step=min(150_000_000,max_bytes-1_000_000)
                with target.open("rb") as f:
                    while True:
                        data=f.read(step)
                        if not data:break
                        part+=1;h.update(data)
                        name="research_r8.sqlite" if size<=step else f"research_r8.sqlite.part{part:04d}"
                        p.member(name,data,0,{"offset":offset,"r8_full_snapshot":True});offset+=len(data)
                manifest["r8_snapshot"]={"bytes":size,"sha256":h.hexdigest(),"part_count":part,"note":"full current R8 snapshot; filter by requested cutoff for replay; concatenate parts by numeric order if split"}
                finish(p);target.unlink()
        manifest["status"]="complete_with_missing" if manifest["missing"] else "complete"
    except BaseException as exc:
        manifest["status"]="failed";manifest["errors"].append(str(exc));checkpoint();raise
    checkpoint()
    print(f"\nEXPORT {manifest['status'].upper()}: {out}\n{len(manifest['archives'])} ZIP files; each < {max_bytes/1e6:g} MB; total {sum(x['bytes'] for x in manifest['archives'])/1e6:.2f} MB",flush=True)
    if manifest["missing"]:print("Missing/unsupported:",manifest["missing"],flush=True)
    if open_folder and os.name=="nt":os.startfile(str(out))
    return manifest

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",default=r"D:\ScalpRadar")
    p.add_argument("--start",required=True,help="ISO datetime, WIB if timezone not specified")
    p.add_argument("--end",required=True,help="ISO datetime, WIB if timezone not specified")
    p.add_argument("--max-mb",type=int,default=180)
    p.add_argument("--open",action="store_true")
    p.add_argument("--groups",nargs="+",choices=("technical","micro","r12_features","r12_events","market","ledgers","r8"))
    a=p.parse_args()
    start,end=stamp(a.start),stamp(a.end)
    if start>=end or not 2<=a.max_mb<=190:p.error("invalid interval or maximum MB (2–190)")
    export(a.root,start,end,a.max_mb*1_000_000,open_folder=a.open,groups=a.groups)

if __name__=="__main__":main()
