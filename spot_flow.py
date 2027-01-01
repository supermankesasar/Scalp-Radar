"""Existing Spot lane of the shared scanner. Closed native bars, no private API.
Separate market identity; FUTURES_ONLY is not zero Spot volume. Legacy R12
decision timing unchanged; later paired research uses actual recorded receipts.
"""
import asyncio,json,time,math,threading,random
from statistics import mean,pstdev,median
from collections import Counter
from filters.r12_micro import cash_flow
import os,urllib.request,urllib.error
from rest_guard import RestGuard
SPOT_GUARD=RestGuard()

def public_get(base,path,ttl=0):
    # Discovery is already scheduled once per hour. Separate Spot weight telemetry.
    SPOT_GUARD.check()
    try:
        with urllib.request.urlopen(base+path,timeout=15) as response:
            info=json.load(response)
            SPOT_GUARD.observe(getattr(response,'headers',None),info)
            return info,None
    except urllib.error.HTTPError as exc:
        if exc.code in (418,429):SPOT_GUARD.pause(exc.headers)
        raise
STEP=60000
MAX_LAG=15000
class SpotFlow:
    def __init__(self,engine,archive=None):
        self.engine=engine;self.archive=archive if os.getenv("SCANNER_STORE_SPOT_FINAL","0")=="1" else None;self.lock=threading.RLock()
        self.rows={};self.mapped=set();self.meta={};self.discovered=False
        self.errors=[];self.online=0;self.counts=Counter();self.by_symbol={}
        self.pending={};self.heartbeat=lambda **kw:None
    def set_futures_metadata(self,info):
        with self.lock:
            self.meta={r['symbol']:r['baseAsset'] for r in info.get('symbols',[])
                       if r.get('status')=='TRADING' and r.get('contractType')=='PERPETUAL'
                       and r.get('quoteAsset')=='USDT' and r.get('baseAsset') and r.get('symbol')}
    def discover(self):
        with self.lock:meta=dict(self.meta)
        if not meta:return set()
        info,_=public_get('https://api.binance.com','/api/v3/exchangeInfo',ttl=3600)
        with self.engine.lock:futures=set(self.engine.symbols)
        # Require native base asset equality on BOTH markets; never strip 1000
        # or infer underlying units from a ticker. Unsupported pairs stay null.
        desired={r['symbol'] for r in info.get('symbols',[]) if r.get('status')=='TRADING'
                 and r.get('quoteAsset')=='USDT' and r.get('symbol') in futures
                 and r.get('symbol')==r.get('baseAsset','')+'USDT'
                 and meta.get(r['symbol'])==r.get('baseAsset') and r.get('isSpotTradingAllowed',True)}
        with self.lock:self.discovered=True
        return desired
    def ingest(self,msg,received):
        try:
            d=msg.get('data',msg);k=d.get('k',{})
            if k.get('x') is not True or k.get('i')!='1m':return
            s=k['s'];cut=int(k['T'])
            if not isinstance(s,str) or s!=d.get('s',s):raise ValueError('wrong symbol')
            q,b=float(k['q']),float(k['Q'])
            if cut%STEP!=STEP-1 or not 0<=b<=q or not math.isfinite(q):raise ValueError('invalid quote')
            # A legacy quote-only input has no OHLC or exchange time. Never store it
            # as a native bar, never allow early or late arrival in this format.
            if set(msg)=={'k'} and set(k)=={'x','i','s','T','q','Q'}:
                with self.lock:
                    if s in self.mapped and 0<received-cut<=MAX_LAG:
                        rows=self.rows.setdefault(s,{})
                        rows.setdefault(cut,(2*b-q,received,q,b))
                        for t in sorted(rows)[:-30]:rows.pop(t,None)
                return
            event=int(d['E'])
            q,b,o,h,l,c,v,bv=(float(k[key]) for key in ('q','Q','o','h','l','c','v','V'))
            if (cut%STEP!=STEP-1 or int(k['t'])!=cut-STEP+1 or event<=cut
                or event>received+2000 or received<cut-2000
                or not all(map(math.isfinite,(q,b,o,h,l,c,v,bv)))
                or not 0<l<=min(o,c)<=max(o,c)<=h or not 0<=b<=q or not 0<=bv<=v):
                raise ValueError('invalid final')
            # Exchange event slightly ahead of local receipt: wait until both
            # close and event time. No entry into an unfinished minute.
            available=max(received,cut+1,event)
            raw=[int(k['t']),o,h,l,c,v,cut,q,int(k['n']),bv,b,0,
                 {"market":"SPOT","source":"LIVE_WS","rawReceivedMs":received,"eventMs":event}]
        except (KeyError,ValueError,TypeError,OverflowError,AttributeError):
            with self.lock:self.counts['invalidFinal']+=1
            return
        with self.lock:
            if s not in self.mapped:self.counts['unmappedFinal']+=1;return
            rows=self.rows.setdefault(s,{})
            stats=self.by_symbol.setdefault(s,Counter())
            if cut in rows:stats['duplicates']+=1;return
            if rows and cut>max(rows)+STEP:stats['gapMinutesAtArrival']+=(cut-max(rows))//STEP-1
            rows[cut]=(2*b-q,available,q,b)
            stats['finals']+=1;stats['early']+=int(received<=cut);stats['late']+=int(available-cut>MAX_LAG)
            if cut>=stats.get('lastClose',0):
                stats['lastClose']=cut;stats['lastReceipt']=available;stats['lastRawReceipt']=received
            if len(rows)>30:
                for t in sorted(rows)[:-30]:rows.pop(t,None)
            if self.archive is not None:
                if len(self.pending)>=10000:self.counts['storageQueueOverflow']+=1
                else:self.pending[(s,cut)]=(available,raw)
    def flush(self):
        if self.archive is None:return
        now=int(time.time()*1000)
        with self.lock:
            batch=[(key,value) for key,value in self.pending.items() if value[0]<=now][:256]
        if not batch:return
        # Same archive DB/lock/PK; one small transaction; never write in socket recv.
        rows=[('spot_kline_1m',s,cut,receipt,json.dumps(raw,separators=(',',':'),allow_nan=False))
              for (s,cut),(receipt,raw) in batch]
        try:
            with self.archive.db() as db:db.executemany('INSERT OR IGNORE INTO market_observations VALUES(?,?,?,?,?)',rows)
        except Exception as exc:
            with self.lock:self.counts['storageErrors']+=1;self.errors=(self.errors+[str(exc)[:140]])[-5:]
            return
        with self.lock:
            for key,_ in batch:self.pending.pop(key,None)
            self.counts['persistAttempts']+=len(batch)
    def snapshot(self,s,cut,decision,perp):
        with self.lock:
            by=dict(self.rows.get(s,{}));mapped=s in self.mapped;discovered=self.discovered;online=self.online
        info={'mapped':mapped,'cutoff':cut,'decisionMs':decision,'status':'UNAVAILABLE'}
        def unavailable(reason):info['status']=reason;return info,None
        if not discovered and not mapped:return unavailable('DISCOVERY_PENDING')
        if not mapped:return unavailable('NO_VERIFIED_SPOT_MAPPING')
        if cut not in by:return unavailable('NO_FINAL' if online else 'DISCONNECTED')
        current=by[cut]
        if current[1]>decision:return unavailable('NOT_YET_AVAILABLE')
        if current[1]-cut>MAX_LAG:return unavailable('LATE_FINAL')
        info.update(receiptMs=current[1],quoteVolume=current[2],takerBuyQuote=current[3],deltaQuote=current[0])
        times=[cut-i*STEP for i in reversed(range(21))]
        if not all(t in by and by[t][1]<=min(decision,t+MAX_LAG) for t in times):return unavailable('WARMUP_OR_GAP')
        base=median(by[t][2] for t in times[:-1])
        info['rvol1m']=current[2]/base if base>0 else None
        if current[2]==0:return unavailable('ZERO_VOLUME')
        try:
            p={int(r[6]):2*float(r[10])-float(r[7]) for r in perp}
            if not all(t in p and math.isfinite(p[t]) for t in times):return unavailable('FUTURES_GAP')
            def z(seq):
                sd=pstdev(seq[:-1])
                return (seq[-1]-mean(seq[:-1]))/sd if sd>1e-12 else None
            a=z([by[t][0] for t in times]);b=z([p[t] for t in times])
            if a is None or b is None:return unavailable('FLAT_DELTA')
            flow={}
            for n in (1,5,15):
                seq=[by[t] for t in times[-n:]]
                buy=sum(v[3] for v in seq);total=sum(v[2] for v in seq)
                flow[str(n)]=cash_flow(buy,max(0.,total-buy))
            info['status']='READY'
            return info,{'divergenceZ':a-b,'spotZ':a,'perpZ':b,'moneyFlow':flow,'source':'BINANCE_SPOT_EXACT_SYMBOL'}
        except (ValueError,TypeError,IndexError,OverflowError):return unavailable('INVALID_FLOW')
    def divergence(self,s,cut,decision,perp):return self.snapshot(s,cut,decision,perp)[1]
    async def session(self,group):
        from websockets.asyncio.client import connect
        url='wss://stream.binance.com:9443/stream?streams='+'/'.join(s.lower()+'@kline_1m' for s in group)
        backoff=5
        await asyncio.sleep(random.uniform(0,2))
        while not self.engine.stop.is_set():
            connected=False
            try:
                async with connect(url,open_timeout=15,ping_interval=None,max_queue=64) as ws:
                    with self.lock:self.online+=1;self.counts['connections']+=1
                    connected=True;start=time.monotonic();rotate_after=23*3600-random.uniform(0,300)
                    while not self.engine.stop.is_set() and time.monotonic()-start<rotate_after:
                        raw=await asyncio.wait_for(ws.recv(),timeout=90)
                        msg=json.loads(raw)
                        if msg.get("data",msg).get("e")=="serverShutdown":break
                        self.ingest(msg,int(time.time()*1000));backoff=5
            except asyncio.CancelledError:raise
            except Exception as exc:
                with self.lock:
                    self.counts[type(exc).__name__]+=1
                    self.errors=(self.errors+[type(exc).__name__+': '+str(exc)[:120]])[-5:]
            finally:
                if connected:
                    with self.lock:self.online-=1
            with self.lock:self.counts['reconnects']+=1
            await asyncio.sleep(backoff+random.uniform(0,backoff*.25));backoff=min(120,backoff*2)
    async def main(self):
        tasks={};next_refresh=0;next_beat=0;writer=None
        try:
            while not self.engine.stop.is_set():
                if time.monotonic()>=next_refresh:
                    try:
                        desired=await asyncio.to_thread(self.discover)
                        next_refresh=time.monotonic()+(3600 if desired else 30)
                        with self.lock:
                            self.mapped=desired;self.rows={s:r for s,r in self.rows.items() if s in desired}
                        # Retain existing groups on small changes instead of opening extra sockets.
                        groups={tuple(s for s in g if s in desired) for g in tasks}
                        groups.discard(())
                        missing=sorted(desired.difference(*groups))
                        packed=set()
                        for g in sorted(groups,key=len,reverse=True):
                            extra=missing[:80-len(g)]
                            del missing[:len(extra)]
                            packed.add(g+tuple(extra))
                        groups=packed|{tuple(missing[i:i+80]) for i in range(0,len(missing),80)}
                        removed=[tasks.pop(g) for g in list(tasks) if g not in groups or tasks[g].done()]
                        for task in removed:task.cancel()
                        if removed:await asyncio.gather(*removed,return_exceptions=True)
                        for g in sorted(groups):
                            if g not in tasks:tasks[g]=asyncio.create_task(self.session(g))
                    except Exception as exc:
                        with self.lock:self.errors=(self.errors+[str(exc)[:140]])[-5:]
                        next_refresh=time.monotonic()+300
                if self.archive is not None and (writer is None or writer.done()):
                    if writer is not None:writer.result()
                    writer=asyncio.create_task(asyncio.to_thread(self.flush))
                if time.monotonic()>=next_beat:
                    self.heartbeat(**self.status(include_symbols=False));next_beat=time.monotonic()+15
                await asyncio.sleep(.5)
        finally:
            for t in tasks.values():t.cancel()
            await asyncio.gather(*tasks.values(),return_exceptions=True)
            if writer is not None:await writer
            if self.archive is not None:await asyncio.to_thread(self.flush)
    def run(self):asyncio.run(self.main())
    def status(self,include_symbols=True):
        with self.lock:
            now=int(time.time()*1000)
            out={'mapped':len(self.mapped),'observed':len(self.rows),'online':self.online,'errors':list(self.errors),
                 'discovered':self.discovered,'nativeStorage':self.archive is not None,
                 'freshFinals90s':sum(0<=now-v.get('lastReceipt',0)<=90000 for k,v in self.by_symbol.items() if k in self.mapped),'counters':dict(self.counts),'pendingStorage':len(self.pending)}
            if include_symbols:
                out['symbols']={s:dict(self.by_symbol.get(s,{}),mapped=s in self.mapped,
                                      ageMs=now-self.by_symbol[s]['lastClose'] if self.by_symbol.get(s,{}).get('lastClose') else None)
                                for s in sorted(set(self.meta)|self.mapped)}
            return out

