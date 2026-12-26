"""Offline directional excursion and exit replay. No live rule or order changes."""
import argparse
import bisect
import csv
import io
import json
import math
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from move_path import MINUTE, classify
from precursor_study import features, decisions, number

SCHEMA = 'scalp-radar-long-moves-v1'
HORIZONS = (5, 15, 30, 60, 120, 240, 360)
TARGETS = (3, 5, 8, 10, 15, 20)
POLICIES = {'SCALP_06_04': (.6,.4), 'SCALP_12_08': (1.2,.8),
            'MOVE_24_12': (2.4,1.2), 'MOVE_5_25': (5,2.5),
            'MOVE_10_4': (10,4)}
EPS = 1e-9
RULESET = 'forward-2026-12-20-v2'
# Frozen entry and exit hypotheses unchanged; diagnostic additions only.


def rows(archive, section):
    with archive.open(section['file']) as raw, io.TextIOWrapper(raw, encoding='utf-8', newline='') as stream:
        yield from csv.DictReader(stream)


def btc_regime(bars, stamps, anchor):
    """Use only a contiguous 60m BTC history received strictly before the anchor."""
    i=bisect.bisect_left(stamps,anchor)-1
    while i>=0 and bars[i][5]>=anchor:
        i-=1
    if i<59 or anchor-bars[i][0]>4*MINUTE:
        return 'UNKNOWN'
    window=bars[i-59:i+1]
    if window[-1][0]-window[0][0]!=59*MINUTE or any(b[5]>=anchor for b in window):
        return 'UNKNOWN'
    base=window[0][1]
    ret=(window[-1][4]/base-1)*100
    span=(max(b[2] for b in window)-min(b[3] for b in window))/base*100
    return ('VOLATILE' if span>=1.8 else 'BULL' if ret>=.6 else 'BEAR' if ret<=-.6 else 'RANGE')


def regime_candidate(snapshot, side, regime):
    """Fixed hypothesis. Missing market context or indicators stays unknown."""
    if regime=='UNKNOWN' or snapshot is None:
        return None
    if regime=='VOLATILE':
        return False
    a=snapshot; sign=1 if side=='UP' else -1
    keys=('atr5mPct','pct5m','flow5','flow15','flow60','relVolume5m','volumeZ','atrRatio','bodyATR')
    v={k:number(a.get(k)) for k in keys}
    required=('atr5mPct','pct5m','flow5','flow60','relVolume5m') if regime in ('BULL','BEAR') else (
        'atr5mPct','pct5m','flow5','flow15','volumeZ','atrRatio','bodyATR')
    if any(v[k] is None for k in required):
        return None
    atr=v['atr5mPct']
    if atr<=0 or abs(v['pct5m'])>max(1,2.5*atr):
        return False
    if regime in ('BULL','BEAR'):
        return ((regime=='BULL')==(side=='UP') and -.5*atr<=sign*v['pct5m']<=.7*atr
                and sign*v['flow60']>=.08 and sign*v['flow5']>=.10 and v['relVolume5m']>=1.1)
    return (sign*v['flow5']>=.15 and sign*v['flow15']>=.10 and v['volumeZ']>=1.5
            and v['atrRatio']>=1.15 and sign*v['bodyATR']>=.3)


def new_candidates(row, btc_row, side):
    """Frozen relative-strength and compression hypotheses; never impute."""
    if row is None:
        return {'RELATIVE_FLOW':None,'COIL_FLOW':None}
    s=1 if side=='UP' else -1
    a={k:number(row.get(k)) for k in ('atr5mPct','pct5m','flow5','flow15','flow60',
                                      'relVolume5m','atrRatio','rangeATR','volumeZ')}
    def assess(keys, test):
        if any(a[k] is None for k in keys):return None
        return a['atr5mPct']>0 and abs(a['pct5m'])<=max(1,2.5*a['atr5mPct']) and bool(test())
    aligned=btc_row is not None and btc_row.get('closeMs')==row.get('closeMs')
    btc_pct=number(btc_row.get('pct5m')) if aligned else None
    return {
        'RELATIVE_FLOW': None if btc_pct is None else assess(
            ('atr5mPct','pct5m','flow5','flow15','flow60','relVolume5m'),
            lambda:s*(a['pct5m']-btc_pct)>=.2*a['atr5mPct'] and s*a['flow5']>=.1
            and s*a['flow15']>=.08 and s*a['flow60']>=0 and a['relVolume5m']>=1.1),
        'COIL_FLOW': assess(('atr5mPct','pct5m','flow5','flow15','atrRatio','rangeATR','volumeZ'),
            lambda:a['atrRatio']<=1.0 and a['rangeATR']<=1.0 and a['volumeZ']>=1.0
            and s*a['flow5']>=.15 and s*(a['flow5']-a['flow15'])>=.10),
    }


