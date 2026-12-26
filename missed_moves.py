"""Offline census of directional 5% opportunities in disjoint clock windows.

All input comes from the exact DETAIL archive. The census is diagnostic: the
future extreme selects an outcome, never a feature or a live entry.
"""
import argparse
import csv
import io
import json
import zipfile
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from move_path import MINUTE, classify, path5
from precursor_study import Study, features as precursor_features

HORIZONS = (15, 30, 60)
LEAD_MS = 10 * MINUTE
FRESH_MS = 8 * MINUTE
TARGET = Decimal('0.05')
ADVERSE = Decimal('0.03')


def rows(archive, section):
    if not section.get('file'):
        return
    with archive.open(section['file']) as raw, io.TextIOWrapper(raw, encoding='utf-8', newline='') as stream:
        yield from csv.DictReader(stream)


def first_touch(path, side):
    """A same-minute adverse/target tie has unknown ordering."""
    base = path[0][0]
    target_price = base*(1+TARGET if side=='UP' else 1-TARGET)
    adverse_price = base*(1-ADVERSE if side=='UP' else 1+ADVERSE)
    target = adverse = None
    for j, (_, high, low, _) in enumerate(path):
        if side == 'UP':
            reach, risk = high >= target_price, low <= adverse_price
        else:
            reach, risk = low <= target_price, high >= adverse_price
        if reach and target is None:
            target = j
        if risk and adverse is None:
            adverse = j
        if target is not None and adverse is not None:
            break
    return target, adverse


def decision_slice(index, symbol, side, anchor, touch_open):
    """A decision inside the touch minute cannot earn a before-touch match."""
    times = index.get((symbol, side), ())
    begin = bisect_left(times, anchor-LEAD_MS)
    before = bisect_left(times, touch_open)
    # Decision exactly at the window open is too late for that minute's open.
    pre = bisect_left(times, anchor)
    if pre > begin:
        return 'before_window'
    if before > pre:
        return 'during_before_touch'
    return 'missed'


