"""Join the exported session to its later local snapshot and read-only cycle ledger."""
import argparse
import csv
import hashlib
import json
import sqlite3
import zipfile
from collections import Counter
from contextlib import closing
from pathlib import Path


def summarize(rows):
    if not rows:
        return None
    totals = {key: sum(r[key] for r in rows) for key in
              ('universe', 'computed', 'reused', 'successful', 'cacheSkipped', 'failed')}
    missing = Counter()
    for row in rows:
        missing.update(row['phaseMetrics']['cacheFirstMissingTf'])
    if (sum(missing.values()) != totals['cacheSkipped'] or
            totals['successful'] + totals['cacheSkipped'] + totals['failed'] != totals['universe']):
        raise ValueError('inconsistent ledger denominators')
    return dict(totals, cycles=len(rows), firstMs=rows[0]['startedAt'], lastMs=rows[-1]['completedAt'],
                firstMissing=dict(missing), successfulPct=round(100*totals['successful']/totals['universe'], 4))


def audit(archive, snapshot, database, cycles=None):
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise ValueError('invalid ZIP CRC')
        manifest = json.loads(z.read('manifest.json'))
        initial = json.loads(z.read('candle-recovery-session.json'))
    raw = snapshot.read_bytes()
    current = json.loads(raw)
    for key in ('sessionId', 'source', 'startedMs', 'schema'):
        if initial[key] != current[key]:
            raise ValueError('different session or source: '+key)
    last = current['lastScan']
    since = current['startedMs']
    if not last or last['symbolsTruncated'] or current['scans'] < initial['scans']:
        raise ValueError('incomplete or older session')
    with closing(sqlite3.connect(database.resolve().as_uri()+'?mode=ro', uri=True, timeout=3)) as db:
        db.execute('PRAGMA query_only=ON')
        rows = [json.loads(r[0]) for r in db.execute(
            'SELECT payload FROM scan_live_cycles WHERE started_at BETWEEN ? AND ? ORDER BY started_at',
            (since, last['observedMs']))]
    full = summarize(rows)
    if (len(rows) != current['scans'] or full['universe'] != current['opportunities'] or
            full['universe'] - full['cacheSkipped'] != current['readyAll']):
        raise ValueError('incomplete ledger or mismatched session')
    history = current['scanHistory']
    if len(history) + current['scanHistoryOmitted'] != len(rows):
        raise ValueError('inconsistent retained scan count')
    for r, h in zip(rows[-len(history):], history):
        if not (r['startedAt'] <= h['observedMs'] <= r['completedAt'] and
                r['successful'] == h['successful'] and r['universe'] == h['denominator']):
            raise ValueError('unaligned scan window')
    if cycles:
        # Retain aggregate evidence only. Empty cells predate retained telemetry.
        fields=('startedAt','completedAt','universe','computed','reused','successful','cacheSkipped','failed')
        tfs=('5m','15m','1h','4h')
        with cycles.open('x',encoding='utf-8',newline='') as out:
            writer=csv.writer(out,lineterminator='\n')
            writer.writerow([*fields,*('firstMissing_'+tf for tf in tfs),'cutoffMs','observedMs',
                             *('ready_'+tf for tf in tfs),'wsTimely5m','wsLate5m','wsMissing5m'])
            for r,h in zip(rows,[None]*(len(rows)-len(history))+history):
                miss=r['phaseMetrics']['cacheFirstMissingTf']
                tail=([h['cutoffMs'],h['observedMs'],*(h['readyByTf'].get(tf,0) for tf in tfs),
                       *(h['wsFinal5m'].get(k,0) for k in ('TIMELY','LATE','MISSING'))] if h else [None]*9)
                writer.writerow([*(r[k] for k in fields),*(miss.get(tf,0) for tf in tfs),*tail])
    closes = {h['cutoffMs']: h for h in history}
    ws = Counter()
    for h in closes.values():
        ws.update(h['wsFinal5m'])
    tf_summary = {}
    for tf in ('5m', '15m', '1h', '4h'):
        items = [s['timeframes'][tf] for s in last['symbols'].values()]
        tf_summary[tf] = {'reasons': dict(Counter(v['reason'] for v in items)),
                          'missingNewest': sum(v['latestMissing'] == v['end'] for v in items)}
    return {
        'zip': archive.name, 'zipSha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
        'zipSnapshotMs': manifest['snapshotMs'], 'zipAuditScans': initial['scans'],
        'zipAuditOpportunities': initial['opportunities'], 'zipAuditReady': initial['readyAll'],
        'zipAuditLastMs': initial['lastScan']['observedMs'], 'sessionStartMs': since,
        'zipSnapshotBeforeSession': manifest['snapshotMs'] < since, 'source': current['source'],
        'localAuditSha256': hashlib.sha256(raw).hexdigest(), 'all': full,
        'excludingFirst15Minutes': summarize([r for r in rows if r['startedAt'] >= since+900000]),
        'last288': summarize(rows[-288:]), 'retained': summarize(rows[-len(history):]),
        'last15Minutes': summarize([r for r in rows if r['startedAt'] >= rows[-1]['completedAt']-900000]),
        'distinctRetainedCloses': len(closes), 'ws5mLastObservationPerClose': dict(ws),
        'allReadyByTf': current['readyByTf'], 'allMissingByTf': current['missingByTf'],
        'repairTotals': current['repairTotals'], 'lastScanByTf': tf_summary,
        'limits': 'Same-process ledger, including reuse. First 15 minutes excluded by convention. '
                  'The final retained close can still receive late frames. No causal or trading conclusion.'}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('archive', 'snapshot', 'database'):
        p.add_argument(name, type=Path)
    p.add_argument('--cycles',type=Path,help='new aggregate CSV path, never overwritten')
    print(json.dumps(audit(**vars(p.parse_args())), indent=2, sort_keys=True))
