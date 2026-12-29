"""Transactional, locally approved HOME overlays. Never merge OFFICE into production."""
from __future__ import annotations
import argparse,contextlib,datetime,hashlib,json,os,re,shutil,socket,subprocess,sys
from pathlib import Path

ORIGIN="https://github.com/supermankesasar/Scalp-Radar.git"
SHA=re.compile(r"^[0-9a-f]{40}$")
FILE_MAP={
 "app.py":"main/app.py","stream_engine.py":"main/stream_engine.py","index.html":"main/index.html",
 "ui.js":"main/ui.js","large_trade_alert.py":"main/large_trade_alert.py",
 "research/unified_db.py":"trial/research/unified_db.py","research/home_runner.py":"trial/research/home_runner.py",
 "research/home_update.py":"trial/research/home_update.py","tools/home_deploy.py":"trial/tools/home_deploy.py",
 "tools/start-home.ps1":"trial/tools/start-home.ps1",
}
# Match the modular scanner paths accepted by the OFFICE code installer.
FILE_MAP.update({name: "main/" + name for name in (
    "scan_math.py", "formulas.json", "signals.py", "local_runner.py", "database_location.py",
    "export_source.py", "filters/registry.py", "scanner/__init__.py", "scanner/experimental.py",
    "scanner/adaptive_depth.py", "scanner/hybrid_trial_status.py", "scanner/impulse_radar.py",
    "scanner/live_publish.py", "scanner/radar_r11.py", "scanner/radar_r111.py",
    "scanner/research_history.py", "scanner/research_r10.py", "scanner/runtime_r10.py",
    "scanner/stream_research.py",
)})
META=("trial/home-release.json","trial/home-settings.json","trial/site.json","START.bat","START-HOME.bat","EXPORT.bat")
def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))
def digest(data):return hashlib.sha256(data).hexdigest()
def hashfile(p):return digest(p.read_bytes()) if p.is_file() else None
def atomic(p,data):
    # Same directory atomic replacement; only whitelisted paths.
    tmp=p.with_name(p.name+".home-update-tmp")
    with tmp.open("xb") as f:f.write(data);f.flush();os.fsync(f.fileno())
    try:os.replace(tmp,p)
    finally:
        if tmp.exists():tmp.unlink()
def git(stage,*args,allow_failure=False):
    p=subprocess.run(["git","-C",str(stage),*args],capture_output=True,timeout=60,
      env=dict(os.environ,GIT_TERMINAL_PROMPT="0"),creationflags=(getattr(subprocess,"CREATE_NO_WINDOW",0) if os.name=="nt" else 0))
    if p.returncode and not allow_failure:raise RuntimeError("Git "+args[0]+" failed: "+p.stderr.decode("utf8",errors="replace")[:250])
    return p
def is_idle(root):
    with socket.socket() as s:
        s.settimeout(.5)
        if s.connect_ex(("127.0.0.1",8765))==0:return False
    try:import psutil
    except ImportError:return False
    main=str(root/"main").casefold()
    for proc in psutil.process_iter(["cmdline"]):
        try:
            a=proc.info.get("cmdline") or []
            vals=[str(x).casefold().replace("/","\\") for x in a]
            if any(v.endswith(main+"\\app.py") or v.endswith(main+"\\local_runner.py") or v=="research.home_runner" for v in vals):return False
        except (psutil.NoSuchProcess,psutil.AccessDenied):continue
    return True
@contextlib.contextmanager
def idle_lock(root):
    path=root/"main/runtime/launcher.lock"
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("a+b") as f:
        f.seek(0,2)
        if not f.tell():f.write(b"0");f.flush()
        f.seek(0)
        if os.name=="nt":
            import msvcrt
            try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:raise RuntimeError("HOME launcher busy; postpone")
        else:
            import fcntl
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not is_idle(root):raise RuntimeError("Collector or HOME batch launcher active; postpone")
        yield
def restore(root,backup,records):
    for rel,exists in records.items():
        p=root/rel
        if exists:atomic(p,(backup/rel).read_bytes())
        elif p.is_file():p.unlink() # only the exact named file added by this transaction
