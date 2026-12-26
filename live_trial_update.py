"""Verified staged trial updates from the public Scalp Radar GitHub channel.
Never changes main/, database/, the running collector, or current trial tasks.
"""
from __future__ import annotations
import hashlib,json,os,re,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path

REPO="https://raw.githubusercontent.com/supermankesasar/Scalp-Radar"
CHANNEL=REPO+"/release/trial-live/trial-release.json"
TRIAL_FILES=("research/office_batch.py","research/lab_grid.py","research/office_r8.py",
             "research/r8_panel.py","research/r8_lifecycle.py","research/shadow_replay.py","eval_r8.py")
COMPAT=("r8_shadow.py","filters/r7_live.py","filters/r12.py","filters/r12_micro.py","move_path.py",
        "precursor_study.py","rest_guard.py","candle_recovery.py","export_lite.py","export_detail.py","export_r8.py")
def digest(b):return hashlib.sha256(b).hexdigest()
def normalized(b):return b.replace(b"\r\n",b"\n").rstrip(b"\n")+b"\n"
def compat_hash(path):return digest(normalized(path.read_bytes()))
def fetch(url,limit=2_000_000):
    # Only fixed HTTPS GitHub raw origin and commit-pinned allowlisted paths.
    if not url.startswith(REPO+"/"):raise ValueError("Unexpected update origin")
    req=urllib.request.Request(url,headers={"User-Agent":"ScalpRadar-TrialUpdater/1","Cache-Control":"no-cache"})
    with urllib.request.urlopen(req,timeout=20) as r:
        if not r.geturl().startswith(REPO+"/"):raise RuntimeError("Unexpected redirect")
        b=r.read(limit+1)
    if len(b)>limit:raise RuntimeError("Update file exceeds size limit")
    return b
def validate(m):
    if not isinstance(m,dict) or m.get("schema")!="scalpradar-trial-v1":raise ValueError("Unknown trial channel schema")
    sha=m.get("sourceCommit","")
    if not re.fullmatch("[0-9a-f]{40}",sha):raise ValueError("Invalid commit")
    for key,expected in (("files",TRIAL_FILES),("mainCompatibility",COMPAT)):
        part=m.get(key)
        if not isinstance(part,dict) or set(part)!=set(expected) or any(not isinstance(h,str) or not re.fullmatch("[0-9a-f]{64}",h) for h in part.values()):
            raise ValueError("Invalid or incomplete "+key)
    return sha
def active(trial,main=None):
    updates=trial/"updates"
    try:
        m=json.loads((updates/"active.json").read_text(encoding="utf8"));sha=validate(m)
        if main is not None and any(compat_hash(main/n)!=h for n,h in m["mainCompatibility"].items()):return None
        release=updates/sha
        if all(digest((release/n).read_bytes())==h for n,h in m["files"].items()):return release
    except (OSError,ValueError,TypeError,KeyError):pass
    return None
def smoke(stage,main,trial):
    env=dict(os.environ,PYTHONPATH=os.pathsep.join([str(stage),str(main),str(trial)]),PYTHONDONTWRITEBYTECODE="1")
    for name in ("research.office_batch","research.office_r8"):
        r=subprocess.run([sys.executable,"-m",name,"--help"],cwd=stage,env=env,
                         capture_output=True,text=True,timeout=45)
        if r.returncode:raise RuntimeError("Trial import smoke test failed: "+r.stderr[-800:])
def refresh(main,trial,get=fetch,verify=smoke):
    m=json.loads(get(CHANNEL));sha=validate(m)
    # Main primitive changes require a compatible main release first.
    if any(compat_hash(main/n)!=h for n,h in m["mainCompatibility"].items()):
        raise RuntimeError("Trial release requires a different main version; retained current trial.")
    old=active(trial,main)
    if old and old.name==sha:return None
    updates=trial/"updates";updates.mkdir(parents=True,exist_ok=True);target=updates/sha
    if target.exists():
        if not all(digest((target/n).read_bytes())==h for n,h in m["files"].items()):raise RuntimeError("Existing immutable trial stage differs; refusing overwrite")
        verify(target,main,trial)
    else:
        with tempfile.TemporaryDirectory(prefix=".stage-",dir=updates) as tmp:
            stage=Path(tmp)/"release";stage.mkdir()
            for n,h in m["files"].items():
                b=get(REPO+"/"+sha+"/"+n)
                if digest(b)!=h:raise RuntimeError("Trial file hash mismatch: "+n)
                p=stage/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
                compile(b,str(p),"exec")
            verify(stage,main,trial)
            stage.rename(target)
    # Write pointer only after complete stage and smoke. Active jobs keep their
    # prior immutable path, so no code is overwritten while imported.
    fd,tmp=tempfile.mkstemp(prefix=".active-",suffix=".json",dir=updates)
    try:
        with os.fdopen(fd,"w",encoding="utf8") as f:json.dump(m,f,indent=2);f.flush();os.fsync(f.fileno())
        os.replace(tmp,updates/"active.json")
    finally:Path(tmp).unlink(missing_ok=True)
    return target
