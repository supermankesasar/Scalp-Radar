"""Build a three-directory ScalpRadar installation from flat Git source."""
from pathlib import Path
import argparse,zipfile

ROOT_LAUNCHERS={"START.bat","EXPORT.bat","START-FRESH.bat"}
TRIAL_FILES={"eval_r8.py","swing_backfill.py","swing_backtest.py"}
def map_file(r):
    """Compiler-style layout mapping; source repo need not be physically moved."""
    name=r.as_posix()
    if name in ROOT_LAUNCHERS:return name
    if r.parts[0] in ("research","tests") or name in TRIAL_FILES or r.name.startswith("test_"):
        return "trial/"+name
    return "main/"+name
def build(root,out):
    root=root.resolve();out=out.resolve()
    if root in out.parents:raise ValueError("Output ZIP must be outside application root")
    exclude_dirs={".git",".github","archive","data","database","main","trial","results","runtime","exports","__pycache__","node_modules","hybrid-trials",".venv",".venv-hybrid",".venv-research",".pytest_cache"}
    with zipfile.ZipFile(out,"x",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for d in ("main/","trial/","trial/results/","database/"):z.writestr("ScalpRadar/"+d,"")
        for p in sorted(root.rglob("*")):
            if not p.is_file() or p.name == ".git":continue
            r=p.relative_to(root)
            if any(part in exclude_dirs for part in r.parts[:-1]):continue
            if r.name.startswith(".env") or ".sqlite" in r.name.lower() or p.suffix.lower() in (".zip",".db",".pyc",".log",".tmp",".bak",".sh"):continue
            if p.suffix.lower()==".bat" and r.as_posix() not in ROOT_LAUNCHERS:continue
            if r.as_posix().startswith("tools/START-OFFICE") or r.as_posix()=="README-OFFICE.txt":continue
            if r.as_posix().startswith("research/validation_samples/"):continue
            if r.name=="research-settings.json":continue
            target = "main/README-START.txt" if r.as_posix() == "docs/README-START.txt" else map_file(r)
            z.write(p,"ScalpRadar/"+target)
    with zipfile.ZipFile(out) as z:
        if z.testzip():raise RuntimeError("ZIP CRC failure")
        for n in ["ScalpRadar/START.bat","ScalpRadar/EXPORT.bat","ScalpRadar/main/app.py","ScalpRadar/trial/research/unified_runner.py","ScalpRadar/main/tools/bootstrap.ps1"]:
            if n not in z.namelist():raise RuntimeError(f"Missing {n}")
        dirs={n.split("/")[1] for n in z.namelist() if n.count("/")>=2}
        if dirs!={"main","trial","database"}:raise RuntimeError(f"Unexpected top-level folders: {dirs}")
    return out
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("output",type=Path);p.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1]);a=p.parse_args();print(build(a.root,a.output))
