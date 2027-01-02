"""Install a reviewed copy outside the repository. Root controls pointers, never runs staged code."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler

BASE = Path('/opt/scalp-releases')
ETC = Path('/etc/scalp-radar')
SERVICE = 'scalp-radar.service'
REPO = 'supermankesasar/Scalp-Radar'
API = 'https://api.github.com/repos/'+REPO
JOBS = {'test (ubuntu-latest)','test (windows-latest)'}
COMPAT = ('signals.py','market_archive.py','scanner/screening_history.py','scanner/forward.py',
          'scanner/vps.py','scanner/momentum.py','scanner/episodes.py','formulas.json','tools/start_fresh.py')
ENV = ('SCANNER_FORMULAS=/etc/scalp-radar/formulas.json',
       'SCANNER_DB=/var/lib/scalp-radar/database/signals.sqlite3')


def require(ok,message):
    if not ok:
        raise RuntimeError(message)


def get(url):
    with build_opener(ProxyHandler({})).open(url,timeout=12) as r:
        return json.load(r)


def exact(sha):
    require(isinstance(sha,str) and re.fullmatch('[0-9a-f]{40}',sha),'Expected full SHA')
    return sha


def candidate():
    sha = exact(get(API+'/commits/main')['sha'])
    runs = get(API+'/actions/workflows/r07-offline.yml/runs?branch=main&event=push&head_sha='+sha)['workflow_runs']
    run = max(runs,key=lambda r:r['id'])
    require(run['head_sha']==sha and run['event']=='push' and run['head_branch']=='main'
            and run['head_repository']['full_name']==REPO and run['status']=='completed'
            and run['conclusion']=='success','Main CI incomplete or failed')
    jobs = get(API+'/actions/runs/'+str(int(run['id']))+'/jobs?filter=latest')['jobs']
    require({j['name'] for j in jobs} >= JOBS and all(j['status']=='completed' and
            j['head_sha']==sha and j['conclusion']=='success' for j in jobs),'CI jobs mismatch')
    return sha


def command(*args,timeout=180):
    return subprocess.run(args,check=True,text=True,stdout=subprocess.PIPE,timeout=timeout).stdout.strip()


def sandbox(path,*args,reader=False):
    flags = ['--uid=scalpradar' if reader else '--uid=scalpbuild','-p','ProtectSystem=strict',
             '-p','PrivateTmp=yes','-p','NoNewPrivileges=yes','-p','ProtectHome=yes',
             '-p','MemoryMax=600M','-p','CPUQuota=75%','-p','RuntimeMaxSec=300',
             '-p','TasksMax=60','-p','UMask=0022','--working-directory='+str(path)]
    env = ['PATH=/usr/bin:/bin','HOME=/tmp','OPENBLAS_NUM_THREADS=1','PYTHONDONTWRITEBYTECODE=1',
           'GIT_TERMINAL_PROMPT=0','PIP_NO_CACHE_DIR=1']
    if reader:
        flags += ['-p','PrivateNetwork=yes']
        env.extend(ENV)
    else:
        env += ['SCANNER_DB=/tmp/fixture.sqlite3','SCANNER_ALLOW_NEW_DB=1']
        flags += ['-p','ReadWritePaths='+str(path),'-p','InaccessiblePaths=/var/lib/scalp-radar /etc/scalp-radar']
    return command('systemd-run','--quiet','--wait','--pipe','--collect',*flags,
                   '/usr/bin/env','-i',*env,*args,timeout=320)


# Only this fixed, isolated stdlib helper may let SQLite initialise WAL sidecars.
# The release under review still runs in the read-only, networkless sandbox.
LEASE = """
import signal, sqlite3, sys
from pathlib import Path
if hasattr(signal, 'alarm'): signal.alarm(350)
handles = []
try:
    for filename in sys.argv[1:]:
        path = Path(filename)
        if path.resolve(strict=True) != path: raise RuntimeError('Unsafe database path')
        db = sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=5)
        handles.append(db)
        db.execute('PRAGMA query_only=ON')
        db.execute('SELECT count(*) FROM sqlite_schema').fetchall()
    print('ready', flush=True)
    sys.stdin.buffer.read(1)