# Native USDT Spot swing lane. Never join onto the perpetual universe.
def swing_symbols(info):
    excluded={'XAU','PAXG','XAUT','GOLD','XAG','XPT','XPD'}
    def crypto(x):
        base=x.get('baseAsset','')
        tags={str(v).upper() for v in (x.get('underlyingSubType') or [])}
        return (x.get('status')=='TRADING' and x.get('quoteAsset')=='USDT' and
                x.get('isSpotTradingAllowed') is True and base and base not in excluded and
                x.get('underlyingType','COIN') in ('COIN','CRYPTO') and
                not tags.intersection({'TRADFI','ETF','INDEX','STOCK','GOLD','PRE-IPO'}) and
                not base.endswith(('STOCK','ETF','XSTOCK')) and
                not (len(base)>3 and base.endswith(('BULL','BEAR'))))
    return {x['symbol'] for x in info['symbols'] if crypto(x)}

class SwingFeed:
    def __init__(self,stop):
        from stream_engine import StreamEngine
        self.stream=StreamEngine()
        self.stop=stop
        self.online=0
        self.error=None
        self.recovered=0

    def seed(self,s,tf):
        from stream_engine import TF, close_at
        from candle_recovery import valid_kline
        t=int(time.time()*1000)
        if self.stream.candles(s,tf,99,t):return
        from urllib.parse import urlencode
        path='/api/v3/klines?'+urlencode(dict(symbol=s,interval=tf,limit=101))
        arr,_=public_get('https://api.binance.com',path)
        now=int(time.time()*1000)
        rows=[b for b in arr if b[6]<now and valid_kline(b,TF[tf])]
        self.stream.seed(s,tf,rows,now,'rest')
        self.recovered+=1
        self.stop.wait(.28)

    async def receive(self,group):
        from websockets.asyncio.client import connect
        from urllib.parse import quote
        url='wss://stream.binance.com:443/stream?streams='+'/'.join(
            quote(s.lower())+'@kline_'+tf for s in group for tf in ('15m','1h','4h'))
        while not self.stop.is_set():
            try:
                async with connect(url,open_timeout=12,close_timeout=2,ping_interval=None,max_queue=256) as ws:
                    self.online+=1
                    try:
                        while not self.stop.is_set():
                            msg=json.loads(await asyncio.wait_for(ws.recv(),60))['data']
                            if msg.get('e')!='kline':continue
                            now=int(time.time()*1000)
                            s=msg['s'];k=msg['k'];price=float(k['c'])
                            if 0<=now-msg['E']<=10000 and 0<price<math.inf:
                                with self.stream.lock:
                                    if msg['E']>=self.stream.quotes.get(s,(0,0))[1]:
                                        self.stream.quotes[s]=(price,msg['E'])
                            if k['x']:self.stream.ingest(msg,now)
                    finally:
                        self.online-=1
            except Exception as exc:
                self.error=str(exc)[:120]
                await asyncio.sleep(5)

    async def repair(self):
        while not self.stop.is_set():
            for s in sorted(self.stream.symbols,key=lambda x:(x not in ('BTCUSDT','ETHUSDT'),x)):
                for tf in ('15m','1h','4h'):
                    if self.stop.is_set():return
                    try:
                        await asyncio.to_thread(self.seed,s,tf)
                    except Exception as exc:
                        self.error=str(exc)[:120]
                        await asyncio.sleep(3)
            await asyncio.sleep(90)

    async def main(self):
        tasks=[]
        due=0
        while not self.stop.is_set():
            if time.monotonic()>=due:
                try:
                    info,_=await asyncio.to_thread(public_get,'https://api.binance.com','/api/v3/exchangeInfo')
                    syms=swing_symbols(info)
                    if syms and syms!=self.stream.symbols:
                        for task in tasks:task.cancel()
                        await asyncio.gather(*tasks,return_exceptions=True)
                        self.stream.set_symbols(syms)
                        seq=sorted(syms)
                        tasks=[asyncio.create_task(self.receive(seq[i:i+40])) for i in range(0,len(seq),40)]
                        tasks.append(asyncio.create_task(self.repair()))
                    due=time.monotonic()+3600
                except Exception as exc:
                    self.error=str(exc)[:120]
                    due=time.monotonic()+60
            self.stream.release_finals()
            await asyncio.sleep(.5)

    def run(self):
        asyncio.run(self.main())
