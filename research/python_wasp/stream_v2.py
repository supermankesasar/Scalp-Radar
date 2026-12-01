"""Native Binance final candle and MEXC Protobuf observation lanes; public only."""
import asyncio
from collections import Counter
import json
import math
import threading
import time
from websockets.asyncio.client import connect
from .mexc_proto import URL, decode

STEP=60000
def now_ms():return time.time_ns()//1_000_000

def validate_raw(r):
    if len(r)<11:raise ValueError("Missing native fields")
    t=int(r[0]);end=int(r[6])
    o,h,l,c,v,q,b=[float(r[i]) for i in (1,2,3,4,5,7,10)]
    n=int(r[8]);bv=float(r[9])
    if t<0 or t%STEP or end!=t+STEP-1 or not all(math.isfinite(x) for x in (o,h,l,c,v,q,b,bv)) or min(o,h,l,c)<=0 or h<max(o,l,c) or l>min(o,c,h) or min(v,q,b,n,bv)<0 or b>q+1e-6 or bv>v+1e-6:
        raise ValueError("Invalid native candle")
    return [t,o,h,l,c,v,end,q,n,bv,b,0]

def binance_row(k):
    if k.get("i")!="1m" or k.get("x") is not True:return None
    row=[int(k["t"]),*[float(k[f]) for f in ("o","h","l","c","v")],int(k["T"]),float(k["q"]),int(k["n"]),float(k["V"]),float(k["Q"]),0]
    return validate_raw(row)

class Feed:
    def __init__(self,binance_ids,mexc_sizes):
        self.binance_ids=set(binance_ids);self.mexc_sizes=dict(mexc_sizes)
        self.lock=threading.Lock();self.stop_event=threading.Event()
        self.rows={};self.last={};self.counts=Counter();self.thread=None
    def note(self,key):
        with self.lock:self.counts[key]+=1
    def status(self):
        with self.lock:return {"counts":dict(self.counts),"latest":dict(self.last)}
    def final(self,symbol,cut):
        with self.lock:return self.rows.get(symbol,{}).get(cut)
    def accept_binance(self,payload,receipt):
        event=payload.get("data",payload)
        if event.get("e")!="kline":return
        s=event.get("s");k=event["k"];src=int(event["E"])
        if s not in self.binance_ids or k.get("s")!=s or src>receipt+2000 or src<1_000_000_000_000:return
        row=binance_row(k)
        if row is None:return
        cut=row[6]+1
        if cut>receipt or src<cut-1:return
        with self.lock:
            bucket=self.rows.setdefault(s,{})
            if cut in bucket:
                self.counts["binance_duplicate_final"]+=1;return
            bucket[cut]=(row,receipt,src)
            for old in sorted(bucket)[:-8]:del bucket[old]
            self.counts["binance_final"]+=1
            self.last["binance:"+s]={"receipt_ms":receipt,"source_ms":src,"cutoff_ms":cut}
    def accept_mexc(self,frame,receipt):
        for e in decode(frame,receipt,self.mexc_sizes):
            if e["sourceTs"]>receipt+2000:continue
            kind=e["kind"]
            if kind not in ("ticker","candle_update"):continue
            with self.lock:
                self.counts["mexc_"+kind]+=1
                self.last["mexc:"+e["symbol"]+":"+kind]={"receipt_ms":receipt,"source_ms":e["sourceTs"],"price":e.get("price",e.get("close")),"closed":None,"open_ms":e.get("openAt")}
    async def lane(self,venue,ids):
        if not ids:return
        url=("wss://fstream.binance.com/market/stream?streams="+"/".join(s.lower()+"@kline_1m" for s in ids)) if venue=="binance" else URL
        while not self.stop_event.is_set():
            try:
                async with connect(url,open_timeout=10,ping_interval=20 if venue=="binance" else None,max_size=4*1024*1024,max_queue=64) as ws:
                    self.note(venue+"_connect")
                    if venue=="mexc":
                        for s in ids:
                            for method,param in (("sub.ticker",{"symbol":s}),("sub.kline",{"symbol":s,"interval":"Min1"})):
                                await ws.send(json.dumps({"method":method,"param":param,"gzip":False}))
                                await asyncio.sleep(.08)
                    last=time.monotonic();ping=last
                    while not self.stop_event.is_set():
                        if venue=="mexc" and time.monotonic()-ping>=15:
                            await ws.send('{"method":"ping"}');ping=time.monotonic()
                        try:frame=await asyncio.wait_for(ws.recv(),timeout=1)
                        except asyncio.TimeoutError:
                            if time.monotonic()-last>35:raise TimeoutError("No frames")
                            continue
                        last=time.monotonic();receipt=now_ms();self.note(venue+"_frames")
                        try:
                            if venue=="binance":self.accept_binance(json.loads(frame),receipt)
                            elif isinstance(frame,bytes):self.accept_mexc(frame,receipt)
                            else:
                                self.note("mexc_control")
                                if "error" in frame.lower():self.note("mexc_control_error")
                        except Exception:self.note(venue+"_decode_error")
            except Exception:
                self.note(venue+"_disconnect")
                for _ in range(10):
                    if self.stop_event.is_set():return
                    await asyncio.sleep(.5)
    async def run(self):
        mids=list(self.mexc_sizes)
        await asyncio.gather(self.lane("binance",sorted(self.binance_ids)),*(self.lane("mexc",mids[i:i+12]) for i in range(0,len(mids),12)))
    def start(self):
        self.thread=threading.Thread(target=lambda:asyncio.run(self.run()),daemon=True)
        self.thread.start()
    def stop(self):
        self.stop_event.set()
        if self.thread:self.thread.join(timeout=16)
