"""Read-only discovery for an explicitly requested latest-session export.

Never changes the scanner's configured DB, copies data, or creates a DB.
"""
import json
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from database_location import canonical, config_path

FRESH_MS = 8 * 60_000


def candidates(root):
    root = Path(root).resolve()
    paths = [canonical(), root/'data'/'signals.sqlite3', root/'signals.sqlite3']
    paths.append(root/'database'/'signals.sqlite3')
    if root.name.lower() == 'main':
        paths.append(root.parent/'database'/'signals.sqlite3')
    if os.environ.get('SCANNER_DB'):
        paths.append(Path(os.environ['SCANNER_DB']))
    try:
        saved = Path(json.loads(config_path().read_text(encoding='utf-8'))['database'])
        if saved.is_absolute():
            paths.append(saved)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    # Bounded, project-specific discovery: common sibling installs and data folders.
    # No recursive drive crawl or automatic migration.
    for folder in root.parent.glob('ScalpRadar*'):
        if folder.is_dir():
            paths.extend((folder/'signals.sqlite3', folder/'data'/'signals.sqlite3', folder/'database'/'signals.sqlite3'))
    return sorted({p.resolve() for p in paths if p.is_file()}, key=str)


def inspect(path, now, freeze_runtime):
    errors = {}
    _, runtime = freeze_runtime(path.parent, now, errors)
    report = dict(path=path, runtime=runtime, valid=False, reason='missing or invalid runtime')
    start, last = runtime.get('sessionStartMs'), runtime.get('lastScanMs')
    if not isinstance(start, int) or not isinstance(last, int) or not 0 <= start <= last <= now:
        return report
    if runtime.get('matchingProcessStart') is not True or not runtime.get('commit') or not runtime.get('sessionId'):
        report['reason'] = 'heartbeat, recovery session or commit provenance unavailable'
        return report
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=2)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            deadline = time.monotonic()+4
            db.set_progress_handler(lambda: int(time.monotonic()>=deadline),10000)
            # Test evidence from this session, not modification time of the DB/WAL.
            tech = db.execute('SELECT MAX(recorded_at) FROM research_snapshots WHERE recorded_at BETWEEN ? AND ?',
                              (max(start,last-FRESH_MS),now)).fetchone()[0]
            bar = db.execute("SELECT MAX(source_ts) FROM market_observations WHERE kind='kline_1m' AND source_ts BETWEEN ? AND ? AND received_at<=?",
                             (max(start,last-FRESH_MS),now,now)).fetchone()[0]
            report.update(latestTechnicalMs=tech, latestMinuteMs=bar)
            if tech is None or bar is None:
                report['reason'] = 'no matching recent technical/1m archive in this DB'
                return report
    except (OSError, sqlite3.Error, ValueError) as exc:
        report['reason'] = 'archive check failed: '+str(exc)
        return report
    report.update(valid=True, reason='matching session and archive evidence')
    return report


def select_latest(root, now, freeze_runtime, notify=print):
    reports = [inspect(path,now,freeze_runtime) for path in candidates(root)]
    for report in reports:
        r = report['runtime']
        last = r.get('lastScanMs')
        stamp = datetime.fromtimestamp(last/1000).isoformat(sep=' ',timespec='seconds') if isinstance(last,int) else 'unknown'
        notify('Candidate: %s | last scan %s | %s' % (report['path'],stamp,report['reason']))
    dated = [r for r in reports if isinstance(r['runtime'].get('lastScanMs'),int)]
    if not dated:
        raise RuntimeError('No known project database has a recorded session. Use --database with the path printed by START-WINDOWS.bat.')
    latest = max(r['runtime']['lastScanMs'] for r in dated)
    newest = [r for r in dated if r['runtime']['lastScanMs']==latest]
    if len(newest)!=1 or not newest[0]['valid']:
        raise RuntimeError('Newest session ambiguous or unverified; refusing to silently export an older DB. Use --database with the confirmed scanner path.')
    winner = newest[0]
    notify('Selected latest verified session: '+str(winner['runtime']['sessionId']))
    return winner['path'], (winner['runtime']['sessionId'],winner['runtime']['commit'])