finally:
    for db in handles: db.close()
"""


def preflight(dest):
    db = Path('/var/lib/scalp-radar/database')
    args = ['/usr/bin/python3','-I','-S','-c',LEASE,str(db/'signals.sqlite3'),str(db/'market.sqlite3')]
    with subprocess.Popen(args,user='scalpradar',group='scalpradar',extra_groups=[],
                          env={},cwd='/',stdin=subprocess.PIPE,stdout=subprocess.PIPE) as lease:
        try:
            require(lease.stdout.readline(16).rstrip(b'\r\n')==b'ready','Cannot open SQLite read lease')
            sandbox(dest,str(dest/'.venv/bin/python'),'-m','scanner.vps','--preflight',reader=True)
            require(lease.poll() is None,'SQLite lease ended during preflight')
        finally:
            lease.stdin.close()
            try:
                lease.wait(timeout=10)
            except subprocess.TimeoutExpired:
                lease.kill()
                lease.wait()
        require(lease.returncode==0,'SQLite lease cleanup failed')


def compatibility(path):
    h = hashlib.sha256()
    for filename in COMPAT:
        p = path/filename
        require(p.resolve()==p.absolute() and p.is_file(),'Unexpected release file')
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def stage(sha):
    dest = BASE/exact(sha)
    require(shutil.disk_usage(BASE).free > 4*1024**3,'Less than 4 GiB free')
    require(not dest.exists() and not dest.is_symlink(),'Release already exists')
    dest.mkdir()
    dest.chmod(0o755)
    shutil.chown(dest,user='scalpbuild')
    try:
        sandbox(dest,'git','init','-q')
        sandbox(dest,'git','fetch','--depth=1','--no-tags','https://github.com/'+REPO+'.git',sha)
        sandbox(dest,'git','checkout','--detach','-q',sha)
        require(sandbox(dest,'git','rev-parse','HEAD')==sha,'Checkout mismatch')
        sandbox(dest,'git','fsck','--strict','--no-dangling')
        require(compatibility(dest)==(ETC/'compat.sha256').read_text().strip(),'Schema review required')
        sandbox(dest,'python3','-m','venv','.venv')
        python = str(dest/'.venv/bin/python')
        sandbox(dest,python,'-m','pip','install','--only-binary=:all:','-r','requirements-unified.txt')
        sandbox(dest,python,'-m','pip','check')
        sandbox(dest,python,'-m','unittest','tests.test_venues','tests.test_paper','tests.test_vps_update')
        require(not sandbox(dest,'git','status','--porcelain','--untracked-files=no'),'Tracked files modified')
        require(compatibility(dest)==(ETC/'compat.sha256').read_text().strip(),'Content changed')
        # Separate build user has no access to scanner state. Freeze before read-only preflight.
        command('chown','-hR','root:root','--',str(dest))
        command('chmod','-R','go-w','--',str(dest))
        preflight(dest)
    except BaseException:
        shutil.rmtree(dest)
        raise
    return dest


def switch(path,target):
    tmp = path.with_suffix('.new')
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(target,target_is_directory=True)
    tmp.replace(path)


def advances(first,second,sha):
    def market(k):
        a,b = first['markets'][k],second['markets'][k]
        return (a['venue']==b['venue'] and a['venue'] in ('Binance','OKX','Gate')
                and a['started']==b['started'] and a['formula']==b['formula'] and a['formula'] in (('V1','V2') if k=='futures' else ('S1',))
                and min(a['readySymbols'],b['readySymbols'])>0 and b['decision']>a['decision']
                and b['lastClosed']>a['lastClosed'] and b['lastQuote']>a['lastQuote']
                and b['closed']>a['closed'] and b['quotes']>a['quotes'])
    return (first['ok'] and second['ok'] and first['sha']==second['sha']==sha
            and all(market(k) for k in ('futures','spot')))


def healthy(sha):
    first = None
    expected=json.loads((ETC/'formulas.json').read_text())['paper']['main']
    until = time.monotonic()+420
    while time.monotonic()<until:
        try:
            data = get('http://127.0.0.1:8765/api/health')
            if data['ok'] and data['sha']==sha and all(v['formula']==expected[k] for k,v in data['markets'].items()):
                if first and advances(first,data,sha):
                    return
                if not first or any(first['markets'][k]['started']!=v['started'] for k,v in data['markets'].items()):
                    first = data
        except (OSError,ValueError,KeyError):
            pass
        time.sleep(6)
    raise RuntimeError('Live feeds did not advance')


def record(name,text):
    tmp = BASE/(name+'.tmp')
    tmp.write_text(text+'\n')
    tmp.replace(BASE/name)


def activate(dest,old):
    command('systemctl','stop',SERVICE)
    try:
        switch(BASE/'current',dest)
        command('systemctl','start',SERVICE)
        healthy(dest.name)
    except BaseException:
        record('failed',dest.name)
        command('systemctl','stop',SERVICE)
        if old:
            switch(BASE/'current',old)
            command('systemctl','reset-failed',SERVICE)
            command('systemctl','start',SERVICE)
        else:
            (BASE/'current').unlink(missing_ok=True)
        record('status','Rollback '+dest.name)
        raise
    if old:
        switch(BASE/'previous',old)
    record('status','Verified '+dest.name)

def pointer(name):
    link = BASE/name
    if not link.is_symlink():
        return None
    dest = link.resolve(strict=True)
    require(dest.parent==BASE and exact(dest.name) and dest.stat().st_uid==0,'Untrusted release')
    return dest


def main(mode):
    import fcntl
    require(sys.platform=='linux' and os.getuid()==0 and BASE.resolve()==BASE,'Use the installed VPS updater')
    require(mode in ('bootstrap','timer','rollback'),'Invalid action')
    require(BASE.stat().st_uid==0 and BASE.stat().st_mode & 0o022==0,'Release root not protected')
    with (BASE/'update.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        old = pointer('current')
        previous = pointer('previous')
        active = command('systemctl','show','-p','ActiveState','--value',SERVICE)
        if mode=='bootstrap':
            require(old is None and active in ('inactive','failed'),'Bootstrap requires a stopped service')
        elif active!='active' or not old:
            return
        if mode=='rollback':
            require(previous and previous!=old,'Previous release missing')
            require(compatibility(previous)==compatibility(old),'Incompatible rollback')
            (ETC/'update.enabled').unlink(missing_ok=True)
            activate(previous,old)
            return
        if mode=='timer' and not (ETC/'update.enabled').is_file():
            return
        sha = candidate()
        if old and sha==old.name:
            return
        if old:
            require(compatibility(old)==(ETC/'compat.sha256').read_text().strip(),'Rollback requires reviewed compatibility')
        failed = BASE/'failed'
        require(not failed.exists() or failed.read_text().strip()!=sha,'Release quarantined')
        # Only reap SHA directories created here. Never prune state, settings or active pointers.
        for p in BASE.iterdir():
            if p not in (old,previous) and re.fullmatch('[0-9a-f]{40}',p.name) and p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
        if previous and previous.name==sha:
            dest = previous
            preflight(dest)
        else:
            dest = stage(sha)
        require(compatibility(dest)==(ETC/'compat.sha256').read_text().strip(),'Rollback boundary crossed')
        require(sha==candidate(),'Main changed during staging')
        require(command('systemctl','show','-p','ActiveState','--value',SERVICE)==active,'Service state changed')
        require(mode=='bootstrap' or (ETC/'update.enabled').is_file(),'Updates paused')
        activate(dest,old)


if __name__=='__main__':
    main(sys.argv[1] if len(sys.argv)==2 else '')
