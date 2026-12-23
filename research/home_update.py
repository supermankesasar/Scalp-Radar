"""HOME-only GitHub update discovery. Never promote an OFFICE head automatically."""
from __future__ import annotations
import argparse, datetime, json, os, re, socket, subprocess, time
from pathlib import Path

BRANCH="research/office-unified-20261221"
ORIGIN="https://github.com/supermankesasar/Scalp-Radar.git"
INTERVAL=3600
SHA=re.compile(r"^[0-9a-f]{40}$")
def read(path):
    try:return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError,ValueError):return {}
def write(path,data):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,indent=2),encoding="utf8")
    os.replace(tmp,path)
def git(stage,*args):
    p=subprocess.run(["git","-C",str(stage),*args],capture_output=True,text=True,encoding="utf8",errors="replace",timeout=45,
                     env=dict(os.environ,GIT_TERMINAL_PROMPT="0"),creationflags=(getattr(subprocess,"CREATE_NO_WINDOW",0) if os.name=="nt" else 0))
    if p.returncode:raise RuntimeError("Git "+args[0]+" failed")
    return p.stdout.strip()
def check(root):
    root=Path(root);trial=root/"trial";stage=trial/"home-git";path=trial/"home-updater-status.json"
    active=read(trial/"home-release.json")
    prev=read(path)
    result={"enabled":True,"profile":"HOME","intervalMinutes":60,
            "activeCommit":active.get("sourceCommit"),"activeUpstreamCommit":active.get("upstreamCommit",active.get("sourceCommit")),
            "remoteBranch":BRANCH,"latestCommit":prev.get("latestCommit"),
            "lastCheckUtc":datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "status":"checking","deployment":"approved HOME candidate only; defer while scanner is running"}
    try:
        if read(trial/"site.json").get("site")!="HOME":raise RuntimeError("Not HOME")
        if not (stage/".git").is_dir() or git(stage,"remote","get-url","origin")!=ORIGIN:raise RuntimeError("Unrecognized staging repository")
        ref="refs/remotes/origin/"+BRANCH
        git(stage,"fetch","--no-tags","origin","+refs/heads/"+BRANCH+":"+ref)
        latest=git(stage,"rev-parse",ref)
        if not SHA.fullmatch(latest):raise RuntimeError("Invalid remote SHA")
        result["latestCommit"]=latest
        if latest==result["activeUpstreamCommit"]:result["status"]="up_to_date"
        else:
            approved=read(trial/"home-approved-update.json")
            result["status"]="approved_pending_idle" if approved.get("upstreamCommit")==latest and SHA.fullmatch(str(approved.get("candidateCommit",""))) else "awaiting_HOME_approval"
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as e:
        result["status"]="check_failed";result["error"]=str(e)
    write(path,result);return result
def worker(root,stop):
    while not stop.is_set():
        try:check(root)
        except (OSError,ValueError):pass
        if stop.wait(INTERVAL):break
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);a=p.parse_args()
    print(json.dumps(check(a.root),indent=2))
