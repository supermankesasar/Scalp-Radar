"""Shared REST cooldown and conservative header-driven budget telemetry."""
import threading,time
from collections import deque
class RestGuard:
    def __init__(self):
        self.lock=threading.Lock();self.until=0.;self.budget_until=0.
        self.limit=None;self.used=None;self.observed_at=None
        self.history_requests=deque()
        self.history_cap=750  # conservative local aggregate of /futures/data requests per 300s
    def pause(self,headers=None):
        try:delay=float((headers or {}).get('Retry-After','300'))
        except (ValueError,TypeError):
            try:delay=parsedate_to_datetime((headers or {}).get('Retry-After','')).timestamp()-time.time()
            except (ValueError,TypeError,OverflowError):delay=300.
        with self.lock:self.until=max(self.until,time.monotonic()+max(300.,delay))
    def observe(self,headers=None,exchange_info=None):
        """Limit from exchangeInfo, never assume fixed Binance IP capacity."""
        with self.lock:
            if isinstance(exchange_info,dict):
                for item in exchange_info.get('rateLimits',[]):
                    if item.get('rateLimitType')=='REQUEST_WEIGHT' and item.get('interval')=='MINUTE' and item.get('intervalNum')==1:
                        try:
                            limit=int(item['limit'])
                            if limit>0:self.limit=limit
                        except (ValueError,TypeError,KeyError):pass
            try:used=int((headers or {}).get('X-MBX-USED-WEIGHT-1M'))
            except (ValueError,TypeError):return
            now=time.time()
            if self.observed_at is not None and int(now//60)==int(self.observed_at//60):
                used=max(used,self.used)
            self.used=used;self.observed_at=now
            # Best-effort headroom, not a hard limiter; other IP clients/in-flight calls may consume weight.
            if self.limit and used>=.8*self.limit:
                self.budget_until=max(self.budget_until,time.monotonic()+62-now%60)
    def ban_remaining(self):
        with self.lock:return max(0.,self.until-time.monotonic())
    def remaining(self):
        with self.lock:return max(0.,max(self.until,self.budget_until)-time.monotonic())
    def history_delay(self,endpoint):
        """Reserve a local historical request slot, or return seconds until one is free.
        Separate from exchangeInfo weight; all local futures/data endpoints share this conservative budget.
        """
        if not endpoint.startswith('/futures/data/'):return 0.
        with self.lock:
            now=time.monotonic()
            while self.history_requests and now-self.history_requests[0]>=300:self.history_requests.popleft()
            if len(self.history_requests)>=self.history_cap:return max(.01,300-(now-self.history_requests[0]))
            self.history_requests.append(now);return 0.
    def check(self):
        if self.remaining()>0:raise RuntimeError('Binance rate limit cooldown active')
    def status(self):
        with self.lock:
            return {'weight1m':self.used,'limit1m':self.limit,'observedAt':self.observed_at,
                    'cooldownSeconds':max(0.,max(self.until,self.budget_until)-time.monotonic()),
                    'historyRequests5m':sum(time.monotonic()-t<300 for t in self.history_requests),'localHistoryCap5m':self.history_cap,
                    'note':'Header-based best effort; unknown until observed; shared IP usage may change.'}
REST_GUARD=RestGuard()

# Separate exchange weight pools; no alternative host on ban. Internal callers
# share canonical GET keys and original receipt, not a fabricated cache timestamp.
from collections import OrderedDict
from email.utils import parsedate_to_datetime
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.error import HTTPError
import json

SPOT_REST_GUARD=RestGuard()
_CACHE=OrderedDict()
_INFLIGHT={}
_CACHE_LOCK=threading.Lock()
_REST_STATS={"network":0,"cacheHits":0,"coalesced":0}

def public_get(base,endpoint,params=None,*,ttl=0,timeout=15,opener=urlopen,stop=None):
    if base not in ("https://fapi.binance.com","https://api.binance.com"):
        raise ValueError("unsupported Binance origin")
    guard=SPOT_REST_GUARD if base=="https://api.binance.com" else REST_GUARD
    key=base+endpoint+"?"+urlencode(sorted((params or {}).items()))
    with _CACHE_LOCK:
        hit=_CACHE.get(key)
        if ttl>0 and hit and time.monotonic()-hit[0]<=min(ttl,hit[1]):
            _CACHE.move_to_end(key);_REST_STATS["cacheHits"]+=1;return hit[2]
        pending=_INFLIGHT.get(key)
        if pending is None:
            pending={"done":threading.Event()};_INFLIGHT[key]=pending;leader=True
        else:leader=False;_REST_STATS["coalesced"]+=1
    if not leader:
        if not pending["done"].wait(timeout+2):raise TimeoutError("shared REST request timed out")
        if "error" in pending:raise pending["error"]
        return pending["value"]
    try:
        # A ban on either market pauses local Binance network requests; cached
        # historical data remains usable. No rate-limit/IP evasion.
        guard.check()
        if REST_GUARD.ban_remaining()>0 or SPOT_REST_GUARD.ban_remaining()>0:
            raise RuntimeError("Binance retry cooldown active")
        while True:
            delay=guard.history_delay(endpoint)
            if delay<=0:break
            if stop is None:raise RuntimeError("history budget active")
            if stop.wait(delay):raise RuntimeError("Stopping")
            guard.check()
        with _CACHE_LOCK:_REST_STATS["network"]+=1
        with opener(Request(key,headers={"Accept":"application/json","User-Agent":"ScalpRadar-market-data/1.0"}),timeout=timeout) as r:
            data=json.loads(r.read());received=int(time.time()*1000)
            guard.observe(getattr(r,"headers",None),data if endpoint.endswith("/exchangeInfo") else None)
        value=(data,received)
        with _CACHE_LOCK:
            pending["value"]=value
            if ttl>0:
                _CACHE[key]=(time.monotonic(),ttl,value);_CACHE.move_to_end(key)
                while len(_CACHE)>512:_CACHE.popitem(last=False)
        return value
    except BaseException as exc:
        if isinstance(exc,HTTPError) and exc.code in (418,429,403,451):guard.pause(exc.headers)
        pending["error"]=exc
        raise
    finally:
        with _CACHE_LOCK:_INFLIGHT.pop(key,None);pending["done"].set()

def shared_rest_status():
    with _CACHE_LOCK:stats=dict(_REST_STATS,cacheEntries=len(_CACHE),inFlight=len(_INFLIGHT))
    return dict(REST_GUARD.status(),spot=SPOT_REST_GUARD.status(),sharedGet=stats)
