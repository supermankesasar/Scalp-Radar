"""Cold seed and reconnect are scoped to one market and one venue generation."""
import asyncio
from collections import deque
import json
import math
import time
from urllib.error import HTTPError

import websockets

from scanner.venues import Public, candle, order
from stream_engine import StreamEngine, TF, close_at, ms

WINDOWS = {'futures':{'1m':180,'5m':36,'15m':12,'1h':220,'4h':220},
           'spot':{'1m':3,'15m':99,'1h':99,'4h':99}}


def kind(venue, market, tf):
    return f'live:{venue}:{market}:{tf}'


class Feed(StreamEngine):
    def __init__(self, venue, market, pairs, archive):
        super().__init__()
        self.venue, self.market = venue, market
        self.public = Public(venue,market)
        self.frames = WINDOWS[market]
        self.symbols = set(pairs)
        self.native = {s:p[0] for s,p in pairs.items()}
        self.reverse = {p[0]:s for s,p in pairs.items()}
        self.mult = {s:p[1] for s,p in pairs.items()}
        self.archive = archive
        self.pending = []
        self.tickers = {}
        self.btc = deque(maxlen=100)
        self.evaluated = 0
        self.live = {}
        self.started = ms()
        self.last_quote = self.last_bar = self.closed = self.updates = 0
        self.online = self.recovered = 0
        self.error = None

    def accept(self, name, tf, data, event, received, ws=True):
        s = self.reverse.get(name)
        if not s or (event is not None and not -2000 <= received-int(event) <= 10000):
            return
        if tf is None:
            price,change,turnover = (float(x) if x not in (None,'') else None for x in data)
            if (not price or price <= 0 or not all(math.isfinite(x) for x in (price,change,turnover) if x is not None)
                    or event is None or event <= self.quotes.get(s,(0,0))[1]):
                return
            with self.lock:
                self.quotes[s] = price,event
                self.tickers[s] = dict(pct24h=change,turnover24h=turnover,quoteReceived=received)
                if s=='BTCUSDT':
                    self.btc.append([event,price])
                self.last_quote = received
                self.updates += 1
            return
        if tf not in self.frames:
            return
        # A confirmed WS final can arrive just before the host boundary. Keep its
        # actual receipt and withhold availability until both clocks have closed.
        allowed = received+2000 if ws else received
        row = candle(self.venue,self.market,tf,data,allowed,self.mult[s],ws)
        if not row:
            return
        end = row[6]
        if event is not None and event < end-2000:
            return
        available = max(received,end+1)
        with self.lock:
            key = s,tf
            bars = self.bars.setdefault(key,{})
            origins = self.candle_origins.setdefault(key,{})
            if ws and tf == '1m' and -2000 <= received-end <= 15000 and end > self.live.get(s,0):
                self.live[s] = end
                self.last_bar = received
                self.closed += 1
            if end in bars:
                if any(not math.isclose(float(a),float(b),rel_tol=1e-10) for a,b in zip(row[:8],bars[end][:8])):
                    raise ValueError('Closed candle conflict')
                return
            route = 'WS' if ws else 'REST'
            bars[end] = row
            origins[end] = (route,available,received)
            if len(bars) > self.frames[tf]+4:
                old = min(bars)
                del bars[old],origins[old]
            payload = dict(bar=row,route=route,event=event,available=available,multiplier=self.mult[s])
            self.pending.append((kind(self.venue,self.market,tf),name,end,received,
                                 json.dumps(payload,allow_nan=False,separators=(',',':'))))

    def fresh(self, s, now):
        return (self.live.get(s,0) == close_at(now,60000) and
                0 <= now-self.quotes.get(s,(0,0))[1] <= 10000)

    async def socket(self,url,requests):
        async with websockets.connect(url,proxy=None,open_timeout=10,close_timeout=2,max_queue=64) as stream:
            for sub in requests:
                await stream.send(json.dumps(sub))
                await asyncio.sleep(.11)
            self.online += 1
            try:
                while True:
                    raw = await asyncio.wait_for(stream.recv(),35)
                    received = ms()
                    if raw == 'pong':
                        continue
                    for args in self.public.messages(json.loads(raw)):
                        # Do not replace an eligible ticker with a future-dated one.
                        lead = (args[3] or 0)-received
                        if args[1] is None and 0 < lead <= 2000:
                            asyncio.get_running_loop().call_later(lead/1000,self.accept,*args,received)
                        else:
                            self.accept(*args,received)
            finally:
                self.online -= 1

    async def backfill(self):
        # Seed once. A particular missing close is retried at most twice.
        tried = {}
        while True:
            for s,name in self.native.items():
                for tf,n in self.frames.items():
                    now = ms()
                    bars = self.bars.get((s,tf),{})
                    if bars and now%TF[tf] < 18000:
                        continue
                    end = close_at(now,TF[tf])
                    if all(t in bars for t in range(end-(n-1)*TF[tf],end+1,TF[tf])):
                        continue
                    k = (s,tf)
                    if k in tried and now-self.live.get(s,0)>120000:
                        continue  # never substitute REST polling for a missing stream
                    prev,attempts = tried.get(k,(0,0))
                    if attempts >= 2 and end == prev:
                        continue
                    tried[k] = end, attempts+1 if end == prev else 1
                    requested = ms()
                    data = await asyncio.to_thread(self.public.history,name,tf,n)
                    received = ms()
                    for raw in data:
                        # A request straddling the close may contain an incomplete Gate futures bar.
                        if self.venue=='Gate' and self.market=='futures' and int(raw['t'])*1000+TF[tf]>requested:
                            continue
                        self.accept(name,tf,raw,None,received,False)
                    self.recovered += 1
                    await asyncio.sleep(.16)
            await asyncio.sleep(20)

    async def run(self):
        tasks = [asyncio.create_task(self.socket(*args)) for args in self.public.sockets(list(self.reverse),self.frames)]
        tasks.append(asyncio.create_task(self.backfill()))
        try:
            while True:
                await asyncio.sleep(1)
                for task in tasks:
                    if task.done():
                        task.result()
                        raise ConnectionError('Disconnected')
                if self.pending:
                    rows,self.pending = self.pending,[]
                    await asyncio.to_thread(self.archive._write_rows,rows)
                now = ms()
                if now-(self.last_quote or self.started)>45000 or now-(self.last_bar or self.started)>100000:
                    raise TimeoutError('No live quotes or closed bars')
                if now-(self.evaluated or self.started)>360000:
                    raise TimeoutError('No complete decisions')
                if now-self.started>6*3600000:
                    return
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)


async def supervise(market, archive, attach):
    blocked = {}
    failures = {}
    while True:
        names = order()
        for venue in names:
            if time.monotonic() < blocked.get(venue,0):
                continue
            feed = None
            try:
                pairs = await asyncio.to_thread(Public(venue,market).universe)
                if not pairs:
                    raise ValueError('No eligible instruments')
                feed = Feed(venue,market,pairs,archive)
                attach(market,feed,None)
                await feed.run()
                attach(market,None,'Refreshing metadata')
                break
            except Exception as exc:
                code = exc.code if isinstance(exc,HTTPError) else getattr(getattr(exc,'response',None),'status_code',None)
                attach(market,None,f'{venue} {type(exc).__name__} {code or ""}')
                if feed and feed.evaluated and ms()-feed.started>300000:
                    failures[venue] = 0
                count = failures[venue] = failures.get(venue,0)+1
                delay = 6*3600 if code in (403,451) else 600 if code in (418,429) else min(900,30*2**min(count,5))
                blocked[venue] = time.monotonic()+delay
        else:
            await asyncio.sleep(max(2,min(60,min(blocked.values())-time.monotonic())))
