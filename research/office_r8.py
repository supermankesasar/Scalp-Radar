"""Snapshot research-only SQLite, prune DERIVED copy to export cutoff, replay.
No production writes. Separate output; never overwrite a prior result.
"""
import argparse, csv, hashlib, io, json, sqlite3, tempfile, zipfile, time
from pathlib import Path
from contextlib import closing
from research import r8_panel
from eval_r8 import evaluate

def supplement_candles(dbpath, symbols, minutes, lower, now, *, seconds=45):
    """Read missing native HTF from the same collector DB, preserving receipts.
    Never synthesize Frozen R8 inputs or relabel an incomplete archive as full.
    """
    from research.lab_grid import mtf_native
    from research.shadow_replay import M
    f=io.StringIO(newline="")
    writer=csv.writer(f)
    writer.writerow(("symbol","closeMs","receivedMs","openMs","open","high","low","close","quoteVolume","takerBuyQuote"))
    info=dict(source="market_observations_readonly",status="unavailable",rows=0,symbolsRead=0,
              cutoffMs=now,lowerMs=lower-36*60*M)
    if not dbpath.is_file():return f.getvalue(),info
    deadline=time.monotonic()+seconds
    try:
        with closing(sqlite3.connect(dbpath.resolve().as_uri()+"?mode=ro",uri=True,timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            db.set_progress_handler(lambda:int(time.monotonic()>=deadline),10000)
            for symbol in sorted(symbols):
                if time.monotonic()>=deadline:
                    info["status"]="partial_deadline";break
                for b in mtf_native(db,symbol,minutes,info["lowerMs"],now).b:
                    writer.writerow((symbol,b.close,b.receipt,b.close-minutes*M+1,b.o,b.h,b.l,b.c,b.q,b.buy))
                    info["rows"]+=1
                info["symbolsRead"]+=1
            else:info["status"]="read_attempted" if info["rows"] else "no_native_rows"
    except sqlite3.Error as exc:
        info.update(status="partial_read_error",error=str(exc)[:180])
    return f.getvalue(),info

def evidence(panel,report):
    from collections import defaultdict
    from statistics import mean
    episodes=panel.get('lifecycleReconstruction',[])
    paired={(x['trigger'],x['horizon']):x for ep in episodes for x in ep['exits']}
    first={x['trigger'] for ep in episodes for x in ep['links'] if x['first']}
    groups=defaultdict(list)
    for r in panel['rows']:
        if r['status']=='OBSERVED':
            groups[r['family'],r['direction'],r['lane'],r['horizon']].append(r)
    out=[]
    for (family,direction,lane,h),rows in sorted(groups.items()):
        def avg(seq):return mean(seq) if seq else None
        matched=[r['grossMatchedExcess'] for r in rows if r.get('grossMatchedExcess') is not None]
        alpha=[r['grossBetaAlpha'] for r in rows if r.get('grossBetaAlpha') is not None]
        pairs=[paired[r['trigger'],h] for r in rows if lane=='PATH' and (r['trigger'],h) in paired]
        out.append(dict(family=family,direction=direction,lane=lane,horizon=h,n=len(rows),
            benchmark=rows[0]['benchmark'],firstEpisodeN=sum(r['trigger'] in first for r in rows),
            matchedN=len(matched),alphaN=len(alpha),meanGrossMatched=avg(matched),meanGrossBetaAlpha=avg(alpha),
            pairedN=len(pairs),pairedGrossE2=avg([r['e2'] for r in pairs]),pairedGrossE3=avg([r['e3'] for r in pairs]),
            netPath={str(c):mean(r['gross'] for r in rows)-c for c in (.1,.2,.35)}))
    return dict(status='SAMPLE_ONLY',snapshotMs=panel['snapshotMs'],counts=panel['counts'],observedGroups=out,
                bookQuoteDiagnostics=[{k:r[k] for k in ('lane','horizon','rule','direction','observed','planned','gross','net')}
                    for r in report['rows'] if r['cohort']=='NONOVERLAP_8H' and r['lane'].startswith('BOOK_') and not r['lane'].endswith('ALIGNED')],
                notes=['Observed groups use PATH returns, including BOOK proxy. E2/E3 paired first PATH episodes only. Quote diagnostics separate, no actual fills.'])

def swing_status(path,asof):
    if not path.is_file():return dict(status='UNVERIFIED',reason='NO_SEPARATE_HISTORY')
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('PRAGMA trusted_schema=OFF')
            timeout=time.monotonic()+10
            db.set_progress_handler(lambda:int(time.monotonic()>timeout),10000)
            db.execute('BEGIN')
            dq={t:dict(db.execute(f'SELECT dq_status,COUNT(*) FROM {t} WHERE {col}<=? GROUP BY dq_status',(asof,)))
                 for t,col in [('swing_bars',"open_ts + CASE tf WHEN '4h' THEN 14400000 WHEN '1d' THEN 86400000 END"),('swing_metrics_4h','close_ts'),('swing_funding','funding_time')]}
            return dict(status='INTEGRITY_ONLY',dq=dq,regular=db.execute("SELECT COUNT(*) FROM swing_funding WHERE funding_time<=? AND rate_type='Regular' AND dq_status='OK'",(asof,)).fetchone()[0],
                        embargo4h=42,reason='Requires independent cohort, parity, split and embargo')
    except sqlite3.Error as e:return dict(status='UNVERIFIED',reason=str(e)[:160])

def run(detail, capture, output):
    output.mkdir(parents=True,exist_ok=True)
    if not capture.is_file():
        (output/"R8-UNAVAILABLE.json").write_text(json.dumps({"status":"CAPTURE_NOT_FOUND","path":str(capture)}))
        return
    with zipfile.ZipFile(detail) as z, tempfile.TemporaryDirectory(prefix="r8-derived-",dir=output) as temp:
        manifest=json.loads(z.read("detail/manifest.json")); now=int(manifest["snapshotMs"])
        lower=int(manifest["sections"]["candles_1m"].get("fromExclusiveMs",now-86400000))
        snapshot=output/"research_r8.sqlite"
        if snapshot.exists():raise ValueError("refuse overwrite")
        with closing(sqlite3.connect(capture.resolve().as_uri()+"?mode=ro",uri=True,timeout=10)) as a, closing(sqlite3.connect(snapshot)) as b:
            a.backup(b,pages=500,sleep=.05)
            expected={"r8_coverage_manifests","r8_coverage_compact","r8_raw_triggers","r8_quote_probes","r8_quote_samples"}
            tables={r[0] for r in b.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables!=expected:raise ValueError("Unknown R8 schema; snapshot retained intact for manual audit.")
            # Only new copy is modified; do not mix future observations with DETAIL cutoff.
            with b:
                pred="trigger_id IN (SELECT trigger_id FROM r8_raw_triggers WHERE ts_ms<=? OR ts_ms>?)"
                b.execute("DELETE FROM r8_quote_samples WHERE sample_ts>? OR source_ts>? OR "+pred,(now,now,lower,now))
                b.execute("DELETE FROM r8_quote_probes WHERE due_ts>? OR sample_ts>? OR source_ts>? OR "+pred,(now,now,now,lower,now))
                b.execute("DELETE FROM r8_raw_triggers WHERE ts_ms<=? OR ts_ms>?",(lower,now))
                b.execute("DELETE FROM r8_coverage_compact WHERE minute_ts<=? OR minute_ts>?",(lower,now))
            b.execute("VACUUM")
            if b.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("R8 copy integrity failure")
        root=Path(temp);packet=root/"panel.zip";prod=root/"candles.sqlite"
        manifest["researchR8"]={"status":"partial","sha256":r8_panel.file_hash(snapshot),"boundedSeparateSnapshot":True}
        symbols=set()
        with closing(sqlite3.connect(prod)) as db, z.open("detail/candles_1m.csv") as f:
            db.execute("CREATE TABLE market_observations(kind text,symbol text,source_ts int,payload text)")
            db.execute("CREATE INDEX ix ON market_observations(kind,symbol,source_ts)")
            rows=csv.DictReader(io.TextIOWrapper(f,"utf8"))
            def causal_rows():
                for r in rows:
                    if int(r["receivedMs"])>now or int(r["closeMs"])>=now:continue
                    symbols.add(r["symbol"])
                    yield ("kline_1m",r["symbol"],int(r["closeMs"]),json.dumps([int(r["openMs"]),r["open"],r["high"],r["low"],r["close"],r["volume"],int(r["closeMs"])]))
            db.executemany("INSERT INTO market_observations VALUES (?,?,?,?)",causal_rows());db.commit()
        supplemental={}
        with zipfile.ZipFile(packet,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=3) as p:
            for n in ("candles_1m","candles_5m","candles_15m","technical"):
                member="detail/"+n+".csv"
                if member in z.namelist():p.writestr(member,z.read(member))
                elif n in ("candles_5m","candles_15m"):
                    minutes=5 if n=="candles_5m" else 15
                    content,info=supplement_candles(capture.parent/"signals.sqlite3",symbols,minutes,lower,now)
                    supplemental[n]=info
                    # Empty CSV means unavailable, not fabricated observations;
                    # attribution still reports observed gross/missing controls.
                    p.writestr(member,content)
            manifest["r8TrialSupplement"]=supplemental
            p.writestr("detail/manifest.json",json.dumps(manifest))
        with zipfile.ZipFile(packet) as p:
            panel=r8_panel.run(p,local_snapshot=snapshot)
        panel["trialSupplement"]=supplemental
        (output/"r8-data-coverage.json").write_text(json.dumps(supplemental,indent=2),encoding="utf8")
        with (output/"r8-panel.json").open("x",encoding="utf8") as f:json.dump(panel,f,allow_nan=False)
        exits=evaluate(prod,snapshot)
        with (output/"r8-exit.json").open("x",encoding="utf8") as f:json.dump(exits,f,allow_nan=False)
        (output/"r8-evidence.json").write_text(json.dumps(evidence(panel,exits),allow_nan=False),encoding='utf8')
        (output/"SWING-STATUS.json").write_text(json.dumps(swing_status(capture.parent/"swing_history.sqlite",now)),encoding='utf8')
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("detail",type=Path);p.add_argument("capture",type=Path);p.add_argument("output",type=Path);a=p.parse_args();run(a.detail,a.capture,a.output)
