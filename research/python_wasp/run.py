"""Generate one isolated JSON preview for Wasp; no production DB or app changes."""
import argparse
import importlib.metadata
from functools import lru_cache
import json
import os
from pathlib import Path
import tempfile
import time
from .data import STEPS, fixture, normalize
from .indicators import compare

SCHEMA = "python-wasp-preview-v1"

@lru_cache(maxsize=1)
def _versions():
    return {p:importlib.metadata.version(p) for p in ("numpy","pandas","TA-Lib","ccxt")}

def snapshot(rows, timeframe, asof_ms, metadata):
    frame = normalize(rows, timeframe, asof_ms)
    return {"schema":SCHEMA, "status":"DIAGNOSTIC_ONLY", **metadata,
            "timeframe":timeframe,"asof_ms":asof_ms,
            "generated_ms":time.time_ns()//1_000_000,
            "close_ms_exclusive":int(frame.close_ms_exclusive.iloc[-1]),
            "barCount":len(frame),"close":float(frame.close.iloc[-1]),
            "versions":dict(_versions()),
            "indicators":compare(frame),"flowAvailable":False,"signalAvailable":False}

def write_preview(path, payload):
    path = Path(path)
    if path.name != "python-wasp-preview.json" or not path.parent.is_dir():
        raise ValueError("Use dedicated python-wasp-preview.json in an existing directory")
    # Do not overwrite unrelated files, symlinks, or the production database.
    if path.is_symlink():
        raise ValueError("Preview destination must not be a symlink")
    if path.exists():
        if not path.is_file() or path.stat().st_size > 128_000:
            raise ValueError("Unexpected destination")
        old = json.loads(path.read_text(encoding="utf-8"))
        if old.get("schema") != SCHEMA:
            raise ValueError("Refusing to replace unrelated data")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            json.dump(payload,f,allow_nan=False,indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--timeframe", choices=STEPS, default="5m")
    p.add_argument("--output",required=True)
    p.add_argument("--live",action="store_true",help="One public REST diagnostic; stop other scanners first")
    p.add_argument("--venue",choices=("binanceusdm","mexc"),default="mexc")
    p.add_argument("--symbol",default="BTC/USDT:USDT")
    a=p.parse_args()
    if a.live:
        from .exchange import fetch_public
        rows, cutoff, meta=fetch_public(a.venue,a.symbol,a.timeframe)
    else:
        rows, cutoff=fixture(a.timeframe)
        meta={"exchange":"SYNTHETIC","symbol":"FIXTURE","source":"SYNTHETIC_FIXTURE",
              "volumeUnit":"SYNTHETIC"}
    result=snapshot(rows,a.timeframe,cutoff,meta)
    write_preview(a.output,result)
    print(json.dumps(result,allow_nan=False))

if __name__=="__main__":
    main()
