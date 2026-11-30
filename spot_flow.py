"""Public Binance spot closed-minute flow, independent from futures scanner.
Exact base/quote mapping only, no guessing multiplier contracts. No account/API key.
"""
import asyncio,json,time,math,threading,urllib.request
from statistics import mean,pstdev
from collections import Counter
from filters.r12_micro import cash_flow
STEP=60000
class SpotFlow:
    def __init__(self,engine):
        self.engine=engine;self.lock=threading.RLock();self.rows={};self.mapped=set();self.errors=[];self.online=0
    def discover(self):
        with urllib.request.urlopen('https://api.binance.com/api/v3/exchangeInfo',timeout=15) as response:
            info=json.load(response)
        with self.engine.lock:futures=set(self.engine.symbols)
        # Exact symbol and baseAsset+USDT equality; multiplier and TradFi mismatches remain unknown.
        return {r['symbol'] for r in info.get('symbols',[]) if r.get('status')=='TRADING' and r.get('quoteAsset')=='USDT' and r.get('symbol')==r.get('baseAsset','')+'USDT' and r.get('symbol') in futures and r.get('isSpotTradingAllowed',True)}
    def ingest(self,msg,received):
        k=msg.get('data',msg).get('k',{})
        if not k.get('x') or k.get('i')!='1m':return
        s=k.get('s');cut=int(k['T']);q=float(k['q']);b=float(k['Q'])
        if not 0<=received-cut<=15000 or cut%STEP!=STEP-1 or not math.isfinite(q) or not math.isfinite(b) or not 0<=b<=q:return
        with self.lock:
            if s not in self.mapped:return
            rows=self.rows.setdefault(s,{})
            rows.setdefault(cut,(2*b-q,received,q,b))
            if len(rows)>30:
                for t in sorted(rows)[:-30]:rows.pop(t,None)
    def divergence(self,s,cut,decision,perp):
        with self.lock:
            by=dict(self.rows.get(s,{}))
        times=[cut-i*STEP for i in reversed(range(21))]
        if not all(t in by and by[t][1]<=decision for t in times):return None
        try:
            p={int(r[6]):2*float(r[10])-float(r[7]) for r in perp}
            if not all(t in p and math.isfinite(p[t]) for t in times):return None
            def z(seq):
                sd=pstdev(seq[:-1])
                return (seq[-1]-mean(seq[:-1]))/sd if sd>1e-12 else None
            a=z([by[t][0] for t in times]);b=z([p[t] for t in times])
            if a is not None and b is not None:
                flow={}
                for n in (1,5,15):
                    seq=[by[t] for t in times[-n:]]
                    if all(len(v)>=4 for v in seq):
                        buy=sum(v[3] for v in seq);total=sum(v[2] for v in seq)
                        flow[str(n)]=cash_flow(buy,max(0.,total-buy))
                return {'divergenceZ':a-b,'spotZ':a,'perpZ':b,'moneyFlow':flow,'source':'BINANCE_SPOT_EXACT_SYMBOL'}
        except (ValueError,TypeError,IndexError):return None
    async def session(self,group):
        from websockets.asyncio.client import connect
        url='wss://stream.binance.com:9443/stream?streams='+'/'.join(s.lower()+'@kline_1m' for s in group)
        backoff=5
        while not self.engine.stop.is_set():
            connected=False
            try:
                async with connect(url,open_timeout=15,ping_interval=30,ping_timeout=20,max_queue=64) as ws:
                    with self.lock:self.online+=1
                    connected=True;start=time.monotonic()
                    while not self.engine.stop.is_set() and time.monotonic()-start<23*3600:
                        try:raw=await asyncio.wait_for(ws.recv(),timeout=5)
                        except asyncio.TimeoutError:continue
                        self.ingest(json.loads(raw),int(time.time()*1000));backoff=5
            except asyncio.CancelledError:raise
            except Exception as exc:
                with self.lock:self.errors=(self.errors+[str(exc)[:140]])[-5:]
            finally:
                if connected:
                    with self.lock:self.online-=1
            await asyncio.sleep(backoff);backoff=min(120,backoff*2)
    async def main(self):
        tasks=[];last=set();next_refresh=0
        try:
            while not self.engine.stop.is_set():
                if time.monotonic()>=next_refresh:
                    try:
                        desired=await asyncio.to_thread(self.discover)
                        next_refresh=time.monotonic()+(3600 if desired else 30)
                        if desired!=last:
                            for t in tasks:t.cancel()
                            await asyncio.gather(*tasks,return_exceptions=True)
                            with self.lock:
                                self.mapped=desired;self.rows={s:r for s,r in self.rows.items() if s in desired}
                            symbols=sorted(desired);tasks=[asyncio.create_task(self.session(symbols[i:i+80])) for i in range(0,len(symbols),80)];last=desired
                    except Exception as exc:
                        with self.lock:self.errors=(self.errors+[str(exc)[:140]])[-5:]
                        next_refresh=time.monotonic()+300
                await asyncio.sleep(1)
        finally:
            for t in tasks:t.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
    def run(self):
        asyncio.run(self.main())
    def status(self):
        with self.lock:return {'mapped':len(self.mapped),'observed':len(self.rows),'online':self.online,'errors':list(self.errors)}
