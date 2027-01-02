"""Cold seed and reconnect are scoped to one market and one venue generation."""
import asyncio
from collections import deque
import json
import logging
import random
from email.utils import parsedate_to_datetime
import math
import sqlite3
import time
from urllib.error import HTTPError, URLError

import websockets

from candle_recovery import valid_kline
from scanner.venues import Public, candle, order, valid_native, request
from scanner import binance_list as listings
from scanner import gate_identity
from stream_engine import StreamEngine, TF, close_at, ms

log = logging.getLogger(__name__)
REQUIRED = {'futures':{'1m','5m','15m'},'spot':{'15m','1h','4h'}}


# All recovery workers and WS shards in this process share one exchange cooldown.
_pause={}


def status_code(exc):
    return getattr(exc,'code',None) or getattr(getattr(exc,'response',None),'status_code',None)


def throttle(venue,exc):
    headers=getattr(exc,'headers',None) or getattr(getattr(exc,'response',None),'headers',{})
    value=headers.get('Retry-After','')
    try:seconds=int(value)
    except (TypeError,ValueError):
        try:seconds=parsedate_to_datetime(value).timestamp()-time.time()
        except (TypeError,ValueError,OverflowError):seconds=60
    _pause[venue]=max(_pause.get(venue,0),time.monotonic()+max(1,seconds))


async def wait_rate(venue):
    while (delay:=_pause.get(venue,0)-time.monotonic())>0:
        await asyncio.sleep(min(300,delay))


def same(a,b):
    return all((x is y) if x is None or y is None else math.isclose(float(x),float(y),rel_tol=1e-10)
               for x,y in zip(a[:11],b[:11]))


WINDOWS = {'futures':{'1m':180,'5m':36,'15m':12,'1h':220,'4h':220},
           'spot':{'1m':3,'15m':99,'1h':99,'4h':99}}


def kind(venue, market, tf):
    return f'live:{venue}:{market}:{tf}'


META_TTL=16*60
WARM_PREFIX=32


def metadata_key(public):
    return f'instruments:v1:{public.venue}:{public.market}'


def save_metadata(archive,public,pairs,checked):
    if archive is None:return
    data=dict(venue=public.venue,market=public.market,source=public.root,checked_at=checked,
              ttl=META_TTL,status='active',ticks=public.ticks,pairs=pairs,binance=public.coverage)
    data['digest']=listings.fingerprint(data)
    raw=json.dumps(data,separators=(',',':'),allow_nan=False)
    key=metadata_key(public)
    try:
        with archive.db() as db:
            if not db.execute('UPDATE market_observations SET source_ts=?,received_at=?,payload=? '
                              'WHERE kind=? AND symbol=?',(checked,checked,raw,key,'USDT')).rowcount:
                db.execute('INSERT INTO market_observations VALUES(?,?,?,?,?)',(key,'USDT',checked,checked,raw))
    except sqlite3.Error as exc:
        log.warning('METADATA_CACHE_WRITE %s %s',key,type(exc).__name__)


def warm_candidates(public,archive):
    """Untrusted hints only. The candidate has no sockets, quotes or authority to publish."""
    if archive is None:return None
    try:
        with archive.read_db() as db:
            row=db.execute('SELECT received_at,payload FROM market_observations WHERE kind=? AND symbol=? '
                           'AND length(payload)<=1048576',(metadata_key(public),'USDT')).fetchone()
        if not row or not 0<=ms()-row[0]<META_TTL*1000:return None
        data=json.loads(row[1])
        if data.pop('digest',None)!=listings.fingerprint(data):return None
        if (data['source']!=public.root or data['venue']!=public.venue or data['market']!=public.market
                or data['checked_at']!=row[0] or data['ttl']!=META_TTL or data['status']!='active'):return None
        pairs={s:tuple(p) for s,p in data['pairs'].items()}
        if not pairs or any(len(p)!=2 or not isinstance(p[0],str) for p in pairs.values()):return None
        feed=Feed(public.venue,public.market,pairs,archive)
        feed.checked=0
        coverage=data['binance']
        if coverage and set(pairs)==set(data['ticks']) and public.venue=='Binance':
            feed.hint=coverage
        elif coverage and set(feed.reverse)==set(data['ticks']):
            feed.hint=coverage
        if feed.hint:
            listing=listings.cached(archive,public.market)
            if (coverage['sha256']!=listings.fingerprint(listing) or not pairs.keys()<=listing['rows'].keys()
                    or coverage['matched']!=len(pairs)):return None
            feed.hint_until=row[0]+META_TTL*1000
        feed.public.ticks=data['ticks']
        feed.restore(list(pairs)[:WARM_PREFIX])
        feed.warmed=min(len(pairs),WARM_PREFIX)
        return feed
    except (sqlite3.Error,TypeError,ValueError,KeyError,AttributeError):
        return None