def path_stats(path, side, exits=False, atr=None):
    """Full contiguous prefixes only. TP/SL checked in chronological order.

    If both barriers hit in one minute, assume stop first. A stop gapped
    through at open takes open loss. Favorable gaps earn at most target.
    """
    sign=1 if side=='UP' else -1
    base=path[0][1]
    peak=0.; peak_at=None; worst=0.; worst_at=None
    hits={}; adverse_at=None; settled={}; out={}
    streak=Counter(); closed=Counter(); confirmed=set(); atr_adverse_at=None
    policies=dict(POLICIES)
    risk=max(.35,min(3.,atr)) if atr is not None and atr>0 else None
    if risk is not None:policies['ATR_2R']=(2*risk,risk)
    trail=-risk if risk is not None else None
    for i,b in enumerate(path,1):
        _,op,hi,lo,cl,_=b
        favorable=((hi if sign==1 else lo)/base-1)*100*sign
        adverse=((lo if sign==1 else hi)/base-1)*100*sign
        opening=(op/base-1)*100*sign
        if favorable>peak+EPS:peak,peak_at=favorable,i
        if adverse<worst-EPS:worst,worst_at=adverse,i
        if adverse_at is None and adverse<=-3+EPS:adverse_at=i
        if atr is not None and atr>0 and atr_adverse_at is None and adverse<=-3*atr+EPS:atr_adverse_at=i
        endpoint=(cl/base-1)*100*sign
        for target in TARGETS:
            if target not in hits and favorable>=target-EPS:hits[target]=i
            if endpoint>=target-EPS:
                closed[target]+=1;streak[target]+=1
                if streak[target]>=2:confirmed.add(target)
            else:streak[target]=0
        if exits:
            for name,(tp,sl) in policies.items():
                if name in settled:continue
                # At open ordering is known; remaining intra-minute ordering isn't.
                if opening<=-sl+EPS:settled[name]=(min(opening,-sl),'STOP',i)
                elif opening>=tp-EPS:settled[name]=(tp,'TARGET',i)
                elif adverse<=-sl+EPS:settled[name]=(-sl,'TIE_STOP' if favorable>=tp-EPS else 'STOP',i)
                elif favorable>=tp-EPS:settled[name]=(tp,'TARGET',i)
            if risk is not None and 'ATR_TRAIL' not in settled:
                # Use only stop level established before this bar; never
                # assume its high occurred before its low.
                if opening<=trail+EPS:settled['ATR_TRAIL']=(min(opening,trail),'STOP',i)
                elif adverse<=trail+EPS:settled['ATR_TRAIL']=(trail,'STOP',i)
                elif peak>=1.5*risk:trail=max(trail,peak-risk)
        if i in HORIZONS:
            endpoint=(cl/base-1)*100*sign
            out[i]=dict(peak=peak,peakAt=peak_at,worst=worst,worstAt=worst_at,
                hits=dict(hits),first=[t for t,j in hits.items() if adverse_at is None or j<adverse_at],
                endpoint=endpoint,
                firstBefore3ATR=[t for t,j in hits.items() if atr is not None and atr>0 and (atr_adverse_at is None or j<atr_adverse_at)],
                states={t:'HELD' if streak[t]>=2 else 'FADED' if t in confirmed else 'BRIEF' if closed[t] else 'WICK_ONLY' for t in hits})
            if exits:
                out[i]['exits']={k:settled.get(k,(endpoint,'TIME',i)) for k in policies}
                if risk is not None:out[i]['exits']['ATR_TRAIL']=settled.get('ATR_TRAIL',(endpoint,'TIME',i))
                out[i]['exits']['TIME_ONLY']=(endpoint,'TIME',i)
    return out


