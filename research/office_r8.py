"""Snapshot research-only SQLite, prune DERIVED copy to export cutoff, replay.
No production writes. Separate output; never overwrite a prior result.
"""
import argparse, csv, hashlib, io, json, sqlite3, tempfile, zipfile, time
from pathlib import Path
from contextlib import closing
from research import r8_panel
from eval_r8 import evaluate

def supplement_candles(dbpath, symbols, minutes, lower, now, *, seconds=45):
    """Read missing native HTF from the same collector DB, preserving receipts.
    Never synthesize Frozen R8 inputs or relabel an incomplete archive as full.
    """
    from research.lab_grid import mtf_native
    from research.shadow_replay import M
    f=io.StringIO(newline="")
    writer=csv.writer(f)
    writer.writerow(("symbol","closeMs","receivedMs","openMs","open","high","low","close","quoteVolume","takerBuyQuote"))
    info=dict(source="market_observations_readonly",status="unavailable",rows=0,symbolsRead=0,
              cutoffMs=now,lowerMs=lower-36*60*M)
    if not dbpath.is_file():return f.getvalue(),info
    deadline=time.monotonic()+seconds
    try:
        with closing(sqlite3.connect(dbpath.resolve().as_uri()+"?mode=ro",uri=True,timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            db.set_progress_handler(lambda:int(time.monotonic()>=deadline),10000)
            for symbol in sorted(symbols):
                if time.monotonic()>=deadline:
                    info["status"]="partial_deadline";break
                for b in mtf_native(db,symbol,minutes,info["lowerMs"],now).b:
                    writer.writerow((symbol,b.close,b.receipt,b.close-minutes*M+1,b.o,b.h,b.l,b.c,b.q,b.buy))
                    info["rows"]+=1
                info["symbolsRead"]+=1
            else:info["status"]="read_attempted" if info["rows"] else "no_native_rows"
    except sqlite3.Error as exc:
        info.update(status="partial_read_error",error=str(exc)[:180])
    return f.getvalue(),info

def evidence(panel,report):
    from collections import defaultdict
    from statistics import mean
    episodes=panel.get('lifecycleReconstruction',[])
    paired={(x['trigger'],x['horizon']):x for ep in episodes for x in ep['exits']}
    first={x['trigger'] for ep in episodes for x in ep['links'] if x['first']}
    groups=defaultdict(list)
    for r in panel['rows']:
        if r['status']=='OBSERVED':
            groups[r['family'],r['direction'],r['lane'],r['horizon']].append(r)
    out=[]
    for (family,direction,lane,h),rows in sorted(groups.items()):
        def avg(seq):return mean(seq) if seq else None
        matched=[r['grossMatchedExcess'] for r in rows if r.get('grossMatchedExcess') is not None]
        alpha=[r['grossBetaAlpha'] for r in rows if r.get('grossBetaAlpha') is not None]
        pairs=[paired[r['trigger'],h] for r in rows if lane=='PATH' and (r['trigger'],h) in paired]
        out.append(dict(family=family,direction=direction,lane=lane,horizon=h,n=len(rows),
            benchmark=rows[0]['benchmark'],firstEpisodeN=sum(r['trigger'] in first for r in rows),
            matchedN=len(matched),alphaN=len(alpha),meanGrossMatched=avg(matched),meanGrossBetaAlpha=avg(alpha),
            pairedN=len(pairs),pairedGrossE2=avg([r['e2'] for r in pairs]),pairedGrossE3=avg([r['e3'] for r in pairs]),
            netPath={str(c):mean(r['gross'] for r in rows)-c for c in (.1,.2,.35)}))
    return dict(status='SAMPLE_ONLY',snapshotMs=panel['snapshotMs'],counts=panel['counts'],observedGroups=out,
                bookQuoteDiagnostics=[{k:r[k] for k in ('lane','horizon','rule','direction','observed','planned','gross','net')}
                    for r in report['rows'] if r['cohort']=='NONOVERLAP_8H' and r['lane'].startswith('BOOK_') and not r['lane'].endswith('ALIGNED')],
                notes=['Observed groups use PATH returns, including BOOK proxy. E2/E3 paired first PATH episodes only. Quote diagnostics separate, no actual fills.'])

def swing_replay(db,asof,deadline):
    """S1/S2 research paths. Archive parity rows have boundary timestamps,
    not candle close-minus-one timestamps. Never shift a row across entry."""
    from collections import Counter,defaultdict
    from statistics import mean,median
    from bisect import bisect_left,bisect_right
    from math import isfinite
    from eval_r8 import Bar,shrunk_beta,signed,extremes
    from swing_backtest import HOUR,SWING_HORIZONS_HOURS,split_eligible
    try:from research.swing_rules import select
    except ImportError:from swing_rules import select
    step=4*HOUR;day=6*step
    end=asof//step*step
    first=end-56*day
    split=end-28*day
    counts=Counter();groups=defaultdict(list);cool={}
    def guard():
        if time.monotonic()>=deadline:raise TimeoutError('Swing diagnostic deadline')
    oi=defaultdict(dict)
    for sym,t,x,usd in db.execute("""SELECT symbol,close_ts,oi,oi_usd FROM swing_metrics_4h
            WHERE source='ARCHIVE_PARITY' AND checksum_ok=1 AND dq_status='OK'
            AND close_ts BETWEEN ? AND ? ORDER BY symbol,close_ts""",(first-7*step,end-1)):
        if t%step==0 and x and usd and x>0 and usd>0 and isfinite(x) and isfinite(usd):
            oi[sym][t]=x
    info=dict(schema='office-swing-path-v1',firstMs=first,splitMs=split,endMs=end,
              horizonsHours=list(SWING_HORIZONS_HOURS),resolution='native 4h',status='UNVERIFIED',
              paritySymbols=len(oi),counts=counts,groups=[],
              notes=['Rolling diagnostic only, no independent validation or actual fills.',
                     'OI uses strict prior 4h ARCHIVE_PARITY boundary and its 24h lag.',
                     'Spot, receipt latency and book fills are not inferred.',
                     'Entry at next open, hold to horizon. Non-overlap per symbol/rule/side/horizon.',
                     'Full-size Regular carry on (entry, exit], missing cadence excluded from net.'])
    if not oi:return dict(info,reason='NO_VERIFIED_OI')
    bars={};vols={};daily={};fund={}
    for sym in oi:
        guard()
        bars[sym]={};vols[sym]={};daily[sym]={}
        for tf,unit,n,dest in [('4h',step,200,bars[sym]),('1d',day,16,daily[sym])]:
            for t,o,h,l,c,q,b in db.execute("""SELECT open_ts,o,h,l,c,qvol,taker_buy_q FROM swing_bars
                WHERE symbol=? AND tf=? AND dq_status='OK' AND open_ts BETWEEN ? AND ?""",
                (sym,tf,first-n*unit,end-unit)):
                bar=Bar(t,o,h,l,c)
                if t%unit or not bar.valid() or not 0<=b<=q or not isfinite(q):continue
                dest[t]=bar
                if tf=='4h':vols[sym][t]=(q,b)
        rows=list(db.execute("""SELECT funding_time,rate,interval_hours,dq_status,rate_type
             FROM swing_funding WHERE symbol=? AND funding_time BETWEEN ? AND ?
             AND (rate_type='Regular' OR dq_status!='OK') ORDER BY funding_time""",(sym,first-day,asof)))
        fund[sym]=([r[0] for r in rows],rows)
    def valid_rate(r):
        return r[3:] == ('OK','Regular') and isfinite(r[1]) and r[2] in (1,2,4,8)
    def carry(sym,t,exit_ts,side):
        stamps,rows=fund[sym]
        i=bisect_right(stamps,t)-1
        if i<0 or not valid_rate(rows[i]):return None
        total=0.
        for j in range(i+1,len(rows)):
            row=rows[j]
            if not valid_rate(row) or row[0]-stamps[j-1]!=row[2]*HOUR:return None
            if row[0]>exit_ts:return (1 if side=='LONG' else -1)*100*total
            total+=row[1]
        return None
    for t in range(first,end,step):
        guard()
        part='discovery' if t<split else 'holdout'
        if not split_eligible(t,168,split,part):
            counts['purged4h']+=1;continue
        # Only symbols with parity history known before t can enter beta.
        active=[s for s,d in oi.items() if t-step in d and t-7*step in d]
        cohort={}
        for sym in active:
            seq=[bars[sym].get(k) for k in range(t-200*step,t,step)]
            if not all(seq):counts['warmup4h']+=1;continue
            cohort[sym]=seq
        returns={}
        if len(cohort)>=5 and len(cohort)==len(active):
            for s,x in cohort.items():
                returns[s]=[b.c/a.c-1 for a,b in zip(x[-127:-7],x[-126:-6])]
            market=[median(v) for v in zip(*returns.values())]
            move=median(x[-1].c/x[-7].c-1 for x in cohort.values())
        for sym,seq in cohort.items():
            guard()
            dayend=t//day*day
            days=[daily[sym].get(k) for k in range(dayend-15*day,dayend,day)]
            if not all(days):counts['warmupDaily']+=1;continue
            stamps,rows=fund[sym]
            i=bisect_left(stamps,t)-1
            if i<0 or not valid_rate(rows[i]) or t-stamps[i]>rows[i][2]*HOUR:
                counts['fundingMissing']+=1;continue
            funding8=800*rows[i][1]/rows[i][2]
            change=100*(oi[sym][t-step]/oi[sym][t-7*step]-1)
            beta=shrunk_beta(returns[sym],market,15) if returns else None
            if beta is None:counts['s1BetaUnavailable']+=1
            volume=[vols[sym][b.open_ts] for b in seq]
            counts['eligibleSymbolTimes']+=1
            for side,sign in [('LONG',1),('SHORT',-1)]:
                rs=None if beta is None else sign*(seq[-1].c/seq[-7].c-1-beta*move)
                rules=select(seq,days,side,change,funding8,rs,volume)
                if rules is None:counts['invalid']+=1;continue
                for rule in rules:
                    counts[rule]+=1
                    for h in SWING_HORIZONS_HOURS:
                        key=(sym,rule,side,h);finish=t+h*HOUR
                        if finish>end:counts['pending']+=1;continue
                        if t<cool.get(key,0):counts['overlap']+=1;continue
                        cool[key]=finish
                        path=[bars[sym].get(k) for k in range(t,finish,step)]
                        if not all(path):counts['incomplete']+=1;continue
                        price=path[0].o
                        gross=signed(path[-1].c,price,side)
                        bounds=[extremes(b,price,side) for b in path]
                        cost=carry(sym,t,finish,side)
                        groups[part,rule,side,h].append((gross,max(x[0] for x in bounds),min(x[1] for x in bounds),cost))
    for (part,rule,side,h),samples in sorted(groups.items()):
        net=[g-.2-c for g,_,_,c in samples if c is not None]
        info['groups'].append(dict(partition=part,rule=rule,side=side,hours=h,n=len(samples),
            meanGrossPct=mean(x[0] for x in samples),meanMfePct=mean(x[1] for x in samples),meanMaePct=mean(x[2] for x in samples),
            netN=len(net),meanNet020Pct=mean(net) if net else None,winNet020=sum(x>0 for x in net)/len(net) if net else None))
    if not counts['eligibleSymbolTimes']:return dict(info,reason='NO_ELIGIBLE_SYMBOL_TIMES')
    return dict(info,status='SAMPLE_ONLY',reason='NATIVE_PATHS' if groups else 'NO_OBSERVED_PATHS')


def swing_status(path,asof):
    if not path.is_file():return dict(status='UNVERIFIED',reason='NO_SEPARATE_HISTORY')
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('PRAGMA trusted_schema=OFF')
            timeout=time.monotonic()+10
            db.set_progress_handler(lambda:int(time.monotonic()>timeout),10000)
            db.execute('BEGIN')
            dq={t:dict(db.execute(f'SELECT dq_status,COUNT(*) FROM {t} WHERE {col}<=? GROUP BY dq_status',(asof,)))
                 for t,col in [('swing_bars',"open_ts + CASE tf WHEN '4h' THEN 14400000 WHEN '1d' THEN 86400000 END"),('swing_metrics_4h','close_ts'),('swing_funding','funding_time')]}
            result=dict(status='INTEGRITY_ONLY',dq=dq,regular=db.execute("SELECT COUNT(*) FROM swing_funding WHERE funding_time<=? AND rate_type='Regular' AND dq_status='OK'",(asof,)).fetchone()[0],
                        embargo4h=42,reason='Requires independent cohort, parity, split and embargo')
            try:
                result['replay']=swing_replay(db,asof,timeout)
                json.dumps(result['replay'],allow_nan=False)
                result.update(status=result['replay']['status'],reason=result['replay']['reason'])
            except (ImportError,sqlite3.Error,TimeoutError,ArithmeticError,ValueError,TypeError,KeyError) as exc:
                result.update(replay=None,reason='REPLAY_BLOCKED: '+str(exc)[:160])
            return result
    except sqlite3.Error as e:return dict(status='UNVERIFIED',reason=str(e)[:160])

def run(detail, capture, output):
    output.mkdir(parents=True,exist_ok=True)
    # The independent history may be evaluable even when R8 capture is absent.
    with zipfile.ZipFile(detail) as source:
        cutoff=int(json.loads(source.read('detail/manifest.json'))['snapshotMs'])
    with (output/"SWING-STATUS.json").open("x",encoding="utf8") as f:
        result=swing_status(capture.parent/"swing_history.sqlite",cutoff)
        pilot=capture.parent.parent/'trial/swing-pilot/swing_history.sqlite'
        if capture.parent.name.lower()=='database' and pilot.is_file():
            result['separateOfficePilot']=swing_status(pilot,cutoff)
        json.dump(result,f,allow_nan=False)
    if not capture.is_file():
        (output/"R8-UNAVAILABLE.json").write_text(json.dumps({"status":"CAPTURE_NOT_FOUND","path":str(capture)}))
        return
    with zipfile.ZipFile(detail) as z, tempfile.TemporaryDirectory(prefix="r8-derived-",dir=output) as temp:
        manifest=json.loads(z.read("detail/manifest.json")); now=int(manifest["snapshotMs"])
        lower=int(manifest["sections"]["candles_1m"].get("fromExclusiveMs",now-86400000))
        snapshot=output/"research_r8.sqlite"
        if snapshot.exists():raise ValueError("refuse overwrite")
        with closing(sqlite3.connect(capture.resolve().as_uri()+"?mode=ro",uri=True,timeout=10)) as a, closing(sqlite3.connect(snapshot)) as b:
            a.backup(b,pages=500,sleep=.05)
            expected={"r8_coverage_manifests","r8_coverage_compact","r8_raw_triggers","r8_quote_probes","r8_quote_samples"}
            tables={r[0] for r in b.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables!=expected:raise ValueError("Unknown R8 schema; snapshot retained intact for manual audit.")
            # Only new copy is modified; do not mix future observations with DETAIL cutoff.
            with b:
                pred="trigger_id IN (SELECT trigger_id FROM r8_raw_triggers WHERE ts_ms<=? OR ts_ms>?)"
                b.execute("DELETE FROM r8_quote_samples WHERE sample_ts>? OR source_ts>? OR "+pred,(now,now,lower,now))
                b.execute("DELETE FROM r8_quote_probes WHERE due_ts>? OR sample_ts>? OR source_ts>? OR "+pred,(now,now,now,lower,now))
                b.execute("DELETE FROM r8_raw_triggers WHERE ts_ms<=? OR ts_ms>?",(lower,now))
                b.execute("DELETE FROM r8_coverage_compact WHERE minute_ts<=? OR minute_ts>?",(lower,now))
            b.execute("VACUUM")
            if b.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("R8 copy integrity failure")
        root=Path(temp);packet=root/"panel.zip";prod=root/"candles.sqlite"
        manifest["researchR8"]={"status":"partial","sha256":r8_panel.file_hash(snapshot),"boundedSeparateSnapshot":True}
        symbols=set()
        with closing(sqlite3.connect(prod)) as db, z.open("detail/candles_1m.csv") as f:
            db.execute("CREATE TABLE market_observations(kind text,symbol text,source_ts int,payload text)")
            db.execute("CREATE INDEX ix ON market_observations(kind,symbol,source_ts)")
            rows=csv.DictReader(io.TextIOWrapper(f,"utf8"))
            def causal_rows():
                for r in rows:
                    if int(r["receivedMs"])>now or int(r["closeMs"])>=now:continue
                    symbols.add(r["symbol"])
                    yield ("kline_1m",r["symbol"],int(r["closeMs"]),json.dumps([int(r["openMs"]),r["open"],r["high"],r["low"],r["close"],r["volume"],int(r["closeMs"])]))
            db.executemany("INSERT INTO market_observations VALUES (?,?,?,?)",causal_rows());db.commit()
        supplemental={}
        with zipfile.ZipFile(packet,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=3) as p:
            for n in ("candles_1m","candles_5m","candles_15m","technical"):
                member="detail/"+n+".csv"
                if member in z.namelist():p.writestr(member,z.read(member))
                elif n in ("candles_5m","candles_15m"):
                    minutes=5 if n=="candles_5m" else 15
                    content,info=supplement_candles(capture.parent/"signals.sqlite3",symbols,minutes,lower,now)
                    supplemental[n]=info
                    # Empty CSV means unavailable, not fabricated observations;
                    # attribution still reports observed gross/missing controls.
                    p.writestr(member,content)
            manifest["r8TrialSupplement"]=supplemental
            p.writestr("detail/manifest.json",json.dumps(manifest))
        with zipfile.ZipFile(packet) as p:
            panel=r8_panel.run(p,local_snapshot=snapshot)
        panel["trialSupplement"]=supplemental
        (output/"r8-data-coverage.json").write_text(json.dumps(supplemental,indent=2),encoding="utf8")
        with (output/"r8-panel.json").open("x",encoding="utf8") as f:json.dump(panel,f,allow_nan=False)
        exits=evaluate(prod,snapshot)
        with (output/"r8-exit.json").open("x",encoding="utf8") as f:json.dump(exits,f,allow_nan=False)
        (output/"r8-evidence.json").write_text(json.dumps(evidence(panel,exits),allow_nan=False),encoding='utf8')

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("detail",type=Path);p.add_argument("capture",type=Path);p.add_argument("output",type=Path);a=p.parse_args();run(a.detail,a.capture,a.output)
