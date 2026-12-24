"""OFFICE only. Run via main/runtime/venv. Never stop collector or edit data."""
import hashlib, os, shutil, sys, tempfile, time, urllib.request
from pathlib import Path
import psutil

BASE='https://raw.githubusercontent.com/supermankesasar/Scalp-Radar/8891ecfb6960fd3dce99d7552188211bd30773d8/research/'
FILES={
'unified_db.py':('44e164848b7e721a2b3ba46463ee8a64e16639c53307f3b662372fde8a598be4','9813dd7b0c999303e1cb3ddb990faccc58db24bc3f56596aaa84936ec0c3309d'),
'unified_runner.py':('3b44114129f00db383c0f0b48f3d4a4092016685bfaa299a5e9d456b189c6e29','c84cbe0432bdbedeb556f8d26748110fc4705fb024e0781b7d5ed07f342d0e6b')}
def digest(b):return hashlib.sha256(b).hexdigest()
def norm(b):return b.replace(b'\r\n',b'\n').rstrip(b'\n')
def require(ok,msg):
    if not ok:raise RuntimeError(msg)
def fetch(name):
    with urllib.request.urlopen(BASE+name,timeout=20) as r:return r.read(100000)
def idle(root,legacy):
    main=root/'main'
    def scan():
        found=[]
        for p in psutil.process_iter(['name','cmdline']):
            if (p.info['name'] or '').lower() not in ('python.exe','pythonw.exe'):continue
            if not any('unified_runner' in x or 'app.py' in x.lower() for x in (p.info['cmdline'] or [])):continue
            try:
                if Path(p.cwd()).resolve()!=main:continue
                args=p.cmdline()[1:]
                if args==['-u','-m','research.unified_runner']:found.append(p)
                elif any(Path(x).name.lower()=='app.py' for x in args) or 'research.unified_runner' in args:
                    raise RuntimeError('Scanner aktif. Gunakan Ctrl+C di jendela scanner.')
            except psutil.NoSuchProcess:continue
        return found
    procs=scan()
    if not procs:return
    leaves=[p for p in procs if not p.children()]
    require(legacy and len(leaves)==1 and len(procs)<=2,'Launcher aktif. Tidak dihentikan.')
    p=leaves[0]
    require(all(x==p or x==p.parent() for x in procs),'Ada beberapa launcher.')
    log=main/'runtime/worker.log'
    for _ in range(2):
        require(log.is_file() and log.stat().st_mtime < p.create_time()-1 and not p.children()
                and time.time()-p.create_time()>15 and p.is_running(),'Belum bisa memastikan tahap preflight.')
        require(not any(c.status=='LISTEN' and c.laddr.port==8765 for c in psutil.net_connections('tcp')),'Port scanner aktif.')
        time.sleep(.3)
    require(not p.children() and log.stat().st_mtime < p.create_time()-1,'Launcher sudah maju.')
    print('Stopping legacy preflight PID',p.pid,flush=True)
    p.terminate()
    for x in procs:x.wait(10)
    require(not scan(),'Launcher masih aktif.')
def install(root,read=fetch,guard=idle):
    trial=root/'trial'
    code=trial/'research'
    require((root/'database/signals.sqlite3').stat().st_size>100,'Database belum tersedia.')
    require(not (root/'main/research/unified_runner.py').exists(),'Launcher ganda.')
    original={n:(code/n).read_bytes() for n in FILES}
    changes={}
    for n,(old,sha) in FILES.items():
        b=read(n)
        require(digest(b)==sha,'Download SHA mismatch '+n)
        compile(b,n,'exec')
        if norm(original[n])==norm(b):continue
        require(digest(norm(original[n]))==old,'Versi lokal berbeda, tidak ditimpa: '+n)
        changes[n]=b
    guard(root,'unified_db.py' in changes)
    if not changes:return
    backup=Path(tempfile.mkdtemp(prefix='backup-start-',dir=trial))
    print('Backup:',backup,flush=True)
    for n,b in changes.items():
        require((code/n).read_bytes()==original[n],'File berubah saat instalasi')
        (backup/n).write_bytes(original[n])
        (backup/(n+'.new')).write_bytes(b)
    done=[]
    try:
        for n,b in changes.items():
            os.replace(backup/(n+'.new'),code/n)
            done.append(n)
            require((code/n).read_bytes()==b,'Verify failed '+n)
    except BaseException:
        for n in reversed(done):shutil.copyfile(backup/n,code/n)
        raise
if __name__=='__main__':
    install(Path(r'D:\ScalpRadar').resolve())
    print('OFFICE fast start ready')