def robustness(trades, horizon):
    """Greedy chronological non-overlap per symbol; exclude top contributors.

    Exclusions are retrospective stress tests, never tradable filters.
    """
    lock={}; disjoint=[]
    for sym,anchor,gross,peak in sorted(trades,key=lambda t:(t[1],t[0])):
        if anchor<lock.get(sym,-1):continue
        lock[sym]=anchor+horizon*MINUTE
        disjoint.append((sym,anchor,gross,peak))
    def summary(rs):
        n=len(rs); total=sum(t[2] for t in rs); mfe=sum(t[3] for t in rs)
        return dict(n=n,symbols=len({t[0] for t in rs}),
                    meanNet010Pct=round(total/n-.10,6) if n else None,
                    meanNetPct=round(total/n-.20,6) if n else None,
                    meanNet035Pct=round(total/n-.35,6) if n else None,
                    grossCaptureRatio=round(total/mfe,6) if mfe>EPS else None)
    result={}
    for key,rs in (('all',trades),('nonOverlapping',disjoint)):
        by=Counter()
        for sym,_,gross,_ in rs:by[sym]+=gross-.20
        leaders=sorted(by,key=lambda k:(-by[k],k))
        result[key]=summary(rs)
        for k in (1,3):
            excluded=set(leaders[:k])
            result[key+'ExTop'+str(k)]=dict(summary([t for t in rs if t[0] not in excluded]),excluded=leaders[:k])
    return result


