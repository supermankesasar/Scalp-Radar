"""OFFICE only. Bounded observational evidence, no calls to trading or SQLite."""
import json, os, time, zipfile, threading
from pathlib import Path

from collections import Counter, defaultdict, deque
from math import sqrt, isfinite
from statistics import median

def pct(n,d):
    return round(100*n/d,4) if d else None

def interval(w,n):
    if not n:return None
    p=w/n
    z=1.96
    a=p+z*z/(2*n)
    b=z*sqrt((p*(1-p)+z*z/(4*n))/n)
    return [round(100*x/(1+z*z/n),4) for x in (a-b,a+b)]

def stats(key,rows):
    tier,side,h=key
    gross=[r['grossSidePct'] for r in rows if r.get('grossSidePct') is not None]
    matched=[r for r in rows if r.get('sideExcessPct') is not None and r['marketN']>=30]
    blocks=defaultdict(list)
    for r in matched:blocks[r['startMs']//14400000].append(r['sideExcessPct'])
    m=len(matched);n=len(gross);b=len(blocks)
    mu=sum(sum(v) for v in blocks.values())/m if m else None
    ci=None
    if b>=4:
        # Trade-weighted cluster sandwich by entry block. Small-sample t critical
        # rounded up at each boundary. Descriptive only (cross-block dependence).
        se=sqrt(b/(b-1)*sum((sum(v)-mu*len(v))**2 for v in blocks.values()))/m
        crit=3.183 if b==4 else 2.777 if b<7 else 2.447
        ci=[round(mu-crit*se,6),round(mu+crit*se,6)]
    net={}
    for c in ('0.10','0.20','0.30'):
        values=[10*(v-float(c)) for v in gross]
        loss=-sum(min(0,v) for v in values)
        net[c]=dict(meanROEPct=sum(values)/n if n else None,winPct=pct(sum(v>0 for v in values),n),
                    profitFactor=sum(max(0,v) for v in values)/loss if loss>0 else None)
    wins=sum(v>0 for v in gross)
    return dict(tier=tier,side=side,horizon=h,due=len(rows),n=n,missing=len(rows)-n,
        coveragePct=pct(n,len(rows)),uniqueSymbols=len({r['symbol'] for r in rows}),
        sideWinPct=pct(wins,n),wilson95Pct=interval(wins,n),grossSidePct=sum(gross)/n if n else None,
        matchedN=m,matchedBlocks4h=b,meanExcessPct=mu,excessCluster95Pct=ci,netEst10x=net,
        state='INSUFFICIENT' if b<4 or m<100 else 'EXPLORATORY_ONLY')

def rolling(records):
    minutes={};decisions={};groups=defaultdict(list)
    gaps=0;disc=Counter();intervals=0;last=None;starts=[];receipts=[]
    missing_polls=0;invalid=0;spot_n=spot_fresh=0
    for r in records:
        row=r['minute'];cut=row['cutoff']
        if row['universe']>0 and row['late']+row['fresh']+row['missing']==row['universe']:
            minutes.setdefault(cut,row)
        else:invalid+=1
        ws=r['ws'];lag=ws.get('lag1m') or {}
        if lag.get('n'):
            starts.append(lag['eventMinusCloseMedianMs']);receipts.append(lag['receiptMinusEventMedianMs'])
        if last and last.get('session') and last['session']==r.get('session'):
            old=last['ws']
            if 0<r['timeMs']-last['timeMs']<=90000:
                intervals+=1
                gaps+=max(0,ws['tradeIdGaps']-old['tradeIdGaps'])
                disc.update(Counter(ws.get('disconnects') or {})-Counter(old.get('disconnects') or {}))
            else:missing_polls+=1
        last=r
        spot=r.get('spot') or {}
        if 'freshFinals90s' in spot:
            spot_n+=spot['mapped'];spot_fresh+=spot['freshFinals90s']
        if r.get('spotCutoff') and r.get('spotDecision'):
            decisions[r['spotCutoff']]=r['spotDecision']
        for e in r['reaction']['closed']:
            groups[e.get('tier') or e['kind'],e['side'],e['horizon']].append(e)
    symbols=sum(v['universe'] for v in minutes.values())
    cov={k:sum(v.get(k,0) for v in minutes.values()) for k in ('fresh','missing','late','heldWithinMissing')}
    expected=(max(minutes)-min(minutes))//60000+1 if minutes else 0
    counts=Counter()
    for d in decisions.values():counts.update(d)
    return dict(status='OBSERVATION_ONLY',samples=len(records),
        ws=dict(sampledMinutes=len(minutes),unobservedMinutes=expected-len(minutes),invalidPolls=invalid,
            symbolMinutes=symbols,freshPct=pct(cov['fresh'],symbols),**cov,
            consecutivePollPairs=intervals,longPollGaps=missing_polls,
            tradeGapIncrements=gaps if intervals else None,disconnectIncrements=dict(disc) if intervals else None,
            eventMinusCloseMedianOfMediansMs=median(starts) if starts else None,
            receiptMinusEventMedianOfMediansMs=median(receipts) if receipts else None),
        spot=dict(mappedSamples=spot_n,freshFinals90sPct=pct(spot_fresh,spot_n),
            distinctDecisions=len(decisions),statusCounts=dict(counts),
            decisionReadyPct=pct(counts['READY'],sum(counts.values()))),
        groups=[stats(k,rows) for k,rows in sorted(groups.items())],
        scope='Up to 24h sampled polls. No imputation. Capped tape, first accepted sample/symbol per 120m, due rows lost on restart excluded. Directional response to observed side, not fills or intent. Wilson assumes IID. Broad ex-self median on same sample timestamps, >=30 peers. Approximate clustered interval by UTC 4h entry blocks, no multiplicity adjustment. Costs in percentage points. No promotion.')

class Evidence:
    def __init__(self,output=None):
        self.records=deque(maxlen=1440)
        self.bad=0;self.truncated=False
        if output is None:return
        left=16_000_000
        paths=[]
        for path in sorted(output.glob('20*.jsonl'),reverse=True)[:2]:
            size=path.stat().st_size
            paths.append((path,max(0,size-left)))
            left-=size
            if left<=0:self.truncated=True;break
        for path,offset in reversed(paths):
            with path.open('rb') as f:
                if offset:f.seek(offset);f.readline()
                for line in f:
                    try:
                        row=json.loads(line)
                        if row.get('schema')=='office-evidence-1':self.add(row)
                    except (ValueError,TypeError,KeyError,AttributeError):self.bad+=1
    def add(self,row):
        now=row['timeMs']
        if self.records and self.records[-1]['timeMs']>=now:return
        while self.records and self.records[0]['timeMs']<=now-86400000:self.records.popleft()
        self.records.append({k:row[k] for k in ('timeMs','session','minute','ws','spot','spotDecision','spotCutoff','reaction')})
    def summary(self):
        return dict(rolling(self.records),badLogRows=self.bad,bootReadCapped=self.truncated)

def counts(d):
    rows=list(d.get('summary',{}).values())
    # Sum the leaf count of each instrument. Do not count array elements.
    totals={tier:{side:sum(r['tiers'][tier][side]['count'] for r in rows)
                  for side in ('BUY','SELL')} for tier in ('SHARK','WHALE')}
    return dict(symbols=len(rows),complete=sum(bool(r['complete']) for r in rows),
                fresh=sum(bool(r['fresh']) for r in rows),counts=totals,
                verified=all(n==d.get('totals',{}).get(t,{}).get(s,{}).get('count')
                             for t,v in totals.items() for s,n in v.items()))

class ResponseAudit:
    """First sampled event per symbol per two hours. No wallet or fill inference."""
    def __init__(self,output=None):
        self.windows=[]
        self.evidence=Evidence(output)
        self.session=time.time_ns()
        self.until={}
        now=int(time.time()*1000)
        for row in self.evidence.records:
            for symbol in row['reaction'].get('accepted',[]):
                until=row['reaction']['sampleMs']+7200000
                if now<until<=now+7200000:self.until[symbol]=until

    def sample(self,now,prices,events):
        from statistics import median
        completed=[]
        for start,base,selected,due in self.windows:
            while due and now-start>=due[0]*60000:
                h=due.pop(0)
                timely=now-start-h*60000<=15000
                moves={s:100*(prices[s]/v-1) for s,v in base.items() if s in prices and v>0} if timely else {}
                for s,signal in selected.items():
                    peers=[r for key,r in moves.items() if key!=s]
                    sign=1 if signal['side']=='BUY' else -1
                    gross=sign*moves[s] if s in moves else None
                    excess=gross-sign*median(peers) if gross is not None and len(peers)>=30 else None
                    completed.append(dict(signal,startMs=start,endMs=now,horizon=h,grossSidePct=gross,
                        marketN=len(peers),sideExcessPct=excess,
                        netEst10x={c:10*(gross-float(c)) if gross is not None else None for c in ('0.10','0.20','0.30')}))
        self.windows=[w for w in self.windows if w[-1]]
        self.until={s:t for s,t in self.until.items() if t>now}
        selected={}
        for e in sorted(events,key=lambda x:x['receivedMs']):
            s=e['symbol']
            if s in self.until or s not in prices or not 0<=now-e['receivedMs']<60000:continue
            self.until[s]=now+7200000
            selected[s]={k:e.get(k) for k in ('symbol','tier','kind','side','eventMs','receivedMs','quoteUSDT')}
        if selected:self.windows.append((now,dict(prices),selected,[1,5,15,30,60,120]))
        return dict(accepted=list(selected),sampleMs=now,offered=len(events),openSymbols=len(self.until),closed=completed,
                    scope='sampled recent feed, first per symbol per 120m this process, <=10s reference prices, side not a forecast, broad crypto median ex self; not fills')

def report(stream,spot,radar,scan,responses):
    now=int(time.time()*1000)
    ws=stream.status()
    c=ws['minuteCloseCoverage']
    stat=dict(scan());stat.pop('cacheSkippedSymbols',None)
    totals={}
    for m in (5,15,30,60):
        packet=stream.large_trade_status(minutes=m)
        totals[str(m)]=counts(packet)
    stamp=int(time.time()*1000)
    prices=stream.prices(set(packet['summary']),stamp)
    reaction=responses.sample(stamp,prices,packet['events']+packet['behaviour']['recent'])
    cycle=(radar.status().get('latestCycle') or {}) if radar else {}
    result=dict(schema='office-evidence-1',session=responses.session,timeMs=now,scan=stat,site='OFFICE',reaction=reaction,
        minute=dict(cutoff=c['cutoff'],universe=c['universe'],fresh=c['fresh'],
                    missing=len(c['missing']),late=len(c['late']),heldWithinMissing=c.get('heldWithinMissing',0)),
        ws={k:ws.get(k) for k in ('onlineConnections','tradeIdGaps','recoveryQueued','lag1m','disconnects')},
        spot=spot.status(include_symbols=False) if spot else None,
        spotDecision=cycle.get('spotDecisionStatus'),spotCutoff=cycle.get('cutoff'),
        tape=totals,patterns=packet.get('behaviour',{}))
    responses.evidence.add(result)
    result['evidence']=responses.evidence.summary()
    return result

def pack(trial,folder):
    # Never read source databases, intermediate scorecards or unfinished batches.
    status=folder/'batch-status.json'
    if not status.is_file():return
    dest=trial/'office-monitor'/(folder.name+'.zip')
    if dest.exists():return
    files=[status,dest.parent/'latest.json',dest.parent/'swing-sync.json']
    for suffix in ('mtf-status.json','mtf-validation.json','market-data-health.json','pipeline-summary.json','r12-spot-summary.json','batch.json','mtf-screen.json','mtf-scorecard.csv'):
        files.extend(folder.glob('*-'+suffix))
    files.extend(folder/'R8'/n for n in ('r8-evidence.json','r8-data-coverage.json','SWING-STATUS.json','R8-UNAVAILABLE.json'))
    # Include a standalone monitor summary for readers that skip nested fields.
    latest=dest.parent/'latest.json'
    files.extend(sorted(dest.parent.glob("20*.jsonl"),reverse=True)[:2])
    left=90_000_000
    skipped=[]
    tmp=dest.with_suffix('.tmp')
    with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=2) as z:
        if latest.is_file():
            payload=json.loads(latest.read_bytes())
            if 'evidence' in payload:
                ev=json.dumps(dict(payload['evidence'],timeMs=payload.get('timeMs'))).encode()
                z.writestr('evidence.json',ev);left-=len(ev)
        for f in files:
            if not f.is_file():continue
            size=f.stat().st_size
            if size>left:skipped.append(f.name);continue
            z.write(f,f.name);left-=size
        z.writestr('scope.json',json.dumps(dict(omittedForSize=skipped,scope='summary only, live snapshot timestamp independent of batch')))
    os.replace(tmp,dest)

