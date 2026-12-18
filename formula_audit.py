"""Reproduce fixed-horizon outcomes using only the CSVs included in a DETAIL ZIP."""
import csv
import io
import json
import math
from collections import Counter, defaultdict, deque
from decimal import Decimal

from move_path import COST_PP, MINUTE

HORIZONS = (5, 15, 30, 60)
COUNTS = ('decisions', 'pending', 'incomplete', 'observed', 'touch5', 'first5',
          'tie5', 'end5', 'positiveNet', 'ledgerObserved', 'compared', 'mismatched')
EXTRA_COUNTS = ('positiveGross', 'adverseTouch5', 'bothTouch5', 'firstFavorable5vs5',
                'firstAdverse5vs5', 'tie5vs5', 'endAdverse5')


def results(window, entry, side):
    """A gap invalidates that horizon and every longer horizon. Do not fill it."""
    sign = 1 if side == 'UP' else -1
    base = window[0][1]
    best = worst = 0
    hit = adverse = adverse5 = None
    out = {}
    for i, (opened, _, high, low, close) in enumerate(window, 1):
        if opened != entry + (i-1)*MINUTE:
            break
        best = max(best, ((high if sign == 1 else low)-base)*sign*100)
        worst = min(worst, ((low if sign == 1 else high)-base)*sign*100)
        if hit is None and best >= 5*base:
            hit = i
        if adverse is None and worst <= -3*base:
            adverse = i
        if adverse5 is None and worst <= -5*base:
            adverse5 = i
        if i in HORIZONS:
            gross = (close-base)*sign*100/base
            out[i] = (gross, best/base, worst/base, hit, adverse, adverse5)
    return out


