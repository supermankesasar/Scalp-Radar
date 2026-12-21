"""Use the exact existing canonical layout; add HOME-only launcher, no DB in ZIP."""
from pathlib import Path
import argparse,json,subprocess,sys,zipfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
import build_single_root as base

def build(root,out,commit=None):
    original=base.map_file
    base.ROOT_LAUNCHERS.add("START-HOME.bat")
    def mapping(r):
        if r.as_posix()=="tools/start-home.ps1":return "trial/tools/start-home.ps1"
        return original(r)
    base.map_file=mapping
    try:base.build(root,out)
    finally:base.map_file=original;base.ROOT_LAUNCHERS.discard("START-HOME.bat")
    if commit is None:
        commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip()
    if len(commit)!=40 or any(c not in "0123456789abcdef" for c in commit):raise ValueError("Exact source commit required")
    with zipfile.ZipFile(out,"a",zipfile.ZIP_DEFLATED) as z:
        z.writestr("ScalpRadar/trial/home-release.json",json.dumps({"profile":"HOME_REGIME_TP_V1","sourceCommit":commit},indent=2))
    with zipfile.ZipFile(out) as z:
        names=set(z.namelist())
        for n in ("ScalpRadar/START-HOME.bat","ScalpRadar/trial/tools/start-home.ps1","ScalpRadar/trial/research/home_runner.py","ScalpRadar/trial/research/home_pattern_lab.py"):
            if n not in names:raise RuntimeError("missing "+n)
        if any(".sqlite" in n for n in names):raise RuntimeError("DB included")
    return out
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("output",type=Path);p.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument("--commit");a=p.parse_args();print(build(a.root,a.output,a.commit))
