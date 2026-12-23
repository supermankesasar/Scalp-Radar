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
SUMMARY_MINUTES=(5,15,30,60)
MINUTE=60_000
# Minute-resolution rolling counters are independent of the short live tape.
# Four mutually exclusive cells: whale/shark x aggressive buy/sell.
CELLS=(("WHALE","BUY"),("WHALE","SELL"),("SHARK","BUY"),("SHARK","SELL"))

def thresholds(turnover,major):
    if not isfinite(turnover) or turnover<=0:return None
    shark,whale=.0005*turnover,.002*turnover
    # Previously tested BOUNDED tier; USDT quote notional only.
    cap=100000. if major else 10000.
    return min(cap,max(cap/10,shark)),min(5*cap,max(cap/2,whale))

class LargeTradeTape:
    def __init__(self):
        self.symbols=set();self.turnover={};self.last={};self.last_seen={};self.clusters={};self.events=OrderedDict()
        self.minute_totals={};self.coverage_since={};self.eligible_seen={}
    def set_market(self,metadata):
        self.symbols={s for s,m in metadata.items() if classify(s,m.get("contractType"),m.get("underlyingType"))=="CRYPTO"}
        for mapping in (self.turnover,self.last,self.last_seen,self.clusters,self.minute_totals,self.coverage_since,self.eligible_seen):
            for s in list(mapping):
                if s not in self.symbols:mapping.pop(s,None)
        for key,event in list(self.events.items()):
            if event["symbol"] not in self.symbols:self.events.pop(key,None)
    def interrupt(self,s):
        # Preserve observed history, but never imply continuous coverage after reconnect.
        self.coverage_since.pop(s,None);self.clusters.pop(s,None)
        self.eligible_seen.pop(s,None)
    def _accumulate(self,event,sign):
        s=event["symbol"];minute=event["eventMs"]//MINUTE
        buckets=self.minute_totals.setdefault(s,{})
        # An evicted active cluster cannot be double counted: updates are independent
        # of the bounded raw display tape.
        if sign<0 and minute not in buckets:return
        values=buckets.setdefault(minute,[0,0.0]*4)
        i=2*CELLS.index((event["tier"],event["side"]))
        values[i]+=sign;values[i+1]+=sign*event["quoteUSDT"]
        if values[i]==0:values[i+1]=0.0
        if not any(values[::2]):buckets.pop(minute,None)
        for old in list(buckets):
            if old<minute-60:buckets.pop(old,None)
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
        if old is not None and aid!=old+1:self.interrupt(s)
        self.last[s]=aid;self.last_seen[s]=received
        ref=self.turnover.get(s)
        if not ref or not 0<=t-ref[0]<=TICKER_TTL:
            self.interrupt(s);return
        _,turn,(shark,whale)=ref
        if not isfinite(price) or not isfinite(q) or price<=0 or q<=0:
            self.interrupt(s);return
        self.coverage_since.setdefault(s,t);self.eligible_seen[s]=received
        def emit(key,amount,kind,parts,previous=None):
            self.events[key]={"id":key,"symbol":s,"market":"USD-M FUTURES","side":side,"tier":"WHALE" if amount>=whale else "SHARK",
                              "quoteUSDT":amount,"turnover24h":turn,"sharkThreshold":shark,"whaleThreshold":whale,
                              "eventMs":t,"receivedMs":received,"price":price,"kind":kind,"parts":parts}
            if previous is not None:self._accumulate(previous,-1)
            event=self.events[key]
            self._accumulate(event,1)
            self.events.move_to_end(key)
            while len(self.events)>MAX_EVENTS:self.events.popitem(last=False)
            return event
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
        if c["n"]>=5 and c["sum"]>=shark:
            c["alert"]=emit(c["id"],c["sum"],"CLUSTER",c["n"],c.get("alert"))
    def snapshot(self,now,minutes=60):
        if minutes not in SUMMARY_MINUTES:raise ValueError("Unsupported summary window")
        # Exclude the incomplete oldest minute; effective lookback is at most
        # 59 seconds shorter than requested, never longer. Expose the boundary.
        start=((now-minutes*MINUTE+MINUTE-1)//MINUTE)*MINUTE
        first=start//MINUTE;current=now//MINUTE
        items=sorted((dict(e) for e in reversed(self.events.values()) if e["symbol"] in self.symbols and 0<=now-e["eventMs"]<=TTL),key=lambda e:e["eventMs"],reverse=True)
        ready=sum(0<=now-v[0]<=TICKER_TTL for s,v in self.turnover.items() if s in self.symbols)
        summaries={}
        for s in sorted(self.symbols):
            buckets=self.minute_totals.get(s,{})
            totals=[0,0.0]*4
            for minute,values in list(buckets.items()):
                if minute<current-60:buckets.pop(minute,None)
                elif first<=minute<=current:
                    for i,value in enumerate(values):totals[i]+=value
            ref=self.turnover.get(s);seen=self.eligible_seen.get(s)
            fresh=bool(ref and 0<=now-ref[0]<=TICKER_TTL and seen is not None and 0<=now-seen<=15000)
            since=self.coverage_since.get(s)
            complete=bool(fresh and since is not None and since<=start)
            observed=bool((seen is not None and start<=seen<=now) or any(totals[::2]))
            entry={"observed":observed,"fresh":fresh,"complete":complete,
                   "coverageSinceMs":since,"lastTradeMs":seen,"tiers":{}}
            if ref and 0<=now-ref[0]<=TICKER_TTL:
                entry.update({"turnover24h":ref[1],"sharkThreshold":ref[2][0],"whaleThreshold":ref[2][1]})
            for i,(tier,side) in enumerate(CELLS):
                entry["tiers"].setdefault(tier,{})[side]={"count":totals[2*i],"quoteUSDT":max(0.,totals[2*i+1])}
            summaries[s]=entry
        return {"enabled":True,"asOfMs":now,"universe":len(self.symbols),"turnoverReady":ready,"tradeReady":sum(0<=now-t<=15000 for s,t in self.last_seen.items() if s in self.symbols),"events":items[:100],
                "latestByTier":{tier:[e for e in items if e["tier"]==tier][:3] for tier in ("WHALE","SHARK")},
                "windowMs":TTL,"summaryMinutes":minutes,"summaryStartMs":start,"summaryResolutionMs":MINUTE,"summary":summaries,
                "note":"Executed aggregate trades / same-side clusters, not wallet identities or predictions."}
