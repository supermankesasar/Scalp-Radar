"""Offline, as-of asset classification and entry replay of an exact DETAIL ZIP."""
import argparse
import bisect
import csv
import io
import json
import math
import sys
import tempfile
import zipfile
from collections import defaultdict
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from formula_audit import replay
from move_path import classify


def metadata(rows):
    by=defaultdict(list)
    for r in rows:
        t,c=int(r['recordedMs']),int(r['closeMs'])
        if not c<t or not r.get('contractType') or not r.get('underlyingType'):
            continue
        g=classify(r['symbol'],r['contractType'],r['underlyingType'])
        by[r['symbol']].append((t,'FOCUS' if g in ('CRYPTO','GOLD') else 'OTHER'))
    for rs in by.values():rs.sort()
    return by,{sym:[t for t,_ in rs] for sym,rs in by.items()}


def asset_at(by,stamps,symbol,decision):
    i=bisect.bisect_left(stamps.get(symbol,()),decision)-1
    if i<0:return 'UNKNOWN'
    t,group=by[symbol][i]
    # Conflicting metadata at the same receipt must not arbitrarily win.
    first=bisect.bisect_left(stamps[symbol],t)
    if any(g!=group for _,g in by[symbol][first:i+1]):
        return 'UNKNOWN'
    return group


def group_key(r):
    return tuple(r[k] for k in ('formula','version','direction','minutes'))


def check_reconciliation(strata,original):
    """Preserve exact shared counts and weighted original rounded means."""
    groups=defaultdict(list)
    for r in strata:groups[group_key(r)].append(r)
    old={group_key(r):r for r in original if r['source']=='r12'}
    if set(groups)!=set(old):raise ValueError('R12 replay group mismatch')
    for key,rs in groups.items():
        ref=old[key]
        for col in ('decisions','pending','incomplete','observed','touch5','first5',
                    'tie5','end5','positiveNet','ledgerObserved','compared','mismatched'):
            if sum(int(r[col]) for r in rs)!=int(ref[col]):
                raise ValueError(f'R12 count mismatch {key}: {col}')
        n=int(ref['observed'])
        if n:
            for col in ('meanGrossPct','meanNetPct','meanMfePct','meanMaePct'):
                mean=sum(float(r[col])*int(r['observed']) for r in rs if int(r['observed']))/n
                if not math.isclose(mean,float(ref[col]),abs_tol=2e-6,rel_tol=0):
                    raise ValueError(f'R12 mean mismatch {key}: {col}')


def run(source,output):
    with zipfile.ZipFile(source) as archive,tempfile.TemporaryDirectory() as tmp:
        manifest=json.loads(archive.read('detail/manifest.json'))
        sections=manifest['sections']
        for key in ('technical','r12','candles_1m','events'):
            if sections[key]['status'] not in ('ok','empty') or sections[key].get('invalid'):
                raise ValueError('Required source partial or invalid: '+key)
        def rows(name):
            with archive.open(name) as raw,io.TextIOWrapper(raw,encoding='utf-8') as f:
                yield from csv.DictReader(f)
        by,stamps=metadata(rows(sections['technical']['file']))
        r12file=sections['r12']['file']
        temp=Path(tmp)/'stratified.csv'
        with archive.open(r12file) as raw,io.TextIOWrapper(raw,encoding='utf-8') as src,temp.open('w',encoding='utf-8',newline='') as dest:
            reader=csv.DictReader(src)
            writer=csv.DictWriter(dest,fieldnames=[*reader.fieldnames,'assetGroup'])
            writer.writeheader()
            for r in reader:
                r['assetGroup']=asset_at(by,stamps,r['symbol'],int(r['decision']))
                writer.writerow(r)
        class Adapter:
            def open(self,name):
                return temp.open('rb') if name==r12file else archive.open(name)
        raw,info=replay(Adapter(),sections,manifest['snapshotMs'])
        if info['status']!='ok' or raw is None:raise ValueError('Replay not complete')
        reader=csv.DictReader(io.StringIO(raw.decode('utf-8')))
        detail=[r for r in reader if r['source']=='r12']
        check_reconciliation(detail,rows(manifest['formulaAudit']['file']))
        event_counts=json.loads(archive.read('summary.json'))['sections']['daily_r12_events']
    # Never overwrite user files. ENTRY path is not WATCH/WAIT; the summary
    # event counts have no per-symbol asset classification in older exports.
    output.mkdir(parents=True,exist_ok=False)
    with (output/'entry_strata.csv').open('x',encoding='utf-8',newline='') as f:
        fields=[*reader.fieldnames,'state','side','meanNet010Pct','meanNet035Pct']
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
        for r in detail:
            r.update(state='ENTRY',side='LONG' if r['direction']=='UP' else 'SHORT')
            for name,cost in (('meanNet010Pct',.1),('meanNet035Pct',.35)):
                r[name]=round(float(r['meanGrossPct'])-cost,6) if r['meanGrossPct'] else ''
            w.writerow(r)
    with (output/'event_states_all_assets.csv').open('x',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['rule','state','direction','assetGroup','n','lagMs'])
        w.writeheader()
        for r in event_counts:w.writerow({k:v for k,v in dict(r,assetGroup='ALL').items() if k in w.fieldnames})
    print('R12 strata reconciled with original audit:',len(detail),'groups; event counts:',len(event_counts))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('zip',type=Path);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();run(a.zip,a.output)
