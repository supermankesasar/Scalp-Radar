"""Home-only launcher. Same three-folder layout and single collector. No office updater.
Fresh database is explicit (--new) and never replaces an existing database.
"""
from __future__ import annotations
import argparse,concurrent.futures,json,os,shutil,sys,threading,time,zipfile
from pathlib import Path
from research import unified_runner as u, unified_db, office_batch as ob
DEFAULTS={"intervalMinutes":30,"minFreeGB":12,"delays":[0,1,3]}
def settings():
    p=u.TRIAL/"home-settings.json"
    if not p.exists():p.write_text(json.dumps(DEFAULTS,indent=2),encoding="utf8")
    cfg=DEFAULTS|json.loads(p.read_text(encoding="utf-8-sig"))
    if not 30<=int(cfg["intervalMinutes"])<=720:raise ValueError("intervalMinutes must be 30..720")
    if not 2<=float(cfg["minFreeGB"])<=500:raise ValueError("minFreeGB must be 2..500")
    if not cfg["delays"] or any(d not in (0,1,3) for d in cfg["delays"]):raise ValueError("delays 0,1,3 only")
    return cfg

def choose_database(data,new=False):
    db=Path(data)/"signals.sqlite3"
    if db.is_file():
        if new:raise RuntimeError("NEW refuses to replace existing database; start normally.")
        unified_db.check(db);return db
    if not new:raise RuntimeError("No database at canonical home path; use explicit --new once.")
    return db # scanner initializes, no migration from office or C:

def home_cycle(db,stop,cfg):
    dest=u.RESULTS/u.nowstamp();dest.mkdir(parents=True)
    done=threading.Event();bench=threading.Thread(target=u.benchmark,args=(db,dest,stop,done));bench.start()
    failures={}
    try:
        detail,manifest=u.export(db,dest,stop)
        conf=dest/"home-settings.json";conf.write_text(json.dumps(cfg,indent=2),encoding="utf8")
        grid=["-m","research.home_pattern_lab",detail,"--output",dest,"--delays",",".join(map(str,cfg["delays"]))]
        jobs={"HOME":(grid,dest/"home-grid.log"),"R8":(["-m","research.office_r8",detail,db.parent/"research_r8.sqlite",dest/"R8"],dest/"r8.log")}
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            fs={pool.submit(u.child,*args,stop):name for name,args in jobs.items()}
            for f in concurrent.futures.as_completed(fs):
                try:f.result()
                except Exception as exc:failures[fs[f]]=str(exc)
        if not stop.is_set():
            import hashlib
            try:ob.export_spot_companion(db,dest,detail.stem,manifest,hashlib.sha256(detail.read_bytes()).hexdigest())
            except Exception as e:failures["SPOT_COMPANION"]=str(e)
        release_meta=u.TRIAL/"home-release.json"
        commit=json.loads(release_meta.read_text(encoding="utf8")).get("sourceCommit") if release_meta.is_file() else "unverified_source"
        state={"site":"HOME","profile":"HOME_REGIME_TP_V1","trialCommit":commit,"snapshotMs":manifest["snapshotMs"],"scope":"separate HOME history; rolling exploratory, no promotion",
               "grid":"evaluated" if (dest/(detail.stem+"-home-summary.json")).is_file() else "not_evaluated",
               "r8":"evaluated" if (dest/"R8/r8-panel.json").is_file() else "not_evaluated",
               "failures":failures}
        state["status"]="complete" if not failures and state["grid"]==state["r8"]=="evaluated" else "partial"
        (dest/"batch-status.json").write_text(json.dumps(state,indent=2),encoding="utf8")
    finally:done.set();bench.join()
    if not stop.is_set():
        files=[f for f in dest.rglob("*") if f.is_file() and f.suffix.lower() in (".csv",".json",".jsonl",".log",".sqlite") and not f.name.endswith("-AUDIT.json")]
        package=dest/"RESEARCH-BATCH.zip"
        with zipfile.ZipFile(package,"x",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for f in files:z.write(f,f.relative_to(dest))
        u.log(f"HOME batch {state['status']}: {dest}; HOME RESEARCH-BATCH {package.stat().st_size/1024**2:.2f} MiB")
        if package.stat().st_size>100_000_000:u.log("HOME result >100 MB; upload home-summary and selected tables if needed; all files retained")

def worker(db,started,stop):
    while not stop.is_set():
        try:
            cfg=settings()
            if shutil.disk_usage(u.ROOT).free<float(cfg["minFreeGB"])*1024**3:
                u.log("HOME research paused: insufficient disk space");stop.wait(60);continue
            if not u.heartbeat_fresh(db,started):
                u.log("HOME waiting for fresh collector heartbeat");stop.wait(30);continue
            home_cycle(db,stop,cfg);stop.wait(int(cfg["intervalMinutes"])*60)
        except InterruptedError:return
        except Exception as e:
            u.log(f"HOME research error: {e}");stop.wait(120)

def main():
    p=argparse.ArgumentParser();p.add_argument("--new",action="store_true");p.add_argument("--export",action="store_true");a=p.parse_args()
    if os.name=="nt" and u.ROOT.resolve()!=Path(r"D:\ScalpRadar").resolve():raise RuntimeError("Use canonical D:\\ScalpRadar")
    for path in (u.DATA,u.TRIAL,u.RESULTS,u.RUNTIME,u.RUNTIME/"temp"):
        if os.name=="nt" and path.resolve().drive.upper()!="D:":raise RuntimeError("Path escaped D:")
        path.mkdir(parents=True,exist_ok=True)
    os.environ.update(TEMP=str(u.RUNTIME/"temp"),TMP=str(u.RUNTIME/"temp"),TMPDIR=str(u.RUNTIME/"temp"))
    if a.export:
        db=choose_database(u.DATA);dest=u.RESULTS/u.nowstamp();u.export(db,dest,threading.Event())
        if os.name=="nt":os.startfile(dest)
        return
    with u.lock():
        if u.listening():raise RuntimeError("Scanner already listening on 8765; do not start a second collector.")
        db=choose_database(u.DATA,a.new)
        settings();os.environ.update(u.FLAGS,SCANNER_DB=str(db))
        u.log(f"HOME profile only; canonical data {db}; office auto-updater disabled.")
        stop=threading.Event();t=threading.Thread(target=worker,args=(db,time.time(),stop),name="home-research");t.start()
        try:
            import local_runner
            return local_runner.main()
        finally:stop.set();t.join()
if __name__=="__main__":
    try:sys.exit(main() or 0)
    except (OSError,RuntimeError,ValueError) as exc:print(f"HOME START STOPPED: {exc}",file=sys.stderr,flush=True);sys.exit(1)
