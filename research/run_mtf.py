"""Offline experiment on the fixed Dec 2026 cuts. Run from an isolated source checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from research.mtf_inputs import extract
from research.mtf_study import load,asof,outcome,events
from research.mtf_diagnostics import lead,gates,c5_test,volume_tables,concentration,paired
from research.mtf_flow import micro_stats,sweep_and_oi,tape_stats,pressure

def run(cache,public,tape,dest):
    sym,tech,fr,dq=load(cache,public)
    x=fr[1]
    ctx={tf:{m:asof(fr[m],fr[tf].r,m) for m in (60,15,5) if m>tf} for tf in (1,5)}
    results=outcome(x)
    dest.mkdir(parents=True,exist_ok=False)
    out=dict(grid=events(fr,x,ctx,results),lead=lead(fr,ctx,results),gates=gates(fr,ctx,results),
             c5=c5_test(tech,sym,fr,ctx,results),pressure=pressure(cache,sym,fr,ctx,results,tech))
    out.update(volume_tables(fr))
    out.update(concentration(sym,fr))
    out["paired"]=paired(out["grid"])
    out.update(micro_stats(cache,tech,sym,x,results))
    out.update(sweep_and_oi(cache,sym,fr,ctx,results))
    if tape:out.update(tape_stats(tape,cache,tech))
    for name,d in out.items():
        print(name,len(d),flush=True)
        d.to_csv(dest/(name+'.csv'),index=False,float_format='%.10g')
    manifest=dict(status='COMPLETE_EXPLORATORY',symbols=len(sym),overlap=dq,full=json.loads((cache/'meta.json').read_text()),
        public_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for root in [public,tape] if root for p in sorted(root.iterdir()) if p.suffix in ('.csv','.json')},
        confirmatory=False,orders=False)
    (dest/'evidence.json').write_text(json.dumps(manifest,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for arg in ('full','public','out','tape'):
        p.add_argument('--'+arg,type=Path,required=arg!='tape')
    a=p.parse_args()
    if a.out.resolve().exists():raise ValueError('Use a new output folder')
    a.out.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=a.out.parent) as d:
        extract(a.full,Path(d))
        run(Path(d),a.public,a.tape,a.out)
