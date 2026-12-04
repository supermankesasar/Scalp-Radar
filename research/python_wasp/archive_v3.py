"""Opt-in private GitHub trial archive; never delete unverified data."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

DEST="supermankesasar/Scalp-Radar-Trials"
RUN_ID=re.compile(r"v3-\d{8}T\d{6}_\d{6}Z")
NAMES=("cycles.jsonl","summary.json","hybrid-v3-status.json")
PART=384*1024
TERMINAL={"FINISHED","FAILED","STOPPED"}

def digest(data):
    return hashlib.sha256(data).hexdigest()

def run(cmd,cwd=None):
    return subprocess.check_output(cmd,cwd=cwd,timeout=180)

def api(path):
    return json.loads(run(["gh","api",path]))

def git(cwd,*args):
    return run(["git","-c","credential.helper=","-c","credential.helper=!gh auth git-credential",*args],cwd)

def destination():
    info=api("repos/"+DEST)
    if info.get("full_name","").lower()!=DEST.lower() or info.get("private") is not True:
        raise RuntimeError("Archive destination must be the exact private repository")
    branch=info.get("default_branch")
    if branch!="main":raise RuntimeError("Expected archive default branch main")
    return branch

def source_folder(root,run_id):
    if not RUN_ID.fullmatch(run_id):raise ValueError("Invalid run ID")
    root=Path(root)
    folder=root/run_id
    if root.is_symlink() or folder.is_symlink() or not folder.is_dir():
        raise ValueError("Unsafe/missing trial folder")
    for p in folder.iterdir():
        if p.name not in NAMES or p.is_symlink() or not p.is_file():
            raise ValueError("Unexpected trial contents; preserve all local files")
    return folder

def read_files(folder):
    summary=folder/"summary.json"
    if not summary.is_file():raise ValueError("Trial has no terminal summary")
    state=json.loads(summary.read_bytes())
    if state.get("schema")!="hybrid-v3-status" or state.get("status") not in TERMINAL:
        raise ValueError("Trial is not terminal")
    files={name:(folder/name).read_bytes() for name in NAMES if (folder/name).is_file()}
    if state["status"]=="FINISHED" and state.get("cycles",0)>0 and "cycles.jsonl" not in files:
        raise ValueError("Missing cycle journal")
    return state,files

def encode_json(obj):
    return (json.dumps(obj,ensure_ascii=True,sort_keys=True,indent=2,allow_nan=False)+"\n").encode()

def pack(run_id,state,files):
    # ASCII JSON produced by the trial is split losslessly; reassemble in manifest order.
    parts={};manifest={"schema":"scalp-trial-archive-v1","run_id":run_id,"files":{}}
    for name,data in sorted(files.items()):
        data.decode("ascii")  # fail closed if format changes
        entry={"bytes":len(data),"sha256":digest(data),"parts":[]}
        for i,offset in enumerate(range(0,len(data),PART)):
            key=f"raw/{name}.part{i:04d}.txt";chunk=data[offset:offset+PART]
            parts[key]=chunk;entry["parts"].append({"path":key,"bytes":len(chunk),"sha256":digest(chunk)})
        manifest["files"][name]=entry
    cycle_rows=[]
    for line in files.get("cycles.jsonl",b"").splitlines():
        r=json.loads(line)
        statuses={}
        for e in r.get("events",[]):
            s=e.get("status","UNKNOWN");statuses[s]=statuses.get(s,0)+1
        cycle_rows.append({k:r.get(k) for k in ("cycle","cutoff_ms","coverage","resources","rest","phase")}|{"statuses":statuses})
    report={k:state.get(k) for k in ("schema","source_commit","status","error","cycles","counts","started_ms","finished_wall_ms",
             "setup_elapsed_ms","bootstrap_errors_count","clock","ws","rest")}
    discovery=state.get("discovery") or {}
    report["universe"]={k:discovery.get(k) for k in ("planned","cohorts","excluded","weight_limit_per_minute")}
    report["bootstrap_errors_count"]=len(state.get("bootstrap_errors") or {})
    report["cycle_metrics"]=cycle_rows
    parts["report.json"]=encode_json(report)
    parts["manifest.json"]=encode_json(manifest)
    return parts

def remote_bytes(path,commit):
    info=api("repos/"+DEST+"/contents/"+path+"?ref="+commit)
    if info.get("type")!="file" or info.get("encoding")!="base64":
        raise RuntimeError("Remote verification requires readable file: "+path)
    return base64.b64decode(info["content"])

def verify(prefix,commit,parts):
    for name,data in parts.items():
        received=remote_bytes(prefix+name,commit)
        if len(received)!=len(data) or digest(received)!=digest(data):
            raise RuntimeError("Remote SHA256 mismatch: "+name)

def cleanup(folder,files):
    # Check every source again before removing any. Never recursively delete.
    if {p.name for p in folder.iterdir()}!=set(files):
        raise RuntimeError("Trial folder changed; no cleanup")
    for name,data in files.items():
        p=folder/name
        if p.is_symlink() or not p.is_file() or digest(p.read_bytes())!=digest(data):
            raise RuntimeError("Local file changed; no cleanup")
    for name in files:(folder/name).unlink()
    folder.rmdir()

def stage_parts(repo, scratch, prefix, parts):
    for name, data in parts.items():
        scratch.write_bytes(data)
        # The manifest hashes raw bytes. Git's text filters can change CRLF.
        blob = git(repo, "hash-object", "-w", "--no-filters", str(scratch)).decode().strip()
        git(repo, "update-index", "--add", "--cacheinfo", "100644," + blob + "," + prefix + name)

def archive(root,run_id):
    branch=destination()
    folder=source_folder(root,run_id)
    state,files=read_files(folder)
    parts=pack(run_id,state,files)
    prefix="runs/"+run_id+"/"
    url="https://github.com/"+DEST+".git"
    with tempfile.TemporaryDirectory(prefix="scalp-archive-") as tmp:
        repo=Path(tmp)/"repo"
        # Sparse object transfer: never check out accumulated trial history.
        git(tmp,"clone","--depth=1","--filter=blob:none","--no-checkout","--branch",branch,url,str(repo))
        head=git(repo,"rev-parse","HEAD").decode().strip()
        existing=git(repo,"ls-tree",head,"runs/"+run_id).strip()
        if not existing:
            git(repo,"read-tree",head)
            stage_parts(repo, Path(tmp)/"chunk", prefix, parts)
            tree=git(repo,"write-tree").decode().strip()
            commit=git(repo,"-c","user.name=Scalp-Radar Trial","-c","user.email=scalp-trial@users.noreply.github.com",
                       "commit-tree",tree,"-p",head,"-m","Archive "+run_id).decode().strip()
            git(repo,"push","origin",commit+":refs/heads/"+branch)
        else:
            # Retry after an interrupted verification: never overwrite existing run.
            commit=head
        destination()
        remote=git(repo,"ls-remote","origin","refs/heads/"+branch).decode().split()
        if not remote or remote[0]!=commit:
            raise RuntimeError("Remote head changed; retain local data and retry")
        verify(prefix,commit,parts)
    # Recheck visibility before cleanup, after actual remote bytes have been verified.
    destination()
    print("Verified archive: https://github.com/"+DEST+"/tree/"+commit+"/"+prefix,flush=True)
    cleanup(folder,files)
    print("Local trial files removed; source and databases untouched.",flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run_id");p.add_argument("--check",action="store_true")
    a=p.parse_args()
    if a.check:destination();print("Private archive destination verified.");return
    archive(Path("hybrid-trials"),a.run_id)

if __name__=="__main__":main()
