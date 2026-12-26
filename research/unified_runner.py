"""Single Windows launcher: one scanner, separate research tasks, one data root."""
from __future__ import annotations
import argparse, concurrent.futures, contextlib, json, os, shutil, socket, subprocess, sys, threading, time, zipfile
from datetime import datetime
from pathlib import Path
from research import unified_db

CODE_ROOT=Path(__file__).resolve().parents[1]
# Source checkout stays flat for Git; distributed app has three internal roots.
if CODE_ROOT.name.lower()=="trial" and (CODE_ROOT.parent/"main/app.py").is_file():
    ROOT=CODE_ROOT.parent
    MAIN=ROOT/"main";TRIAL=CODE_ROOT
else:
    ROOT=CODE_ROOT;MAIN=CODE_ROOT;TRIAL=ROOT/"trial"
DATA=ROOT/"database";RESULTS=TRIAL/"results";RUNTIME=MAIN/"runtime" if MAIN!=ROOT else ROOT/"main/runtime"
# The trial process may import stable scanner primitives, but never edits them.
for location in (str(MAIN),str(CODE_ROOT)):
    if location not in sys.path:sys.path.insert(0,location)
DEFAULTS=dict(intervalMinutes=180, regimes=True, minFreeGB=12, trialAutoUpdate=True, trialUpdateMinutes=5,
              horizons=[5,15,30,60,120],entryDelays=[0,1,3],
              targetsPct=[3,5,8,10,15,20],stopsPct=[.5,1,1.5,3])
FLAGS=dict(SCANNER_OVERNIGHT="1",SCANNER_BACKGROUND="1",SCANNER_WEBSOCKET="1",
    SCANNER_R10="1",SCANNER_R11="1",SCANNER_R111="1",SCANNER_R112="1",
    SCANNER_R12="1",SCANNER_R12_SPOT="1",SCANNER_R7_FORWARD="1",SCANNER_R8_CAPTURE="1",
    SCANNER_LIVE_FILTER="R08_MULTI_CORE",SCANNER_LIVE_UPDATE="0",SCANNER_PRESERVE_HISTORY="1",HOST="127.0.0.1",PORT="8765",
    SCANNER_OPEN_BROWSER="1")
def nowstamp():return datetime.now().strftime("%Y%m%d-%H%M%S-%f")
def log(message):
    line=f"{datetime.now().isoformat(timespec='seconds')} {message}"
    print(line,flush=True)
    with (RUNTIME/"worker.log").open("a",encoding="utf8") as f:f.write(line+"\n")
def listening():
    with socket.socket() as s:
        s.settimeout(.3);return s.connect_ex(("127.0.0.1",8765))==0
@contextlib.contextmanager
def lock():
    with (RUNTIME/"launcher.lock").open("a+b") as f:
        f.seek(0,2)
        if not f.tell():f.write(b"0");f.flush()
        f.seek(0)
        if os.name=="nt":
            import msvcrt
            try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:raise RuntimeError("Unified launcher is already running.")
        else:
            import fcntl
            try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except OSError:raise RuntimeError("Unified launcher is already running.")
        yield
def settings():
    p=TRIAL/"research-settings.json"
    if not p.exists():p.write_text(json.dumps(DEFAULTS,indent=2),encoding="utf8")
    cfg=DEFAULTS|json.loads(p.read_text(encoding="utf-8-sig"))
    if not 30<=cfg["intervalMinutes"]<=720:raise ValueError("intervalMinutes must be 30..720")
    if not 2<=cfg["minFreeGB"]<=500:raise ValueError("minFreeGB must be 2..500")
    if not 1<=cfg["trialUpdateMinutes"]<=60:raise ValueError("trialUpdateMinutes must be 1..60")
    return cfg
def select_db(allow_new=False):
    if (DATA/"signals.sqlite3").is_file():
        unified_db.check(DATA/"signals.sqlite3")
        return DATA/"signals.sqlite3"
    home=Path(os.environ.get("LOCALAPPDATA",str(Path.home()/".local/share")))/"ScalpRadar"
    legacy=home/"data/signals.sqlite3"
    candidates=unified_db.discovered(Path(ROOT.anchor))
    archives=[ROOT/unified_db.ZIP_NAME,DATA/unified_db.ZIP_NAME,(ROOT/"data")/unified_db.ZIP_NAME,
              legacy.parent/unified_db.ZIP_NAME,Path.home()/"Downloads"/unified_db.ZIP_NAME]
    return unified_db.resolve(ROOT,legacy,unified_db.legacy_config(home),candidates,archives,allow_new)
def heartbeat_fresh(db,started):
    try:
        hb=json.loads((db.parent/"r10-heartbeat.json").read_text(encoding="utf8"))
        now=time.time()
        return listening() and 0<=now-float(hb["time"])<=180 and float(hb["started"])>=started-5
    except (ValueError,TypeError,KeyError,OSError):return False