def run(main,stop,stream,spot,radar,scan):
    trial=main.parent/'trial'
    output=trial/'office-monitor';output.mkdir(exist_ok=True)
    def check_release():
        from office_release import stage
        while not stop.wait(300):
            try:stage(main.parent)
            except Exception as e:print('MAIN stage retained:',str(e)[:160],flush=True)
    threading.Thread(target=check_release,name='office-release-stage',daemon=True).start()
    def swing_worker():
        if stop.wait(90):return
        import office_swing
        office_swing.run(trial,stop)
    threading.Thread(target=swing_worker,name='office-swing-pilot',daemon=True).start()
    reactions=ResponseAudit(output)
    next_sample=time.monotonic()+5
    while not stop.wait(max(0,next_sample-time.monotonic())):
        next_sample=max(next_sample+60,time.monotonic()+55)
        try:
            result=report(stream,spot,radar,scan,reactions)
            line=json.dumps(result,allow_nan=False)
            p=output/'latest.tmp';p.write_text(line,encoding='utf8');os.replace(p,output/'latest.json')
            result.pop('evidence')
            line=json.dumps(result,allow_nan=False)
            with (output/time.strftime('%Y%m%d.jsonl')).open('a',encoding='utf8') as f:f.write(line+'\n')
            for folder in sorted((trial/'results').glob('20*'),reverse=True)[:3]:
                pack(trial,folder)
        except Exception as exc:print('OFFICE monitor:',str(exc)[:180],flush=True)