def deploy(root,manifest):
    trial=root/"trial";stage=trial/"home-git";release=trial/"home-release.json"
    info=read(trial/"site.json")
    if info.get("site")!="HOME" or Path(info.get("database","")).resolve()!= (root/"database/signals.sqlite3").resolve():raise RuntimeError("Wrong HOME site/database")
    if not (root/"database/signals.sqlite3").is_file():raise RuntimeError("Existing HOME DB missing; refuse deployment")
    current=read(release)
    target=manifest.get("candidateCommit","");upstream=manifest.get("upstreamCommit","")
    if not SHA.fullmatch(target) or not SHA.fullmatch(upstream) or manifest.get("approvedFor")!="HOME" or not manifest.get("regressionPassed"):
        raise RuntimeError("Invalid HOME approval manifest")
    if current.get("sourceCommit")==target:return {"status":"unchanged","commit":target}
    if current.get("sourceCommit")!=manifest.get("previousCommit"):raise RuntimeError("Current version differs from approved base")
    if git(stage,"remote","get-url","origin").stdout.decode().strip()!=ORIGIN:raise RuntimeError("Unexpected origin")
    if git(stage,"merge-base","--is-ancestor",current["sourceCommit"],target,allow_failure=True).returncode:raise RuntimeError("Candidate not derived from HOME")
    expected=manifest.get("files",{})
    if not expected or any(k not in FILE_MAP for k in expected):raise RuntimeError("Unapproved file path")
    payload={};records={}
    for src,spec in expected.items():
        dst=FILE_MAP[src];p=root/dst
        if p.is_symlink() or p.resolve() != root.resolve()/dst:raise RuntimeError("Unsafe destination")
        if hashfile(p)!=spec.get("beforeSha256"):raise RuntimeError("Local change detected: "+dst)
        blob=git(stage,"show",target+":"+src).stdout
        if digest(blob)!=spec.get("sha256"):raise RuntimeError("Candidate hash mismatch: "+src)
        if src.endswith(".py"):compile(blob,src,"exec")
        payload[dst]=blob;records[dst]=p.is_file()
    metadata=dict(current,sourceCommit=target,upstreamCommit=upstream,previousCommit=current.get("sourceCommit"),
                  deployedUtc=datetime.datetime.now(datetime.timezone.utc).isoformat(),regressionPassed=manifest["regressionPassed"])
    payload["trial/home-release.json"]=json.dumps(metadata,indent=2).encode()
    records["trial/home-release.json"]=True
    stamp=datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup=trial/"home-backups"/stamp
    backup.mkdir(parents=True,exist_ok=False)
    for rel in set(META)|set(records):
        p=root/rel
        if p.is_file():
            q=backup/rel;q.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,q)
    (backup/"rollback.json").write_text(json.dumps({"previous":current.get("sourceCommit"),"candidate":target,"records":records},indent=2),encoding="utf8")
    written=[]
    try:
        for rel,blob in payload.items():
            p=root/rel
            if (rel!="trial/home-release.json" and hashfile(p)!=expected[next(k for k,v in FILE_MAP.items() if v==rel)].get("beforeSha256")):raise RuntimeError("Destination changed before copy: "+rel)
            p.parent.mkdir(exist_ok=True)
            atomic(p,blob);written.append(rel)
            if digest(p.read_bytes())!=digest(blob):raise RuntimeError("Post-copy verification failed")
    except BaseException:
        restore(root,backup,{rel:records[rel] for rel in reversed(written)})
        raise
    return {"status":"deployed","commit":target,"backup":str(backup),"files":list(payload)}
def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);p.add_argument("--manifest",type=Path)
    a=p.parse_args();root=a.root.resolve()
    if os.name=="nt" and root!=Path(r"D:\\ScalpRadar").resolve():raise RuntimeError("Expected canonical HOME root")
    m=a.manifest or root/"trial/home-approved-update.json"
    if not m.is_file():print("HOME update: no approved candidate");return 0
    manifest=read(m)
    if read(root/"trial/home-release.json").get("sourceCommit")==manifest.get("candidateCommit"):
        print("HOME update: unchanged");return 0
    with idle_lock(root):result=deploy(root,manifest)
    print(json.dumps(result));return 0
if __name__=="__main__":
    try:sys.exit(main())
    except Exception as exc:print("HOME update deferred/failed:",str(exc),file=sys.stderr);sys.exit(2)
