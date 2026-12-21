"""Snapshot research-only SQLite, prune DERIVED copy to export cutoff, replay.
No production writes. Separate output; never overwrite a prior result.
"""
import argparse, csv, hashlib, io, json, sqlite3, tempfile, zipfile
from pathlib import Path
from contextlib import closing
from research import r8_panel
from eval_r8 import evaluate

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
        raw=snapshot.read_bytes()
        manifest["researchR8"]={"status":"partial","sha256":hashlib.sha256(raw).hexdigest(),"boundedSeparateSnapshot":True}
        with zipfile.ZipFile(packet,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=3) as p:
            p.writestr("detail/manifest.json",json.dumps(manifest))
            for n in ("candles_1m","candles_5m","candles_15m","technical"):
                member="detail/"+n+".csv"
                if member in z.namelist():p.writestr(member,z.read(member))
            p.writestr("detail/research_r8.sqlite",raw)
        with closing(sqlite3.connect(prod)) as db, z.open("detail/candles_1m.csv") as f:
            db.execute("CREATE TABLE market_observations(kind text,symbol text,source_ts int,payload text)")
            db.execute("CREATE INDEX ix ON market_observations(kind,symbol,source_ts)")
            rows=csv.DictReader(io.TextIOWrapper(f,"utf8"))
            db.executemany("INSERT INTO market_observations VALUES (?,?,?,?)",(("kline_1m",r["symbol"],int(r["closeMs"]),json.dumps([int(r["openMs"]),r["open"],r["high"],r["low"],r["close"],r["volume"],int(r["closeMs"])])) for r in rows if int(r["receivedMs"])<=now));db.commit()
        with zipfile.ZipFile(packet) as p:
            panel=r8_panel.run(p)
        with (output/"r8-panel.json").open("x",encoding="utf8") as f:json.dump(panel,f,allow_nan=False)
        with (output/"r8-exit.json").open("x",encoding="utf8") as f:json.dump(evaluate(prod,snapshot),f,allow_nan=False)
        (output/"SWING-STATUS.json").write_text(json.dumps({"status":"UNVERIFIED","reason":"Separate 4h/1d/OI/funding DQ archive and embargo required; DETAIL rolling window insufficient."}))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("detail",type=Path);p.add_argument("capture",type=Path);p.add_argument("output",type=Path);a=p.parse_args();run(a.detail,a.capture,a.output)