def child(args,path,stop,release=None):
    flags=(subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.BELOW_NORMAL_PRIORITY_CLASS) if os.name=="nt" else 0
    with path.open("w",encoding="utf8") as f:
        env=dict(os.environ)
        env["PYTHONPATH"]=os.pathsep.join(([str(release)] if release else [])+[str(MAIN),str(CODE_ROOT)])
        p=subprocess.Popen([sys.executable,"-u",*map(str,args)],cwd=release or MAIN,env=env,stdout=f,stderr=subprocess.STDOUT,
                           creationflags=flags,start_new_session=(os.name!="nt"))
        while p.poll() is None:
            if stop.wait(1):
                p.terminate() # only child research/export tasks; no collector process
                try:p.wait(15)
                except subprocess.TimeoutExpired:p.kill();p.wait()
                raise InterruptedError("Research stopped; incomplete derived output retained")
        if p.returncode:raise RuntimeError(f"Task failed ({p.returncode}): {path}")
def export(db,dest,stop):
    dest.mkdir(parents=True,exist_ok=True)
    detail=dest/f"ScalpRadar-DETAIL-{nowstamp()}.zip"
    child(["export_lite.py","--database",db,"--daily","--complete","--detail","--output",detail],dest/"export.log",stop)
    if not detail.is_file():raise RuntimeError("DETAIL export missing")
    with zipfile.ZipFile(detail) as z:
        manifest=json.loads(z.read("detail/manifest.json"))
    return detail,manifest
def benchmark(db,dest,stop,done):
    from research.home_audit import observe
    try:import psutil
    except ImportError:psutil=None
    while not stop.is_set() and not done.is_set():
        t=time.time();r={"time":datetime.now().isoformat(),"freeDiskBytes":shutil.disk_usage(ROOT).free}
        try:r["scanner"]=observe(db,int(t*1000))
        except Exception as e:r["scannerError"]=str(e)
        if psutil:
            r.update(cpuPct=psutil.cpu_percent(),freeRamBytes=psutil.virtual_memory().available)
            disk=psutil.disk_io_counters()
            if disk:r.update(diskReadBytes=disk.read_bytes,diskWriteBytes=disk.write_bytes)
        with (dest/"benchmark.jsonl").open("a",encoding="utf8") as f:f.write(json.dumps(r)+"\n")
        done.wait(5)
