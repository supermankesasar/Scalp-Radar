"""Bounded native 5m repair and session diagnostics. No synthetic candles."""
import hashlib
import json
import math
import os
import subprocess
import threading
import time
import uuid
from collections import Counter, deque
from pathlib import Path

STEP = 300_000
WINDOW = 309
GRACE_MS = 15_000
AUDIT_SCHEMA = 'candle-recovery-session-v1'
AUDIT_LIMIT = 1024 * 1024
MAX_SYMBOLS = 2048
SCAN_HISTORY_LIMIT = 64


def valid_kline(row, step=STEP):
    """Validate native REST/WS kline shape and timestamps before repair."""
    try:
        opened, closed = int(row[0]), int(row[6])
        op, high, low, close, volume = (float(row[i]) for i in (1, 2, 3, 4, 5))
        return (len(row) >= 12 and opened % step == 0 and closed == opened + step - 1
                and all(math.isfinite(x) for x in (op, high, low, close, volume))
                and all(math.isfinite(float(row[i])) and float(row[i]) >= 0 for i in (7, 8, 9, 10))
                and 0 < low <= min(op, close) <= max(op, close) <= high and volume >= 0)
    except (IndexError, KeyError, TypeError, ValueError, OverflowError):
        return False


def gap_ranges(missing, step=STEP, bridge=2):
    """Join nearby missing slots; bounds are inclusive close timestamps."""
    ranges = []
    for stamp in sorted(set(missing)):
        if ranges and stamp - ranges[-1][1] <= (bridge + 1) * step:
            first, _, count = ranges[-1]
            ranges[-1] = (first, stamp, count + 1)
        else:
            ranges.append((stamp, stamp, 1))
    return ranges


def select_gap(missing, end):
    ranges = gap_ranges(missing)
    if not ranges:
        return None
    # Restore the current tail first. One bounded historical request then covers
    # scattered holes, avoiding a request for each hole in the same window.
    if ranges[-1][1] == end:
        return ranges[-1][:2]
    return ranges[0][0], ranges[-1][1]


