"""OFFICE only. Bounded observational evidence, no calls to trading or SQLite."""
import json, os, time, zipfile, threading
from pathlib import Path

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
    def __init__(self):
        self.windows=[]
        self.until={}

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
        if selected:self.windows.append((now,prices,selected,[1,5,15,30,60,120]))
        return dict(openSymbols=len(self.until),closed=completed,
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
    return dict(timeMs=now,scan=stat,site='OFFICE',reaction=reaction,
        minute=dict(cutoff=c['cutoff'],universe=c['universe'],fresh=c['fresh'],
                    missing=len(c['missing']),late=len(c['late'])),
        ws={k:ws.get(k) for k in ('onlineConnections','tradeIdGaps','recoveryQueued','lag1m','disconnects')},
        spot=spot.status(include_symbols=False) if spot else None,
        spotDecision=radar.status().get('latestCycle',{}).get('spotDecisionStatus') if radar else None,
        tape=totals,patterns=packet.get('behaviour',{}))

def pack(trial,folder):
    # Never read source databases, intermediate scorecards or unfinished batches.
    status=folder/'batch-status.json'
    if not status.is_file():return
    dest=trial/'office-monitor'/(folder.name+'.zip')
    if dest.exists():return
    files=[status]
    for suffix in ('mtf-status.json','market-data-health.json','pipeline-summary.json','r12-spot-summary.json','batch.json','mtf-screen.json','mtf-scorecard.csv'):
        files.extend(folder.glob('*-'+suffix))
    files.extend(folder/'R8'/n for n in ('r8-evidence.json','r8-data-coverage.json','SWING-STATUS.json','R8-UNAVAILABLE.json'))
    files.append(dest.parent/'latest.json')
    files.extend(sorted(dest.parent.glob("20*.jsonl"),reverse=True)[:2])
    left=90_000_000
    skipped=[]
    tmp=dest.with_suffix('.tmp')
    with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=2) as z:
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
    reactions=ResponseAudit()
    next_sample=time.monotonic()+5
    while not stop.wait(max(0,next_sample-time.monotonic())):
        next_sample=max(next_sample+60,time.monotonic()+55)
        try:
            line=json.dumps(report(stream,spot,radar,scan,reactions),allow_nan=False)
            p=output/'latest.tmp';p.write_text(line,encoding='utf8');os.replace(p,output/'latest.json')
            with (output/time.strftime('%Y%m%d.jsonl')).open('a',encoding='utf8') as f:f.write(line+'\n')
            for folder in sorted((trial/'results').glob('20*'),reverse=True)[:3]:
                pack(trial,folder)
        except Exception as exc:print('OFFICE monitor:',str(exc)[:180],flush=True)
