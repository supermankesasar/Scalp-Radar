"""OFFICE code-only installer. Stage while live, activate at a clean startup."""
import threading
import concurrent.futures, hashlib, json, os, re, socket, sys, tempfile, time, urllib.request
from pathlib import Path
from contextlib import contextmanager

URL='https://raw.githubusercontent.com/supermankesasar/Scalp-Radar/'
NAMES=set('app.py signals.py stream_engine.py spot_flow.py radar_r12.py large_trade_alert.py index.html ui.js local_runner.py office_watch.py office_release.py swing_backfill.py swing_backtest.py swing_rules.py office_swing.py'.split())
# NAMES is the original flat release. Accept exactly that set or the complete
# modular release so a partial backend can never be activated.
SCANNER_FILES = {
    'scanner/__init__.py', 'scanner/adaptive_depth.py', 'scanner/experimental.py',
    'scanner/hybrid_trial_status.py', 'scanner/impulse_radar.py', 'scanner/live_publish.py',
    'scanner/radar_r11.py', 'scanner/radar_r111.py', 'scanner/research_history.py',
    'scanner/research_r10.py', 'scanner/runtime_r10.py', 'scanner/stream_research.py',
}
PREVIOUS_FILES = NAMES | SCANNER_FILES | {
    'database_location.py', 'export_source.py', 'scan_math.py', 'formulas.json',
    'filters/registry.py',
}
CURRENT_FILES = PREVIOUS_FILES | {'scanner/momentum.py','scanner/forward.py','scanner/episodes.py',
    'scanner/screening_history.py','market_archive.py','tools/start_fresh.py','tools/bootstrap.ps1',
    'START-HOME.bat','sw.js','tools/paper_export.py'}
WEB={'index.html','ui.js'}
WEB_LOCK=threading.RLock()
_scripts={}
# Approved dashboard after v1. Never accept arbitrary locally edited UI.
DASH={'index.html':'46cbc94f4e43b75239914a06d591151af3b0c46065613a5b1acbdf5332f90c14',
      'ui.js':'cd4814047d942d746d5624f21fbc26310c68f16e88fb2d7e9d0429c2a8e91b7f'}
def source_name(n):return 'research/'+n if n=='swing_rules.py' else n
def previous(n,old,expected):
    return (sha(old) if old is not None else None)==expected or (n in DASH and old is not None and sha(old)==DASH[n])

def web_file(main,name,revision=None):
    # A navigation in progress keeps its original JS even across an update.
    with WEB_LOCK:
        if name=='ui.js' and revision:
            return _scripts.get((main,revision))
        data=(main/name).read_bytes()
        if name=='index.html' and (main.parent/'trial/office-enabled.json').is_file():
            js=(main/'ui.js').read_bytes()
            h=sha(js)
            _scripts[main,h]=js
            while len(_scripts)>4:del _scripts[next(iter(_scripts))]
            return data.replace(b'src="/ui.js"',b'src="/ui.js?v='+h.encode()+b'"')
        return data

def dashboard(root):
    trial=root/'trial'
    def read(name):
        try:return json.loads((trial/name).read_bytes())
        except (OSError,ValueError):return {}
    active=read('office-enabled.json')
    if not active:return dict(enabled=False)
    latest=read('office-monitor/latest.json')
    evidence=latest.get('evidence',{})
    return dict(enabled=True,build=active.get('build'),ui=active['files']['ui.js'],
        revision=active.get('commit','')[:10],pending=read('office-pending.json').get('build'),
        paused=(trial/'pause-main-update.flag').exists(),timeMs=latest.get('timeMs'),
        ws=evidence.get('ws'),spot=evidence.get('spot'),groups=evidence.get('groups',[]),
        history=read('office-monitor/swing-sync.json').get('status'),
        trial=read('updates/active.json').get('sourceCommit','')[:10])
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
    files = set(meta['files'])
    check(files in (NAMES, PREVIOUS_FILES, CURRENT_FILES) and set(meta['base']) <= files, 'File list mismatch')
    for h in [*meta['files'].values(),*meta['base'].values()]:
        check(re.fullmatch('[a-f0-9]{64}',h),'Malformed hash')
