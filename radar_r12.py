"""R12 independent prospective one-minute research worker.
Never blocks or replaces the live scalp signal engine. Uses only existing caches.
"""
import json,time,sqlite3,threading,math,os
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from filters import r12, r12_micro, r7_live
import r8_shadow
from move_path import classify
import r12_dataset
from scan_math import parse_klines, rsi, macd_hist, extra_indicators
from stream_engine import close_at
STEP=60000
HORIZONS=(5,15,30,60)
def ms():return int(time.time()*1000)
def pack(v):return json.dumps(v,allow_nan=False,separators=(',',':'))
class RadarR12:
    def __init__(self,path,lock,engine,spot=None):
        self.path,self.db_lock,self.engine=str(path),lock,engine
        self.spot=spot
        self.adaptive_depth=None
        self.dataset_enabled=os.getenv('SCANNER_R12_DATASET','1')=='1'
        self.r7=r7_live.Forward() if os.getenv('SCANNER_R7_FORWARD','0')=='1' else None
        self.r7_meta={};self.r7_rows=[];self.r7_counts=Counter()
        self.r8=None
        self.lock=threading.RLock();self.latest={};self.last_error=None;self.cut=None
        self.context={};self.context_at=0;self.market24={};self.context_error=None
        self.rows={};self.reasons={};self.symbols=[];self.finished=False
        with self.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS r12_cycles(cutoff INTEGER PRIMARY KEY,finished INTEGER,universe INTEGER,eligible INTEGER,coverage TEXT,reasons TEXT);
            CREATE TABLE IF NOT EXISTS r12_chase_diagnostics(cutoff INTEGER PRIMARY KEY,counts TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS r7_cycles(cutoff INTEGER PRIMARY KEY,counts TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS r12_events(symbol TEXT,cutoff INTEGER,decision INTEGER,rule TEXT,state TEXT,direction TEXT,version TEXT,payload TEXT,PRIMARY KEY(symbol,cutoff,rule,direction));
            CREATE TABLE IF NOT EXISTS r12_entries(id INTEGER PRIMARY KEY,symbol TEXT,cutoff INTEGER,decision INTEGER,rule TEXT,direction TEXT,entry_at INTEGER,quote REAL,atr REAL,complete INTEGER DEFAULT 0,UNIQUE(symbol,cutoff,rule,direction));
            CREATE INDEX IF NOT EXISTS r12_pending ON r12_entries(entry_at) WHERE complete=0;
            CREATE TABLE IF NOT EXISTS r12_outcomes(entry_id INTEGER,horizon INTEGER,state TEXT,gross REAL,mfe REAL,mae REAL,evaluated INTEGER,PRIMARY KEY(entry_id,horizon));
            """)
            if self.dataset_enabled:r12_dataset.schema(db)
        if self.r7 and os.getenv("SCANNER_R8_CAPTURE","0")=="1":
            try:self.r8=r8_shadow.Collector(path,engine)
            except Exception as exc:print("R8 capture disabled:",exc,flush=True)
        if self.r7:print('R7 FORWARD SHADOW enabled: seven rule families, PRICE_PATH vs BOOK, no live ranking change.',flush=True)
    def set_market(self,metadata):
        if self.r7:self.r7_meta={s:classify(s,v.get('contractType'),v.get('underlyingType')) for s,v in metadata.items()}
    @contextmanager
    def db(self,read=False):
        if read:
            db=sqlite3.connect(Path(self.path).resolve().as_uri()+'?mode=ro',uri=True,timeout=5);db.row_factory=sqlite3.Row
            try:yield db
            finally:db.close()
        else:
            with self.db_lock:
                db=sqlite3.connect(self.path,timeout=15);db.row_factory=sqlite3.Row
                try:yield db;db.commit()
                except Exception:db.rollback();raise
                finally:db.close()
    def refresh_context(self,now):
        """Bulk historical context from existing archive, outside fresh decision window."""
        from collections import defaultdict
        from statistics import pstdev,mean
        groups=defaultdict(list);funding={};volume={}
        try:
            with self.db(read=True) as db:
                for row in db.execute("SELECT symbol,source_ts,payload FROM market_observations WHERE kind='oi' AND source_ts BETWEEN ? AND ? AND received_at<=? ORDER BY source_ts",(now-130*STEP,now,now)):
                    try:
                        x=float(json.loads(row['payload'])['sumOpenInterest'])
                        if math.isfinite(x) and x>0:groups[row['symbol']].append((row['source_ts'],x))
                    except (ValueError,TypeError,KeyError):continue
                for kind,target in (('mark_funding',funding),('ticker24h',volume)):
                    for row in db.execute("SELECT symbol,source_ts,payload FROM market_observations WHERE kind=? AND source_ts BETWEEN ? AND ? AND received_at<=? ORDER BY source_ts",(kind,now-40*STEP,now,now)):
                        try:target[row['symbol']]=(row['source_ts'],json.loads(row['payload']))
                        except (ValueError,TypeError):continue
            context={}
            for s in set(groups)|set(funding):
                d={};series=groups.get(s,[]);by=dict(series)
                if series:
                    t,x=series[-1];old=by.get(t-15*STEP)
                    if old and now-t<=20*STEP:
                        delta=100*(x/old-1);d.update(oiDelta15=delta,oiSourceTs=t)
                        history=[100*(v/by[ts-15*STEP]-1) for ts,v in series[:-1] if ts-15*STEP in by]
                        if len(history)>=10 and pstdev(history)>1e-10:d['oiZ']=(delta-mean(history))/pstdev(history)
                if s in funding:
                    t,v=funding[s]
                    try:
                        fr=float(v['lastFundingRate']);mark=float(v['markPrice']);idx=float(v['indexPrice'])
                        if math.isfinite(fr) and math.isfinite(mark) and math.isfinite(idx) and idx>0:
                            d.update(fundingSnapshot=fr,basisPct=100*(mark/idx-1),fundingSourceTs=t)
                    except (ValueError,TypeError,KeyError):pass
                context[s]=d
            vols={}
            for s,(t,v) in volume.items():
                try:
                    q=float(v['quoteVolume'])
                    if math.isfinite(q) and q>0:vols[s]=(t,q)
                except (KeyError,TypeError,ValueError):pass
            self.context,self.market24=context,vols;self.context_at=now;self.context_error=None
        except Exception as exc:self.context_error=str(exc)[:180]
    def book(self,s,now):
        with self.engine.lock:
            book=self.engine.best_book.get(s);connected=self.engine.connected.get((s,'depth'))
        if not book or connected is None:return None,None,None
        bid,ask,t,received=book
        if connected>received or not 0<=now-t<=5000 or not 0<=now-received<=5000 or not 0<bid<=ask:return None,None,None
        return ask,bid,100*(ask-bid)/((ask+bid)/2)
    def new_cycle(self,cut):
        self.cut=cut;self.rows={};self.reasons={};self.finished=False
        with self.engine.lock:self.symbols=sorted(self.engine.symbols)
        self.r7_rows=[];self.r7_counts=Counter();self.r7_btc_hourly=None;self.r7_error=None
        self.r7_inputs={}
        self.r8_cov={};self.r8_triggers=[]
        if self.r7:self.r7.prune(cut,set(self.symbols))
        # Rotate first-processed symbols fairly across time; no alphabetical starvation.
        if self.symbols:
            i=(cut//STEP*53)%len(self.symbols);self.symbols=self.symbols[i:]+self.symbols[:i]
    def tick(self):
        now=ms();cut=close_at(now,STEP)
        if self.cut!=cut:
            if self.cut is not None and not self.finished:self.finish()
            self.new_cycle(cut)
        if self.finished:
            if now-self.context_at>=60*STEP and now-cut>20000:self.refresh_context(now)
            return
        if now-cut>15000:self.finish();return
        if now-cut<1000:return
        btc=self.engine.candles('BTCUSDT','1m',61,cut+1) or []
        receipt=self.engine.receipt('BTCUSDT','1m',cut)
        if receipt is None or not 0<=receipt-cut<=15000 or receipt>now:btc=[]
        for s in self.symbols:
            if s in self.rows:continue
            now=ms()
            if now-cut>15000:break
            receipt=self.engine.receipt(s,'1m',cut)
            if receipt is None or receipt>now or not 0<=receipt-cut<=15000:self.reasons[s]='NO_TIMELY_WS_CLOSE';continue
            bars=self.engine.candles(s,'1m',61,cut+1)
            if not bars:self.reasons[s]='SEED_OR_GAP';continue
            ask,bid,spread=self.book(s,now)
            micro=self.engine.minute(s,cut,now)
            d=self.context.get(s,{}) if self.context_at<=cut else {}
            d={k:v for k,v in d.items() if (not k.startswith('oi') or 0<=cut-d.get('oiSourceTs',0)<=20*STEP) and (k not in ('fundingSnapshot','basisPct','fundingSourceTs') or 0<=cut-d.get('fundingSourceTs',0)<=40*STEP)}
            spot_status,spot=self.spot.snapshot(s,cut,now,bars) if self.spot is not None else ({"status":"DISABLED"},None)
            f=r12.features(bars,cut,self.engine.candles(s,'5m',31,cut+1) or [],self.engine.candles(s,'1h',31,cut+1) or [],btc,micro,d,ask,bid,spread,spot=spot)
            if f is not None:
                parsed=parse_klines(bars,cut+1);cl=[x['close'] for x in parsed]
                f['technical1m']={'rsi14':rsi(cl),'macdHistogram':macd_hist(cl),
                    'rsiDelta5':rsi(cl)-rsi(cl[:-5]),'macdDelta5':macd_hist(cl)-macd_hist(cl[:-5]),
                    **(extra_indicators(parsed) or {})}
                f['closedBar1m']=bars[-1]
                f['spotDataStatus']=spot_status
                f['adaptiveDepth100ms']=self.adaptive_depth.minute(s,cut) if self.adaptive_depth else None
                f['derivativeSource']={k:d.get(k) for k in ('oiSourceTs','fundingSourceTs')}
                f['contextAsOf']=self.context_at if d else None
            decision=ms()
            if decision-cut>15000:self.reasons[s]='PROCESSING_DEADLINE';break
            if f is None:self.reasons[s]='INVALID_FEATURE';continue
            # Missing fresh order book remains WAIT. Record decision and contemporaneous quote.
            f['decisionAt']=decision;f['receiptAt']=receipt
            self.rows[s]=(f,r12.candidates(f),sum(float(r[7]) for r in bars[-15:]))
            self.reasons[s]='OK'
            if self.r7:self.r7_inputs[s]=bars
        # Existing R12 gets the decision budget first. R7 may only use
        # remaining time; never delay the baseline's per-symbol decisions.
        if self.r7 and len(self.rows)==len(self.symbols):
            self.r7_drain(cut)
        elif self.r7 and ms()-cut<12000:
            self.r7_drain(cut)
    def r7_drain(self,cut):
        for s,bars in list(self.r7_inputs.items()):
            if ms()-cut>14500:break
            self.r7_inputs.pop(s,None)
            try:self.r7_sample(s,cut,bars)
            except Exception as exc:
                self.r7_counts['error']+=1;self.r7_error=str(exc)[:160]
    def r7_sample(self,s,cut,bars):
        if self.r7_meta.get(s)!='CRYPTO':self.r7_counts['outside_crypto_or_unknown']+=1;return
        t=ms()
        if t-cut>15000:self.r7_counts['deadline']+=1;return
        def native(sym,tf,n,step,prior=False):
            # At 5m/15m close use preceding native window, aggregate
            # the newly closed interval from the already visible 1m bars.
            end=cut if prior and (cut+1)%step==0 else cut+1
            raw=self.engine.candles(sym,tf,n,end,observed_at=t) or []
            return r12.parse(raw,cut)
        is5=(cut+1)%(5*STEP)==0
        five=native(s,'5m',31 if is5 else 15,5*STEP,True)
        fifteen=[];hourly=[];btc_hourly=[]
        if is5:
            fifteen=native(s,'15m',110,15*STEP,True) or native(s,'15m',15,15*STEP,True)
            if any((s,side) in self.r7.legs for side in (1,-1)):
                hourly=native(s,'1h',73,60*STEP)
                if self.r7_btc_hourly is None:self.r7_btc_hourly=native('BTCUSDT','1h',73,60*STEP)
                btc_hourly=self.r7_btc_hourly
        one=r12.parse(bars,cut)
        signals,cov=self.r7.select(s,cut,one,five,fifteen,hourly,btc_hourly)
        for (rule,side),state in cov.items():self.r7_counts[rule+':'+side+':'+state]+=1
        a=r12.atr(five);price=one[-1][4] if one else None
        d=ms()
        if self.r8:
            for rule in r7_live.RULES:
                for di in ('UP','DOWN'):
                    key=(s,'LONG' if di=='UP' else 'SHORT',rule)
                    state=cov.get((rule,di))
                    # No control from unevaluated or missing inputs.
                    code=(r8_shadow.NOT_EVALUATED if d-cut>15000 or (not is5 and rule not in ('SWEEP_RECLAIM','EXHAUSTION'))
                          else r8_shadow.NO_TRIGGER if state=='rejected'
                          else r8_shadow.NOT_EVALUATED if state=='trigger'
                          else r8_shadow.DATA_UNAVAILABLE)
                    self.r8_cov[key]=(code,r8_shadow.NOT_EVALUATED)
        if d-cut>15000:self.r7_counts['deadline']+=1;return
        if not a or not price:return
        ask,bid,spread=self.book(s,d)
        for rule,side in signals:
            key=(s,rule,side);cooldown=(60 if rule=='RUNNER_RECLAIM' else 15)*STEP
            if cut-self.r7.last.get(key,-10**18)<cooldown:
                self.r7_counts[rule+':cooldown']+=1;continue
            if len(self.r7_rows)>=40:
                self.r7_counts[rule+':cycle_cap']+=1;continue
            self.r7.last[key]=cut
            quote=ask if side=='UP' else bid
            chase=((quote-price) if side=='UP' else (price-quote))/a if quote is not None else None
            gated=(chase is not None and spread is not None and spread<=.08
                   and -.25<=chase<=.4)
            self.r7_rows.append((s,rule,side,d,a,price,quote,spread,chase,gated))
            if self.r8:
                di='LONG' if side=='UP' else 'SHORT'
                self.r8_cov[s,di,rule]=(r8_shadow.TRIGGERED,
                    r8_shadow.TRIGGERED if gated else r8_shadow.DATA_UNAVAILABLE if spread is None or quote is None or chase is None else r8_shadow.NO_TRIGGER)
                q=self.market24.get(s)
                qvol=q[1] if q and self.context_at<=cut and 0<=cut-q[0]<=40*STEP else None
                self.r8_triggers.append((s,rule,di,d,a,price,bid,ask,spread,gated,qvol))
            self.r7_counts[rule+':PATH_READY']+=1
            self.r7_counts[rule+(':BOOK_READY' if gated else ':BOOK_WAIT')]+=1
    def finish(self):
        cut=self.cut;coverage=Counter();reasons=Counter(self.reasons.get(s,'PROCESSING_DEADLINE') for s in self.symbols)
        rows=self.rows
        if self.r7:self.r7_counts['unprocessed_before_deadline']+=len(self.r7_inputs)
        chase_diagnostics=Counter()
        # Formula 25: same sampled cohort in both denominators; only aggregate after window.
        # Context received prior to cutoff; report as diagnostic, never as a retroactive trigger.
        sample={s:v for s,v in rows.items() if s in self.market24 and self.context_at<=cut and 0<=cut-self.market24[s][0]<=40*STEP}
        q15=sum(v[2] for v in sample.values());q24=sum(self.market24[s][1] for s in sample)
        for s,(f,tags,vol) in sample.items():
            if q15>0 and q24>0:f['rotationRatio']=(vol/q15)/(self.market24[s][1]/q24);f['rotationSample']=len(sample);f['rotationDiagnosticOnly']=True
        dataset_rows=list(r12_dataset.records(self.symbols,rows,self.reasons,cut,r12.VERSION)) if self.dataset_enabled else []
        with self.db() as db:
            if dataset_rows:db.executemany("INSERT OR IGNORE INTO r12_feature_samples VALUES(?,?,?,?,?,?,?)",dataset_rows)
            for s,(f,tags,_) in rows.items():
                for direction in ('UP','DOWN'):
                    chase_diagnostics[direction+':'+r12.chase_gate_reason(f,direction)]+=1
                for no,key in r12.FORMULAS.items():
                    if f.get(key) is not None:coverage[str(no)]+=1
                for rule,state,di in tags:
                    db.execute("INSERT OR IGNORE INTO r12_events VALUES(?,?,?,?,?,?,?,?)",(s,cut,f['decisionAt'],rule,state,di,r12.VERSION,pack(f)))
                    if state!='READY':continue
                    quote=f['quoteUp'] if di=='UP' else f['quoteDown']
                    if quote is None or not f['atr5m']:continue
                    # Entry at next whole 1m open after actual decision; quote is contextual only.
                    entry=(f['decisionAt']//STEP+1)*STEP
                    db.execute("INSERT OR IGNORE INTO r12_entries(symbol,cutoff,decision,rule,direction,entry_at,quote,atr) VALUES(?,?,?,?,?,?,?,?)",(s,cut,f['decisionAt'],rule,di,entry,quote,f['atr5m']))
            db.execute("INSERT OR IGNORE INTO r12_cycles VALUES(?,?,?,?,?,?)",(cut,ms(),len(self.symbols),len(rows),pack(dict(coverage)),pack(dict(reasons))))
            db.execute("INSERT OR IGNORE INTO r12_chase_diagnostics VALUES(?,?)",(cut,pack(dict(chase_diagnostics))))
            if self.r7:
                for s,rule,di,d,a,price,quote,spread,chase,gated in self.r7_rows:
                    for track,state,context in (('PATH','READY',None),('BOOK','READY' if gated else 'WAIT',quote)):
                        name='R7_'+rule+'_'+track
                        payload=pack(dict(version=r7_live.VERSION,price=price,atr5m=a,cutoff=cut,decisionAt=d,
                                          quote=context,spreadPct=spread,chaseATR=chase,track=track,assetGroup='CRYPTO',
                                          entryModel='NEXT_1M_OPEN',bookGatePassed=gated))
                        db.execute("INSERT OR IGNORE INTO r12_events VALUES(?,?,?,?,?,?,?,?)",
                                   (s,cut,d,name,state,di,r7_live.VERSION,payload))
                        if state=='READY':
                            db.execute("INSERT OR IGNORE INTO r12_entries(symbol,cutoff,decision,rule,direction,entry_at,quote,atr) VALUES(?,?,?,?,?,?,?,?)",
                                       (s,cut,d,name,di,(d//STEP+1)*STEP,context,a))
                db.execute("INSERT OR IGNORE INTO r7_cycles VALUES(?,?)",(cut,pack(dict(self.r7_counts))))
        if self.r8:
            try:
                syms=[s for s in self.symbols if self.r7_meta.get(s)=='CRYPTO']
                for s in syms:
                    for direction in r8_shadow.DIRECTIONS:
                        for family in r7_live.RULES:
                            if (s,direction,family) not in self.r8_cov:
                                reason=self.reasons.get(s,'PROCESSING_DEADLINE')
                                code=(r8_shadow.DATA_UNAVAILABLE if reason in ('NO_TIMELY_WS_CLOSE','SEED_OR_GAP','INVALID_FEATURE')
                                      else r8_shadow.NOT_EVALUATED)
                                self.r8_cov[s,direction,family]=(code,r8_shadow.NOT_EVALUATED)
                self.r8.offer(cut,syms,self.r8_cov,self.r8_triggers)
            except Exception as exc:
                print("R8 capture:",str(exc)[:160],flush=True)
        self.settle(cut)
        with self.lock:self.latest={'cutoff':cut,'universe':len(self.symbols),'eligible':len(rows),'formulaCoverage':{str(n):coverage[str(n)] for n in r12.FORMULAS},'reasons':dict(reasons),'rotationSample':len(sample),'contextError':self.context_error,'events':sum(len(v[1]) for v in rows.values()),'datasetEnabled':self.dataset_enabled,'datasetAttempted':len(dataset_rows),'datasetCompressedBytes':sum(len(x[-1] or b'') for x in dataset_rows)}
        # Rank observed aggressive quote flow independently of the production signal ranking.
        def money_rows(source):
            values=[]
            for s,(f,_,_) in rows.items():
                flow=(f.get(source) or {}).get('15')
                if not flow:continue
                values.append({'symbol':s,'cutoff':cut,'decisionAt':f['decisionAt'],
                    **flow,'oiDelta15':f.get('oiDelta15'),'rvol':f.get('rvol'),
                    'rotationRatio':f.get('rotationRatio')})
            return {'covered':len(values),'universe':len(self.symbols),
                'buyPressure':sorted((x for x in values if x['netAggressiveQuote']>0),key=lambda x:-x['netAggressiveQuote'])[:10],
                'sellPressure':sorted((x for x in values if x['netAggressiveQuote']<0),key=lambda x:x['netAggressiveQuote'])[:10]}
        with self.lock:
            if self.r8:self.latest['r8Capture']={'enabled':True,'error':self.r8.error,'droppedCycles':self.r8.dropped}
            if self.r7:self.latest['r7Forward']={'version':r7_live.VERSION,'counts':dict(self.r7_counts),'lastError':getattr(self,'r7_error',None)}
            self.latest['spotDecisionStatus']=dict(Counter(f.get('spotDataStatus',{}).get('status','UNKNOWN') for f,_,_ in rows.values()))
            self.latest['chaseDiagnostics']=dict(chase_diagnostics)
            self.latest['moneyFlow15m']={k:money_rows(k) for k in ('moneyFlow','candleMoneyFlow','spotMoneyFlow')}
            self.latest['microCoverage']={k:sum(v[0].get(k) is not None for v in rows.values()) for k in
                ('vpin','weightedObiQuote','bidLtrQuote','askLtrQuote','ofiNormalized','hawkesRatioFixed',
                 'liqShortRatio','liqLongRatio','adaptiveChaseUp','adaptiveChaseDown')}
        self.finished=True
        if self.r7 and (cut+1)%(5*STEP)==0:
            print('[R7 SHADOW] PATH:',len(self.r7_rows),'BOOK:',sum(x[-1] for x in self.r7_rows),'errors:',self.r7_counts['error'],flush=True)
        if ms()-self.context_at>=5*STEP:self.refresh_context(ms())
    def settle(self,cut):
        # Read pending observations outside writer lock; only bounded short batched writes.
        with self.db(read=True) as db:
            pending=[dict(r) for r in db.execute("SELECT * FROM r12_entries WHERE complete=0 AND entry_at+5*60000-1<=? ORDER BY entry_at LIMIT 5000",(cut,))]
        cache={};results=[];completed=[]
        for e in pending:
            s=e['symbol']
            if s not in cache:
                cache[s]={int(r[6]):r for r in self.engine.candles(s,'1m',100,cut+1,require=False) or []}
            by=cache[s];sign=1 if e['direction']=='UP' else -1
            for h in HORIZONS:
                end=e['entry_at']+h*STEP-1
                if end>cut:continue
                seq=[by.get(e['entry_at']+i*STEP-1) for i in range(1,h+1)]
                if all(seq):
                    p=float(seq[0][1])
                    if p<=0:continue
                    signed=lambda x:sign*100*(float(x)/p-1)
                    gross=signed(seq[-1][4]);mfe=max(0.,*(signed(r[2 if sign==1 else 3]) for r in seq));mae=min(0.,*(signed(r[3 if sign==1 else 2]) for r in seq))
                    results.append((e['id'],h,'OBSERVED',gross,mfe,mae,ms()))
                elif cut>end+20*STEP:
                    results.append((e['id'],h,'UNOBSERVED',None,None,None,ms()))
            if cut>=e['entry_at']+60*STEP-1:completed.append(e['id'])
        if results or completed:
            with self.db() as db:
                db.executemany("INSERT OR IGNORE INTO r12_outcomes VALUES(?,?,?,?,?,?,?)",results)
                db.executemany("UPDATE r12_entries SET complete=1 WHERE id=? AND (SELECT COUNT(*) FROM r12_outcomes WHERE entry_id=?)=4",[(i,i) for i in completed])
    def run(self,heartbeat=lambda:None):
        while not self.engine.stop.is_set():
            try:self.tick();self.last_error=None
            except Exception as exc:self.last_error=str(exc)[:200];print('R12:',self.last_error,flush=True)
            heartbeat();self.engine.stop.wait(.5)
        if self.r8:self.r8.close()
    def status(self):
        with self.lock:latest=dict(self.latest)
        return {'enabled':True,'shadow':True,'version':r12.VERSION,'latestCycle':latest,'lastError':self.last_error,'formulas':r12.FORMULAS,'spot':self.spot.status() if self.spot is not None else {'enabled':False}}
    def report(self):
        with self.db(read=True) as db:
            out=[dict(r) for r in db.execute("""SELECT e.rule,e.direction,o.horizon,COUNT(*) n,COUNT(o.gross) observed,
            AVG(o.gross) gross,AVG(o.gross)-.10 net010,AVG(o.gross)-.20 net020,AVG(o.gross)-.35 net035,AVG(o.mfe) mfe,AVG(o.mae) mae
            FROM r12_entries e JOIN r12_outcomes o ON e.id=o.entry_id GROUP BY 1,2,3""")]
            events=[dict(r) for r in db.execute("SELECT rule,state,direction,COUNT(*) n FROM r12_events GROUP BY 1,2,3")]
            targets=[dict(r) for r in db.execute("""SELECT v.version,e.rule,e.direction,o.horizon,COUNT(*) n,
                COUNT(o.mfe) observed,SUM(CASE WHEN o.mfe>=3 THEN 1 ELSE 0 END) hit3,
                SUM(CASE WHEN o.mfe>=5 THEN 1 ELSE 0 END) hit5,
                SUM(CASE WHEN o.mfe>=8 THEN 1 ELSE 0 END) hit8,
                SUM(CASE WHEN o.mfe>=10 THEN 1 ELSE 0 END) hit10
                FROM r12_entries e JOIN r12_outcomes o ON e.id=o.entry_id
                JOIN r12_events v ON v.symbol=e.symbol AND v.cutoff=e.cutoff AND v.rule=e.rule AND v.direction=e.direction
                GROUP BY 1,2,3,4""")]
            liquidation=[]
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ws_minute_snapshots'").fetchone():
                cutoff=close_at(ms(),STEP)
                liquidation=[dict(r) for r in db.execute("""SELECT symbol,COUNT(*) observedMinutes,
                  SUM(CASE WHEN json_extract(payload,'$.micro.coverage.liquidations')=1 THEN 1 ELSE 0 END) coveredMinutes,
                  SUM(CASE WHEN json_extract(payload,'$.micro.coverage.liquidations')=1 THEN json_extract(payload,'$.micro.liqBuy') END) sampledBuyQuote,
                  SUM(CASE WHEN json_extract(payload,'$.micro.coverage.liquidations')=1 THEN json_extract(payload,'$.micro.liqSell') END) sampledSellQuote
                  FROM ws_minute_snapshots WHERE candle_time>? AND candle_time<=? GROUP BY symbol""",(cutoff-60*STEP,cutoff))]
        return dict(self.status(),outcomes=out,events=events,targetTouches=targets,sampledLiquidation60m=liquidation,liquidationExpectedMinutes=60,note='Fixed-horizon directional return from next whole minute open; overlapping observations, no simulated fill or win-rate claim.')
