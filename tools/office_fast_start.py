"""OFFICE only. Run via main/runtime/venv. Never stop collector or edit data."""
import hashlib, os, shutil, sys, tempfile, urllib.request
from pathlib import Path
import psutil

BASE='https://raw.githubusercontent.com/supermankesasar/Scalp-Radar/8891ecfb6960fd3dce99d7552188211bd30773d8/research/'
FILES={
'unified_db.py':('44e164848b7e721a2b3ba46463ee8a64e16639c53307f3b662372fde8a598be4','9813dd7b0c999303e1cb3ddb990faccc58db24bc3f56596aaa84936ec0c3309d'),
}
def digest(b):return hashlib.sha256(b).hexdigest()
def norm(b):return b.replace(b'\r\n',b'\n').rstrip(b'\n')
def require(ok,msg):
    if not ok:raise RuntimeError(msg)
def fetch(name):
    with urllib.request.urlopen(BASE+name,timeout=20) as r:return r.read(100000)
def status(root):
    for p in psutil.process_iter(['name','cmdline']):
        if (p.info['name'] or '').lower() not in ('python.exe','pythonw.exe'):continue
        args=p.info['cmdline'] or []
        if any('unified_runner' in x or x.lower().endswith('app.py') for x in args):
            try:
                if Path(p.cwd()).resolve()==root/'main':
                    print('Launcher/scanner aktif PID',p.pid,'- tidak dihentikan.')
                    return 10
            except psutil.NoSuchProcess:continue
            except psutil.AccessDenied:return 10
    if any(c.status=='LISTEN' and c.laddr.port==8765 for c in psutil.net_connections('tcp')):
        print('Port 8765 aktif.')
        return 10
    return 0

def install(root,read=fetch):
    trial=root/'trial'
    code=trial/'research'
    require((root/'database/signals.sqlite3').stat().st_size>100,'Database belum tersedia.')
    require(not (root/'main/research/unified_runner.py').exists(),'Launcher ganda.')
    runner=(code/'unified_runner.py').read_bytes()
    print('Runner retained SHA256',digest(runner))
    print('DB calls:',[line.strip()[:140] for line in runner.decode('utf-8-sig').splitlines() if 'unified_db.check(' in line])
    original={n:(code/n).read_bytes() for n in FILES}
    changes={}
    for n,(old,sha) in FILES.items():
        b=read(n)
        require(digest(b)==sha,'Download SHA mismatch '+n)
        compile(b,n,'exec')
        if norm(original[n])==norm(b):continue
        require(digest(norm(original[n]))==old,'Versi lokal berbeda, tidak ditimpa: '+n)
        changes[n]=b

    if not changes:
        print('DB preflight sudah terpasang. Tidak ada perubahan.')
        return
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
    print('DB preflight siap untuk start berikutnya.')
    sys.exit(status(Path(r'D:\ScalpRadar').resolve()))