def target(folder, name):
    # Only explicitly whitelisted one-level paths, including on Windows.
    path = folder / name
    check(name in CURRENT_FILES and not path.is_symlink()
          and path.resolve() == folder.resolve() / name, 'Invalid target ' + name)
    return path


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
    pending=trial/'office-pending.json'
    if auto and pending.exists() and json.loads(pending.read_bytes()).get('commit')==ref:
        return apply_pending(root,web_only=True)
    meta=json.loads(get(ref+'/office-release.json'))
    valid(meta)
    if meta['build']<=current['build']:return
    meta['commit']=ref
    dest=trial/'office-updates'/ref
    dest.mkdir(parents=True,exist_ok=True)
    for n in meta['files']:
        target(dest,n).parent.mkdir(exist_ok=True)
    def download(n):
        b=get(ref+'/'+source_name(n))
        check(sha(b)==meta['files'][n],'Invalid hash '+n)
        if n.endswith('.py'):compile(b,n,'exec')
        save(target(dest,n),b)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(download,sorted(meta['files'])))
    save(trial/'office-pending.json',json.dumps(meta).encode())
    print('MAIN staged:',ref,flush=True)

    if auto:apply_pending(root,web_only=True)

def apply_pending(root,manual=False,web_only=False):
    with WEB_LOCK:return _apply(root,manual,web_only)

def _apply(root,manual,web_only):
    trial=root/'trial';main=root/'main'
    pending=trial/'office-pending.json';active=trial/'office-enabled.json'
    if not pending.exists() or (not manual and (trial/'pause-main-update.flag').exists()):return
    meta=json.loads(pending.read_bytes());valid(meta)
    check(re.fullmatch('[a-f0-9]{40}',meta['commit']),'Invalid pending revision')
    current=json.loads(active.read_bytes()) if active.exists() else {'build':0,'files':{}}
    if current['build']>=meta['build']:return
    files = set(meta['files'])
    if web_only and (files != set(current['files']) or not current['build']
                     or any(meta['files'][n] != current['files'].get(n) for n in files - WEB)):
        return
    dest=trial/'office-updates'/meta['commit']
    changed={}
    for n in sorted(files):
        b=target(dest,n).read_bytes()
        check(sha(b)==meta['files'][n],'Staged file changed '+n)
        path=target(main,n)
        old=path.read_bytes() if path.exists() else None
        if b==old:continue
        expected=current['files'].get(n,meta['base'].get(n))
        if not previous(n,old,expected) or (web_only and n not in WEB):
            if manual:raise RuntimeError('Local change retained: '+n)
            print('MAIN retained. Local change:',n,flush=True);return
        changed[n]=(old,b)
    backup=Path(tempfile.mkdtemp(prefix='backup-',dir=dest.parent))
    for n,(old,b) in changed.items():
        (backup/n).parent.mkdir(exist_ok=True)
        if old is not None:(backup/n).write_bytes(old)
        (backup/(n+'.new')).write_bytes(b)
    if active.exists():(backup/'previous.json').write_bytes(active.read_bytes())
    (backup/'changes.json').write_text(json.dumps({n:old is not None for n,(old,b) in changed.items()}))
    print('Backup:',backup,flush=True)
    done=[]
    try:
        for n,(old,b) in changed.items():
            path = target(main,n)
            path.parent.mkdir(exist_ok=True)
            check(path.read_bytes()==old if old is not None else not path.exists(),'Concurrent modification '+n)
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

def idle_batch(root):
    """Only a positive completion record after the latest export permits a drain."""
    try:
        with (root/'main/runtime/worker.log').open('rb') as log:
            log.seek(0,2);log.seek(max(0,log.tell()-65536))
            lines=log.read().decode('utf8','replace').splitlines()
    except OSError:return False
    for line in reversed(lines):
        if 'Export started:' in line or 'Active database:' in line or 'Research error:' in line:return False
        if 'Research batch complete:' in line or 'Research batch partial:' in line:return True
    return False

