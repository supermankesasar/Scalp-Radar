"""Home-only launcher. Same three-folder layout and single collector. No office updater.
Fresh database is explicit (--new) and never replaces an existing database.
"""
from __future__ import annotations
import argparse,concurrent.futures,hashlib,json,os,shutil,sys,tempfile,threading,time,uuid,zipfile
from pathlib import Path
from research import unified_runner as u, unified_db, office_batch as ob
DEFAULTS={"intervalMinutes":30,"minFreeGB":12,"delays":[0,1,3]}
RESEARCH_SLOTS=threading.BoundedSemaphore(2)
def bounded_child(args,path,stop):
    while not stop.is_set():
        if RESEARCH_SLOTS.acquire(timeout=1):
            try:return u.child(args,path,stop)
            finally:RESEARCH_SLOTS.release()
    raise InterruptedError("HOME research stopped")
def settings():
    p=u.TRIAL/"home-settings.json"
    if not p.exists():p.write_text(json.dumps(DEFAULTS,indent=2),encoding="utf8")
    cfg=DEFAULTS|json.loads(p.read_text(encoding="utf-8-sig"))
    if not 30<=int(cfg["intervalMinutes"])<=720:raise ValueError("intervalMinutes must be 30..720")
    if not 2<=float(cfg["minFreeGB"])<=500:raise ValueError("minFreeGB must be 2..500")
    if not cfg["delays"] or any(d not in (0,1,3) for d in cfg["delays"]):raise ValueError("delays 0,1,3 only")
    return cfg

def ensure_site(trial,data,new=False):
    """PC-local label; never silently adopt an existing unlabeled history."""
    trial=Path(trial);data=Path(data);p=trial/"site.json";db=data/"signals.sqlite3"
    if p.exists():
        info=json.loads(p.read_text(encoding="utf8"))
        if info.get("site")!="HOME" or info.get("database")!=str(db.resolve()):
            raise RuntimeError("HOME refused: wrong site marker or database path")
        return info
    if db.exists() or not new:
        raise RuntimeError("HOME refused: unlabeled existing history (no automatic OFFICE adoption)")
    info={"site":"HOME","installationId":uuid.uuid4().hex,"database":str(db.resolve()),"createdUtcMs":int(time.time()*1000)}
    with p.open("x",encoding="utf8") as f:json.dump(info,f,indent=2)
    return info

def choose_database(data,new=False):
    db=Path(data)/"signals.sqlite3"
    if db.is_file():
        if new:raise RuntimeError("NEW refuses to replace existing database; start normally.")
        unified_db.check(db);return db
    if not new:raise RuntimeError("No database at canonical home path; use explicit --new once.")
    return db # explicit fresh HOME; initialized before collector startup

