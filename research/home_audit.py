"""Local observer for the existing scanner. No writes to production or orders."""
import argparse
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import time

def observe(path,now):
    path=Path(path).resolve()
    result=dict(at=now,walBytes=0,heartbeat="MISSING")
    try:
        b=json.loads((path.parent/"r10-heartbeat.json").read_text(encoding="utf-8"))
        age=now-int(float(b["time"])*1000)
        result.update(heartbeatAgeMs=age,heartbeat="CLOCK_ERROR" if age<0 else "STALE" if age>90000 else "RECENT")
    except (ValueError,TypeError,KeyError,OSError,OverflowError):pass
    wal=Path(str(path)+"-wal")
    try:result["walBytes"]=wal.stat().st_size
    except OSError:pass
    start=time.perf_counter()
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.set_progress_handler(lambda:int(time.perf_counter()-start>1),5000)
        db.execute("BEGIN")
        n,t=db.execute("SELECT COUNT(*),MIN(observed_at) FROM scan_research_queue").fetchone()
        latest=db.execute("SELECT MAX(recorded_at) FROM research_snapshots").fetchone()[0]
        result.update(queueDepth=n,oldestMs=now-t if t is not None else None,
                      technicalLagMs=now-latest if latest is not None else None)
    result["readMs"]=round(1000*(time.perf_counter()-start),3)
    return result

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("db",type=Path)
    args=cli.parse_args()
    try:print(json.dumps(observe(args.db,int(time.time()*1000))))
    except sqlite3.Error as e:print(json.dumps({"status":"DB_UNAVAILABLE","error":str(e)}))
