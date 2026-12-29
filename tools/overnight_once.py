"""One-shot Windows collection; no changes to the regular launcher."""
import argparse
import ctypes
import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from database_location import existing_database

ROOT = Path(__file__).resolve().parents[1]


def run(hours, poweroff):
    if sys.platform != 'win32':
        raise RuntimeError('This one-shot launcher is for Windows.')
    db = existing_database(ROOT)
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(('127.0.0.1', 8765))
        except OSError:
            raise RuntimeError('Port 8765 occupied. Stop the existing scanner first.')
    import websockets
    if websockets.__version__ != '15.0.1':
        raise RuntimeError('Run START-WINDOWS.bat to install the required dependency first.')
    env = dict(os.environ)
    for key in ('OVERNIGHT', 'BACKGROUND', 'WEBSOCKET', 'R10', 'R11',
                'R111', 'R112', 'R12', 'R12_SPOT', 'PRESERVE_HISTORY'):
        env['SCANNER_'+key] = '1'
    env.update(SCANNER_DB=str(db), SCANNER_LIVE_FILTER='R08_MULTI_CORE',
               SCANNER_LIVE_UPDATE='0', SCANNER_OPEN_BROWSER='0',
               HOST='127.0.0.1', PORT='8765')
    deadline = time.monotonic() + hours*3600
    print('Database:', db, flush=True)
    print('Collection deadline:', (datetime.now()+timedelta(hours=hours)).isoformat(timespec='seconds'),
          '| Windows shutdown:', poweroff, '| Ctrl+C cancels shutdown.', flush=True)
    if not ctypes.windll.kernel32.SetThreadExecutionState(0x80000001):
        raise RuntimeError('Could not prevent automatic sleep; collection not started.')
    child = None
    try:
        delay = 10
        with tempfile.TemporaryDirectory(prefix='scalp-radar-once-') as control:
            request = Path(control)/'shutdown.request'
            env['SCANNER_SHUTDOWN_FILE'] = str(request)
            while time.monotonic() < deadline:
                started = time.monotonic()
                child = subprocess.Popen([sys.executable, '-u', str(ROOT/'app.py')], cwd=ROOT, env=env,
                                         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
                try:
                    code = child.wait(timeout=max(0, deadline-time.monotonic()))
                except KeyboardInterrupt:
                    print('Cancelled. Windows will remain on.', flush=True)
                    if child.poll() is None:
                        request.write_text('manual stop', encoding='utf-8')
                        child.wait()
                    return 130
                except subprocess.TimeoutExpired:
                    print('Timed collection finished; draining scanner safely.', flush=True)
                    request.write_text('timed collection complete', encoding='utf-8')
                    try:
                        code = child.wait()
                    except KeyboardInterrupt:
                        print('Shutdown cancelled; waiting for scanner to drain.', flush=True)
                        child.wait()
                        return 130
                    child = None
                    if code:
                        raise RuntimeError('Scanner did not exit cleanly; Windows remains on.')
                    break
                child = None
                print('Scanner exited:', code, '; retry before deadline.', flush=True)
                if time.monotonic()-started > 300:
                    delay = 10
                time.sleep(min(delay, max(0, deadline-time.monotonic())))
                delay = min(120, delay*2)
            if poweroff:
                print('Collection complete. Requesting Windows shutdown (no force).', flush=True)
                subprocess.run(['shutdown.exe', '/s', '/t', '0'], check=True)
    except KeyboardInterrupt:
        print('Cancelled. Windows will remain on.', flush=True)
        if child is not None and child.poll() is None:
            child.wait()
        return 130
    finally:
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
    return 0


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--hours', type=float, default=6)
    p.add_argument('--shutdown', action='store_true', help='Power off Windows after graceful stop.')
    a = p.parse_args()
    if not 0 < a.hours <= 24:
        p.error('--hours must be greater than zero and at most 24')
    sys.exit(run(a.hours, a.shutdown))