def census(archive, sections, freeze):
    # The root manifest is written before the detailed export. Never infer a
    # live session from rolling archive timestamps alone.
    runtime = json.loads(archive.read('manifest.json')).get('runtimeSnapshot', {}) if 'manifest.json' in archive.namelist() else {}
    session_start, session_end = runtime.get('sessionStartMs'), runtime.get('lastScanMs')
    matched = (runtime.get('matchingProcessStart') is True and bool(runtime.get('commit'))
               and type(session_start) is int and type(session_end) is int
               and 0 <= session_start <= session_end <= freeze)
    study = Study(session_start if matched else None,session_end if matched else None)
    required = ('candles_1m', 'technical', 'events', 'r12')
    sources = {k: sections.get(k, {}).get('status', 'unavailable') for k in required}
    usable = lambda k: sources[k] in ('ok', 'empty') and not sections[k].get('invalid')
    if not all(usable(k) for k in required):
        return dict(schema='scalp-radar-missed-moves-v1', snapshotMs=freeze,
                    status='partial_sources', sources=sources,
                    note='Complete source sections required to distinguish absence from truncation.')
    tech = defaultdict(list)
    for r in rows(archive, sections['technical']):
        t, cut = int(r['recordedMs']), int(r['closeMs'])
        if not cut < t <= freeze:
            continue
        meta = (classify(r['symbol'],r.get('contractType'),r.get('underlyingType'))
                if r.get('contractType') and r.get('underlyingType') else 'UNKNOWN')
        try:
            reasons = json.loads(r.get('promotionReasons') or '{}')
        except ValueError:
            reasons = {}
        tech[r['symbol']].append((t, cut, meta, reasons if isinstance(reasons,dict) else {},precursor_features(r)))
    tech_times = {}
    for sym, items in tech.items():
        items.sort(key=lambda x:(x[0],x[1]))
        tech_times[sym] = [r[0] for r in items]

    live, shadow = defaultdict(set), defaultdict(set)
    # R08 is the dashboard filter identifier; do not treat older or other
    # engines as an R08 match. R12 can have repeated horizon rows per ID.
    for r in rows(archive, sections['events']):
        if r['filter_id']=='R08_MULTI_CORE' and r['direction'] in ('UP','DOWN'):
            live[r['symbol'],r['direction']].add(int(r['started_at']))
    for r in rows(archive, sections['r12']):
        if r['direction'] in ('UP','DOWN'):
            shadow[r['symbol'],r['direction']].add(int(r['decision']))
    live = {k:sorted(v) for k,v in live.items()}
    shadow = {k:sorted(v) for k,v in shadow.items()}

    counts = defaultdict(Counter)
    missed_reasons = defaultdict(Counter)
    contributors = defaultdict(set)
    # Export orders by closeMs descending across symbols. Accumulate one
    # block per symbol per horizon. Reject any malformed or unordered stream.
    pending = {}
    previous = None

    def finish(sym,h,start,bars):
        items = tech.get(sym,())
        i = bisect_right(tech_times.get(sym,()), start)-1
        t,cut,group,reasons,feature = items[i] if i>=0 else (None,None,'UNKNOWN',{},None)
        group = 'FOCUS' if group in ('CRYPTO','GOLD') else group
        keys = [('rolling_24h',group,h)]
        if matched and start >= session_start+15*MINUTE and start+h*MINUTE-1<=session_end:
            keys.append(('steady_session',group,h))
        c = Counter()
        why = Counter()
        touched = False
        def accumulate():
            for key in keys:
                counts[key].update(c)
                missed_reasons[key].update(why)
                if touched:
                    contributors[key].add(sym)
        c['windowsWithData'] += 1
        if start+h*MINUTE-1 > freeze:
            c['pending'] += 1
            accumulate()
            return
        if len(bars)!=h or any(b[0]!=start+j*MINUTE for j,b in enumerate(reversed(bars))):
            c['incomplete'] += 1
            accumulate()
            return
        c['complete'] += 1
        if t is not None and start-cut<=FRESH_MS and start-t<=FRESH_MS:
            c['freshTechnical'] += 1
        path = [b[1] for b in reversed(bars)]
        for side in ('UP','DOWN'):
            hit, adverse = first_touch(path,side)
            # This is an offline hypothetical at the window OPEN, not an
            # actual alert. Do not use a snapshot stamped at the open itself.
            if group=='FOCUS' and t is not None and t<start and start-cut<=FRESH_MS and start-t<=FRESH_MS:
                first5=hit is not None and (adverse is None or hit<adverse)
                study.add(feature,side,start,h,len(keys)>1,first5,path[0][0],path[-1][3])
            if hit is None:
                continue
            c['touch5'] += 1
            touched = True
            if adverse is not None and hit>=adverse:
                c['tie5' if hit==adverse else 'adverseFirst'] += 1
                continue
            c['first5'] += 1
            profile = path5(path,side)
            c[profile['state']] += 1
            touch_open = start + hit*MINUTE
            lc = decision_slice(live,sym,side,start,touch_open)
            sc = decision_slice(shadow,sym,side,start,touch_open)
            c['r08_'+lc] += 1
            c['r12_'+sc] += 1
            if lc=='missed':
                if t is None:
                    reason = 'NO_PRIOR_SNAPSHOT'
                elif start-cut>FRESH_MS or start-t>FRESH_MS:
                    reason = 'STALE_SNAPSHOT'
                else:
                    reason = reasons.get(side) or 'NO_RECORDED_REASON'
                    if not isinstance(reason,str):
                        reason = 'INVALID_REASON'
                why[reason] += 1
        accumulate()

    for r in rows(archive, sections['candles_1m']):
        t, close, received = (int(r[k]) for k in ('openMs','closeMs','receivedMs'))
        if (t%MINUTE or close!=t+MINUTE-1 or not close<received<=freeze
                or (previous is not None and t>previous)):
            return dict(schema='scalp-radar-missed-moves-v1',snapshotMs=freeze,
                        status='invalid_candle_stream',sources=sources)
        previous=t
        sym=r['symbol']
        bar=tuple(Decimal(r[k]) for k in ('open','high','low','close'))
        if not all(x.is_finite() for x in bar) or not 0<bar[2]<=min(bar[0],bar[3])<=max(bar[0],bar[3])<=bar[1]:
            return dict(schema='scalp-radar-missed-moves-v1',snapshotMs=freeze,
                        status='invalid_candle_stream',sources=sources)
        for h in HORIZONS:
            start=t//(h*MINUTE)*(h*MINUTE)
            key=sym,h
            block=pending.get(key)
            if block is not None and block[0]!=start:
                finish(sym,h,*block)
                block=None
            if block is None:
                block=(start,[])
                pending[key]=block
            block[1].append((t,bar))
    for (sym,h),block in pending.items():
        finish(sym,h,*block)
    output=[]
    for key,c in sorted(counts.items()):
        scope,group,h = key
        assert c['windowsWithData']==c['pending']+c['complete']+c['incomplete']
        assert c['touch5']==c['first5']+c['tie5']+c['adverseFirst']
        for prefix in ('r08_','r12_'):
            assert sum(c[prefix+k] for k in ('before_window','during_before_touch','missed'))==c['first5']
        assert sum(missed_reasons[key].values())==c['r08_missed']
        output.append(dict(scope=scope,group=group,minutes=h,**{k:c[k] for k in (
            'windowsWithData','pending','incomplete','complete','freshTechnical',
            'touch5','first5','tie5','adverseFirst','HELD','FADED','BRIEF','WICK_ONLY',
            'r08_before_window','r08_during_before_touch','r08_missed',
            'r12_before_window','r12_during_before_touch','r12_missed')},
            touchSymbols=len(contributors[key]),r08MissedSnapshotReasons=dict(missed_reasons[key])))
    return dict(schema='scalp-radar-missed-moves-v1',snapshotMs=freeze,status='ok',sources=sources,
                horizonsMinutes=HORIZONS,leadMinutes=10,freshMinutes=8,groups=output,precursorStudy=study.report(),
                steadySession=dict(status='matched' if matched else 'unavailable',
                    startMs=session_start if matched else None,lastScanMs=session_end if matched else None,
                    warmupMinutes=15,commit=runtime.get('commit') if matched else None),
                notes=[
                    'Fixed UTC-aligned non-overlapping windows per symbol and horizon. Windows without any exported bar are outside the denominator; boundary, partial and missing windows are separate.',
                    'Rolling 24h may span process restarts or downtime. Steady-session subset requires matching heartbeat and recovery session, starts 15 minutes after launch and ends by last recorded scan. Empty subset is not evidence of zero market moves.',
                    'FOCUS = crypto/gold based on metadata available by window start. Missing metadata is UNKNOWN. Technical snapshot is a frozen record, not evidence of all live decisions.',
                    '5% move from first open before adverse 3%; same-minute ties excluded from first5. Counts across horizons can refer to the same episode.',
                    'R08/R12 matched by same symbol and direction; alert decision in the 10 minutes before window or from window start strictly before target minute open. No claim of 5% profit from the alert price.',
                    'Miss reasons use latest pre-window snapshot only, not the full promotion ledger. No snapshot or stale snapshot separated. Evidence is retrospective, no trading action.'
                ])


