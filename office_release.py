"""OFFICE code-only installer. Stage while live, activate at a clean startup."""
import concurrent.futures, hashlib, json, os, re, socket, sys, tempfile, time, urllib.request
from pathlib import Path
from contextlib import contextmanager

URL='https://raw.githubusercontent.com/supermankesasar/Scalp-Radar/'
NAMES=set('app.py signals.py stream_engine.py spot_flow.py radar_r12.py large_trade_alert.py index.html ui.js local_runner.py office_watch.py office_release.py'.split())
def sha(data):return hashlib.sha256(data).hexdigest()
def check(condition,message):
    if not condition:raise RuntimeError(message)
def fetch(path):
    with urllib.request.urlopen(URL+path,timeout=20) as f:
        check(f.geturl().startswith(URL),'GitHub redirect')
        data=f.read(1000001)
        check(len(data)<=1000000,'Oversize release')
        return data
def save(p,data):
    tmp=p.with_suffix('.pending')
    tmp.write_bytes(data)
    os.replace(tmp,p)
def valid(meta):
    check(type(meta['build']) is int and meta['build']>0,'Invalid build')
    check(set(meta['files'])==NAMES and set(meta['base'])<=NAMES,'File list mismatch')
    for h in [*meta['files'].values(),*meta['base'].values()]:
        check(re.fullmatch('[a-f0-9]{64}',h),'Malformed hash')
def stage(root,ref=None,get=fetch):
    trial=root/'trial'
    active=trial/'office-enabled.json'
    auto=not ref
    if auto:
        if not active.exists() or (trial/'pause-main-update.flag').exists():return
        ref=json.loads(get('release/trial-live/trial-release.json'))['sourceCommit']
    check(re.fullmatch('[a-f0-9]{40}',ref),'Invalid revision')
    current=json.loads(active.read_bytes()) if active.exists() else {'build':0}
    if current.get('commit')==ref:
        if not auto:
            for n,h in current['files'].items():
                check(sha((root/'main'/n).read_bytes())==h,'Local change retained '+n)
        return
    meta=json.loads(get(ref+'/office-release.json'))
    valid(meta)
    if meta['build']<=current['build']:return
    meta['commit']=ref
    dest=trial/'office-updates'/ref
    dest.mkdir(parents=True,exist_ok=True)
    def download(n):
        b=get(ref+'/'+n)
        check(sha(b)==meta['files'][n],'Invalid hash '+n)
        if n.endswith('.py'):compile(b,n,'exec')
        save(dest/n,b)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(download,sorted(NAMES)))
    save(trial/'office-pending.json',json.dumps(meta).encode())
    print('MAIN staged:',ref,flush=True)

def apply_pending(root,manual=False):
    trial=root/'trial';main=root/'main'
    pending=trial/'office-pending.json';active=trial/'office-enabled.json'
    if not pending.exists() or (not manual and (trial/'pause-main-update.flag').exists()):return
    meta=json.loads(pending.read_bytes());valid(meta)
    check(re.fullmatch('[a-f0-9]{40}',meta['commit']),'Invalid pending revision')
    current=json.loads(active.read_bytes()) if active.exists() else {'build':0,'files':{}}
    if current['build']>=meta['build']:return
    dest=trial/'office-updates'/meta['commit']
    changed={}
    for n in sorted(NAMES):
        b=(dest/n).read_bytes()
        check(sha(b)==meta['files'][n],'Staged file changed '+n)
        path=main/n
        check(not path.is_symlink() and path.resolve().parent==main.resolve(),'Invalid target')
        old=path.read_bytes() if path.exists() else None
        if b==old:continue
        expected=current['files'].get(n) if current['build'] else meta['base'].get(n)
        if (sha(old) if old is not None else None)!=expected:
            if manual:raise RuntimeError('Local change retained: '+n)
            print('MAIN retained. Local change:',n,flush=True);return
        changed[n]=(old,b)
    backup=Path(tempfile.mkdtemp(prefix='backup-',dir=dest.parent))
    for n,(old,b) in changed.items():
        if old is not None:(backup/n).write_bytes(old)
        (backup/(n+'.new')).write_bytes(b)
    if active.exists():(backup/'previous.json').write_bytes(active.read_bytes())
    (backup/'changes.json').write_text(json.dumps({n:old is not None for n,(old,b) in changed.items()}))
    print('Backup:',backup,flush=True)
    done=[]
    try:
        for n,(old,b) in changed.items():
            check((main/n).read_bytes()==old if old is not None else not (main/n).exists(),'Concurrent modification '+n)
            os.replace(backup/(n+'.new'),main/n);done.append(n)
            check((main/n).read_bytes()==b,'Failed verification '+n)
        save(active,json.dumps(meta).encode())
    except BaseException:
        for n in reversed(done):
            if changed[n][0] is None:(main/n).unlink()
            else:save(main/n,changed[n][0])
        raise
    pending.unlink(missing_ok=True)
    print('MAIN installed:',meta['commit'],flush=True)

@contextmanager
def wait_idle(root):
    import msvcrt
    path=root/'main/runtime/launcher.lock'
    with path.open('a+b') as lock:
        if not path.stat().st_size:lock.write(b'0');lock.flush()
        waiting=False
        while True:
            lock.seek(0)
            try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:
                if not waiting:print('Siap. Setelah batch selesai, tekan Ctrl+C di jendela scanner lama. Installer menunggu.',flush=True)
                waiting=True;time.sleep(2);continue
            break
        with socket.socket() as s:
            s.settimeout(.5)
            check(s.connect_ex(('127.0.0.1',8765))!=0,'Scanner still listening. Stop it normally.')
        yield

if __name__=='__main__':
    root=Path(r'D:\ScalpRadar')
    check((root/'database/signals.sqlite3').is_file() and (root/'trial/research/unified_runner.py').is_file(),'Missing OFFICE layout')
    check(all((root/n).resolve().drive.upper()=='D:' for n in ('main','database','trial')),'D: only')
    site=root/'trial/site.json'
    if site.exists():check(json.loads(site.read_text(encoding='utf-8-sig')).get('site')=='OFFICE','Not OFFICE')
    check(len(sys.argv)==2 and re.fullmatch('[a-f0-9]{40}',sys.argv[1]),'Require exact SHA')
    stage(root,sys.argv[1])
    # Windows launcher holds an exclusive lock for its entire life.
    # Validate the existing install before asking the user to stop it.
    check((root/'trial/office-pending.json').exists(),'Already installed or older release requested. No restart needed.')
    manifest=json.loads((root/'trial/office-pending.json').read_bytes())
    check(manifest['commit']==sys.argv[1],'A different pending version exists.')
    current=root/'trial/office-enabled.json'
    old=json.loads(current.read_bytes())['files'] if current.is_file() else manifest['base']
    for n in NAMES:
        f=root/'main'/n
        check((sha(f.read_bytes()) if f.is_file() else None) in (old.get(n),manifest['files'][n]),'Local change retained '+n)
    check('launcher.lock' in (root/'trial/research/unified_runner.py').read_text(encoding='utf-8-sig'),'Unknown launcher lock')
    with wait_idle(root):apply_pending(root,manual=True)