def cycle(db,stop,cfg):
    from live_trial_update import active
    release=active(TRIAL,MAIN) if cfg.get("trialAutoUpdate",True) else None
    dest=RESULTS/nowstamp();dest.mkdir(parents=True)
    done=threading.Event();b=threading.Thread(target=benchmark,args=(db,dest,stop,done));b.start()
    try:
        log(f"Export started: {dest}")
        detail,manifest=export(db,dest,stop)
        conf=dest/"batch-settings.json";conf.write_text(json.dumps(cfg,indent=2),encoding="utf8")
        grid=["-m","research.office_batch",detail,"--output",dest,"--config",conf]
        if cfg["regimes"]:grid.append("--regimes")
        # Rolling decision windows intentionally repeat until long paths mature.
        # Reports are exploratory; never pool them as independent observations.
        jobs={"GRID":(grid,dest/"grid.log"),"R8":(["-m","research.office_r8",detail,db.parent/"research_r8.sqlite",dest/"R8"],dest/"r8.log")}
        failures={}
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures={pool.submit(child,*args,stop,release):name for name,args in jobs.items()}
            for f in concurrent.futures.as_completed(futures):
                try:f.result()
                except Exception as e:failures[futures[f]]=str(e)
        grid_report=dest/(detail.stem+"-batch.json")
        grid_state="evaluated" if grid_report.is_file() else "no_observed_or_failed"
        r8_state=("evaluated" if (dest/"R8/r8-panel.json").is_file() else
                  "capture_unavailable" if (dest/"R8/R8-UNAVAILABLE.json").is_file() else "not_evaluated")
        status=dict(snapshotMs=manifest.get("snapshotMs"),trialCommit=release.name if release else "bundled",scope="rolling exploratory; overlaps previous cycles",failures=failures,
                    grid=grid_state,r8=r8_state,
                    status="partial" if failures or grid_state!="evaluated" or r8_state!="evaluated" else "complete")
        (dest/"batch-status.json").write_text(json.dumps(status,indent=2),encoding="utf8")
    finally:
        done.set();b.join()
    if stop.is_set():return
    files=[f for f in dest.rglob("*") if f.is_file() and f.suffix.lower() in (".csv",".json",".jsonl",".log",".sqlite") and not f.name.endswith("-AUDIT.json")]
    with zipfile.ZipFile(dest/"RESEARCH-BATCH.zip","x",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for f in files:z.write(f,f.relative_to(dest))
    log(f"Research batch {status['status']}: {dest}; upload DETAIL, AUDIT and RESEARCH-BATCH. ")
    if (dest/"RESEARCH-BATCH.zip").stat().st_size>100_000_000:log("Research ZIP >100 MB; individual files retained.")
def update_worker(stop,ready):
    from live_trial_update import refresh
    while not stop.is_set():
        try:
            cfg=settings()
            if cfg.get("trialAutoUpdate",True):
                release=refresh(MAIN,TRIAL)
                if release:
                    log(f"GitHub trial update staged: {release.name}; next batch will use it. Collector unchanged.")
                    ready.set()
            delay=cfg["trialUpdateMinutes"]*60
        except Exception as e:
            log(f"Trial update retained current version: {e}")
            delay=300
        stop.wait(delay)
def wait_for_next(stop,ready,seconds):
    end=time.monotonic()+seconds
    while not stop.is_set() and time.monotonic()<end:
        if ready.wait(min(1,max(0,end-time.monotonic()))):
            ready.clear();return

def cache_ready(db, started):
    try:
        hb=json.loads((db.parent/"r10-heartbeat.json").read_text(encoding="utf8"))
        seed=hb["workers"]["local-cache-seed"]
        return (float(hb["started"])>=started-5 and 0<=time.time()-float(hb["time"])<=180
                and seed["processed"]>=seed["total"]>0 and not seed.get("error"))
    except (ValueError,KeyError,TypeError,OSError):
        return False

def reserve_startup(db,started,stop):
    # Defer only the first automatic export. Manual export and capture are independent.
    t=time.monotonic()
    while not listening():
        if stop.wait(.5):return
    log(f"Startup: scanner port ready after {time.monotonic()-t:.1f}s from launcher worker")
    deadline=time.monotonic()+180
    while not stop.is_set():
        if cache_ready(db,started):
            log(f"Startup: cache pass observed after {time.monotonic()-t:.1f}s")
            return
        if time.monotonic()>=deadline:
            log("Startup: cache wait limit reached; fresh heartbeat still required")
            return
        stop.wait(5)

def worker(db,started,stop,ready):
    reserve_startup(db,started,stop)
    while not stop.is_set():
        try:
            cfg=settings()
            if shutil.disk_usage(ROOT).free<cfg["minFreeGB"]*1024**3:
                log("Research paused: insufficient free disk space");stop.wait(60);continue
            if not heartbeat_fresh(db,started):
                log("Waiting for a fresh scanner heartbeat");stop.wait(30);continue
            ready.clear() # any already-staged release is captured at cycle start
            cycle(db,stop,cfg)
            wait_for_next(stop,ready,cfg["intervalMinutes"]*60)
        except InterruptedError:return
        except Exception as e:log(f"Research error: {e}");stop.wait(120)
def main():
    p=argparse.ArgumentParser();p.add_argument("--export",action="store_true");p.add_argument("--new",action="store_true");a=p.parse_args()
    if os.name=="nt" and ROOT.drive.upper()!="D:":raise RuntimeError("Extract to D:\\ScalpRadar; C: not allowed.")
    for path in (DATA,TRIAL,RESULTS,RUNTIME,RUNTIME/"temp"):
        if os.name=="nt" and path.resolve().drive.upper()!="D:":raise RuntimeError(f"Path resolves outside D: {path}")
        path.mkdir(parents=True,exist_ok=True)
    os.environ.update(TEMP=str(RUNTIME/"temp"),TMP=str(RUNTIME/"temp"),TMPDIR=str(RUNTIME/"temp"))
    if a.export:
        db=DATA/"signals.sqlite3"
        if not db.is_file():raise RuntimeError("No active database. Start the application first to recover history.")
        dest=RESULTS/nowstamp();export(db,dest,threading.Event())
        if os.name=="nt":os.startfile(dest)
        return
    with lock():
        if listening():raise RuntimeError("Scanner already listening on 8765; close existing instance normally.")
        t0=time.monotonic()
        db=select_db(a.new)
        log(f"Startup: database selection and check {time.monotonic()-t0:.2f}s")
        settings()
        os.environ.update(FLAGS,SCANNER_DB=str(db))
        log(f"Active database: {db}; research output: {RESULTS}")
        stop=threading.Event();ready=threading.Event();started=time.time()
        thread=threading.Thread(target=worker,args=(db,started,stop,ready),name="unified-research")
        updater=threading.Thread(target=update_worker,args=(stop,ready),name="trial-github-update",daemon=True)
        thread.start();updater.start()
        try:
            import local_runner
            return local_runner.main()
        finally:
            stop.set();thread.join()
if __name__=="__main__":
    try:sys.exit(main() or 0)
    except (OSError,RuntimeError,ValueError) as e:print(f"START STOPPED: {e}",file=sys.stderr,flush=True);sys.exit(1)