def audit_packet(archive, manifest, moves):
    """Small text alternative when a large archive cannot be transferred."""
    names = set(archive.namelist())
    root = json.loads(archive.read('manifest.json')) if 'manifest.json' in names else {}
    formula_file = manifest.get('formulaAudit',{}).get('file')
    formula = list(rows(archive,{'file':formula_file})) if formula_file in names else None
    recovery = None
    if 'candle-recovery-session.json' in names:
        recovery = json.loads(archive.read('candle-recovery-session.json'))
        recovery = {k:v for k,v in recovery.items() if k!='scanHistory'}
        if isinstance(recovery.get('lastScan'),dict):
            recovery['lastScan'] = {k:v for k,v in recovery['lastScan'].items() if k!='symbols'}
    runtime = root.get('runtimeSnapshot',{})
    sections = manifest.get('sections',{})
    now = manifest.get('snapshotMs')
    def age(stamp):
        return round((now-stamp)/60000,2) if isinstance(now,int) and isinstance(stamp,int) and stamp<=now else None
    steady = [g for g in moves.get('groups',[]) if g['scope']=='steady_session' and g['group']=='FOCUS']
    complete = {str(g['minutes']):g['freshTechnical'] for g in steady}
    if moves.get('status')!='ok':
        status='partial_sources'
    elif moves.get('steadySession',{}).get('status')!='matched':
        status='unverified_session'
    elif not any(complete.values()):
        status='no_fresh_complete_session_windows'
    else:
        status='session_windows_present'
    evidence=dict(status=status,lastScanAgeMinutes=age(runtime.get('lastScanMs')),
                  latestMinuteAgeMinutes=age(sections.get('candles_1m',{}).get('latestMs')),
                  latestTechnicalAgeMinutes=age(sections.get('technical',{}).get('latestMs')),
                  freshSessionWindows=complete,r12Rows=sections.get('r12',{}).get('rows'),
                  note='Window availability is not proof of predictive value. Empty R12 rows do not establish why no entries were recorded.')
    diagnostics={}
    if 'summary.json' in names:
        summary=json.loads(archive.read('summary.json'))
        keys=('daily_r12_coverage','daily_r12_reasons','daily_r12_events',
              'daily_r12_formula_coverage','daily_r12_chase_diagnostics','daily_r7_forward','daily_promotion_reasons','daily_cache_first_missing')
        diagnostics={key:summary.get('sections',{}).get(key) for key in keys}
        diagnostics['unavailable']=[key for key in keys if key in summary.get('unavailable',{})]
    long_info=manifest.get('longMoves',{})
    longer=None
    if long_info.get('file') in names:
        longer=json.loads(archive.read(long_info['file']))
        if longer.get('schema')!='scalp-radar-long-moves-v1' or longer.get('snapshotMs')!=manifest.get('snapshotMs'):
            raise ValueError('Long-move audit does not match archive cutoff')
    return dict(schema='scalp-radar-audit-packet-v1',manifest=root,detailManifest=manifest,
                rollingDiagnostics=diagnostics,
                longMoveAudit=longer,
                formulaAudit=formula,missedMoves=moves,recovery=recovery,
                evidence=evidence,
                notes=['Summary of the exact ZIP; raw price paths are not included.',
                       'Do not interpret missing or partial sections as zero events.'])