def audit(archive, sections, freeze):
    required=('candles_1m','technical','events','r12')
    sources={k:sections.get(k,{}).get('status','unavailable') for k in required}
    if any(sources[k] not in ('ok','empty') or sections[k].get('invalid') for k in required):
        return dict(schema=SCHEMA,snapshotMs=freeze,status='partial_sources',sources=sources)
    root=json.loads(archive.read('manifest.json'))
    rt=root.get('runtimeSnapshot',{})
    start,end=rt.get('sessionStartMs'),rt.get('lastScanMs')
    identity='git_commit' if rt.get('commit') else None
    # Downloaded Windows installations can lack Git. A matching session file
    # still identifies the recorded executable inputs by hash, not a commit.
    if identity is None and 'candle-recovery-session.json' in archive.namelist():
        recovery=json.loads(archive.read('candle-recovery-session.json'))
        digest=recovery.get('source',{}).get('runtimeSha256')
        if (recovery.get('schema')=='candle-recovery-session-v1'
                and rt.get('sessionId') and recovery.get('sessionId')==rt['sessionId']
                and recovery.get('startedMs')==start
                and (recovery.get('lastScan') or {}).get('observedMs')==end
                and isinstance(digest,str) and len(digest)==64
                and all(c in '0123456789abcdef' for c in digest)):
            identity='runtime_sha256'
    matched=(rt.get('matchingProcessStart') is True and identity and
             type(start) is int and type(end) is int and 0<=start<=end<=freeze)
    # Research cohort uses the verified active session after startup. Rolling
    # anchors remain separately labelled, even if the session is unavailable.
    warm=start+15*MINUTE if matched else None
    split=warm+2*(end-warm)//3 if matched and end>warm else None
    tech=defaultdict(list); bars=defaultdict(list); alerts=defaultdict(list)
    for r in rows(archive,sections['technical']):
        t,c=int(r['recordedMs']),int(r['closeMs'])
        if c<t<=freeze:tech[r['symbol']].append((t,c,r))
    times={}
    for sym,values in tech.items():
        values.sort(key=lambda r:(r[0],r[1]));times[sym]=[r[0] for r in values]
    for r in rows(archive,sections['candles_1m']):
        t,cut,received=map(int,(r['openMs'],r['closeMs'],r['receivedMs']))
        o,h,l,c=map(float,(r['open'],r['high'],r['low'],r['close']))
        if t%MINUTE or cut!=t+MINUTE-1 or not cut<received<=freeze or not all(map(math.isfinite,(o,h,l,c))) or not 0<l<=min(o,c)<=max(o,c)<=h:
            return dict(schema=SCHEMA,snapshotMs=freeze,status='invalid_candle_stream',sources=sources)
        bars[r['symbol']].append((t,o,h,l,c,received))
    for sym,b in bars.items():
        b.sort(key=lambda r:r[0])
        if any(y[0]==x[0] for x,y in zip(b,b[1:])):
            return dict(schema=SCHEMA,snapshotMs=freeze,status='duplicate_candle',sources=sources)
    btc=bars.get('BTCUSDT',[]); bt=[r[0] for r in btc]; regimes={}
    def regime(anchor):
        if anchor not in regimes:regimes[anchor]=btc_regime(btc,bt,anchor)
        return regimes[anchor]
    events=defaultdict(list); indexes=defaultdict(set)
    for source in ('events','r12'):
        for r in rows(archive,sections[source]):
            if source=='events' and r['filter_id']!='R08_MULTI_CORE':continue
            t=int(r['started_at' if source=='events' else 'decision'])
            side=r['direction']; sym=r['symbol']
            if side not in ('UP','DOWN') or t>freeze:continue
            indexes[source,sym,side].add(t)
            if source=='events' and r.get('assetGroup') in ('CRYPTO','GOLD'):
                events[sym].append((t,side))
    indexes={k:sorted(v) for k,v in indexes.items()}
    def snapshot(sym,t,fresh=True):
        i=bisect.bisect_left(times.get(sym,()),t)-1
        if i<0:return None
        rec,cut,row=tech[sym][i]
        if fresh and (t-rec>8*MINUTE or t-cut>8*MINUTE):return None
        return row
    def scopes(anchor,h):
        yield 'rolling'
        finish=anchor+h*MINUTE-1
        if matched and warm<=anchor and finish<=end:
            yield 'steady'
            if split is not None:
                if finish<split:yield 'steady_early'
                elif anchor>=split:yield 'steady_later'
    def caught(source,sym,side,anchor,touch):
        ts=indexes.get((source,sym,side),())
        return bisect.bisect_left(ts,touch)>bisect.bisect_left(ts,anchor-10*MINUTE)
    market=defaultdict(Counter);exitstats=defaultdict(Counter); candidate_stats=defaultdict(Counter); examples={}
    exclusions=Counter(); steady_exits=defaultdict(list)
    peak_times=defaultdict(Counter); hit_times=defaultdict(Counter)
    def tally_exit(key,profiles):
        for name,(gross,state,i) in profiles.items():
            c=exitstats[(*key,name)]
            c['observed']+=1;c[state]+=1;c['sum']+=gross-.20;c['stressSum']+=gross-.35
            c['positiveNet']+=gross>.20+EPS;c['minutesSum']+=i
    def process(sym,anchor,side,path,reg,rule_decisions,is_market,fresh=False,atr=None):
        rule_names=[name for name,selected in rule_decisions.items() if selected is True]
        result=path_stats(path,side,bool(rule_names),atr) if path else {}
        for h in HORIZONS:
            sc=list(scopes(anchor,h));v=result.get(h)
            status='pending' if anchor+h*MINUTE-1>freeze else 'incomplete' if v is None else 'observed'
            for scope in sc:
                dimensions=('ALL',reg) if scope in ('rolling','steady') else ('ALL',)
                if is_market:
                    for rg in dimensions:
                        key=(scope,h,side,rg);c=market[key];c['windows']+=1;c[status]+=1
                        if status=='incomplete' and matched and anchor+h*MINUTE-1>end:c['extendsPastSession']+=1
                        if status=='observed':
                            c['freshTechnical']+=fresh
                            c['peakSum']+=v['peak'];c['worstSum']+=v['worst']
                            if v['peakAt']:peak_times[key][v['peakAt']]+=1
                            for target,minute in v['hits'].items():c['touch'+str(target)]+=1
                            for target in v['first']:c['first'+str(target)]+=1
                            for target,state in v['states'].items():c[target,state]+=1
                            if atr is not None and atr>0:
                                c['atrObserved']+=1;c['peakAtrSum']+=v['peak']/atr;c['worstAtrSum']+=v['worst']/atr
                                for target in v['firstBefore3ATR']:c['firstAtr'+str(target)]+=1
                            if 5 in v['hits']:hit_times[key][v['hits'][5]]+=1
                            if 5 in v['first']:
                                touch=anchor+(v['hits'][5]-1)*MINUTE
                                for src in ('events','r12'):c[src+'Matched5']+=caught(src,sym,side,anchor,touch)
                    if scope=='steady' and status=='observed' and v['peak']>=5:
                        key=(h,side,sym);old=examples.get(key)
                        if old is None or old['peakPct']<v['peak']:
                            examples[key]=dict(symbol=sym,side=side,minutes=h,anchorMs=anchor,
                                peakMinute=v['peakAt'],peakPct=v['peak'],peakPrice=path[v['peakAt']-1][2 if side=='UP' else 3],
                                reference=path[0][1],worstPct=v['worst'],time5=v['hits'].get(5),regime=reg)
                    if status=='observed':
                        for name,selected in rule_decisions.items():
                            for rg in dimensions:
                                cc=candidate_stats[scope,h,side,rg,name]
                                cc['windows']+=1;cc['opportunities5']+=5 in v['first']
                                if selected is None:
                                    cc['unknown']+=1
                                else:
                                    cc['eligible']+=1;cc['eligibleOpportunities5']+=5 in v['first']
                                    if selected:
                                        cc['selected']+=1;cc['hits5']+=5 in v['first']
                                        for target in v['first']:
                                            if target!=5:cc['hits'+str(target)]+=1
                if status=='observed':
                    for name in rule_names:
                        for rg in dimensions:
                            tally_exit((scope,h,side,rg,name),v['exits'])
                            if scope=='steady' and rg=='ALL':
                                for policy,(gross,_,_) in v['exits'].items():
                                    steady_exits[h,side,name,policy].append((sym,anchor,gross,v['peak']))
                            if 'ATR_TRAIL' not in v['exits']:
                                for policy in ('ATR_2R','ATR_TRAIL'):
                                    exitstats[scope,h,side,rg,name,policy]['missingATR']+=1
                else:
                    for name in rule_names:
                        for rg in dimensions:
                            for policy in (*POLICIES,'TIME_ONLY','ATR_2R','ATR_TRAIL'):exitstats[scope,h,side,rg,name,policy][status]+=1
    for sym,b in bars.items():
        ix={r[0]:i for i,r in enumerate(b)}
        remaining=[1]*len(b)
        for i in range(len(b)-2,-1,-1):
            if b[i+1][0]-b[i][0]==MINUTE:remaining[i]=remaining[i+1]+1
        def path_at(t):
            i=ix.get(t)
            return [] if i is None else b[i:i+min(remaining[i],max(HORIZONS))]
        for i,p in enumerate(b):
            t=p[0]
            if t%(15*MINUTE):continue
            metadata=snapshot(sym,t,fresh=False)
            if metadata is None:
                exclusions['noPriorMetadata']+=1;continue
            if classify(sym,metadata.get('contractType'),metadata.get('underlyingType')) not in ('CRYPTO','GOLD'):
                exclusions['outsideFocusOrUnknown']+=1;continue
            row=snapshot(sym,t)
            rg=regime(t);path=path_at(t)
            for side in ('UP','DOWN'):
                names=('R08_TAG','FLOW_ACTIVITY','IMPULSE_ACCEL','FLOW_REVERSAL')
                rules=decisions(features(row),side) if row else dict.fromkeys(names)
                rules['REGIME_EARLY']=regime_candidate(row,side,rg)
                rules.update(new_candidates(row,snapshot('BTCUSDT',t),side))
                process(sym,t,side,path,rg,rules,True,row is not None,
                        number(row.get('atr5mPct')) if row else None)
        for t,side in events.pop(sym,[]):
            anchor=(t//MINUTE+1)*MINUTE
            row=snapshot(sym,t)
            process(sym,anchor,side,path_at(anchor),regime(t),{'R08_ALERT':True},False,
                    atr=number(row.get('atr5mPct')) if row else None)
    for sym,evs in events.items():
        for t,side in evs:
            process(sym,(t//MINUTE+1)*MINUTE,side,[],regime(t),{'R08_ALERT':True},False)
    def med(c):
        seq=sorted(c.items());n=sum(v for _,v in seq)
        if not n:return None
        answers=[];running=0
        for k,v in seq:
            running+=v
            for pos in ((n-1)//2,n//2):
                if running-v<=pos<running:answers.append(k)
        return sum(answers)/len(answers)
    groups=[]
    for key,c in sorted(market.items()):
        scope,h,side,reg=key;n=c['observed']
        groups.append(dict(scope=scope,minutes=h,side=side,regime=reg,
            **{k:c[k] for k in ('windows','observed','pending','incomplete','freshTechnical','eventsMatched5','r12Matched5')},
            touches={str(t):c['touch'+str(t)] for t in TARGETS},firstBefore3={str(t):c['first'+str(t)] for t in TARGETS},
            meanPeakPct=round(c['peakSum']/n,6) if n else None,meanAdversePct=round(c['worstSum']/n,6) if n else None,
            medianPeakMinute=med(peak_times[key]),medianTouch5Minute=med(hit_times[key]),
            extendsPastSession=c['extendsPastSession'],atrObserved=c['atrObserved'],
            meanPeakATR=round(c['peakAtrSum']/c['atrObserved'],6) if c['atrObserved'] else None,
            meanAdverseATR=round(c['worstAtrSum']/c['atrObserved'],6) if c['atrObserved'] else None,
            firstBefore3ATR={str(t):c['firstAtr'+str(t)] for t in TARGETS},
            pathStates={str(t):{s:c[t,s] for s in ('HELD','FADED','BRIEF','WICK_ONLY')} for t in TARGETS}))
    exits=[]
    for key,c in sorted(exitstats.items()):
        scope,h,side,reg,rule,policy=key;n=c['observed']
        exits.append(dict(scope=scope,minutes=h,side=side,regime=reg,rule=rule,policy=policy,
            **{k:c[k] for k in ('observed','pending','incomplete','missingATR','TARGET','STOP','TIE_STOP','TIME','positiveNet')},
            meanNetPct=round(c['sum']/n,6) if n else None,stressNetPct=round(c['stressSum']/n,6) if n else None,
            meanExitMinutes=round(c['minutesSum']/n,2) if n else None))
        if scope=='steady' and reg=='ALL' and n:
            exits[-1]['robustness']=robustness(steady_exits[h,side,rule,policy],h)
    peaks=[]
    for h in HORIZONS:
        for side in ('UP','DOWN'):
            peaks.extend(sorted((r for (hh,ss,_),r in examples.items() if hh==h and ss==side),
                key=lambda r:-r['peakPct'])[:3])
    candidates=[dict(scope=k[0],minutes=k[1],side=k[2],regime=k[3],rule=k[4],
        **{field:c[field] for field in ('windows','opportunities5','unknown','eligible','eligibleOpportunities5','selected','hits5')},
        firstTargetHits={str(t):c['hits'+str(t)] for t in TARGETS})
        for k,c in sorted(candidate_stats.items())]
    return dict(schema=SCHEMA,ruleset=RULESET,status='ok',snapshotMs=freeze,sources=sources,
                sessionIdentity=identity if matched else None,horizonsMinutes=HORIZONS,
                targetPct=TARGETS,anchorMinutes=15,splitMs=split,market=groups,exitStudy=exits,peakExamples=peaks,
                candidateStudy=candidates,excludedAnchorCounts=dict(exclusions),
                notes=['Window anchors every 15 minutes, so longer windows overlap. Counts are directional window observations, not unique market episodes.',
                       'FOCUS price paths use asset metadata recorded strictly before an existing 15-minute anchor. Unknown metadata is excluded and counted. Fresh technical features are required only for candidate comparisons. Complete outcome needs every minute through horizon.',
                       'BTC regime uses only received 60-minute history before decision. Thresholds and candidates are fixed exploratory hypotheses.',
                       'R08_ALERT uses next full minute open after actual decision. Candidate variants use hypothetical window open. No real orders or actual fills.',
                       'TP/SL fixed percent, stop first for same-bar ambiguity, stop gaps at adverse open, favorable gaps capped at TP. Round trip cost 0.20 pp and stress 0.35 pp. Complete horizon required for all policies.',
                       'Peak minute identifies the minute containing the extreme, not exact intraminute time. No lookahead of features; future extremes are labels only.',
                       'ATR_2R uses prior ATR5mPct clamped to 0.35–3% as risk R, TP 2R and SL R. ATR_TRAIL starts at -R, activates after 1.5R and trails peak by R from the next bar. Missing ATR excluded and counted; compare on matching coverage.',
                       'Steady split chronological, crossing windows excluded from split. No rule or policy selected for production.',
                       'extendsPastSession is a subset of incomplete, not a proven internal gap. ATR sensitivity uses 3x prior unclamped ATR5mPct; ATR-observed reports its denominator. Path states use consecutive target closes (held/faded), any isolated closes (brief), or wick only.',
                       'Robustness on steady ALL exits uses greedy chronological fixed-horizon non-overlap per symbol within each rule/side/policy. Top 1/3 exclusions rank net contribution within each cohort. Capture ratio is sum gross exit / sum full-horizon MFE, or null when denominator is zero.'])


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('zip',type=Path);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    with zipfile.ZipFile(a.zip) as z:
        m=json.loads(z.read('detail/manifest.json'));result=audit(z,m['sections'],m['snapshotMs'])
    with a.output.open('x',encoding='utf-8') as f:json.dump(result,f,ensure_ascii=True,separators=(',',':'))
    print('Long-move audit:',result['status'],a.output)
