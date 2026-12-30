"""Build canonical HOME package; production files remain byte-identical."""
from pathlib import Path
import argparse,copy,json,subprocess,sys,tempfile,zipfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
import build_single_root as base

def build(root,out,commit=None):
    root=root.resolve();out=out.resolve()
    if root in out.parents:raise ValueError("Output must be outside source")
    if commit is None:commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip()
    if len(commit)!=40 or any(c not in "0123456789abcdef" for c in commit):raise ValueError("Exact source commit required")
    original=base.map_file
    def mapping(r):
        if r.as_posix()=="tools/start-home.ps1":return "trial/tools/start-home.ps1"
        return original(r)
    base.map_file=mapping
    with tempfile.TemporaryDirectory(dir=out.parent,prefix="home-build-") as td:
        initial=Path(td)/"base.zip"
        try:base.build(root,initial)
        finally:base.map_file=original
        with zipfile.ZipFile(initial) as src,zipfile.ZipFile(out,"x",zipfile.ZIP_DEFLATED,compresslevel=6) as dest:
            start=b'@echo off\r\ncd /d "%~dp0"\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0trial\\tools\\start-home.ps1"\r\nif errorlevel 1 echo HOME start failed. Review above.\r\npause\r\n'
            for entry in src.infolist():
                if entry.filename in ("ScalpRadar/START.bat","ScalpRadar/EXPORT.bat"):continue
                dest.writestr(copy.copy(entry),src.read(entry))
            dest.writestr("ScalpRadar/START.bat",start)
            dest.writestr("ScalpRadar/EXPORT.bat",b'@echo off\r\ncd /d "%~dp0"\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0trial\\tools\\start-home.ps1" -Export\r\npause\r\n')
            dest.writestr("ScalpRadar/trial/home-release.json",json.dumps({"profile":"HOME_REGIME_TP_V1","sourceCommit":commit},indent=2))
    with zipfile.ZipFile(out) as z:
        names=set(z.namelist())
        for n in ("ScalpRadar/START.bat","ScalpRadar/trial/tools/start-home.ps1","ScalpRadar/trial/research/home_runner.py","ScalpRadar/trial/research/home_pattern_lab.py","ScalpRadar/trial/research/home_candle_structure.py"):
            if n not in names:raise RuntimeError("missing "+n)
        if any(".sqlite" in n.lower() for n in names):raise RuntimeError("DB included")
        if z.read("ScalpRadar/START.bat")!=start:raise RuntimeError("HOME start mismatch")
        if z.testzip():raise RuntimeError("ZIP integrity fail")
    return out
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("output",type=Path);p.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument("--commit");a=p.parse_args();print(build(a.root,a.output,a.commit))
