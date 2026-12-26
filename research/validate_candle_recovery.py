"""Replay native public 5m klines through the recovery path.

Use --input with a captured JSON file or --fetch for a fresh public REST sample.
Faults, archive receipts and REST responses are simulated. This is not a WS
uptime, trading-edge or full-universe test.
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from candle_recovery import GRACE_MS, STEP, WINDOW, repair_window, valid_kline
from scan_math import indicators, parse_klines
from stream_engine import StreamEngine, close_at

SYMBOLS = ('BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'XRPUSDT', 'DOGEUSDT', 'LINKUSDT')


def ms():
    return int(time.time()*1000)


def fetch_samples():
    samples = []
    for symbol in SYMBOLS:
        query = urlencode({'symbol':symbol, 'interval':'5m', 'limit':320})
        req = Request('https://fapi.binance.com/fapi/v1/klines?'+query,
                      headers={'User-Agent':'ScalpRadar-recovery-validation/1.0'})
        with urlopen(req, timeout=20) as response:
            rows = json.load(response)
        samples.append({'symbol':symbol, 'receivedMs':ms(), 'rows':rows})
        time.sleep(.8)
    return {'source':'Binance public USD-M REST', 'capturedAtMs':ms(), 'samples':samples}


class ReplayArchive:
    def __init__(self, records):
        self.records = dict(records)

    def cached_range(self, symbol, tf, first, last, observed):
        return [(row, received) for t,(row,received) in sorted(self.records.items())
                if first <= t <= last and t <= received <= observed]

    def put(self, kind, symbol, items, received):
        for t,row in items:
            self.records.setdefault(t, (row, received))


def replay(sample, scenario):
    now = int(sample['receivedMs'])
    end = close_at(now-GRACE_MS, STEP)
    rows = [r for r in sample['rows'] if valid_kline(r) and int(r[6]) <= end][-WINDOW:]
    expected = list(range(end-(WINDOW-1)*STEP, end+1, STEP))
    if [int(r[6]) for r in rows] != expected:
        raise ValueError(sample['symbol']+': incomplete or invalid source window')
    symbol = sample['symbol']
    holes = {'tail':{WINDOW-1}, 'scattered':{2,6,54,105,205,307},
             'mixed_archive':{2,6,54,105,205,WINDOW-1},
             'unavailable':{WINDOW-1}}[scenario]
    engine = StreamEngine()
    engine.set_symbols({symbol})
    engine.seed(symbol, '5m', [r for i,r in enumerate(rows) if i not in holes], now, source='rest')
    archive = ReplayArchive({int(rows[i][6]):(rows[i], now-1 if i in (2,54) else now+60000)
                             for i in holes}) if scenario=='mixed_archive' else None
    calls = []
    def fetch(params):
        calls.append(dict(params))
        if scenario=='unavailable':
            return []
        return [r for r in rows if int(r[0]) >= params['startTime'] and int(r[6]) <= params['endTime']]
    used_archive = used_rest = 0
    for _ in range(WINDOW):
        result = repair_window(engine, archive, fetch, symbol, now, lambda:now)
        used_archive += result['archiveUsed']; used_rest += result['restUsed']
        if result['remaining']==0 or not (result['archiveUsed'] or result['restUsed']):
            break
    restored = engine.candles(symbol, '5m', WINDOW, now-GRACE_MS, observed_at=now)
    parity = restored == rows
    indicator_parity = bool(restored) and indicators(parse_klines(restored, now-GRACE_MS)) == indicators(parse_klines(rows, now-GRACE_MS))
    fake_ws = engine.receipt(symbol, '5m', end) is not None
    expected_ready = scenario != 'unavailable'
    passed = (parity == expected_ready and indicator_parity == expected_ready and not fake_ws
              and (expected_ready or result['remaining']==1))
    return {'symbol':symbol, 'scenario':scenario, 'initialMissing':len(holes),
            'restCalls':len(calls), 'requestedSlots':sum(p['limit'] for p in calls),
            'archiveUsed':used_archive, 'restUsed':used_rest, 'remaining':result['remaining'],
            'rawParity':parity, 'indicatorParity':indicator_parity, 'fakeWsReceipt':fake_ws, 'pass':passed}


def main():
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--input', type=Path)
    source.add_argument('--fetch', action='store_true')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    raw = args.input.read_bytes() if args.input else None
    data = json.loads(raw) if raw else fetch_samples()
    if not data.get('samples'):
        raise ValueError('no samples')
    results = [replay(s, scenario) for s in data['samples']
               for scenario in ('tail','scattered','mixed_archive','unavailable')]
    report = {'source':data.get('source'), 'capturedAtMs':data.get('capturedAtMs'),
              'inputSha256':hashlib.sha256(raw or json.dumps(data, separators=(',',':')).encode()).hexdigest(),
              'symbols':len(data['samples']), 'scenarios':len(results),
              'passed':sum(r['pass'] for r in results), 'results':results,
              'limits':'Real closed 5m input. Faults, archive receipts and REST responses are simulated. No live WS or signal validation.'}
    out = json.dumps(report, indent=2)
    if args.output:
        args.output.write_text(out+'\n', encoding='utf-8')
    print(out)
    return 0 if all(r['pass'] for r in results) else 1


if __name__=='__main__':
    sys.exit(main())