def shutdown_target(root,processes):
    targets=set()
    for cmd,cwd,env in processes:
        if Path(cwd).resolve()!=(root/'main').resolve():continue
        if not any(Path(arg)==root/'main/app.py' for arg in cmd[1:]):continue
        if Path(env.get('SCANNER_DB',''))!=root/'database/signals.sqlite3':continue
        if env.get('SCANNER_LIVE_UPDATE')!='0' or env.get('PORT')!='8765':continue
        path=Path(env.get('SCANNER_SHUTDOWN_FILE',''))
        if (path.name=='shutdown.request' and not path.is_symlink() and path.parent.is_dir()
            and path.parent.name.startswith('scalp-radar-stop-')
            and path.parent.resolve().parent==(root/'main/runtime/temp').resolve()):
            targets.add(path)
    return targets.pop() if len(targets)==1 else None

def request_drain(root):
    import psutil
    def candidates():
        for p in psutil.process_iter(['name']):
            if (p.info.get('name') or '').lower() not in ('python.exe','pythonw.exe'):continue
            try:
                cmd=p.cmdline()
                if not any(Path(a)==root/'main/app.py' for a in cmd[1:]):continue
                env=p.environ()
                yield cmd,p.cwd(),{k:env.get(k) or '' for k in ('SCANNER_SHUTDOWN_FILE','SCANNER_DB','SCANNER_LIVE_UPDATE','PORT')}
            except (OSError,psutil.Error):continue
    target=shutdown_target(root,candidates())
    if target and idle_batch(root):
        with target.open('x') as f:f.write('OFFICE installer graceful restart')
        return True
    return False

@contextmanager
def wait_idle(root,drain=False):
    import msvcrt
    path=root/'main/runtime/launcher.lock'
    with path.open('a+b') as lock:
        if not path.stat().st_size:lock.write(b'0');lock.flush()
        waiting=False;requested=False;started=time.monotonic()
        while True:
            lock.seek(0)
            try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:
                if drain and not requested and idle_batch(root):
                    try:requested=request_drain(root)
                    except (OSError,ImportError):requested=False
                    if requested:print('Batch selesai. Meminta shutdown normal, menunggu launcher lama keluar.',flush=True)
                    else:drain=False;waiting=False
                if not waiting and not requested:
                    print('Menunggu batch aktif selesai.' if drain else 'Setelah batch selesai, tekan Ctrl+C di jendela scanner lama. Installer menunggu.',flush=True)
                check(time.monotonic()-started<5400,'Batas tunggu tercapai. Tidak ada paksa stop atau instalasi.')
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
    check(sys.argv[2:] in ([],["--drain"]) and len(sys.argv)>=2 and re.fullmatch('[a-f0-9]{40}',sys.argv[1]),'Require exact SHA')
    stage(root,sys.argv[1])
    # Windows launcher holds an exclusive lock for its entire life.
    # Validate the existing install before asking the user to stop it.
    if not (root/'trial/office-pending.json').exists():
        print('Build sudah aktif atau lebih baru. Tidak memulai scanner kedua.')
        sys.exit(10)
    manifest=json.loads((root/'trial/office-pending.json').read_bytes())
    check(manifest['commit']==sys.argv[1],'A different pending version exists.')
    current=root/'trial/office-enabled.json'
    old=json.loads(current.read_bytes())['files'] if current.is_file() else manifest['base']
    valid(manifest)
    for n in manifest['files']:
        staged=target(root/'trial/office-updates'/manifest['commit'],n)
        check(sha(staged.read_bytes())==manifest['files'][n],'Staged file changed '+n)
        f=target(root/'main',n)
        b=f.read_bytes() if f.is_file() else None
        check(previous(n,b,old.get(n,manifest['base'].get(n))) or (b is not None and sha(b)==manifest['files'][n]),'Local change retained '+n)
    check('launcher.lock' in (root/'trial/research/unified_runner.py').read_text(encoding='utf-8-sig'),'Unknown launcher lock')
    with wait_idle(root,"--drain" in sys.argv):
        pending=root/'trial/office-pending.json'
        check(pending.is_file() and json.loads(pending.read_bytes())['commit']==sys.argv[1],'Pending release changed')
        apply_pending(root,manual=True)
        check(json.loads(current.read_bytes())['commit']==sys.argv[1],'Activation not confirmed')
