"""Bounded observational Futures tape. Caller owns StreamEngine lock.
An aggTrade is NOT a wallet, an individual order, or a direction forecast.
No order placement, DB writes, extra subscriptions or external requests.
"""
from collections import OrderedDict
from math import isfinite
from move_path import classify

MAJORS={"BTCUSDT","ETHUSDT","SOLUSDT"}
TTL=120_000
TICKER_TTL=180_000
MAX_EVENTS=512

def thresholds(turnover,major):
    if not isfinite(turnover) or turnover<=0:return None
    shark,whale=.0005*turnover,.002*turnover
    # Previously tested BOUNDED tier; USDT quote notional only.
    cap=100000. if major else 10000.
    return min(cap,max(cap/10,shark)),min(5*cap,max(cap/2,whale))

class LargeTradeTape:
    def __init__(self):
        self.symbols=set();self.turnover={};self.last={};self.last_seen={};self.clusters={};self.events=OrderedDict()
    def set_market(self,metadata):
        self.symbols={s for s,m in metadata.items() if classify(s,m.get("contractType"),m.get("underlyingType"))=="CRYPTO"}
        for mapping in (self.turnover,self.last,self.last_seen,self.clusters):
            for s in list(mapping):
                if s not in self.symbols:mapping.pop(s,None)
    def ticker(self,s,q,t,received):
        if s not in self.symbols or not 0<=received-t<=15000:return
        try:q=float(q)
        except (ValueError,TypeError):return
        bands=thresholds(q,s in MAJORS)
        if bands and t>=self.turnover.get(s,(0,))[0]:self.turnover[s]=(t,q,bands)
    def trade(self,s,aid,t,received,price,q,side):
        if s not in self.symbols or not 0<=received-t<=15000 or side not in ("BUY","SELL"):return
        old=self.last.get(s)
        if old is not None and aid<=old:return
        self.last[s]=aid;self.last_seen[s]=received
        ref=self.turnover.get(s)
        if not ref or not 0<=t-ref[0]<=TICKER_TTL:
            self.clusters.pop(s,None);return
        _,turn,(shark,whale)=ref
        if not isfinite(price) or not isfinite(q) or price<=0 or q<=0:return
        def emit(key,amount,kind,parts):
            self.events[key]={"id":key,"symbol":s,"market":"USD-M FUTURES","side":side,"tier":"WHALE" if amount>=whale else "SHARK",
                              "quoteUSDT":amount,"turnover24h":turn,"sharkThreshold":shark,"whaleThreshold":whale,
                              "eventMs":t,"receivedMs":received,"price":price,"kind":kind,"parts":parts}
            self.events.move_to_end(key)
            while len(self.events)>MAX_EVENTS:self.events.popitem(last=False)
        if q>=shark:
            self.clusters.pop(s,None)
            emit(f"{s}:T:{aid}",q,"AGG_TRADE",1)
            return
        # Contiguous same-side executed prints, <=2s, <=500ms spacing,
        # <=0.10% price band. No claim that prints share a beneficial owner.
        # Exclude tiny prints and single alerts to limit noisy duplicate sums.
        if q<min(1000.,shark/5):
            self.clusters.pop(s,None);return
        c=self.clusters.get(s)
        if (c is None or old!=aid-1 or c["side"]!=side or not 0<=t-c["last"]<=500
                or t-c["start"]>2000 or max(price,c["high"])/min(price,c["low"])>1.001):
            c={"id":f"{s}:C:{aid}","side":side,"start":t,"last":t,"high":price,"low":price,"n":0,"sum":0.}
            self.clusters[s]=c
        c["n"]+=1;c["sum"]+=q;c["last"]=t;c["high"]=max(c["high"],price);c["low"]=min(c["low"],price)
        if c["n"]>=5 and c["sum"]>=shark:emit(c["id"],c["sum"],"CLUSTER",c["n"])
    def snapshot(self,now):
        items=[dict(e) for e in reversed(self.events.values()) if e["symbol"] in self.symbols and 0<=now-e["eventMs"]<=TTL]
        ready=sum(0<=now-v[0]<=TICKER_TTL for s,v in self.turnover.items() if s in self.symbols)
        return {"enabled":True,"asOfMs":now,"universe":len(self.symbols),"turnoverReady":ready,"tradeReady":sum(0<=now-t<=15000 for s,t in self.last_seen.items() if s in self.symbols),"events":items[:100],
                "windowMs":TTL,"note":"Executed aggregate trades / same-side clusters, not wallet identities or predictions."}
