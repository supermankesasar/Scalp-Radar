"""Opt-in 15-minute close-aligned dual venue trial, not a trading scanner."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
import json,os,socket,tempfile,threading,time,webbrowser
from pathlib import Path
import psutil
from .exchange import PublicClient,native_binance
from .stream_v2 import Feed,validate_raw,now_ms,STEP
from .run import snapshot
from .formulas_v2 import research
from .trial import cooldown_seconds,json_bytes

BASES="BTC ETH SOL XRP BNB DOGE ADA AVAX LINK LTC BCH DOT TRX SUI TON HBAR XLM NEAR APT UNI ETC ATOM FIL AAVE".split()
BACKUP=BASES[:4]
OFFSET=2000
DEADLINE=15000
PORT=8801
def next_cut(now):
    return ((now-OFFSET)//STEP+1)*STEP
def symbol(base):return base+"/USDT:USDT"
def window(raw,cut,receipt):
    if receipt<cut:raise ValueError("Receipt before close")
    rows=[validate_raw(r) for r in raw if int(r[6])<cut]
    if len(rows)<305 or rows[-1][6]!=cut-1 or any(b[0]-a[0]!=STEP for a,b in zip(rows,rows[1:])):
        raise ValueError("Native window incomplete")
    return rows[-400:]

class Lane:
    def __init__(self,venue,bases):
        self.venue=venue;self.bases=bases;self.client=PublicClient(venue)
        self.ids={};self.sizes={};self.failures={};self.cache={};self.blocked=0
    def discover(self):
        for b in self.bases:
            if time.monotonic()<self.blocked:
                self.failures[b]="COOLDOWN";continue
            try:
                m=self.client.market(symbol(b));size=float(m["contractSize"])
                if size<=0:raise ValueError("Bad contract size")
                self.ids[b]=m["id"];self.sizes[m["id"]]=size
            except Exception as e:
                self.failures[b]=type(e).__name__
                delay=cooldown_seconds(e)
                if delay:self.blocked=time.monotonic()+delay
    def sample(self,b,cut,feed):
        e={"exchange":self.venue,"symbol":symbol(b),"cutoff_ms":cut,"attempt_ms":now_ms(),"status":"WAIT"}
        if b not in self.ids:return dict(e,reason=self.failures.get(b,"UNLISTED"))
        if now_ms()>cut+DEADLINE:return dict(e,reason="DEADLINE")
        try:
            started=time.perf_counter();source="CCXT_PUBLIC_REST";receipt=None;src=None;raw=None
            if self.venue=="binanceusdm":
                cached=self.cache.get(b,[])
                final=feed.final(self.ids[b],cut)
                if final and cached and cached[-1][6]==cut-STEP-1:
                    row,receipt,src=final
                    raw=window(cached+[row],cut,receipt);source="BINANCE_NATIVE_WS"
                else:
                    if time.monotonic()<self.blocked:return dict(e,reason="COOLDOWN")
                    rows,receipt=native_binance(self.client,symbol(b),400)
                    raw=window(rows,cut,receipt);source="BINANCE_CCXT_NATIVE_REST"
                self.cache[b]=raw
                rows=[r[:6] for r in raw]
                meta={"exchange":self.venue,"symbol":symbol(b),"source":source,"volumeUnit":"BASE_NATIVE"}
            else:
                if time.monotonic()<self.blocked:return dict(e,reason="COOLDOWN")
                rows,receipt,meta=self.client.fetch(symbol(b),"1m")
            acquired=time.perf_counter()
            if receipt>cut+DEADLINE:return dict(e,reason="LATE_RECEIPT",source=source,receipt_ms=receipt)
            # Fixed cut; data received later than decision deadline never qualifies.
            s=snapshot(rows,"1m",cut,meta)
            f=research(raw,cut) if raw is not None else None
            done=now_ms()
            return dict(e,status="OK" if done<=cut+DEADLINE else "LATE",source=source,receipt_ms=receipt,
                source_ms=src,decision_ms=done,age_ms=done-cut,acquire_ms=round((acquired-started)*1000,2),
                compute_ms=round((time.perf_counter()-acquired)*1000,2),snapshot=s,research=f)
        except Exception as exc:
            delay=cooldown_seconds(exc)
            if delay:self.blocked=time.monotonic()+delay
            return dict(e,status="ERROR",reason=type(exc).__name__,error=str(exc)[:180])
    def cycle(self,cut,feed):
        # No catch-up requests, no queue of missed cycles, no cross-venue data blending.
        return [self.sample(b,cut,feed) for b in self.bases]

def routes(events):
    by={(e["exchange"],e["symbol"]):e for e in events}
    out=[]
    for b in BASES:
        s=symbol(b);p=by.get(("binanceusdm",s),{});m=by.get(("mexc",s),{})
        # Only known major exact-base mappings; backup is price-only, never formula substitution.
        route="BINANCE" if p.get("status")=="OK" else "MEXC_PRICE_ONLY" if b in BACKUP and m.get("status")=="OK" and p.get("cutoff_ms")==m.get("cutoff_ms") else "WAIT"
        out.append({"symbol":s,"route":route})
    return out

def atomic(path,data):
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
            tmp=Path(f.name);f.write(json_bytes(data))
        os.replace(tmp,path)
    finally:
        if tmp and tmp.exists():tmp.unlink()

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--minutes",type=int,default=15,choices=range(1,16));p.add_argument("--no-browser",action="store_true");a=p.parse_args()
    for port in (8765,8766,8799,8801):
        with socket.socket() as s:
            s.settimeout(.3)
            if s.connect_ex(("127.0.0.1",port))==0:raise SystemExit("Stop existing scanner, port "+str(port))
    folder=Path("hybrid-trials")/datetime.now(timezone.utc).strftime("v2-%Y%m%dT%H%M%S_%fZ");folder.mkdir(parents=True)
    path=folder/"hybrid-v2-status.json";proc=psutil.Process();proc.cpu_percent(None)
    state={"schema":"hybrid-v2-status","status":"DISCOVERY","primary":"binanceusdm","signalAvailable":False,"events":[],"routes":[],"counts":{}}
    lock=threading.Lock()
    def publish(data):
        with lock:state.update(data);atomic(path,state)
    page=Path(__file__).with_name("trial_v2.html").read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path=="/":body,typ=page,"text/html; charset=utf-8"
            elif self.path=="/api/status":
                with lock:body=json_bytes(state)
                typ="application/json"
            else:self.send_error(404);return
            self.send_response(200);self.send_header("Content-Type",typ);self.send_header("Cache-Control","no-store");self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(("127.0.0.1",PORT),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    if not a.no_browser:threading.Thread(target=webbrowser.open,args=("http://127.0.0.1:8801",),daemon=True).start()
    print("Report:",folder.resolve(),flush=True);print("Wasp snapshot:",path.resolve(),flush=True)
    lanes=[Lane("binanceusdm",BASES),Lane("mexc",BACKUP)]
    feed=None;counts=Counter();cycles=0;start=None;deadline=None
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            # Discovery is a setup step; 15-minute measurement starts after discovery.
            list(pool.map(lambda lane:lane.discover(),lanes))
            feed=Feed(lanes[0].ids.values(),lanes[1].sizes);feed.start()
            start=now_ms();deadline=start+a.minutes*60000;end=time.monotonic()+a.minutes*60
            publish({"status":"RUNNING","started_ms":start,"deadline_ms":deadline,"discovery":[{"venue":l.venue,"ids":l.ids,"missing":l.failures} for l in lanes]})
            cut=next_cut(start)
            while time.monotonic()<end and cut+OFFSET<deadline:
                time.sleep(max(0,min((cut+OFFSET-now_ms())/1000,end-time.monotonic())))
                if time.monotonic()>=end:break
                cycles+=1
                # Each venue owns a separate CCXT client/thread. Binance never waits to compute on MEXC.
                futures=[pool.submit(l.cycle,cut,feed) for l in lanes]
                primary=futures[0].result()
                # Publish the primary venue first: MEXC latency must not block Binance UI.
                publish({"cycle":cycles,"cutoff_ms":cut,"events":primary,"routes":routes(primary),
                    "ws":feed.status(),"phase":"PRIMARY_PUBLISHED"})
                events=primary+futures[1].result()
                for e in events:counts[e["exchange"]+":"+e["status"]]+=1
                ws=feed.status();resources={"processCpuPct":proc.cpu_percent(None),"rssBytes":proc.memory_info().rss,"systemCpuPct":psutil.cpu_percent(None),"systemRamPct":psutil.virtual_memory().percent}
                cycle={"cycle":cycles,"cutoff_ms":cut,"published_ms":now_ms(),"events":events,"routes":routes(events),"resources":resources,"ws":ws}
                with (folder/"cycles.jsonl").open("a",encoding="utf-8") as f:f.write(json_bytes(cycle).decode()+"\n")
                publish({**cycle,"counts":dict(counts),"phase":"CYCLE_COMPLETE"})
                print("Cycle",cycles,"coverage",dict(Counter(e["exchange"]+":"+e["status"] for e in events)),"WS",ws["counts"],flush=True)
                cut+=STEP
                while cut+OFFSET<now_ms():
                    # Explicit missing cycles; no silent denominator shrink on scheduler overrun.
                    missing=[{"exchange":l.venue,"symbol":symbol(b),"cutoff_ms":cut,"status":"WAIT","reason":"SCHEDULER_OVERRUN"} for l in lanes for b in l.bases]
                    if cut+OFFSET>=deadline:break
                    cycles+=1
                    for e in missing:counts[e["exchange"]+":WAIT"]+=1
                    with (folder/"cycles.jsonl").open("a",encoding="utf-8") as f:f.write(json_bytes({"cycle":cycles,"cutoff_ms":cut,"events":missing,"routes":routes(missing)}).decode()+"\n")
                    cut+=STEP
            time.sleep(max(0,end-time.monotonic()))
    except KeyboardInterrupt:print("Stopped by user.",flush=True)
    finally:
        if feed:feed.stop()
        publish({"status":"FINISHED","finished_ms":now_ms(),"cycle":cycles,"counts":dict(counts),"ws":feed.status() if feed else {}})
        atomic(folder/"summary.json",state);server.shutdown();server.server_close()
        print("Saved:",folder.resolve(),flush=True)

if __name__=="__main__":main()
