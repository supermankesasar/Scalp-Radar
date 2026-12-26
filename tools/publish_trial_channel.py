"""Generate commit-pinned, hash-checked trial manifest after regression tests."""
import argparse,json,sys,re
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from live_trial_update import TRIAL_FILES,COMPAT,digest,compat_hash
def manifest(source,commit):
    if not re.fullmatch("[0-9a-f]{40}",commit):raise ValueError("Need exact full Git commit SHA")
    return dict(schema="scalpradar-trial-v1",sourceCommit=commit,
                files={n:digest((source/n).read_bytes()) for n in TRIAL_FILES},
                mainCompatibility={n:compat_hash(source/n) for n in COMPAT})
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--commit",required=True);p.add_argument("--output",type=Path,required=True);p.add_argument("--source",type=Path,default=root);a=p.parse_args()
    a.output.write_text(json.dumps(manifest(a.source,a.commit),indent=2)+"\n",encoding="utf8")