def write_audit_packet(archive_path, output_path):
    """Use the finished ZIP's stored replay; no second market scan or DB query."""
    with zipfile.ZipFile(archive_path) as archive:
        manifest=json.loads(archive.read('detail/manifest.json'))
        move_file=manifest.get('missedMoves',{}).get('file')
        if move_file and move_file in archive.namelist():
            moves=json.loads(archive.read(move_file))
            if moves.get('schema')!='scalp-radar-missed-moves-v1' or moves.get('snapshotMs')!=manifest['snapshotMs']:
                raise ValueError('Stored missed-move audit does not match archive cutoff')
        else:
            moves=census(archive,manifest['sections'],manifest['snapshotMs'])
        packet=audit_packet(archive,manifest,moves)
    with Path(output_path).open('x',encoding='utf-8') as out:
        json.dump(packet,out,indent=2,ensure_ascii=True)
        out.write('\n')
    return packet['evidence']


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('zip',type=Path)
    parser.add_argument('--packet',action='store_true',help='Include compact formula audit and runtime summary')
    parser.add_argument('--output',type=Path,help='Write new JSON file without overwriting an existing file')
    args=parser.parse_args()
    if args.packet and args.output:
        evidence=write_audit_packet(args.zip,args.output)
        print('Audit saved: '+str(args.output.resolve()))
        print('Audit evidence: '+evidence['status'])
        raise SystemExit(0)
    with zipfile.ZipFile(args.zip) as archive:
        manifest=json.loads(archive.read('detail/manifest.json'))
        result=census(archive,manifest['sections'],manifest['snapshotMs'])
        if args.packet:
            result=audit_packet(archive,manifest,result)
    report=json.dumps(result,indent=2,ensure_ascii=True)+'\n'
    if args.output:
        with args.output.open('x',encoding='utf-8') as out:
            out.write(report)
        print('Audit saved: '+str(args.output.resolve()))
    else:
        print(report,end='')
