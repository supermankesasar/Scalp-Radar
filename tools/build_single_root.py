"""Build one clean ZIP from a Scalp Radar checkout or verified staged source."""
from pathlib import Path
import argparse,zipfile
def build(root,out):
    root=root.resolve();out=out.resolve()
    if root in out.parents:raise ValueError("Output ZIP must be outside application root")
    exclude_dirs={".git",".github","archive","data","results","runtime","exports","__pycache__","node_modules","hybrid-trials",".venv",".venv-hybrid",".venv-research",".pytest_cache"}
    with zipfile.ZipFile(out,"x",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        z.writestr("ScalpRadar/data/","");z.writestr("ScalpRadar/results/","")
        for p in sorted(root.rglob("*")):
            if not p.is_file():continue
            r=p.relative_to(root)
            if any(part in exclude_dirs for part in r.parts[:-1]):continue
            if r.name.startswith(".env") or ".sqlite" in r.name.lower() or p.suffix.lower() in (".zip",".db",".pyc",".log",".tmp",".bak",".sh"):continue
            if p.suffix.lower()==".bat" and r.as_posix() not in ("START.bat","EXPORT.bat"):continue
            if r.as_posix().startswith("tools/START-OFFICE") or r.as_posix()=="README-OFFICE.txt":continue
            if r.as_posix().startswith("research/validation_samples/"):continue
            z.write(p,"ScalpRadar/"+r.as_posix())
    with zipfile.ZipFile(out) as z:
        if z.testzip():raise RuntimeError("ZIP CRC failure")
        for n in ["ScalpRadar/START.bat","ScalpRadar/EXPORT.bat","ScalpRadar/app.py","ScalpRadar/research/unified_runner.py","ScalpRadar/tools/bootstrap.ps1"]:
            if n not in z.namelist():raise RuntimeError(f"Missing {n}")
    return out
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("output",type=Path);p.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1]);a=p.parse_args();print(build(a.root,a.output))