def repair_window(engine, archive, fetch, symbol, now, clock_ms):
    """At most two bounded archive reads and one public REST request.

    `now` is the decision wall time. The archive supplies original receipt times;
    a repaired candle never receives a fabricated WebSocket receipt.
    """
    cutoff = now - GRACE_MS
    state = engine.window_status(symbol, '5m', WINDOW, cutoff, now, include_missing=True)
    result = {'archiveRead': False, 'archiveRows': 0, 'archiveLateRows': 0,
              'archiveUsed': 0, 'restRequested': False, 'restRows': 0, 'restUsed': 0,
              'errors': []}
    if state['reason'] in ('READY', 'LISTING_TOO_YOUNG'):
        result['remaining'] = state['missingCount']
        return result
    gap = select_gap(state['missing'], state['end'])
    if gap is None:
        result['remaining'] = 0
        return result
    # A restored tail can reveal a separate historical gap. Check its archive
    # before requesting it from REST. Bound the work to tail + history.
    for _ in range(2):
        if archive is None or gap is None:
            break
        first, last = gap
        result['range'] = [first, last]
        try:
            result['archiveRead'] = True
            records = archive.cached_range(symbol, '5m', first, last, now)
            result['archiveRows'] += len(records)
            result['archiveLateRows'] += sum(received - int(row[6]) > GRACE_MS
                                             for row, received in records if valid_kline(row))
            rows = [row for row, received in records if valid_kline(row)
                    and first <= int(row[6]) <= last and int(row[6]) <= received <= now]
            receipts = {int(row[6]): received for row, received in records if valid_kline(row)}
            used = engine.seed(symbol, '5m', rows, clock_ms(), source='archive', source_receipts=receipts)
            result['archiveUsed'] += used
        except Exception as exc:
            result['errors'].append('archive: ' + str(exc)[:120])
            break
        state = engine.window_status(symbol, '5m', WINDOW, cutoff, clock_ms(), include_missing=True)
        next_gap = select_gap(state['missing'], state['end'])
        if next_gap == gap:break
        # One archive query already covered any smaller subrange.
        if next_gap and first<=next_gap[0] and next_gap[1]<=last:
            gap=next_gap
            break
        gap = next_gap
    if gap:
        first, last = gap
        result['range'] = [first, last]
        params = {'symbol': symbol, 'interval': '5m', 'startTime': first - STEP + 1,
                  'endTime': last, 'limit': (last - first) // STEP + 1}
        try:
            result['restRequested'] = True
            raw = fetch(params)
            if raw is None:
                # The range was filled while queued, or requests are paused.
                result['restRequested'] = False
                raw = []
            received = clock_ms()
            if not isinstance(raw, list):
                raise ValueError('invalid kline response')
            rows = [row for row in raw if valid_kline(row)
                    and first <= int(row[6]) <= last and int(row[6]) < received]
            result['restRows'] = len(raw)
            result['restUsed'] = engine.seed(symbol, '5m', rows, received, source='rest')
            if archive is not None and rows:
                try:
                    archive.put('kline_5m', symbol, [(r[6], r) for r in rows], received)
                except Exception as exc:
                    result['errors'].append('archive write: ' + str(exc)[:120])
        except Exception as exc:
            result['errors'].append('rest: ' + str(exc)[:120])
    final = engine.window_status(symbol, '5m', WINDOW, cutoff, clock_ms())
    result['remaining'] = final['missingCount']
    return result


class RepairQueue:
    """Prefer small tail gaps while reserving one of four turns for older work."""
    def __init__(self):
        self.served = {}
        self.due = {}
        self.failures = {}
        self.turn = 0

    def choose(self, candidates, now, busy=()):
        # candidates maps symbol to its current window status.
        for mapping in (self.served, self.due, self.failures):
            for symbol in set(mapping) - set(candidates):
                mapping.pop(symbol, None)
        eligible = [s for s, v in candidates.items() if s not in busy and v['reason'] not in
                    ('READY', 'LISTING_TOO_YOUNG') and self.due.get(s, 0) <= now]
        if not eligible:
            return None
        tail = [s for s in eligible if candidates[s]['reason'] == 'TAIL_GAP'
                and candidates[s]['missingCount'] <= 2]
        pool = eligible if self.turn % 4 == 3 or not tail else tail
        symbol = min(pool, key=lambda s: (self.served.get(s, -1), s))
        self.served[symbol] = now
        self.turn += 1
        return symbol

    def finish(self, symbol, now, progress):
        if progress:
            self.failures.pop(symbol, None)
            self.due[symbol] = now + 1
        else:
            n = self.failures.get(symbol, 0) + 1
            self.failures[symbol] = n
            self.due[symbol] = now + min(300, 15 * 2 ** min(n - 1, 5))


class RecoveryPacer:
    """Share start slots across recovery lanes. Never hold the lock during HTTP."""
    def __init__(self):
        self.lock = threading.Lock()
        self.turn = threading.Lock()
        self.next_start = 0.
        self.starts = deque()
        self.totals = Counter()

    @staticmethod
    def weight(limit):
        if not 1 <= limit <= 1500:
            raise ValueError('invalid kline request size')
        return 1 if limit < 100 else 2 if limit < 500 else 5 if limit <= 1000 else 10

    def reserve(self, params, guard, stop, needed):
        weight = self.weight(params['limit'])
        # Only waiting callers share this turn. A scan reading the counters
        # must not block behind sleeping dispatchers or network I/O.
        with self.turn:
            while not stop.is_set():
                now = time.monotonic()
                delay = self.next_start - now
                if delay > 0:
                    if stop.wait(delay):return False
                    continue
                with self.lock:
                    return self._reserve_now(params, weight, now, guard, needed)
        return False

    def _reserve_now(self, params, weight, now, guard, needed):
        status = guard.status()
        limit, used, stamp = (status[k] for k in ('limit1m', 'weight1m', 'observedAt'))
        if status['cooldownSeconds'] > 0:
            self.totals['paused'] += 1
            return False
        fresh = limit and used is not None and stamp is not None and 0 <= time.time()-stamp <= 10
        # At most 15% of the observed minute budget, capped at 360.
        # Without fresh headers, retain conservative single-slot spacing.
        budget = min(360, int(limit*.15)) if limit else 75
        fast = fresh and used+weight <= .60*limit
        if fresh and used+weight >= .75*limit:
            self.totals['headroomDeferred'] += 1
            return False
        while self.starts and now-self.starts[0][0] >= 60:
            self.starts.popleft()
        if sum(w for _,w in self.starts)+weight > budget:
            self.totals['minuteDeferred'] += 1
            return False
        if not needed():
            self.totals['alreadyFilled'] += 1
            return False
        self.starts.append((now, weight))
        self.next_start = now + max(60*weight/budget, 0 if fast else .8)
        self.totals['weight'] += weight
        self.totals[params['interval']] += 1
        self.totals['pacedFast' if fast else 'pacedConservative'] += 1
        return True

    def snapshot(self):
        with self.lock:
            return dict(self.totals)


def source_identity(root):
    """Record the checked-out commit when available and hash runtime inputs."""
    root = Path(root)
    files = ('app.py', 'stream_engine.py', 'market_archive.py', 'candle_recovery.py',
             'signals.py', 'scan_math.py', 'scan_worker.py', 'move_path.py',
             'radar_r12.py', 'r12_dataset.py', 'spot_flow.py',
             'filters/r12.py', 'filters/r12_micro.py', 'filters/r7_live.py')
    digest = hashlib.sha256()
    for name in files:
        digest.update(name.encode() + b'\0' + (root / name).read_bytes())
    commit = None
    dirty = None
    try:
        def git(*args):
            return subprocess.run(['git', '-C', str(root), *args], capture_output=True,
                                  text=True, timeout=5, check=True).stdout.strip()
        commit = git('rev-parse', 'HEAD')
        dirty = bool(git('status', '--porcelain', '--untracked-files=normal'))
    except (OSError, subprocess.SubprocessError):
        pass
    return {'commit': commit, 'dirty': dirty, 'runtimeSha256': digest.hexdigest(),
            'runtimeHashSchema':'r7-inclusive-v1','r7Forward':os.getenv('SCANNER_R7_FORWARD','0')=='1',
            'preserveHistory': os.getenv('SCANNER_PRESERVE_HISTORY', '1') == '1'}


class RecoveryAudit:
    """Bounded, atomic latest-session diagnostics outside the historical DB."""
    def __init__(self, path, identity, started_ms=None):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.data = {'schema': AUDIT_SCHEMA, 'sessionId': uuid.uuid4().hex,
                     'startedMs': started_ms if started_ms is not None else int(time.time()*1000),
                     'source': identity, 'scans': 0, 'opportunities': 0, 'readyAll': 0, 'successful': 0,
                     'readyByTf': {}, 'missingByTf': {}, 'repairTotals': {}, 'lastScan': None,
                     'scanHistory': [], 'scanHistoryOmitted': 0, 'firstScanByClose': []}
        self.repairs = {}

    def start(self):
        """Publish the new session identity before the first completed scan."""
        with self.lock:
            self._write()

    def repair(self, symbol, result, at):
        with self.lock:
            totals = self.data['repairTotals']
            for key in ('archiveRead', 'archiveRows', 'archiveLateRows', 'archiveUsed',
                        'restRequested', 'restRows', 'restUsed'):
                totals[key] = totals.get(key, 0) + int(result.get(key, 0))
            totals['errors'] = totals.get('errors', 0) + len(result.get('errors', []))
            if len(self.repairs) < MAX_SYMBOLS or symbol in self.repairs:
                self.repairs[symbol] = dict(result, at=at)

    def scan(self, cutoff, observed, statuses, successful, *, finals=None, dispatch=None):
        with self.lock:
            d = self.data
            d['scans'] += 1
            d['opportunities'] += len(statuses)
            d['successful'] += successful
            d['wsFinalCounters'] = finals or {}
            d['recoveryDispatch'] = dispatch or {}
            ready = sum(all(v['reason'] == 'READY' for v in tfs.values()) for tfs in statuses.values())
            d['readyAll'] += ready
            scan_ready = {}
            scan_missing = {}
            ws_final = {}
            archive_late = 0
            for tfs in statuses.values():
                for tf, item in tfs.items():
                    if item['reason'] == 'READY':
                        d['readyByTf'][tf] = d['readyByTf'].get(tf, 0) + 1
                        scan_ready[tf] = scan_ready.get(tf, 0) + 1
                    else:
                        counts = d['missingByTf'].setdefault(tf, {})
                        reason = item['reason']
                        counts[reason] = counts.get(reason, 0) + 1
                        local = scan_missing.setdefault(tf, {})
                        local[reason] = local.get(reason, 0) + 1
                    if tf == '5m':
                        final = item.get('wsFinal', 'MISSING')
                        ws_final[final] = ws_final.get(final, 0) + 1
                        archive_late += item.get('archiveLate', 0)
            d['scanHistory'].append({'cutoffMs': cutoff, 'observedMs': observed,
                'denominator': len(statuses), 'readyAll': ready, 'successful': successful,
                'readyByTf': scan_ready, 'missingByTf': scan_missing,
                'wsFinal5m': ws_final, 'archiveLate5m': archive_late})
            # Measure one first pass per distinct close, independent of the
            # many subsequent reuses. The initial cutoff may predate startup.
            first = d['firstScanByClose']
            if not first or cutoff > first[-1]['cutoffMs']:
                first.append(dict(d['scanHistory'][-1], ageMs=observed-cutoff,
                                  afterLaunch=cutoff>=d['startedMs']))
                del first[:-SCAN_HISTORY_LIMIT]
            if len(d['scanHistory']) > SCAN_HISTORY_LIMIT:
                del d['scanHistory'][:-SCAN_HISTORY_LIMIT]
            d['scanHistoryOmitted'] = d['scans'] - len(d['scanHistory'])
            symbols = {s: {'timeframes': tfs, 'lastRepair': self.repairs.get(s)}
                       for s, tfs in list(statuses.items())[:MAX_SYMBOLS]}
            d['lastScan'] = {'cutoffMs': cutoff, 'observedMs': observed,
                             'denominator': len(statuses), 'readyAll': ready,
                             'successful': successful, 'symbolsTruncated': len(statuses) > MAX_SYMBOLS,
                             'symbols': symbols}
            self._write()

    def _write(self):
        # Retain exact aggregates if an unusually large universe exceeds the cap.
        payload = json.dumps(self.data, separators=(',', ':'), allow_nan=False).encode('utf-8')
        if len(payload) > AUDIT_LIMIT and self.data['lastScan']:
            self.data['lastScan']['symbols'] = {}
            self.data['lastScan']['symbolsTruncated'] = True
            payload = json.dumps(self.data, separators=(',', ':'), allow_nan=False).encode('utf-8')
        if len(payload) > AUDIT_LIMIT:
            raise ValueError('candle recovery audit exceeds limit')
        tmp = self.path.with_name(self.path.name + '.tmp')
        try:
            tmp.write_bytes(payload)
            os.replace(tmp, self.path)
        finally:
            if tmp.exists():
                tmp.unlink()
