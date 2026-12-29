"""P7 opt-in 100ms sidecar; never mutates baseline depth500ms or trading scores."""
import asyncio,json,math,threading,time
from collections import defaultdict
from filters.r12_micro import book_features
from stream_engine import BASE,ms

MAX_SYMBOLS=12
INTERVAL=60
class AdaptiveDepth:
    def __init__(self,engine):
        self.engine=engine;self.lock=threading.Lock();self.selected=();self.buckets={};self.last={};self.errors=0;self.frames=0;self.online=False
    def choose(self):
        # Observed ticker movement, not future outcomes; cap and hold membership for 60s.
        m=self.engine.movement_status()
        return tuple(sorted(x['symbol'] for x in m['moves'][:MAX_SYMBOLS]))
    def ingest(self,msg,received,selected):
        e=msg.get('data',msg);s=e.get('s')
        if s not in selected or e.get('e')!='depthUpdate':return
        try:
            t=int(e.get('T',e['E']));u=int(e['u'])
            if not 0<=received-t<=5000:return
            b=[(float(p),float(q)) for p,q in e['b'] if float(q)>0]
            a=[(float(p),float(q)) for p,q in e['a'] if float(q)>0]
            f=book_features(b,a)
            if f is None:return
            bid=max(p for p,_ in b);ask=min(p for p,_ in a)
            spread=100*(ask-bid)/((ask+bid)/2)
            with self.lock:
                old=self.last.get(s)
                if old and (u<=old[0] or t<old[1]):return
                self.last[s]=(u,t)
                key=(s,t//60000*60000)
                z=self.buckets.setdefault(key,{'n':0,'obi':0.,'spread':0.,'bid':0.,'ask':0.,'first':t,'last':t,'maxLag':0})
                z['n']+=1;z['obi']+=f['weightedObiQuote'];z['spread']+=spread;z['bid']+=f['bidQuote'];z['ask']+=f['askQuote'];z['last']=t;z['maxLag']=max(z['maxLag'],received-t);self.frames+=1
        except (KeyError,ValueError,TypeError,OverflowError,ZeroDivisionError):
            with self.lock:self.errors+=1
    def minute(self,s,cut):
        with self.lock:
            z=self.buckets.get((s,cut-59999))
            if not z:return None
            n=z['n']
            return {'source':'BINANCE_DEPTH5_100MS_SIDECAR','sampleCount':n,'firstTs':z['first'],'lastTs':z['last'],
                'meanObiQuote':z['obi']/n,'meanSpreadPct':z['spread']/n,'meanBidQuote':z['bid']/n,'meanAskQuote':z['ask']/n,
                'maxTransportLagMs':z['maxLag'],'coverage':'SAMPLED_NOT_FULL_TAPE'}
    def status(self):
        with self.lock:return {'enabled':True,'selected':list(self.selected),'online':self.online,'frames':self.frames,'errors':self.errors}
    async def main(self):
        from websockets.asyncio.client import connect
        while not self.engine.stop.is_set():
            selected=self.choose()
            with self.lock:
                self.selected=selected;self.last={}
                self.buckets={k:v for k,v in self.buckets.items() if k[1]>=ms()-180000}
            end=time.monotonic()+INTERVAL
            if selected:
                url=BASE+'/public/stream?streams='+'/'.join(s.lower()+'@depth5@100ms' for s in selected)
                try:
                    async with connect(url,open_timeout=10,ping_interval=30,ping_timeout=10,max_queue=64,max_size=1024*1024) as ws:
                        with self.lock:self.online=True
                        while not self.engine.stop.is_set() and time.monotonic()<end:
                            try:raw=await asyncio.wait_for(ws.recv(),timeout=2)
                            except asyncio.TimeoutError:continue
                            self.ingest(json.loads(raw),ms(),selected)
                except Exception:
                    with self.lock:self.errors+=1
                finally:
                    with self.lock:self.online=False
            while not self.engine.stop.is_set() and time.monotonic()<end:await asyncio.sleep(.5)
    def run(self):asyncio.run(self.main())