def replay(archive, sections, now):
    """Read the descending minute stream once. Keep at most 60 bars per symbol."""
    sources = ('events', 'r12', 'candles_1m')
    info = dict(status='ok', horizonsMinutes=HORIZONS, assumedCostPp=float(COST_PP),
                invalidDecisions=0, sources={k: sections[k]['status'] for k in sources},
                notes=[
                    'Rolling 24h. One event or R12 entry ID per horizon. R12 includes all asset types. '
                    'Version UNKNOWN means it was not recorded. An entry can overlap other entries.',
                    'Directional gross from the first whole minute open after decision to the last close. '
                    'Net subtracts the assumed round-trip cost in percentage points. No actual fills.',
                    'Observed requires every closed minute. Pending has not matured. Incomplete means missing '
                    'from this ZIP, including truncation. Means and positiveNet use observed only.',
                    'touch5 uses high/low. first5 requires a touch before adverse 3%. tie5 is same-bar ambiguity. '
                    'end5 uses the final close. No stop or target is applied to the return.',
                    'adverseTouch5 is a 5% adverse excursion. bothTouch5 counts both barriers, '
                    'firstFavorable5vs5 and firstAdverse5vs5 count exclusive first touches, '
                    'tie5vs5 is same-minute ambiguity at symmetric 5% barriers. '
                    'endAdverse5 uses the final close. positiveGross excludes zero.',
                    'Compared checks R12 recorded gross/MFE/MAE against replay within 0.000001 percentage points. '
                    'Events use a different live rule and are not compared. Counts are not independent trials.'
                ])
    if any(info['sources'][k] not in ('ok', 'empty') or sections[k]['invalid'] for k in sources):
        info['status'] = 'partial'

    def rows(key):
        name = sections[key].get('file')
        if name:
            with archive.open(name) as raw, io.TextIOWrapper(raw, encoding='utf-8', newline='') as stream:
                yield from csv.DictReader(stream)

    # Only use candidate versions from the exact baseline already recorded
    # when the alert started. Never attach today's code version to a past event.
    events = list(rows('events'))
    wanted = {(r['symbol'], r['baseline_time']) for r in events}
    versions = {}
    if wanted and sections.get('technical', {}).get('file'):
        for snap in rows('technical'):
            anchor = snap['symbol'], snap['closeMs']
            if anchor not in wanted or not snap.get('researchCandidates'):
                continue
            try:
                tags = json.loads(snap['researchCandidates'])
            except ValueError:
                continue
            for tag in tags if isinstance(tags, list) else ():
                if isinstance(tag, dict) and tag.get('version'):
                    key = (*anchor, tag.get('id'), tag.get('direction'))
                    versions[key] = int(snap['recordedMs']), str(tag['version'])
    for row in events:
        key = (row['symbol'], row['baseline_time'], row['filter_id'], row['direction'])
        if key in versions and versions[key][0] <= int(row['started_at']):
            row['version'] = versions[key][1]

    # A left join repeats an R12 entry once for each available horizon.
    waiting = defaultdict(dict)
    symbols = set()
    for source in ('events', 'r12'):
        shadow = source == 'r12'
        for row in (rows(source) if shadow else events):
            decision = int(row['decision' if shadow else 'started_at'])
            cutoff = int(row['cutoff' if shadow else 'baseline_time'])
            entry = (decision//MINUTE+1)*MINUTE
            side, symbol = row['direction'], row['symbol']
            if (side not in ('UP','DOWN') or not cutoff < decision <= now or
                    (shadow and int(row['entry_at']) != entry)):
                info['invalidDecisions'] += 1
                info['status'] = 'partial'
                continue
            key = (source, row['rule' if shadow else 'filter_id'], row.get('version') or 'UNKNOWN',
                   row.get('assetGroup') or 'ALL', side)
            ledger = waiting[symbol, entry].setdefault((key, row['id']), {})
            symbols.add(symbol)
            if shadow and row['state'] == 'OBSERVED' and row['horizon']:
                ledger[int(row['horizon'])] = tuple(float(row[k]) for k in ('gross','mfe','mae'))

    totals = defaultdict(Counter)
    coins = defaultdict(set)

    def score(symbol, entry, decisions, window):
        by_side = {}
        for (key, _), ledger in decisions.items():
            side = key[-1]
            if side not in by_side:
                by_side[side] = results(window, entry, side) if window else {}
            for h in HORIZONS:
                group = (*key, h)
                c = totals[group]
                c['decisions'] += 1
                c['ledgerObserved'] += h in ledger
                if entry+h*MINUTE-1 > now:
                    c['pending'] += 1
                    continue
                if h not in by_side[side]:
                    c['incomplete'] += 1
                    continue
                gross, mfe, mae, hit, adverse, adverse5 = by_side[side][h]
                coins[group].add(symbol)
                c['observed'] += 1
                c['gross'] += gross
                c['mfe'] += mfe
                c['mae'] += mae
                c['positiveNet'] += gross > COST_PP
                c['end5'] += gross >= 5
                c['positiveGross'] += gross > 0
                c['endAdverse5'] += gross <= -5
                c['adverseTouch5'] += adverse5 is not None
                c['bothTouch5'] += hit is not None and adverse5 is not None
                c['firstFavorable5vs5'] += hit is not None and (adverse5 is None or hit < adverse5)
                c['firstAdverse5vs5'] += adverse5 is not None and (hit is None or adverse5 < hit)
                c['tie5vs5'] += hit is not None and hit == adverse5
                if hit is not None:
                    c['touch5'] += 1
                    c['first5'] += adverse is None or hit < adverse
                    c['tie5'] += hit == adverse
                if h in ledger:
                    c['compared'] += 1
                    c['mismatched'] += any(not math.isclose(float(a), b, abs_tol=1e-6, rel_tol=0)
                                           for a,b in zip((gross,mfe,mae),ledger[h]))

    cache = defaultdict(lambda: deque(maxlen=max(HORIZONS)))
    if waiting:
        for bar in rows('candles_1m'):
            sym = bar['symbol']
            if sym not in symbols:
                continue
            stamp = int(bar['openMs'])
            window = cache[sym]
            window.appendleft((stamp, *(Decimal(bar[k]) for k in ('open','high','low','close'))))
            batch = waiting.pop((sym, stamp), None)
            if batch:
                score(sym, stamp, batch, window)
            if not waiting:
                break
    for (sym, entry), batch in waiting.items():
        score(sym, entry, batch, None)

    info['rows'] = len(totals)
    if not totals:
        if info['status'] == 'ok':
            info['status'] = 'empty'
        return None, info
    buf = io.StringIO(newline='')
    writer = csv.writer(buf, lineterminator='\n')
    writer.writerow(['source','formula','version','assetGroup','direction','minutes',*COUNTS,
                     'observedSymbols','meanGrossPct','meanNetPct','meanMfePct','meanMaePct', *EXTRA_COUNTS])
    for group, c in sorted(totals.items()):
        n = c['observed']
        means = [None]*4
        if n:
            means = [round(float(x/n), 6) for x in
                     (c['gross'], c['gross']-COST_PP*n, c['mfe'], c['mae'])]
        writer.writerow([*group, *(c[k] for k in COUNTS), len(coins[group]), *means, *(c[k] for k in EXTRA_COUNTS)])
    return buf.getvalue().encode('utf-8'), info
