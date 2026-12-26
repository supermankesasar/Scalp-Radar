"""Bounded R08 paper outcomes for a portable, session-specific daily export."""
import json
from collections import Counter, defaultdict
from decimal import Decimal
from candle_recovery import valid_kline

from move_path import COST_PP, GOLD, HORIZONS, MINUTE, STATES, classify, path5

EVENT_LIMIT=256
TARGETS=(3,5,8,10)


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


def minute_number(index):
    return index+1 if index is not None else None


def portable_r08(db, runtime, freeze):
    """Use only the existing query-only export transaction. No network or writes."""
    start=runtime['sessionStartMs']
    end=runtime['lastScanMs']
    if (not runtime.get('matchingProcessStart') or not runtime.get('commit')
            or not end or not start<=end<=freeze):
        raise ValueError('unverified R08 session')
    since=max(start,freeze-24*60*MINUTE)
    found=db.execute("""
        SELECT e.symbol,e.direction,e.started_at,e.baseline_time,
               json_extract(r.payload,'$.contractType'),json_extract(r.payload,'$.underlyingType')
        FROM events e LEFT JOIN research_snapshots r
          ON r.symbol=e.symbol AND r.candle_time=e.baseline_time
          AND r.recorded_at BETWEEN ? AND e.started_at
        WHERE e.filter_id='R08_MULTI_CORE' AND e.started_at BETWEEN ? AND ?
          AND e.baseline_time>=? AND e.baseline_time<e.started_at
        ORDER BY e.started_at DESC,e.id DESC LIMIT ?
        """,(start,since,end,start,EVENT_LIMIT+1)).fetchall()
    totals=defaultdict(Counter)
    events=[]
    for symbol,side,decision,cutoff,contract,underlying in found[:EVENT_LIMIT]:
        if side not in ('UP','DOWN'):
            raise ValueError('unknown R08 direction')
        group=classify(symbol,contract,underlying) if contract and underlying else 'UNKNOWN'
        bucket='FOCUS' if group in ('CRYPTO','GOLD') else group
        first=(decision//MINUTE+1)*MINUTE
        bars={}
        for stamp,raw in db.execute("""
            SELECT source_ts,payload FROM market_observations
            WHERE kind='kline_1m' AND symbol=? AND source_ts BETWEEN ? AND ?
             AND received_at>source_ts AND received_at<=?
            ORDER BY source_ts LIMIT 60""",(symbol,first+MINUTE-1,min(freeze,first+60*MINUTE-1),freeze)):
            bar=json.loads(raw)
            if valid_kline(bar,MINUTE) and bar[6]==stamp:
                bars[int(bar[0])]=tuple(Decimal(str(x)) for x in bar[1:5])
        event=dict(symbol=symbol,side=side,group=group,cutoffMs=cutoff,decisionMs=decision,
                   referenceMs=first,referenceOpen=str(bars[first][0]) if first in bars else None,
                   horizons={})
        for h in HORIZONS:
            result=path_outcome(bars,decision,h,freeze)
            c=totals[bucket,h]
            tally(c,result,side)
            if isinstance(result,str):
                event['horizons'][str(h)]=result
                continue
            opposite='DOWN' if side=='UP' else 'UP'
            base=bars[first][0]
            change=(bars[first+(h-1)*MINUTE][3]-base)*100*(1 if side=='UP' else -1)
            profile=None
            if result[side][5] is not None:
                profile=path5([bars[first+i*MINUTE] for i in range(h)],side)
                c[profile['state']]+=1
                if profile['delayedNetPct'] is not None:
                    c['delayedObserved']+=1
                    c['delayedNetSum']+=profile['delayedNetPct']
                    c['delayedPositive']+=int(profile['delayedNetPct']>0)
            c['endAt5']+=int(change>=5*base)
            c['touch5ThenNegative']+=int(result[side][5] is not None and change<0)
            event['horizons'][str(h)]=dict(path5=profile,touchMinute=[minute_number(result[side][n]) for n in TARGETS],
                adverse3Minute=minute_number(result[opposite][3]),grossEndPct=round(float(change/base),6))
        events.append(event)
    summary=[]
    for (group,h),c in sorted(totals.items()):
        if sum(c[key] for key in STATES)!=c['touch5']:
            raise ValueError('5% state counts do not reconcile')
        summary.append(dict(group=group,horizon=h,total=c['total'],observed=c['observed'],
            states5={key:c[key] for key in STATES},delayedObserved=c['delayedObserved'],
            delayedPositive=c['delayedPositive'],
            meanDelayedNetPct=round(c['delayedNetSum']/c['delayedObserved'],6) if c['delayedObserved'] else None,
            gapped=c['gapped'],pending=c['pending'],touch=[c[f'touch{n}'] for n in TARGETS],
            first=[c[f'first{n}'] for n in TARGETS],ambiguous=[c[f'ambiguous{n}'] for n in TARGETS],
            endAt5=c['endAt5'],touch5ThenNegative=c['touch5ThenNegative']))
    return dict(schema='r08-session-reach-v1',commit=runtime['commit'],sessionStartMs=start,
                path5Version=1,confirmationCloses=2,delayMinutes=1,assumedCostPp=float(COST_PP),
                fromMs=since,throughDecisionMs=end,freezeMs=freeze,eventLimit=EVENT_LIMIT,
                truncated=len(found)>EVENT_LIMIT,targetsPct=list(TARGETS),summary=summary,events=events,
                note='Newest R08 alerts in the session within 24h. FOCUS is crypto and gold. '
                     'Next whole minute open, full native paths, 1-based minutes. First excludes '
                     'same-minute ties with adverse 3%. HELD requires two final consecutive closes '
                     'at 5%. Delayed scenario uses the open one minute after confirmation and '
                     'subtracts 0.20 percentage points at horizon. Observations can overlap. No actual fills.')