async def prepare(venue,market,archive,warm_ws=False):
    public=Public(venue,market)
    public.archive=archive
    def verify():
        pairs=public.universe()
        return pairs,ms(),time.monotonic()+META_TTL
    await wait_rate(venue)
    checking=asyncio.create_task(asyncio.to_thread(verify))
    hint=await asyncio.to_thread(warm_candidates,public,archive)
    if warm_ws and hint and hint.hint_until>ms() and not checking.done():
        hint.connect_shards()  # subscriptions may warm, ingestion waits for the official result
    try:
        pairs,checked,expiry=await checking
    except BaseException:
        if hint:await hint.disconnect_shards()
        raise
    if hint and hint.shard_tasks and checked>=hint.hint_until:
        await hint.disconnect_shards()
        hint=None
    if not pairs:
        if hint:await hint.disconnect_shards()
        raise listings.ListUnavailable('No verified Binance pairs')
    if (hint and list(pairs)==list(hint.native) and hint.public.ticks==public.ticks and
            pairs=={s:(name,hint.mult[s]) for s,name in hint.native.items()}):
        feed=hint
    else:
        if hint:await hint.disconnect_shards()
        feed=Feed(venue,market,pairs,archive)
    feed.public=public
    feed.coverage=public.coverage
    feed.identity_expiry=dict(public.identity_expiry)
    feed.started=feed.checked=checked
    feed.refresh_by=expiry
    await asyncio.to_thread(save_metadata,archive,public,pairs,feed.checked)
    return feed


