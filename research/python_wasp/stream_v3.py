"""Batched Binance kline subscriptions, calibrated receipt and final taxonomy."""
import asyncio
from collections import Counter
import json
import threading
import time
from websockets.asyncio.client import connect
from .integrity_v3 import canonical,ws_row

class Feed:
    def __init__(self,ids,clock):
        self.ids=set(ids);self.clock=clock
        self.lock=threading.Lock();self.stop_event=threading.Event()
        self.rows={};self.conflicts=set();self.counts=Counter();self.thread=None
        self.versions=Counter()
    def note(self,key):
        with self.lock:self.counts[key]+=1
    def accept(self,payload,mono,wall,allowed=None):
        event=payload.get("data",payload)
        if "result" in event:
            self.note("ack_ok" if event["result"] is None else "ack_other");return
        if "code" in event:self.note("subscribe_error");return
        if event.get("e")!="kline":self.note("other_frame");return
        try:
            k=event["k"];s=event["s"];src=int(event["E"])
            if s not in self.ids or k.get("s")!=s or (allowed is not None and s not in allowed):
                self.note("rej_symbol");return
            if k.get("i")!="1m" or k.get("x") is not True:
                self.note("non_final");return
            row=ws_row(k);d=canonical(row);cut=int(d[6])+1
        except (ValueError,KeyError,TypeError,ArithmeticError):
            self.note("rej_invalid");return
        receipt=self.clock.at(mono);u=self.clock.uncertainty_ms
        if not self.clock.healthy():self.note("rej_clock_stale");return
        if src<cut-1 or src<1_000_000_000_000:self.note("rej_event_before_close");return
        if cut>receipt+u:self.note("rej_cut_future");return
        if src>receipt+u+2000:self.note("rej_event_future");return
        with self.lock:
            bucket=self.rows.setdefault(s,{})
            if cut in bucket:
                if bucket[cut]["decimal"]==d:self.counts["duplicate_final"]+=1
                else:
                    if (s,cut) not in self.conflicts:
                        self.conflicts.add((s,cut));self.versions[s]+=1
                    self.counts["conflicting_final"]+=1
                return
            bucket[cut]={"row":row,"decimal":d,"receipt_ms":receipt,"receipt_wall_ms":wall,
                         "receipt_mono_ns":mono,"source_ms":src,"cutoff_ms":cut}
            for old in sorted(bucket)[:-40]:
                del bucket[old];self.conflicts.discard((s,old))
            self.counts["final"]+=1;self.versions[s]+=1
    def _records_locked(self,s):
        return [({k:(list(v) if k=="row" else v) for k,v in r.items() if k!="decimal"},(s,t) in self.conflicts)
                for t,r in sorted(self.rows.get(s,{}).items())]
    def records(self,s):
        with self.lock:return self._records_locked(s)
    def changes(self,s,version):
        with self.lock:
            current=self.versions[s]
            return current,[] if current==version else self._records_locked(s)
    def record(self,s,cut):
        with self.lock:
            r=self.rows.get(s,{}).get(cut)
            if r is None:return None
            return ({k:(list(v) if k=="row" else v) for k,v in r.items() if k!="decimal"},(s,cut) in self.conflicts)
    def status(self):
        with self.lock:return {"counts":dict(self.counts),"symbols_with_final":len(self.rows)}
    async def lane(self,ids):
        allowed=set(ids)
        while not self.stop_event.is_set():
            try:
                async with connect("wss://fstream.binance.com/market/stream",open_timeout=5,
                                   close_timeout=2,ping_interval=20,max_queue=128) as ws:
                    self.note("connect")
                    for i in range(0,len(ids),100):
                        await ws.send(json.dumps({"method":"SUBSCRIBE","params":[s.lower()+"@kline_1m" for s in ids[i:i+100]],"id":i//100+1}))
                        await asyncio.sleep(.25)
                    last=time.monotonic()
                    while not self.stop_event.is_set():
                        try:frame=await asyncio.wait_for(ws.recv(),1)
                        except asyncio.TimeoutError:
                            if time.monotonic()-last>35:raise TimeoutError("No frames")
                            continue
                        last=time.monotonic();mono=time.monotonic_ns();wall=time.time_ns()/1e6
                        self.note("frames")
                        try:self.accept(json.loads(frame),mono,wall,allowed)
                        except Exception:self.note("decode_error")
            except Exception:
                self.note("disconnect")
                for _ in range(10):
                    if self.stop_event.is_set():return
                    await asyncio.sleep(.5)
    async def run(self):
        ids=sorted(self.ids)
        await asyncio.gather(*(self.lane(ids[i:i+400]) for i in range(0,len(ids),400)))
    def start(self):
        self.thread=threading.Thread(target=lambda:asyncio.run(self.run()),daemon=True)
        self.thread.start()
    def stop(self):
        self.stop_event.set()
        if self.thread:self.thread.join(10)