def initialize_database(db):
    """Build real collector tables on D: before local_runner validates the path."""
    db=Path(db)
    def refuse_existing():
        for name in unified_db.DB_NAMES:
            for suffix in ('','-wal','-shm','-journal'):
                path=db.parent/(name+suffix)
                if path.exists():raise RuntimeError(f'HOME NEW refuses existing database artifact: {path}')
    refuse_existing()
    from signals import SignalStore
    from market_archive import MarketArchive
    from scanner.research_history import ResearchHistory
    with tempfile.TemporaryDirectory(prefix='.home-init-',dir=db.parent) as folder:
        staged=Path(folder)/db.name
        store=SignalStore(staged)
        ResearchHistory(store.path,store.lock)
        MarketArchive(store.path,store.lock)
        # All schema constructors close their connections. Verify before publishing.
        unified_db.check(staged,full=True)
        refuse_existing()
        unified_db.publish(staged,db)
    unified_db.check(db)
    return db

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
            fs={pool.submit(bounded_child,*args,stop):name for name,args in jobs.items()}
            for f in concurrent.futures.as_completed(fs):
                try:f.result()
                except Exception as exc:failures[fs[f]]=str(exc)
        if not stop.is_set():
            import hashlib
            try:ob.export_spot_companion(db,dest,detail.stem,manifest,hashlib.sha256(detail.read_bytes()).hexdigest())
            except Exception as e:failures["SPOT_COMPANION"]=str(e)
        release_meta=u.TRIAL/"home-release.json"
        commit=json.loads(release_meta.read_text(encoding="utf8")).get("sourceCommit") if release_meta.is_file() else "unverified_source"
        site=json.loads((u.TRIAL/"site.json").read_text(encoding="utf8"))
        state={"site":"HOME","installationId":site["installationId"],"profile":"HOME_REGIME_TP_V1","trialCommit":commit,"snapshotMs":manifest["snapshotMs"],"scope":"separate HOME history; rolling exploratory, no promotion",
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

def historical_worker(stop):
    """Explicit archive inbox; never import raw records into HOME production DB.
    Immutable archive cohorts, replay only when input/profile fingerprint changes."""
    inbox=u.TRIAL/"archives";inbox.mkdir(parents=True,exist_ok=True)
    cache=u.TRIAL/"home-historical-completed.json"
    while not stop.is_set():
        try:
            cfg=settings()
            if shutil.disk_usage(u.ROOT).free<float(cfg["minFreeGB"])*1024**3:
                stop.wait(60);continue
            done=json.loads(cache.read_text(encoding="utf8")) if cache.is_file() else {}
            sources=[]
            for file in inbox.glob("*.zip"):
                # Ignore result ZIPs and incomplete copies: validate manifest.
                try:
                    with zipfile.ZipFile(file) as z:
                        m=json.loads(z.read("detail/manifest.json"))
                        if "detail/candles_1m.csv" not in z.namelist():continue
                    sources.append((int(m["snapshotMs"]),file))
                except (OSError,ValueError,KeyError,zipfile.BadZipFile):continue
            sources.sort()
            if sources:
                # Re-evaluate ordered disjoint decision windows when archive set
                # changes; never combine archives with fresh HOME forward rows.
                sig=hashlib.sha256(json.dumps([(t,p.name,p.stat().st_size,p.stat().st_mtime_ns) for t,p in sources]+[cfg["delays"],hashlib.sha256(Path(__file__).with_name("home_pattern_lab.py").read_bytes()+Path(__file__).with_name("home_candle_structure.py").read_bytes()).hexdigest()]).encode()).hexdigest()
                if sig not in done:
                    dest=u.RESULTS/("HISTORICAL-"+u.nowstamp());dest.mkdir(parents=True)
                    args=["-m","research.home_pattern_lab",*[p for t,p in sources],"--output",dest,"--delays",",".join(map(str,cfg["delays"]))]
                    bounded_child(args,dest/"historical.log",stop)
                    (dest/"historical-status.json").write_text(json.dumps({"site":"HISTORICAL_ARCHIVES","scope":"separate archives, chronological windows, not HOME forward", "status":"complete","inputs":[p.name for t,p in sources]},indent=2),encoding="utf8")
                    done[sig]=dest.name;tmp=cache.with_suffix(".tmp")
                    tmp.write_text(json.dumps(done,indent=2),encoding="utf8");os.replace(tmp,cache)
                    u.log(f"HOME historical replay complete: {dest}")
        except InterruptedError:return
        except Exception as exc:u.log(f"HOME historical replay error: {exc}")
        stop.wait(60)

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
        ensure_site(u.TRIAL,u.DATA);db=choose_database(u.DATA);dest=u.RESULTS/u.nowstamp();u.export(db,dest,threading.Event())
        if os.name=="nt":os.startfile(dest)
        return
    with u.lock():
        if u.listening():raise RuntimeError("Scanner already listening on 8765; do not start a second collector.")
        ensure_site(u.TRIAL,u.DATA,a.new)
        db=choose_database(u.DATA,a.new)
        settings();os.environ.update(u.FLAGS,SCANNER_DB=str(db))
        if a.new:
            initialize_database(db)
            u.log('HOME fresh database initialized and verified; starting collector.')
        u.log(f"HOME profile only; canonical data {db}; office auto-updater disabled.")
        stop=threading.Event();t=threading.Thread(target=worker,args=(db,time.time(),stop),name="home-research");t.start()
        history=threading.Thread(target=historical_worker,args=(stop,),name="home-history");history.start()
        from research import home_update
        os.environ["SCANNER_HOME_UPDATER_STATUS"]=str(u.TRIAL/"home-updater-status.json")
        updater=threading.Thread(target=home_update.worker,args=(u.ROOT,stop),name="home-update-check",daemon=True);updater.start()
        try:
            import local_runner
            return local_runner.main()
        finally:stop.set();t.join();history.join()
if __name__=="__main__":
    try:sys.exit(main() or 0)
    except (OSError,RuntimeError,ValueError) as exc:print(f"HOME START STOPPED: {exc}",file=sys.stderr,flush=True);sys.exit(1)
