"""Read-only, session-bounded target reach from actual decisions and native 1m OHLC."""
import argparse
import hashlib
import json
import sqlite3
import sys
import time
import zipfile
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from candle_recovery import valid_kline
from research.python_wasp.universe_v3 import GOLD

MINUTE = 60_000
TARGETS = (3, 5, 8, 10)
HORIZONS = (15, 30, 60)


def classify(symbol, contract, underlying):
    if symbol in GOLD and contract in ('PERPETUAL', 'TRADIFI_PERPETUAL'):
        return 'GOLD'
    if contract == 'PERPETUAL' and underlying in ('COIN', 'CRYPTO'):
        return 'CRYPTO'
    return 'OTHER'


def path_outcome(bars, decision, horizon, freeze):
    # Start with the next complete minute. Never use high/low of the decision bar.
    first = (decision // MINUTE + 1) * MINUTE
    if first + horizon * MINUTE - 1 > freeze:
        return 'pending'
    path = [bars.get(first+i*MINUTE) for i in range(horizon)]
    if None in path:
        return 'gapped'
    base = path[0][0]
    hits = {}
    for direction, col, sign in (('UP', 1, 1), ('DOWN', 2, -1)):
        # Integer percent comparisons on Decimal prices include exact touches.
        distances = [(bar[col]-base)*sign*100 for bar in path]
        hits[direction] = {target: next((i for i,d in enumerate(distances) if d >= base*target), None)
                           for target in TARGETS}
    return hits


def tally(counts, result, direction):
    counts['total'] += 1
    if isinstance(result, str):
        counts[result] += 1
        return
    counts['observed'] += 1
    for target in TARGETS:
        if direction == 'ANY':
            if any(result[d][target] is not None for d in ('UP','DOWN')):
                counts[f'touch{target}'] += 1
            continue
        hit = result[direction][target]
        adverse = result['DOWN' if direction=='UP' else 'UP'][3]
        if hit is not None:
            counts[f'touch{target}'] += 1
            if adverse is None or hit < adverse:
                counts[f'first{target}'] += 1
            elif hit == adverse:
                counts[f'ambiguous{target}'] += 1
            else:
                counts[f'adverseBefore{target}'] += 1


def fetch_public(events, freeze):
    """One bounded public historical USD-M query per distinct R08 focus symbol."""
    if (freeze+1)%MINUTE or freeze>=int(time.time()*1000):
        raise ValueError('expected a past UTC minute end')
    starts=defaultdict(list)
    for s,decision,_ in events:
        starts[s].append((decision//MINUTE+1)*MINUTE)
    data={}
    for symbol in sorted(starts):
        first=min(starts[symbol])
        end=min(freeze,max(starts[symbol])+max(HORIZONS)*MINUTE-1)
        count=(end+1-first)//MINUTE
        if not 0<count<=1500:
            raise ValueError('outside bounded one-query range')
        query=urlencode(dict(symbol=symbol,interval='1m',startTime=first,endTime=end,limit=count))
        with urlopen('https://fapi.binance.com/fapi/v1/klines?'+query,timeout=20) as r:
            data[symbol]=json.load(r)
        time.sleep(.8)
    return {'freeze':freeze,'rows':data}


def followup(public, events, prices, freeze):
    """Retrospective prices only. Never merge refetched bars with as-of evidence."""
    later=public['freeze']
    if later<freeze or (later+1)%MINUTE:
        raise ValueError('require a later closed minute boundary')
    wanted={s for s,_,_ in events}
    if set(public['rows'])!=wanted:
        raise ValueError('incomplete R08 symbol census')
    overlap=0
    data=defaultdict(dict)
    digest=hashlib.sha256()
    for symbol in sorted(wanted):
        for bar in public['rows'][symbol]:
            if not valid_kline(bar, MINUTE) or bar[6]>later or bar[0] in data[symbol]:
                raise ValueError('invalid follow-up candle')
            ohl=tuple(Decimal(str(x)) for x in bar[1:4])
            old=prices[symbol].get(bar[0])
            if old is not None:
                if ohl!=old:
                    raise ValueError('public vs archive price discrepancy')
                overlap+=1
            digest.update(json.dumps([symbol,bar],separators=(',',':')).encode())
            data[symbol][bar[0]]=(*ohl,Decimal(str(bar[4])))
    cells=[]
    for at in (freeze,later):
        for h in HORIZONS:
            for side in ('UP','DOWN'):
                c=Counter()
                endpoints=[]
                for symbol,decision,direction in events:
                    if side!=direction:
                        continue
                    outcome=path_outcome(data[symbol],decision,h,at)
                    tally(c,outcome,direction)
                    if isinstance(outcome,dict):
                        first=(decision//MINUTE+1)*MINUTE
                        start=data[symbol][first][0]
                        finish=data[symbol][first+(h-1)*MINUTE][3]
                        change=(finish-start)*100*(1 if direction=='UP' else -1)
                        endpoints.append(change/start)
                        c['endAt5']+=int(change>=5*start)
                        c['reversed5']+=int(outcome[side][5] is not None and change<0)
                if c['gapped']:
                    raise ValueError('incomplete follow-up path')
                cells.append(dict(asOfMs=at,horizon=h,side=side,total=c['total'],observed=c['observed'],
                                  pending=c['pending'],touch=[c[f'touch{i}'] for i in TARGETS],
                                  endAt5=c['endAt5'],touch5ThenNegative=c['reversed5'],
                                  meanGrossEndPct=round(float(sum(endpoints)/len(endpoints)),6) if endpoints else None,
                                  first=[c[f'first{i}'] for i in TARGETS],
                                  ambiguous=[c[f'ambiguous{i}'] for i in TARGETS]))
    return dict(symbols=len(wanted),events=len(events),rows=sum(map(len,data.values())),
                overlappingOpenHighLow=overlap,rowsSha256=digest.hexdigest(),cells=cells,
                source='Binance USD-M 1m refetch, after decisions. Research only. No DB writes.')


def analyze(db, session, freeze, public=None):
    start = session['startedMs']
    end = session['lastScan']['observedMs']
    if not start < end <= freeze:
        raise ValueError('invalid session window')
    census = set(session['lastScan']['symbols'])
    if session['lastScan']['symbolsTruncated'] or len(census)!=session['lastScan']['denominator']:
        raise ValueError('incomplete census')
    prices = defaultdict(dict)
    digest = hashlib.sha256()
    rejected = 0
    for symbol,stamp,received,payload in db.execute("""
            SELECT symbol,source_ts,received_at,payload FROM market_observations
            WHERE kind='kline_1m' AND source_ts BETWEEN ? AND ? AND received_at<=?
            ORDER BY source_ts,symbol""",(start,freeze,freeze)):
        if symbol not in census:
            continue
        bar = json.loads(payload)
        if not valid_kline(bar, MINUTE) or bar[6]!=stamp or received<=stamp:
            rejected += 1
            continue
        prices[symbol][int(bar[0])] = tuple(Decimal(str(x)) for x in bar[1:4])
        digest.update(json.dumps([symbol,stamp,received,bar],separators=(',',':')).encode())
    labels = {}
    decisions = []
    prelaunch = 0
    for symbol,cut,recorded,payload in db.execute("""
            SELECT symbol,candle_time,recorded_at,payload FROM research_snapshots
            WHERE recorded_at BETWEEN ? AND ? ORDER BY recorded_at,symbol""",(start,end)):
        row = json.loads(payload)
        if symbol not in census or row['lastClosed5m']!=cut or row['symbol']!=symbol:
            raise ValueError('snapshot outside session universe')
        cohort = classify(symbol,row.get('contractType'),row.get('underlyingType'))
        if labels.setdefault(symbol,cohort)!=cohort:
            raise ValueError('inconsistent cohort')
        decision = max(row['computedAt'],recorded)
        if cut < start:
            prelaunch += 1
        elif cut < decision <= end:
            decisions.append(('SNAPSHOT',symbol,decision,'ANY'))
        else:
            raise ValueError('misaligned snapshot')
    for table, stamp, cut, strategy in (
            ('events','started_at','baseline_time','filter_id'),
            ('r12_entries','decision','cutoff','rule')):
        for symbol,decision,direction,rule in db.execute(
                f'SELECT symbol,{stamp},direction,{strategy} FROM {table} '
                f'WHERE {stamp} BETWEEN ? AND ? AND {cut}>=? AND {cut}<{stamp} '
                f'ORDER BY {stamp},symbol,direction,{strategy}',(start,end,start)):
            if symbol not in census or direction not in ('UP','DOWN'):
                raise ValueError('unmatched event')
            decisions.append((rule,symbol,decision,direction))

    # End the query-only snapshot before computation or optional network I/O.
    db.rollback()
    totals = defaultdict(Counter)
    hits5 = defaultdict(Counter)
    paths = {}
    for rule,symbol,decision,direction in decisions:
        cohort = labels.get(symbol,'UNKNOWN')
        group = 'FOCUS' if cohort in ('CRYPTO','GOLD') else cohort
        for horizon in HORIZONS:
            key = (symbol,decision//MINUTE,horizon)
            if key not in paths:
                paths[key] = path_outcome(prices[symbol],decision,horizon,freeze)
            result = paths[key]
            for side in (('ANY','UP','DOWN') if direction=='ANY' else (direction,)):
                cell = (group,rule,horizon,side)
                tally(totals[cell],result,side)
                if side=='ANY' and isinstance(result,dict) and any(v[5] is not None for v in result.values()):
                    hits5[cell][symbol] += 1

    rows = []
    for cell,c in sorted(totals.items()):
        if c['observed']+c['gapped']+c['pending']!=c['total']:
            raise ValueError('inconsistent outcomes')
        group,rule,horizon,side = cell
        rows.append(dict(cohort=group,rule=rule,horizon=horizon,side=side,
                         total=c['total'],pending=c['pending'],gapped=c['gapped'],observed=c['observed'],
                         touch=[c[f'touch{i}'] for i in TARGETS],
                         **({'symbolsTouch5':len(hits5[cell]),'largestSymbolCount5':max(hits5[cell].values(),default=0)}
                            if side=='ANY' else dict(first=[c[f'first{i}'] for i in TARGETS],
                                                    ambiguous=[c[f'ambiguous{i}'] for i in TARGETS]))))
    report=dict(startMs=start,lastScanMs=end,freezeMs=freeze,source=session['source']['commit'],
                symbolCount=len(census),classifiedSymbols=dict(Counter(labels.values())),
                unknownSymbols=len(census-labels.keys()),excludedPrelaunchSnapshots=prelaunch,
                nativeMinutes=sum(map(len,prices.values())),rejectedMinutes=rejected,
                normalizedMinuteSha256=digest.hexdigest(),targetsPct=list(TARGETS),adversePct=3,
                note='Next whole minute open after decision. Complete native 1m paths only. '
                     'FOCUS uses crypto and gold among session snapshots. ANY counts either direction once. '
                     'First excludes same-minute ambiguity. Overlapping observations, no fill or profit inference.',
                cells=rows)
    if public is not None:
        events=[(s,d,side) for rule,s,d,side in decisions
                if rule=='R08_MULTI_CORE' and labels.get(s) in ('CRYPTO','GOLD')]
        if isinstance(public,int):
            public=fetch_public(events,public)
        report['r08Refetch']=followup(public,events,prices,freeze)
    return report


def run(archive, database, public=None):
    with zipfile.ZipFile(archive) as z:
        session=json.loads(z.read('candle-recovery-session.json'))
        manifest=json.loads(z.read('manifest.json'))
    runtime=manifest['runtimeSnapshot']
    if (runtime['sessionId']!=session['sessionId'] or runtime['commit']!=session['source']['commit']
            or runtime['sessionStartMs']!=session['startedMs'] or not runtime['matchingProcessStart']
            or runtime['lastScanMs']!=session['lastScan']['observedMs']):
        raise ValueError('session mismatch')
    with closing(sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        return analyze(db,session,manifest['snapshotMs'],public)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('database',type=Path)
    source=parser.add_mutually_exclusive_group()
    source.add_argument('--public',type=Path,help='Optional later USD-M 1m JSON with freeze and rows by symbol')
    source.add_argument('--refetch-end-ms',type=int,help='Public USD-M refetch through this completed minute')
    args=parser.parse_args()
    extra=json.loads(args.public.read_text(encoding='utf8')) if args.public else args.refetch_end_ms
    print(json.dumps(run(args.archive,args.database,extra),separators=(',',':')))
