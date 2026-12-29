"""Isolated read-only UI publication process. No exchange or SQLite access.
One replaceable snapshot across bounded IPC; never drops market data.
"""
import json,multiprocessing,queue,time,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

def serve_snapshots(mailbox,stop,port,origin):
    lock=threading.Lock();slots={'data':None,'seq':0};clients=threading.BoundedSemaphore(8)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path!='/events' or self.headers.get('Origin')!=origin:
                self.send_error(403);return
            if not clients.acquire(blocking=False):
                self.send_error(503);return
            try:
                self.connection.settimeout(5)
                self.send_response(200);self.send_header('Content-Type','text/event-stream')
                self.send_header('Cache-Control','no-store');self.send_header('Access-Control-Allow-Origin',origin)
                self.send_header('X-Content-Type-Options','nosniff');self.end_headers()
                previous=-1;last=0.
                while not stop.is_set():
                    with lock:seq,data=slots['seq'],slots['data']
                    if data is not None and seq!=previous:
                        self.wfile.write(b'event: snapshot\ndata: '+data+b'\n\n');self.wfile.flush()
                        previous=seq;last=time.monotonic()
                    elif time.monotonic()-last>=10:
                        self.wfile.write(b': heartbeat\n\n');self.wfile.flush();last=time.monotonic()
                    stop.wait(.5)
            except (OSError,ConnectionError):pass
            finally:clients.release()
        def log_message(self,*a):pass
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler);server.timeout=.5;server.daemon_threads=True
    def consume():
        while not stop.is_set():
            try:data=mailbox.get(timeout=.5)
            except queue.Empty:continue
            with lock:slots['data']=data;slots['seq']+=1
    threading.Thread(target=consume,daemon=True).start()
    try:
        while not stop.is_set():server.handle_request()
    finally:server.server_close()

class Publisher:
    def __init__(self,port,origin):
        ctx=multiprocessing.get_context('spawn')
        self.mailbox=ctx.Queue(maxsize=1);self.stop=ctx.Event()
        self.process=ctx.Process(target=serve_snapshots,args=(self.mailbox,self.stop,port,origin),daemon=True)
        self.process.start();self.dropped=0
    def publish(self,payload):
        if not self.process.is_alive():return False
        data=json.dumps(payload,allow_nan=False,separators=(',',':')).encode()
        if len(data)>256*1024:return False
        try:self.mailbox.put_nowait(data);return True
        except queue.Full:
            # Latest-only UI data; existing observation/DB path unaffected.
            try:self.mailbox.get_nowait()
            except queue.Empty:pass
            self.dropped+=1
            try:self.mailbox.put_nowait(data);return True
            except queue.Full:return False
    def close(self):
        self.stop.set();self.process.join(5)
        if self.process.is_alive():self.process.terminate();self.process.join(2)
        self.mailbox.cancel_join_thread();self.mailbox.close()
