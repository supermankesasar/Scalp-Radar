"""Bounded, local-only 60-minute public REST indicator trial. No orders or legacy DB writes."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import threading
import time
import webbrowser
import ccxt
from .exchange import PublicClient
from .run import snapshot, write_preview

VENUES = ("mexc", "binanceusdm")
SYMBOLS = ("BTC/USDT:USDT", "ETH/USDT:USDT")
PERIOD = 60
PORT = 8801

def epoch_ms():
    return time.time_ns() // 1_000_000

def json_bytes(data):
    return json.dumps(data,allow_nan=False,ensure_ascii=True).encode()

def cooldown_seconds(exc):
    if isinstance(exc, (ccxt.RateLimitExceeded,ccxt.DDoSProtection)):
        return 300
    if isinstance(exc, (ccxt.AuthenticationError,ccxt.PermissionDenied)):
        return 3600
    if isinstance(exc, ccxt.NetworkError):
        return 60
    return 0

def sample(client, venue, symbol, cycle, timeframe="1m"):
    started = time.perf_counter()
    base = {"cycle":cycle,"exchange":venue,"symbol":symbol,"timeframe":timeframe,
            "attempt_ms":epoch_ms()}
    try:
        rows, cutoff, metadata = client.fetch(symbol,timeframe)
        fetched = time.perf_counter()
        result = snapshot(rows,timeframe,cutoff,metadata)
        return {**base,"status":"OK","rest_ms":round((fetched-started)*1000,2),
                "compute_ms":round((time.perf_counter()-fetched)*1000,2),
                "snapshot":result}, 0
    except Exception as exc:
        return {**base,"status":"ERROR","error_type":type(exc).__name__,
                "error":str(exc)[:240],"elapsed_ms":round((time.perf_counter()-started)*1000,2)}, cooldown_seconds(exc)

class TrialState:
    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.Lock()
        self.latest = {}
        self.counts = Counter()
        self.started = epoch_ms()
        self.deadline = self.started + 3600000
        self.finished = False
        self.cycle = 0

    def record(self, event):
        with (self.folder/"trial.jsonl").open("a",encoding="utf-8") as file:
            file.write(json_bytes(event).decode()+"\n")
        with self.lock:
            self.latest[event["exchange"]+":"+event["symbol"]] = event
            self.counts[event["status"]] += 1
            self.cycle = event["cycle"]

    def status(self):
        with self.lock:
            return {"status":"FINISHED" if self.finished else "RUNNING",
                "started_ms":self.started,"deadline_ms":self.deadline,"cycle":self.cycle,
                "counts":dict(self.counts),"latest":list(self.latest.values()),
                "signalAvailable":False,"source":"PUBLIC_REST_DIAGNOSTIC"}

def make_handler(state):
    page = Path(__file__).with_name("trial.html").read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/":
                data, content_type = page, "text/html; charset=utf-8"
            elif self.path == "/api/status":
                data, content_type = json_bytes(state.status()), "application/json"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(data)
        def log_message(self,*args):
            pass
    return Handler

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes",type=int,default=60,choices=range(1,61),metavar="1..60")
    parser.add_argument("--no-browser",action="store_true")
    args=parser.parse_args()
    for port in (8765,8766,8799):
        with socket.socket() as sock:
            sock.settimeout(.3)
            if sock.connect_ex(("127.0.0.1",port)) == 0:
                raise SystemExit("Stop existing scanner/START-AUTO/Node preview first (port %s)." % port)
    root=Path("hybrid-trials")
    root.mkdir(exist_ok=True)
    folder=root/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    folder.mkdir()
    state=TrialState(folder)
    state.deadline=state.started+args.minutes*60000
    server=ThreadingHTTPServer(("127.0.0.1",PORT),make_handler(state))
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    clients={v:PublicClient(v) for v in VENUES}
    blocked={}
    start=time.monotonic()
    end=start+args.minutes*60
    next_cycle=start
    cycle=0
    print("Local diagnostic: http://127.0.0.1:8801",flush=True)
    print("Report directory:",folder.resolve(),flush=True)
    print("Wasp snapshot:",(folder/"python-wasp-preview.json").resolve(),flush=True)
    if not args.no_browser:
        threading.Thread(target=webbrowser.open,args=("http://127.0.0.1:8801",),daemon=True).start()
    try:
        while time.monotonic()<end:
            cycle+=1
            for venue in VENUES:
                for symbol in SYMBOLS:
                    if time.monotonic()>=end:
                        break
                    remaining=blocked.get(venue,0)-time.monotonic()
                    if remaining>0:
                        event={"cycle":cycle,"exchange":venue,"symbol":symbol,
                            "attempt_ms":epoch_ms(),"status":"COOLDOWN","remaining_s":round(remaining)}
                    else:
                        event, delay=sample(clients[venue],venue,symbol,cycle)
                        if delay:
                            blocked[venue]=time.monotonic()+delay
                    state.record(event)
                    # Wasp shows the latest successful MEXC BTC observation, not a fake venue fallback.
                    if event["status"]=="OK" and venue=="mexc" and symbol==SYMBOLS[0]:
                        write_preview(folder/"python-wasp-preview.json",event["snapshot"])
                    print(cycle,venue,symbol,event["status"],event.get("error_type",""),
                          event.get("rest_ms",""),flush=True)
            next_cycle+=PERIOD
            now=time.monotonic()
            if next_cycle<now:
                next_cycle=now+PERIOD
            time.sleep(max(0,min(next_cycle,end)-now))
    except KeyboardInterrupt:
        print("Stopped by user.",flush=True)
    finally:
        with state.lock:
            state.finished=True
        (folder/"summary.json").write_bytes(json_bytes(state.status()))
        server.shutdown()
        server.server_close()
        print("Saved:",folder.resolve(),flush=True)

if __name__=="__main__":
    main()