class Feed(StreamEngine):
    def __init__(self, venue, market, pairs, archive):
        super().__init__()
        self.venue, self.market = venue, market
        self.public = Public(venue,market)
        self.public.archive=archive
        self.coverage={}
        self.identity_expiry={}
        self.identity_event=None
        self.primary_retry=None
        self.frames = WINDOWS[market]
        self.symbols = set(pairs)
        self.native = {s:p[0] for s,p in pairs.items()}
        self.reverse = {p[0]:s for s,p in pairs.items()}
        self.mult = {s:p[1] for s,p in pairs.items()}
        self.archive = archive
        self.pending = []
        self.incompatible = set()
        self.checked = ms()
        self.refresh_by = time.monotonic()+META_TTL
        self.warmed = 0
        self.evidence = {}
        self.generation = object()
        self.hint=None
        self.hint_until=0
        self.ingest_ready=asyncio.Event()
        self.shard_tasks=[]
        self.shards={}
        self.transport=deque(maxlen=512)
        self.route_counts={}
        self.restore_stats={}
        self.revision = {}
        self.derived = {}
        self.blocked = set()
        self.tickers = {}
        self.btc = deque(maxlen=100)
        self.evaluated = 0
        self.processed={}
        self.hourly={}
        self.live = {}
        self.live_receipts = {}
        self.started = ms()
        self.last_quote = self.last_bar = self.closed = self.updates = 0
        self.online = self.recovered = 0
        self.error = None

    def restore(self,symbols=None):
        """Warm native windows from the current archive. Never restore WS liveness."""
        if self.archive is None:
            return
        now=ms()
        if symbols is None:symbols=list(self.native)[self.warmed:]
        validate=valid_kline if self.venue=='Binance' else valid_native
        started=time.monotonic()
        queries=loaded=0
        with self.archive.read_db() as db:
            for tf,n in self.frames.items():
                step=TF[tf]
                end=close_at(now,step)
                for i in range(0,len(symbols),24):
                    names=[self.native[s] for s in symbols[i:i+24]]
                    placeholders=','.join('?' for _ in names)
                    rows=db.execute('SELECT symbol,source_ts,received_at,payload FROM market_observations '
                        f'WHERE kind=? AND symbol IN ({placeholders}) AND source_ts BETWEEN ? AND ? AND received_at<=?',
                        (kind(self.venue,self.market,tf),*names,end-(n-1)*step,end,now))
                    queries+=1
                    for name,t,at,payload in rows:
                        s=self.reverse[name]
                        saved=json.loads(payload)
                        if saved.get('multiplier')!=self.mult[s]:
                            self.incompatible.add((s,tf,t))
                            continue
                        key=s,tf,t
                        if 'evidence' in saved:
                            self.evidence[key]=saved['evidence']
                        row=saved['bar']
                        if row is None and key in self.evidence:
                            self.blocked.add(key)
                            self.conflict_status(s,now)
                            continue
                        if (not validate(row,step) or row[6]!=t or saved['route'] not in ('REST','WS')
                                or at<=0 or saved['available']!=max(t+1,at) or saved['available']>now):
                            continue
                        self.remember(s,tf,row,saved,at)
                        loaded+=1
        self.restore_stats=dict(queries=queries,bars=loaded,ms=round((time.monotonic()-started)*1000))

    def stamp(self,s,frames,now):
        # Scoped to this feed generation. A replacement, gap or advancing TF invalidates it.
        return tuple((close_at(now,TF[tf]),self.revision.get((s,tf),0)) for tf in frames)

    def remember(self,s,tf,row,record,at):
        key=s,tf
        end=row[6]
        bars=self.bars.setdefault(key,{})
        origins=self.candle_origins.setdefault(key,{})
        events=self.exchange_closes.setdefault(key,{})
        bars[end]=row
        origins[end]=('WS' if record['route']=='WS' else 'REST',max(at,end+1),at)
        self.revision[key]=self.revision.get(key,0)+1
        events[end]=record.get('event')
        if len(bars)>self.frames[tf]+4:
            old=min(bars)
            del bars[old],origins[old],events[old]

    def reconcile(self,s,tf,end,record):
        """On disagreement withdraw this key until a second closed REST read agrees."""
        key = s,tf,end
        old = self.bars[s,tf].get(end)
        if key not in self.blocked:
            if old is None or same(old,record['bar']):
                return False
            if key not in self.evidence:
                route,available,receipt = self.candle_origins[s,tf][end]
                self.evidence[key] = [dict(bar=old,route=route,received=receipt,available=available,
                    event=self.exchange_closes[s,tf].get(end),multiplier=self.mult[s])]
            self.blocked.add(key)
            self.bars[s,tf].pop(end,None)
            self.revision[s,tf]=self.revision.get((s,tf),0)+1
            self.candle_origins[s,tf].pop(end,None)
            self.exchange_closes.get((s,tf),{}).pop(end,None)
            self.conflict_status(s,record['received'])
        evidence = self.evidence[key]
        # Repeated alternation must stay quarantined without unbounded RAM or journal growth.
        if len(evidence)>=16 and key in self.blocked and old is None:return True
        last = evidence[-1]
        # No decision can use a repair before the confirming response was received.
        rest = next((r for r in reversed(evidence) if r['route']=='REST'),None)
        repaired = (record['route']=='REST' and rest is not None and
                    record['received']>=max(end+20000,max(r['received'] for r in evidence)+5000)
                    and same(rest['bar'],record['bar']))
        if not repaired and record['route']==last['route'] and same(last['bar'],record['bar']):
            return True
        evidence.append(record)
        status = 'REPAIRED' if repaired else 'QUARANTINE'
        name = self.native[s]
        log.warning('%s %s %s %s %s close=%s revision=%s observations=%s',
                    status,self.venue,self.market,name,tf,end,len(evidence),evidence[-2:])
        if self.archive is not None:
            # Atomic invalid marker also blocks the existing settlement reader. A delayed
            # INSERT OR IGNORE from the normal batch cannot undo this revision.
            payload = dict(record,bar=record['bar'] if repaired else None,status=status,
                           version=len(evidence),evidence=evidence)
            with self.archive.db() as db:
                db.execute('INSERT INTO market_observations VALUES(?,?,?,?,?) '
                           'ON CONFLICT(kind,symbol,source_ts) DO UPDATE SET '
                           'received_at=excluded.received_at,payload=excluded.payload',
                           (kind(self.venue,self.market,tf),name,end,record['received'],
                            json.dumps(payload,separators=(',',':'),allow_nan=False)))
        if repaired:
            self.blocked.remove(key)
        self.conflict_status(s,record['received'])
        return not repaired

    def conflict_status(self,s,now):
        # Only withdraw quotes while a disputed bar intersects the required window.
        issue = next((dict(tf=tf,close=end) for sym,tf,end in self.blocked
                      if sym==s and tf in REQUIRED[self.market] and
                      end>close_at(now,TF[tf])-self.frames[tf]*TF[tf]),None)
        if issue:
            self.quotes.pop(s,None)
        self.tickers.setdefault(s,{})['barConflict'] = issue
        return issue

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
                if self.blocked and self.conflict_status(s,received):
                    return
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
            if (s,tf,end) in self.incompatible:return
            if ws and tf=='1h' and self.market=='spot' and -2000<=received-end<=15000:
                self.hourly[s]=end,received
            if ws and tf == '1m' and -2000 <= received-end <= 15000 and end > self.live.get(s,0):
                self.live[s] = end
                self.live_receipts[s] = received
                self.last_bar = received
                self.closed += 1
            route = 'WS' if ws else 'REST'
            payload = dict(bar=row,route=route,event=event,available=available,multiplier=self.mult[s])
            if self.reconcile(s,tf,end,dict(payload,received=received)) or end in bars:
                return
            self.remember(s,tf,row,payload,received)
            route_key=tf+':'+route
            self.route_counts[route_key]=self.route_counts.get(route_key,0)+1
            self.transport.append((s,route_key,end,event,received))
            if (s,tf,end) in self.evidence:
                return
            self.pending.append((kind(self.venue,self.market,tf),name,end,received,
                                 json.dumps(payload,allow_nan=False,separators=(',',':'))))

    def wait_reason(self,s,now):
        if not self.metadata_current():return 'Metadata kedaluwarsa'
        if s in self.identity_expiry and now>=self.identity_expiry[s]:return 'Identitas aset kedaluwarsa'
        ticker=self.tickers.get(s,{})
        if ticker.get('barConflict'):return 'Konflik candle'
        price,at=self.quotes.get(s,(None,0))
        if not price or not 0<ticker.get('quoteReceived',0)<=now:return 'Quote belum tersedia'
        if not 0<=now-at<10000:return 'Quote kedaluwarsa'
        if self.market=='spot':return None
        return self.minute_reason(s,now)

    def minute_reason(self,s,now):
        end=close_at(now,60000)
        if (s,'1m',end) in self.blocked or (s,'1m',end) in self.incompatible:return 'Konflik candle'
        if self.live.get(s)!=end or not 0<self.live_receipts.get(s,0)<=now:
            return 'Menunggu candle WS 1m'
        return None

    def admission_reason(self,s,now):
        reason=self.wait_reason(s,now)
        if reason or self.market!='spot' or now%TF['1h']>=60000:return reason
        # Spot scores do not need 1m. An actual entry still needs a live minute
        # and the just-closed native hour, not a REST seed or an older snapshot.
        end,receipt=self.hourly.get(s,(0,0))
        if end!=close_at(now,TF['1h']) or not 0<receipt<=now:return 'Menunggu candle WS 1h'
        return self.minute_reason(s,now)

    def fresh(self,s,now):
        return self.wait_reason(s,now) is None

    def missing_profiles(self,now):
        """Only infer a missing field from observed, closed native rows. Zero is data."""
        if self.market!='futures' or not self.metadata_current():return {}
        end=close_at(now,60000)
        missing={'B':'Jumlah transaksi tidak tersedia','D':'Arus taker tidak tersedia'}
        observed=False
        with self.lock:
            for s in self.symbols:
                key=s,'1m'
                bar=self.bars.get(key,{}).get(end)
                if not bar or self.candle_origins[key][end][1]>now:continue
                observed=True
                if bar[8] is not None:missing.pop('B',None)
                if bar[10] is not None:missing.pop('D',None)
                if not missing:break
        return missing if observed else {}

    def list_status(self,now):
        if not self.coverage:return {}
        age=now-self.coverage['checkedAt']
        status='UNAVAILABLE' if age<0 else 'STALE' if now>=self.coverage['expiresAt'] else 'FRESH'
        return dict(self.coverage,status=status,ageMs=age if age>=0 else None)

    def metadata_current(self):
        # Native venue metadata still expires in 16 minutes, regardless of list age.
        if not self.checked or time.monotonic()>=self.refresh_by:return False
        now=time.time()*1000
        return not self.coverage or self.coverage['checkedAt']<=self.checked<=now<self.checked+META_TTL*1000

    async def primary_available(self):
        if self.primary_retry is None or time.monotonic()<self.primary_retry:return False
        try:
            primary=await asyncio.to_thread(listings.official,self.market)
            if not listings.valid(primary,self.market,ms()):raise listings.ListUnavailable('Invalid primary list')
        except (ValueError,OSError,KeyError) as exc:
            delay=6*3600 if getattr(exc,'code',None) in (403,451) else 900
            self.primary_retry=time.monotonic()+delay
            return False
        self.checked=0  # Stop the old generation before committing any delistings.
        await asyncio.to_thread(listings.remember,self.archive,primary)
        return True

    async def gate_identity_loop(self):
        """Low-priority background metadata only, after live native data arrives."""
        local_sha=None
        local_next=0
        while True:
            if self.last_quote and self.last_bar and self.metadata_current() and self.public.identity_context:
                sha,context=self.public.identity_context
                if sha!=local_sha:
                    local_sha=sha
                    local_next=0
                try:
                    now=ms()
                    if context and now>=local_next:
                        previous=await asyncio.to_thread(gate_identity.load,self.archive,sha,now)
                        if now>=previous['nextAttempt']:
                            local_next=now+gate_identity.REFRESH
                            changed=await gate_identity.refresh(self.archive,sha,context,request,
                                lambda:wait_rate('Gate'),lambda exc:throttle('Gate',exc))
                            if changed:self.identity_event.set()
                except Exception as exc:
                    log.warning('GATE_IDENTITY_REFRESH %s',type(exc).__name__)
                await asyncio.sleep(60)
            else:await asyncio.sleep(5)

    async def check_metadata(self):
        delay=15*60
        while True:
            if self.identity_event is None:
                await asyncio.sleep(delay)
            else:
                future=[t for t in self.identity_expiry.values() if t>ms()]
                timeout=min(delay,max(1,(min(future)-ms())/1000)) if future else delay
                try:await asyncio.wait_for(self.identity_event.wait(),timeout)
                except asyncio.TimeoutError:pass
                self.identity_event.clear()
            if await self.primary_available():return
            await wait_rate(self.venue)
            ticks=self.public.ticks
            try:
                current=await asyncio.to_thread(self.public.universe)
            except listings.ListUnavailable:
                self.checked=0
                raise
            except (OSError,URLError,json.JSONDecodeError) as exc:
                if isinstance(exc,HTTPError) and exc.code<500:
                    self.checked=0
                    raise
                # Keep the last verified generation only within its original TTL.
                delay=10 if delay>60 else min(60,2*delay)
                log.warning('METADATA_RETRY %s %s %s in %ss',self.venue,self.market,type(exc).__name__,delay)
                continue
            if ticks!=self.public.ticks or current!={s:(name,self.mult[s]) for s,name in self.native.items()}:
                self.checked=0
                return
            self.checked=ms()
            self.coverage=self.public.coverage
            self.identity_expiry=dict(self.public.identity_expiry)
            self.refresh_by=time.monotonic()+META_TTL
            await asyncio.to_thread(save_metadata,self.archive,self.public,current,self.checked)
            delay=15*60

    def trim_conflicts(self,now):
        with self.lock:
            for key in self.evidence.keys() | self.incompatible:
                s,tf,t=key
                if t<=close_at(now,TF[tf])-self.frames[tf]*TF[tf]:
                    self.incompatible.discard(key)
                    self.blocked.discard(key)
                    self.evidence.pop(key,None)
                    self.conflict_status(s,now)

    def connect_shards(self):
        if self.shard_tasks:return
        frames=sorted(self.frames,key=lambda tf:tf not in REQUIRED[self.market])
        for part,(url,requests) in enumerate(self.public.sockets(list(self.reverse),frames)):
            self.shard_tasks.append(asyncio.create_task(self.shard(part,url,requests)))

    async def disconnect_shards(self):
        for task in self.shard_tasks:task.cancel()
        await asyncio.gather(*self.shard_tasks,return_exceptions=True)
        self.shard_tasks.clear()

    async def shard(self,part,url,requests):
        stats=self.shards[part]=dict(restarts=0,packets=0,subscriptions=len(requests),lastPacket=0)
        attempts=0
        if part:await asyncio.sleep(part*.8)
        while True:
            before=stats['packets']
            try:
                await wait_rate(self.venue)
                await self.socket(url,requests,stats)
                raise ConnectionError('WS ended')
            except listings.ListUnavailable:
                raise
            except Exception as exc:
                code=status_code(exc)
                if code in (403,451):raise
                if code in (418,429):throttle(self.venue,exc)
                attempts=1 if stats['packets']>before else min(attempts+1,6)
                stats['restarts']+=1
                stats['error']=type(exc).__name__
                log.warning('SHARD_RETRY %s %s #%s %s %s',self.venue,self.market,part,type(exc).__name__,code)
                await asyncio.sleep(random.uniform(.75,1.25)*2**(attempts-1))

    def subscription_allowed(self):
        return self.metadata_current() or (not self.ingest_ready.is_set() and ms()<self.hint_until)

    async def subscribe(self,stream,requests,stats=None):
        started=ms()
        for sub in requests:
            await wait_rate(self.venue)
            if not self.subscription_allowed():raise listings.ListUnavailable('Metadata expired before subscription')
            if self.venue=='Gate':sub['time']=int(time.time())
            await stream.send(json.dumps(sub))
            await asyncio.sleep(.11)
        if stats is not None:stats['subscribeMs']=ms()-started

    async def socket(self,url,requests,stats):
        if not self.subscription_allowed():raise listings.ListUnavailable('Metadata expired before connection')
        async with websockets.connect(url,proxy=None,open_timeout=10,close_timeout=2,max_queue=64) as stream:
            sender=asyncio.create_task(self.subscribe(stream,requests,stats))
            self.online+=1
            try:
                await self.ingest_ready.wait()
                while True:
                    if sender.done():sender.result()
                    raw=await asyncio.wait_for(stream.recv(),75 if self.venue=='Gate' else 35)
                    received=ms()
                    if raw=='pong':continue
                    if not self.metadata_current():raise listings.ListUnavailable('Metadata expired')
                    second=received//1000
                    burst=stats.get('burst',0)+1 if stats['lastPacket']//1000==second else 1
                    stats.update(lastPacket=received,packets=stats['packets']+1,error=None,
                                 burst=burst,peakPacketsPerSec=max(burst,stats.get('peakPacketsPerSec',0)))
                    for args in self.public.messages(json.loads(raw)):
                        lead=(args[3] or 0)-received
                        if args[1] is None and 0<lead<=2000:
                            asyncio.get_running_loop().call_later(lead/1000,self.accept,*args,received)
                        elif self.venue=='Gate' and args[1]:
                            self.gate_update(*args,received)
                        else:self.accept(*args,received)
            finally:
                self.online-=1
                sender.cancel()
                await asyncio.gather(sender,return_exceptions=True)

    def gate_update(self,name,tf,raw,event,received):
        # A native rollover proves that a period ended, not that its last
        # partial OHLCV snapshot contains every trade. The optional Gate w
        # flag may be absent; only an explicitly final WS update is accepted.
        # Missing closes are recovered by bounded REST backfill, never by
        # converting a partial update into final WS admission evidence.
        if not event or raw.get('w') is not True:return
        self.accept(name,tf,raw,event,received)

    async def backfill(self,part=0,workers=1):
        # Seed once. A particular missing close is retried at most twice.
        tried = {}
        conflicts = {}
        symbols=list(self.native.items())[part::workers]
        if part:await asyncio.sleep(part*.1)
        while True:
            for primary in (True,False):
                jobs=((s,name,tf,n) for s,name in symbols for tf,n in self.frames.items()
                      if (tf in REQUIRED[self.market])==primary)
                for s,name,tf,n in jobs:
                    now = ms()
                    bars = self.bars.get((s,tf),{})
                    end = close_at(now,TF[tf])
                    start = end-(n-1)*TF[tf]
                    if (s,tf,end) in self.incompatible:continue
                    missing=next((t for t in range(start,end+1,TF[tf]) if t not in bars),None)
                    if missing is None or (s,tf,missing) in self.incompatible:
                        continue
                    if missing==end and bars and now%TF[tf]<18000 and (s,tf,end) not in self.blocked:
                        continue
                    k = (s,tf)
                    conflict = tuple(sorted(t for sym,f,t in self.blocked if (sym,f)==k))
                    if conflict != conflicts.get(k,()):
                        conflicts[k] = conflict
                        tried.pop(k,None)
                    if not conflict and k in tried and now-self.live.get(s,0)>120000:
                        continue  # never substitute REST polling for a missing stream
                    prev,attempts = tried.get(k,(0,0))
                    if attempts >= 2 and (end == prev or conflict):
                        continue
                    tried[k] = end, attempts+1 if end == prev or conflict else 1
                    try:
                        await wait_rate(self.venue)
                        requested=ms()
                        needed=1+(end-missing)//TF[tf]
                        data = await asyncio.to_thread(self.public.history,name,tf,needed)
                    except (OSError,URLError,ValueError,KeyError) as exc:
                        code=status_code(exc)
                        if code in (403,451):raise
                        if code in (418,429):throttle(self.venue,exc)
                        label='REST_TIMEOUT' if isinstance(getattr(exc,'reason',exc),TimeoutError) else 'REST_RETRY'
                        log.warning('%s %s %s %s %s close=%s http=%s',label,self.venue,self.market,name,tf,end,code)
                        if code:await asyncio.sleep(.35)
                        continue
                    received = ms()
                    try:
                        for raw in data:
                            # A request straddling a close may contain an incomplete Gate futures bar.
                            if self.venue=='Gate' and self.market=='futures' and int(raw['t'])*1000+TF[tf]>requested:
                                continue
                            self.accept(name,tf,raw,None,received,False)
                    except (TypeError,ValueError,KeyError,IndexError):
                        log.warning('REST_INVALID %s %s %s %s',self.venue,self.market,name,tf)
                    self.recovered += 1
                    await asyncio.sleep(.35 if workers>1 else .16)
            await asyncio.sleep(20)

    def check_transport(self,now):
        # Liveness depends on actual updates, never on admissions or scoring.
        bar_limit = 135000 if self.venue=='Gate' and self.last_bar else 100000
        if now-(self.last_quote or self.started)>45000 or now-(self.last_bar or self.started)>bar_limit:
            raise TimeoutError('No live quotes or closed bars')

    async def run(self):
        self.connect_shards()
        try:
            await asyncio.to_thread(self.restore)
            if not self.metadata_current():raise listings.ListUnavailable('Expired during restore')
        except BaseException:
            await self.disconnect_shards()
            raise
        self.ingest_ready.set()
        tasks=list(self.shard_tasks)
        if self.venue=='Gate' and self.market=='futures' and self.archive is not None:
            self.identity_event=asyncio.Event()
            tasks.append(asyncio.create_task(self.gate_identity_loop()))
        metadata=asyncio.create_task(self.check_metadata())
        workers=min(len(self.symbols),3)
        tasks.extend(asyncio.create_task(self.backfill(i,workers)) for i in range(workers))
        tasks.append(metadata)
        try:
            while True:
                await asyncio.sleep(1)
                for task in tasks:
                    if task.done():
                        task.result()
                        if task is metadata:return
                        raise ConnectionError('Disconnected')
                if self.pending:
                    rows,self.pending = self.pending,[]
                    await asyncio.to_thread(self.archive._write_rows,rows)
                now = ms()
                self.trim_conflicts(now)
                self.check_transport(now)

        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
            self.shard_tasks.clear()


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
                feed=await prepare(venue,market,archive,warm_ws=True)
                if venue!='Binance' and names[0]=='Binance':
                    feed.primary_retry=blocked.get('Binance',0)
                await asyncio.to_thread(attach,market,feed,None)
                await feed.run()
                if feed.primary_retry is not None:
                    blocked['Binance']=feed.primary_retry
                await asyncio.to_thread(attach,market,None,'Refreshing metadata')
                break
            except Exception as exc:
                code=status_code(exc)
                if feed:feed.checked=0
                if feed and isinstance(exc,TimeoutError):
                    log.warning('FEED_TIMEOUT %s %s lastQuote=%s lastClosed=%s lastDecision=%s reason=%s',
                                venue,market,feed.last_quote,feed.last_bar,feed.evaluated,exc)
                if feed and feed.shard_tasks:await feed.disconnect_shards()
                if feed and feed.primary_retry is not None:
                    blocked['Binance']=feed.primary_retry
                error=f'WAIT · {exc}' if isinstance(exc,listings.ListUnavailable) else f'{venue} {type(exc).__name__} {code or ""}'
                await asyncio.to_thread(attach,market,None,error)
                if feed and feed.last_bar and ms()-feed.started>300000:
                    failures[venue] = 0
                count = failures[venue] = failures.get(venue,0)+1
                delay = 6*3600 if code in (403,451) else 600 if code in (418,429) else min(900,30*2**min(count,5))
                blocked[venue] = time.monotonic()+delay
        else:
            await asyncio.sleep(max(2,min(60,min(blocked.values())-time.monotonic())))
