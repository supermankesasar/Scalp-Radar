"""Public Binance USD-M streams. No private endpoints, credentials, or orders.
Bounded candle cache and minute microstructure aggregates; no SQLite in receive loop.
"""
import asyncio
import random
import json
import math
import threading
import time
from collections import Counter, defaultdict, deque
from statistics import median
from filters import r12_micro
from large_trade_alert import LargeTradeTape
from candle_recovery import GRACE_MS, valid_kline

BASE='wss://fstream.binance.com'
TF={'1m':60000,'5m':300000,'15m':900000,'1h':3600000,'4h':14400000}
LIMIT={'1m':181,'5m':310,'15m':230,'1h':230,'4h':230}
MAX_FINAL_LEAD_MS=2000
def ms():return int(time.time()*1000)
def close_at(now,step):return now//step*step-1
def finite(x):return math.isfinite(x)
def chunks(values,n):
    return [values[i:i+n] for i in range(0,len(values),n)]
def stream_groups(symbols):
    syms=sorted(s.lower() for s in symbols)
    return [('market','candles',g,[s+'@kline_1m' for s in g]) for g in chunks(syms,60)]+[
      ('market','candles',g,[s+'@kline_5m' for s in g]) for g in chunks(syms,120)]+[
      ('market','candles',g,[s+'@kline_'+tf for s in g for tf in ('15m','1h','4h')]) for g in chunks(syms,60)]+[
      ('market','trades',g,[s+'@aggTrade' for s in g]) for g in chunks(syms,50)]+[
      ('public','depth',g,[s+'@depth5@500ms' for s in g]) for g in chunks(syms,60)]+[
      ('market','liquidations',syms,['!forceOrder@arr']),('market','tickers',syms,['!ticker@arr'])]

def stream_lane(group):
    _,kind,_,streams=group
    if kind=='tickers':return 'ticker'
    if kind=='candles':
        if streams[0].endswith('@kline_1m'):return 'minute'
        if streams[0].endswith('@kline_5m'):return 'five'
        return 'higher'
    return 'other'

class StreamEngine:
    def __init__(self):
        self.lock=threading.RLock()
        self.stop=threading.Event()
        self.symbols=set()
        self.bars={}
        self.quotes={}
        self.best_book={}  # independent current bid/ask snapshot, not a last-trade quote
        self.r12_book={}  # last sampled top-of-book quantities for OFI proxy
        self.r12_vpin={}
        self.r12_vpin_attempt={}
        self.r12_hawkes={}  # fixed-kernel aggregated trade-arrival intensity, not fitted branching
        self.buckets={}
        self.last_trade={}
        self.last_depth={}
        self.last_liq={}
        self.candle_received={}
        self.exchange_closes={}
        self.candle_origins={}  # (source, available locally, original source receipt)
        self.held_finals={}  # one validated early final per active (symbol, native timeframe)
        self.final_counts={tf:Counter() for tf in TF}
        self.listing_times={}
        self.last_prune=0
        self.connected={}
        self.conn={}
        self.errors=[]
        self.rest_hits=0
        self.cache_hits=0
        self.late=0
        self.messages=0
        self.last_message_at=None
        self.gaps=0
        self.ticker_samples={}
        self.large_trade_tape=LargeTradeTape()
        self.shard_health={}
        self.disconnect_counts=Counter()
        self.final_lags=deque(maxlen=1000)
        self.shard_reconnect_at={}
        self.recovery_needed=set()
    def set_symbols(self,symbols):
        with self.lock:
            self.symbols=set(symbols)
            self.recovery_needed.intersection_update(self.symbols)
            for s in list(self.ticker_samples):
                if s not in self.symbols:del self.ticker_samples[s]
            for mapping in (self.bars,self.exchange_closes,self.buckets,self.connected,self.candle_received,self.candle_origins,self.held_finals):
                for k in list(mapping):
                    if k[0] not in self.symbols: del mapping[k]
            self.listing_times={s:t for s,t in self.listing_times.items() if s in self.symbols}
            for mapping in (self.quotes,self.best_book,self.last_trade,self.last_depth,self.last_liq,self.r12_book,self.r12_hawkes,self.r12_vpin,self.r12_vpin_attempt):
                for k in list(mapping):
                    if k not in self.symbols: del mapping[k]
    def set_alert_market(self,metadata):
        with self.lock:self.large_trade_tape.set_market(metadata)
    def large_trade_status(self,now=None,minutes=60):
        with self.lock:return self.large_trade_tape.snapshot(ms() if now is None else now,minutes)
    def set_listing_times(self,times):
        with self.lock:
            self.listing_times={s:t for s,t in times.items() if s in self.symbols and isinstance(t,int) and t>0}
    def seed(self,symbol,tf,rows,now,source='unknown',source_receipts=None):
        with self.lock:
            if symbol not in self.symbols:return 0
            key=(symbol,tf)
            d=self.bars.setdefault(key,{})
            origins=self.candle_origins.setdefault(key,{})
            added=0
            for r in rows:
                if tf=='5m' and not valid_kline(r):continue
                t=int(r[6])
                if t<now and t not in d:
                    receipt=(source_receipts or {}).get(t,now)
                    if not t<receipt<=now:continue
                    d[t]=r;added+=1
                    origins[t]=(source,now,receipt)
            self.trim(d,LIMIT[tf]+5)
            for t in list(origins):
                if t not in d:del origins[t]
            return added
    @staticmethod
    def trim(d,n):
        if len(d)>n:
            for k in sorted(d)[:-n]:del d[k]
    def candles(self,symbol,tf,limit,now,require=True,observed_at=None):
        with self.lock:
            d=self.bars.get((symbol,tf),{})
            step=TF[tf]; end=close_at(now,step)
            origins=self.candle_origins.get((symbol,tf),{})
            rows=[d[t] for t in range(end-(limit-1)*step,end+1,step) if t in d
                  and (observed_at is None or (t in origins and origins[t][1]<=observed_at))]
            if require and (len(rows)!=limit or int(rows[-1][6])!=end):return None
            return rows or None
    def window_status(self,symbol,tf,limit,now,observed_at,include_missing=False):
        """Classify the exact native window at a fixed decision time."""
        with self.lock:
            step=TF[tf];end=close_at(now,step);start=end-(limit-1)*step
            d=self.bars.get((symbol,tf),{})
            origins=self.candle_origins.get((symbol,tf),{})
            missing=[];sources={};archive_late=0
            for t in range(start,end+1,step):
                origin=origins.get(t,('unknown',0,0))
                if t not in d or t not in origins or origin[1]>observed_at:
                    missing.append(t);continue
                if tf=='5m':
                    sources[origin[0]]=sources.get(origin[0],0)+1
                    archive_late+=int(origin[0]=='archive' and origin[2]-t>GRACE_MS)
            listing=self.listing_times.get(symbol)
            if not missing:reason='READY'
            elif listing and start-step+1 < (listing//step)*step:reason='LISTING_TOO_YOUNG'
            elif len(missing)==limit:reason='NO_BARS'
            elif missing==list(range(end-(len(missing)-1)*step,end+1,step)):reason='TAIL_GAP'
            else:reason='HISTORY_GAP'
            result={'reason':reason,'end':end,'missingCount':len(missing),
                    'oldestMissing':missing[0] if missing else None,
                    'latestMissing':missing[-1] if missing else None}
            if tf=='5m':
                receipt=self.candle_received.get((symbol,tf),{}).get(end)
                if receipt is not None and receipt>observed_at:receipt=None
                lag=receipt-end if receipt is not None else None
                origin=origins.get(end)
                held=origin and origin[0]=='ws_held' and origin[1]<=observed_at
                final=('HELD' if held else 'MISSING') if lag is None else ('TIMELY' if 0<=lag<=GRACE_MS else 'LATE')
                if held:
                    result.update(heldReceiptMs=origin[2],heldAvailableMs=origin[1])
                result.update(sources=sources,archiveLate=archive_late,wsFinal=final,
                              wsLagMs=lag,listingMs=listing)
            if include_missing:result['missing']=missing
            return result
    def missing_span(self,symbol,tf,limit,now):
        """Return close-time bounds of missing bars, not invented observations."""
        with self.lock:
            step=TF[tf];end=close_at(now,step);d=self.bars.get((symbol,tf),{})
            missing=[t for t in range(end-(limit-1)*step,end+1,step) if t not in d]
            if not missing:return None
            return missing[0],missing[-1],(missing[-1]-missing[0])//step+1
    def recovery_priorities(self):
        with self.lock:return set(self.recovery_needed)
    def clear_recovery_if_ready(self,symbol,now):
        if self.ready(symbol,now):
            with self.lock:self.recovery_needed.discard(symbol)
    def ready(self,symbol,now):
        # R08 uses at least 220 bars and latest closed candle; full lookback matches REST.
        return all(self.candles(symbol,tf,n-1,now) is not None for tf,n in LIMIT.items())
    def prices(self,symbols,now):
        with self.lock:
            return {s:p for s,(p,t) in self.quotes.items() if (symbols is None or s in symbols) and 0<=now-t<=10000}
    def bucket(self,s,t):
        key=(s,t//60000*60000)
        return self.buckets.setdefault(key,{'buy':0.,'sell':0.,'count':0,'maxBuy':0.,'maxSell':0.,
            'tradeGap':False,'depthCount':0,'depthSum':0.,'imbSum':0.,'depthLast':None,'spreadLast':None,
            'depthTs':None,'liqBuy':0.,'liqSell':0.,'liqCount':0})
    def ingest(self,msg,received=None):
        received=ms() if received is None else received
        data=msg.get('data',msg) if isinstance(msg,dict) else msg
        # Open updates never contribute to a closed-candle decision. Avoid
        # acquiring the shared book/trade lock for each one.
        if isinstance(data,dict) and data.get('e')=='kline' and isinstance(data.get('k'),dict) and data['k'].get('x') is False:
            return
        events=data if isinstance(data,list) else [data]
        with self.lock:
            for e in events:
                if not isinstance(e,dict):continue
                try:self._ingest(e,received)
                except (ValueError,KeyError,TypeError,IndexError,OverflowError,ZeroDivisionError):
                    self.errors=(self.errors+['invalid stream event'])[-20:]
    def _hold_final(self,s,tf,raw,received,event_time):
        # The exchange must already consider this candle closed. Do not
        # weaken the independent 1m receipt gate used by the research engines.
        t=raw[6]
        if type(event_time) is not int or not t<event_time<=received+MAX_FINAL_LEAD_MS:
            return
        key=(s,tf)
        counts=self.final_counts[tf]
        previous=self.held_finals.get(key)
        if previous is not None and previous[0]==t:
            if previous[3]!=raw:
                # Keep a tombstone until release. A third packet cannot break a tie.
                self.held_finals[key]=(t,received,event_time,None)
                counts['heldConflict']+=1
            else:
                counts['heldDuplicate']+=1
            return
        self.held_finals[key]=(t,received,event_time,raw)
        counts['held']+=1

    def release_finals(self):
        """Publish only after both clocks have crossed the close. No invented receipt."""
        with self.lock:
            for key,(t,received,event_time,raw) in list(self.held_finals.items()):
                now=ms()
                if now<event_time:continue
                del self.held_finals[key]
                s,tf=key
                if raw is None or s not in self.symbols:continue
                counts=self.final_counts[tf]
                if now-t>GRACE_MS:
                    counts['heldExpired']+=1
                elif t in self.bars.get(key,{}):
                    counts['heldSuperseded']+=1
                else:
                    self._store_final(key,raw,'ws_held',now,received,event_time)
                    counts['heldReleased']+=1

    def _store_final(self,key,raw,source,available,received,event_time=None):
        t=raw[6]
        d=self.bars.setdefault(key,{})
        origins=self.candle_origins.setdefault(key,{})
        if t not in d or available<origins.get(t,('unknown',available,received))[1]:
            d[t]=raw
            origins[t]=(source,available,received)
            events=self.exchange_closes.setdefault(key,{})
            events[t]=event_time if type(event_time) is int else None
            self.trim(events,5)
        self.trim(d,LIMIT[key[1]]+5)
        for stamp in list(origins):
            if stamp not in d:del origins[stamp]

    def candle_source(self,s,tf,cutoff):
        with self.lock:
            source=self.candle_origins.get((s,tf),{}).get(cutoff,('unknown',))[0]
            return {'ws':'websocket','ws_held':'websocket_held'}.get(source,source)

    def _ingest(self,e,received):
        kind=e.get('e');s=e.get('s')
        if kind=='forceOrder':s=e['o']['s']
        if s not in self.symbols:return
        self.messages+=1
        self.last_message_at=received
        if kind=='kline':
            k=e['k'];tf=k['i']
            if tf not in TF:return
            if k['x'] is True:
                t=int(k['T'])
                counts=self.final_counts[tf]
                if t>=received:
                    counts['beforeLocalClose']+=1
                if t%TF[tf]!=TF[tf]-1 or k.get('s',s)!=s:
                    counts['invalid']+=1
                    return
                raw=[k['t'],k['o'],k['h'],k['l'],k['c'],k['v'],t,k['q'],k['n'],k['V'],k['Q'],'0']
                if not valid_kline(raw,TF[tf]) or not all(finite(float(raw[i])) for i in (7,9,10)):
                    counts['invalid']+=1
                    return
                if t>=received:
                    self._hold_final(s,tf,raw,received,e.get('E'))
                    return
                self._store_final((s,tf),raw,'ws',received,received,e.get('E'))
                receipts=self.candle_received.setdefault((s,tf),{})
                counts['duplicate' if t in receipts else 'timely' if received-t<=GRACE_MS else 'late']+=1
                if tf=='1m' and t not in receipts and isinstance(e.get('E'),int):
                    self.final_lags.append((e['E']-t,received-e['E']))
                receipts.setdefault(t,received);self.trim(receipts,LIMIT[tf]+5)
            return
        if kind=='24hrTicker':
            p=float(e['c']); t=int(e['E'])
            self.large_trade_tape.ticker(s,e.get('q'),t,received)
            if p>0 and finite(p) and 0<=received-t<=10000 and t>=self.quotes.get(s,(0,0))[1]:
                self.quotes[s]=(p,t)
            if p>0 and finite(p) and 0<=received-t<=10000:
                history=self.ticker_samples.setdefault(s,deque(maxlen=75))
                if not history or t>history[-1][0]:
                    if history and t//5000==history[-1][0]//5000:history[-1]=(t,p)
                    else:history.append((t,p))
            return
        t=int(e.get('T',e.get('E',received)))
        if kind=='forceOrder':t=int(e['o']['T'])
        if t>received+2000 or received-t>15000:
            self.late+=1;return
        if kind=='aggTrade':
            aid=int(e['a']); old=self.last_trade.get(s)
            if old is not None and aid<=old:return
            q=float(e['p'])*float(e['q'])
            if q<=0 or not finite(q):return
            b=self.bucket(s,t)
            if old is not None and aid!=old+1:
                b['tradeGap']=True;self.gaps+=1
                self.r12_vpin.pop(s,None);self.r12_hawkes.pop(s,None)
            self.last_trade[s]=aid
            side='sell' if e['m'] else 'buy';big='maxSell' if e['m'] else 'maxBuy'
            b[side]+=q;b['count']+=1;b[big]=max(b[big],q)
            self.large_trade_tape.trade(s,aid,t,received,float(e['p']),q,side.upper())
            # Freeze bucket size using only candles already closed at event time.
            epoch=t//86400000
            state=self.r12_vpin.get(s)
            if state is not None and t<state[1]:
                self.r12_vpin.pop(s,None);b['tradeGap']=True;state=None
            if state is not None and state[0].epoch!=epoch:
                self.r12_vpin.pop(s,None);state=None
            if state is None and self.r12_vpin_attempt.get(s)!=t//60000:
                self.r12_vpin_attempt[s]=t//60000
                size=r12_micro.bucket_size(self.candles(s,'1m',20,t) or [])
                state=(r12_micro.VolumeBuckets(size,epoch),t) if size else None
            if state is not None:
                state[0].add(float(e['q']),not e['m'])
                self.r12_vpin[s]=(state[0],t)
                if b.get('vpinCompleted')!=state[0].completed or b.get('vpinEpoch')!=epoch:
                    b.update(state[0].snapshot())
            prior=self.r12_hawkes.get(s)
            if prior is None or t>=prior[0]:
                # beta=1/sec, alpha=.5/sec; descriptive fixed kernel, not estimated Hawkes parameters.
                intensity=.5+(prior[1]*math.exp(-(t-prior[0])/1000) if prior else 0.)
                self.r12_hawkes[s]=(t,intensity)
                b['hawkesLast']=intensity;b['hawkesTs']=t
            p=float(e['p'])
            if t>=self.quotes.get(s,(0,0))[1]:self.quotes[s]=(p,t)
        elif kind=='depthUpdate':
            u=int(e['u']);old=self.last_depth.get(s)
            if old is not None and u<=old:return
            bids=[(float(p),float(q)) for p,q in e['b'] if float(q)>0]
            asks=[(float(p),float(q)) for p,q in e['a'] if float(q)>0]
            if not bids or not asks:return
            bid=max(p for p,q in bids);ask=min(p for p,q in asks)
            if bid<=0 or ask<bid:return
            bq=sum(p*q for p,q in bids);aq=sum(p*q for p,q in asks);total=bq+aq
            if total<=0 or not finite(total):return
            self.last_depth[s]=u
            old_book=self.best_book.get(s)
            if old_book is None or t>=old_book[2]:self.best_book[s]=(bid,ask,t,received)
            b=self.bucket(s,t);b['depthCount']+=1;b['depthSum']+=total;b['imbSum']+=(bq-aq)/total
            bs=sorted(bids,reverse=True)[:5];az=sorted(asks)[:5]
            if len(bs)==5 and len(az)==5:
                self.large_trade_tape.depth(s,t,received,bs,az)
                wb=sum(q/(i+1) for i,(_,q) in enumerate(bs));wa=sum(q/(i+1) for i,(_,q) in enumerate(az))
                if wb+wa>0:
                    b['weightedObiSum']=b.get('weightedObiSum',0.)+(wb-wa)/(wb+wa);b['weightedObiCount']=b.get('weightedObiCount',0)+1
                b['bidSideSum']=b.get('bidSideSum',0.)+sum(q for _,q in bs);b['askSideSum']=b.get('askSideSum',0.)+sum(q for _,q in az);b['sideCount']=b.get('sideCount',0)+1
                book=r12_micro.book_features(bs,az)
                if book:
                    for k,v in book.items():b[k+'Sum']=b.get(k+'Sum',0.)+v
                    b['quoteSideCount']=b.get('quoteSideCount',0)+1
                prev=self.r12_book.get(s)
                if prev and t>=prev[4] and t-prev[4]<=2000:
                    bp,bsize,ap,asize,_=prev
                    # Sampled BBO changes, not a complete exchange order-event tape.
                    ef=(bs[0][1] if bid>=bp else 0)-(bsize if bid<=bp else 0)-(az[0][1] if ask<=ap else 0)+(asize if ask>=ap else 0)
                    b['eventOfiProxy']=b.get('eventOfiProxy',0.)+ef
                    b['ofiQuoteSum']=b.get('ofiQuoteSum',0.)+ef*(bid+ask)/2
                    b['ofiScaleSum']=b.get('ofiScaleSum',0.)+(bs[0][1]+az[0][1])*(bid+ask)/2
                    b['ofiPairs']=b.get('ofiPairs',0)+1
                if prev is None or t>=prev[4]:self.r12_book[s]=(bid,bs[0][1],ask,az[0][1],t)
            if b['depthTs'] is None or t>=b['depthTs']:
                b['depthLast']=total;b['spreadLast']=100*(ask-bid)/((ask+bid)/2);b['depthTs']=t
        elif kind=='forceOrder':
            o=e['o'];key=(t,o['S'],o['ap'],o['z'])
            if self.last_liq.get(s)==key:return
            self.last_liq[s]=key
            q=float(o['ap'])*float(o['z'])
            if q<=0 or not finite(q):return
            b=self.bucket(s,t);b['liqBuy' if o['S']=='BUY' else 'liqSell']+=q;b['liqCount']+=1
    def connection(self,kind,group,online,now):
        with self.lock:
            for s in group:
                s=s.upper()
                if online:self.connected[(s,kind)]=now
                else:self.connected.pop((s,kind),None)
                if kind=='trades':
                    self.large_trade_tape.interrupt(s)
                    self.last_trade.pop(s,None);self.r12_hawkes.pop(s,None);self.r12_vpin.pop(s,None);self.r12_vpin_attempt.pop(s,None)
                if kind=='depth':
                    self.large_trade_tape.depth_interrupt(s)
                    self.last_depth.pop(s,None)
                    self.best_book.pop(s,None);self.r12_book.pop(s,None)
    def minute(self,s,cutoff,now):
        start=cutoff-59999
        with self.lock:
            b=dict(self.buckets.get((s,start),{}))
            past=[dict(self.buckets.get((s,start-i*60000),{})) for i in range(1,21)]
            connected={kind:self.connected.get((s,kind),now+1) for kind in ('trades','depth','liquidations')}
            coverage={kind:t<=start for kind,t in connected.items()}
            if start>self.last_prune:
                for k in list(self.buckets):
                    if k[1]<start-22*60000:del self.buckets[k]
                self.last_prune=start
        trade=coverage['trades'] and not b.get('tradeGap') and b.get('count',0)>0
        depth=coverage['depth'] and b.get('depthCount',0)>=3 and b.get('depthTs',0)>=cutoff-5000
        liq=coverage['liquidations']
        trade_past=[x for i,x in enumerate(past,1) if connected['trades']<=start-i*60000 and x.get('count',0)>0 and not x.get('tradeGap')]
        depth_past=[x for i,x in enumerate(past,1) if connected['depth']<=start-i*60000 and x.get('depthCount',0)>=3]
        sizes=[(x['buy']+x['sell'])/x['count'] for x in trade_past]
        volumes=[x['buy']+x['sell'] for x in trade_past]
        depths=[x['depthSum']/x['depthCount'] for x in depth_past]
        # Compare to prior complete windows only after 10 observed minutes.
        if not coverage['trades'] or self.connected_since(s,'trades')>start-10*60000:sizes=[];volumes=[]
        if not coverage['depth'] or self.connected_since(s,'depth')>start-10*60000:depths=[]
        total=b.get('buy',0)+b.get('sell',0)
        sides=[x for x in depth_past if x.get('sideCount',0)>0]
        def ltr(k):
            if not depth or len(sides)!=20 or not b.get('sideCount'):return None
            base=median(x[k]/x['sideCount'] for x in sides)
            return (b[k]/b['sideCount'])/base if base>0 else None
        full3=trade and liq and connected['trades']<=start-120000 and connected['liquidations']<=start-120000 and all(x.get('count',0)>0 and not x.get('tradeGap') for x in past[:2])
        base_rate=median(x['count']/60 for x in trade_past) if len(trade_past)>=10 else None
        kernel=b.get('hawkesLast',0.)*math.exp(-(cutoff-b.get('hawkesTs',cutoff))/1000) if trade and b.get('hawkesTs') else None
        intensity=base_rate+kernel if base_rate is not None and kernel is not None else None
        stationary_intensity=base_rate*(1-r12_micro.HAWKES_ALPHA/r12_micro.HAWKES_BETA)+kernel if intensity is not None else None
        def side_ratio(k):
            if not depth or b.get('quoteSideCount',0)<3:return None
            valid=[x for x in depth_past if x.get('quoteSideCount',0)>=3]
            if len(valid)!=20:return None
            base=median(x[k]/x['quoteSideCount'] for x in valid)
            return b[k]/b['quoteSideCount']/base if base>0 else None
        # Source-specific observations, no inference of deposits or positions.
        cash={}
        for n in (1,5,15):
            seq=[b]+past[:n-1]
            if trade and connected['trades']<=start-(n-1)*60000 and all(x.get('count',0)>0 and not x.get('tradeGap') for x in seq):
                cash[str(n)]=r12_micro.cash_flow(sum(x['buy'] for x in seq),sum(x['sell'] for x in seq))
        nside=b.get('quoteSideCount',0)
        return {'microVersion':'r12-micro-v2','moneyFlow':cash,
          'vpin':b.get('vpin') if trade else None,'vpinBucketBase':b.get('vpinBucketBase') if trade else None,
          'vpinCompleted':b.get('vpinCompleted') if trade else None,'vpinEpoch':b.get('vpinEpoch') if trade else None,
          'vpinMethod':b.get('vpinMethod') if trade else None,
          'weightedObiQuote':b.get('weightedObiQuoteSum',0.)/nside if depth and nside>=3 else None,
          'bidDepthQuote5':b.get('bidQuoteSum',0.)/nside if depth and nside>=3 else None,
          'askDepthQuote5':b.get('askQuoteSum',0.)/nside if depth and nside>=3 else None,
          'bidLtrQuote':side_ratio('bidQuoteSum'),'askLtrQuote':side_ratio('askQuoteSum'),
          'ofiSamplePairs':b.get('ofiPairs',0) if depth else None,
          'ofiQuote':b.get('ofiQuoteSum') if depth else None,
          'ofiNormalized':b['ofiQuoteSum']/b['ofiScaleSum'] if depth and b.get('ofiScaleSum',0)>0 else None,
          'liquidationSource':'BINANCE_FORCE_ORDER_SAMPLED',
          'weightedObi':b.get('weightedObiSum',0.)/b['weightedObiCount'] if depth and b.get('weightedObiCount') else None,
          'askLtr':ltr('askSideSum'),'bidLtr':ltr('bidSideSum'),'eventOfiProxy':b.get('eventOfiProxy') if depth else None,
          'hawkesIntensity':intensity,'hawkesRatio':intensity/base_rate if intensity is not None and base_rate else None,
          'hawkesIntensityFixed':stationary_intensity,'hawkesRatioFixed':stationary_intensity/base_rate if stationary_intensity is not None and base_rate else None,
          'hawkesAlpha':r12_micro.HAWKES_ALPHA,'hawkesBeta':r12_micro.HAWKES_BETA,
          'tradeQuote3m':sum(x.get('buy',0)+x.get('sell',0) for x in [b]+past[:2]) if full3 else None,
          'liqBuy3m':sum(x.get('liqBuy',0) for x in [b]+past[:2]) if full3 else None,'liqSell3m':sum(x.get('liqSell',0) for x in [b]+past[:2]) if full3 else None,
          'coverage':{'trades':bool(trade),'depth':bool(depth),'liquidations':bool(liq)},
          'tradeQuote':total if trade else None,'tradeCount':b.get('count') if trade else None,
          'cvdQuote':b.get('buy',0)-b.get('sell',0) if trade else None,
          'flow':(b['buy']-b['sell'])/total if trade and total else None,
          'bigBuy':b.get('maxBuy') if trade else None,'bigSell':b.get('maxSell') if trade else None,
          'bigThreshold':max(10000.,10*median(sizes)) if len(sizes)>=10 else None,
          'volumeRatio':total/median(volumes) if trade and len(volumes)>=10 and median(volumes)>0 else None,
          'imbalance':b['imbSum']/b['depthCount'] if depth else None,
          'depthQuote':b['depthLast'] if depth else None,'spreadPct':b['spreadLast'] if depth else None,
          'depthRatio':b['depthLast']/median(depths) if depth and len(depths)>=10 and median(depths)>0 else None,
          'liqBuy':b.get('liqBuy',0.) if liq else None,'liqSell':b.get('liqSell',0.) if liq else None,
          'liqCount':b.get('liqCount',0) if liq else None}
    def receipt(self,s,tf,cutoff):
        with self.lock:return self.candle_received.get((s,tf),{}).get(cutoff)
    def connected_since(self,s,kind):
        with self.lock:return self.connected.get((s,kind),ms()+1)
    def major_status(self,symbols,now=None):
        """Small independent watchlist from existing cache; no requests or entry rules."""
        now=ms() if now is None else now
        rows=[]
        for s in symbols:
            with self.lock:
                listed=s in self.symbols
                q=self.quotes.get(s)
            fresh=bool(listed and q and 0<=now-q[1]<=10000)
            returns={};cutoffs={}
            if listed:
                for tf in ('1m','5m','15m','1h','4h'):
                    # Latest complete pair of closed bars only; 15s close grace.
                    bars=self.candles(s,tf,2,now-15000)
                    if bars:
                        try:
                            p0,p1=float(bars[0][4]),float(bars[1][4])
                            if p0>0 and finite(p0) and finite(p1):
                                returns[tf]=100*(p1/p0-1);cutoffs[tf]=int(bars[-1][6])
                        except (ValueError,TypeError,IndexError,ZeroDivisionError):pass
            rows.append({'symbol':s,'listed':listed,'price':q[0] if fresh else None,
                         'quoteAt':q[1] if fresh else None,'returns':returns,'cutoffs':cutoffs})
        return {'enabled':True,'at':now,'rows':rows,'source':'WS_CACHE'}

    def movement_status(self,now=None):
        """Observed ticker movement, not a candle receipt, signal or predicted entry."""
        now=ms() if now is None else now
        with self.lock:
            universe=len(self.symbols)
            histories={s:tuple(h) for s,h in self.ticker_samples.items() if s in self.symbols}
        moves=[];fresh=0;covered1=0;covered5=0
        for s,h in histories.items():
            if not h or not 0<=now-h[-1][0]<=10000:continue
            fresh+=1;t,p=h[-1];ret={}
            for minutes in (1,5):
                target=t-minutes*60000
                anchor=next(((ts,px) for ts,px in reversed(h) if ts<=target),None)
                if anchor and target-anchor[0]<=10000:
                    ret[minutes]=100*(p/anchor[1]-1)
            covered1+=1 in ret;covered5+=5 in ret
            if abs(ret.get(1,0))>=1 or abs(ret.get(5,0))>=2:
                moves.append({'symbol':s,'price':p,'at':t,'pct1m':ret.get(1),'pct5m':ret.get(5)})
        moves.sort(key=lambda r:-max(abs(r['pct1m'] or 0),abs(r['pct5m'] or 0)))
        return {'enabled':True,'source':'WS_TICKER_OBSERVATION','at':now,'universe':universe,
                'fresh':fresh,'covered1m':covered1,'covered5m':covered5,'moves':moves}
    def minute_shard_check(self,label,group,cut,now):
        """Detect a large missing-close shard; never manufacture WS receipts."""
        with self.lock:
            if now-cut<15000:return False
            old=self.shard_health.get(label,{})
            if cut<=old.get('cutoff',-1):return False
            symbols=[s.upper() for s in group if s.upper() in self.symbols]
            if not symbols:return False
            receipts={s:self.candle_received.get((s,'1m'),{}).get(cut) for s in symbols}
            missing=[s for s,r in receipts.items() if r is None]
            late=[s for s,r in receipts.items() if r is not None and not 0<=r-cut<=15000]
            # Held finals cannot enter R12 as timely WS receipts, but they are
            # evidence of a working connection. Avoid disconnecting a healthy shard.
            held=sum(self.candle_source(s,'1m',cut)=='websocket_held' for s in missing)
            self.recovery_needed.update(s for s in missing if cut not in self.bars.get((s,'1m'),{}))
            severe=(len(missing)-held)*5>=len(symbols)*4
            streak=(old.get('severeStreak',0)+1 if old.get('cutoff')==cut-60000 else 1) if severe else 0
            reconnect=streak>=2 and now-self.shard_reconnect_at.get(label,-300000)>=300000
            self.shard_health[label]={'cutoff':cut,'symbols':len(symbols),'missing':missing,'late':late,
                'held':held,'reconnects':old.get('reconnects',0)+int(reconnect),'severeStreak':streak}
            if reconnect:self.shard_reconnect_at[label]=now
            return reconnect
    def coverage_status(self,now=None):
        now=ms() if now is None else now
        cut=close_at(now-14999,60000)
        with self.lock:
            missing=[];late=[];fresh=0;held=0
            for s in sorted(self.symbols):
                r=self.candle_received.get((s,'1m'),{}).get(cut)
                if r is None:
                    missing.append(s)
                    held+=self.candle_source(s,'1m',cut)=='websocket_held'
                elif not 0<=r-cut<=15000:late.append(s)
                else:fresh+=1
            return {'cutoff':cut,'universe':len(self.symbols),'fresh':fresh,'missing':missing,'late':late,'heldWithinMissing':held,
                    'shards':{k:dict(v) for k,v in self.shard_health.items()}}
    def status(self):
        with self.lock:
            return {'enabled':True,'symbols':len(self.symbols),'cachedSymbols':len({k[0] for k in self.bars}),
              'connections':dict(self.conn),'onlineConnections':sum(v=='connected' for v in self.conn.values()),'messages':self.messages,'lastMessageAt':self.last_message_at,'lateEvents':self.late,'tradeIdGaps':self.gaps,
              'disconnects':dict(self.disconnect_counts),'finalCounts':{tf:dict(c) for tf,c in self.final_counts.items()},
              'lag1m':{'n':len(self.final_lags),'eventMinusCloseMedianMs':median(a for a,b in self.final_lags) if self.final_lags else None,
                       'receiptMinusEventMedianMs':median(b for a,b in self.final_lags) if self.final_lags else None},
              'minuteCloseCoverage':self.coverage_status(),'recoveryQueued':len(self.recovery_needed),'restKlineRequests':self.rest_hits,'wsCacheHits':self.cache_hits,'recentErrors':list(self.errors)}
    async def session(self,route,kind,group,streams,delay):
        from websockets.asyncio.client import connect
        await asyncio.sleep(delay)
        label=kind+':'+group[0]+(':'+streams[0].split('@')[-1] if kind=='candles' else '')
        url=BASE+'/'+route+'/stream?streams='+'/'.join(streams)
        is_minute=stream_lane((route,kind,group,streams))=='minute'
        connection_kind=('candles_1m' if is_minute else
                         'candles_5m' if stream_lane((route,kind,group,streams))=='five' else kind)
        backoff=2
        while not self.stop.is_set():
            try:
                async with connect(url,open_timeout=20,ping_interval=45,ping_timeout=60,max_queue=128,max_size=4*1024*1024) as ws:
                    connected_at=ms()
                    self.connection(connection_kind,group,True,connected_at)
                    with self.lock:self.conn[label]='connected'
                    started=time.monotonic();last_message=started;frames=0;checked=-1
                    rotate_after=23*3600-random.uniform(0,300)
                    while not self.stop.is_set() and time.monotonic()-started<rotate_after:
                        if is_minute:
                            now=ms();cut=close_at(now-14999,60000)
                            if cut>checked and connected_at<=cut-59999:
                                checked=cut
                                if self.minute_shard_check(label,group,cut,now):
                                    raise RuntimeError('missing 1m closes; reconnect shard')
                        try:message=await asyncio.wait_for(ws.recv(),timeout=5 if is_minute else 90)
                        except asyncio.TimeoutError:
                            if time.monotonic()-last_message>=90:raise
                            continue
                        received=ms();last_message=time.monotonic()
                        self.ingest(json.loads(message),received)
                        backoff=2;frames+=1
                        if frames%32==0:await asyncio.sleep(0)
            except asyncio.CancelledError:raise
            except Exception as exc:
                with self.lock:
                    reason='missing_finals' if str(exc).startswith('missing 1m closes') else ('ping_timeout' if 'ping timeout' in str(exc) else type(exc).__name__)
                    self.disconnect_counts[connection_kind+':'+reason]+=1
                    self.errors=(self.errors+[label+': '+reason+' '+str(exc)[:120]])[-20:]
            finally:
                self.connection(connection_kind,group,False,ms())
                with self.lock:
                    self.conn[label]='disconnected'
                    if kind=='candles' and not self.stop.is_set():self.recovery_needed.update(s.upper() for s in group if s.upper() in self.symbols)
            await asyncio.sleep(backoff+random.uniform(0,backoff*.25));backoff=min(120,backoff*2)
    async def run(self,lane=None):
        tasks={};current=None
        try:
            while not self.stop.is_set():
                if lane in (None,'minute','five','higher'):self.release_finals()
                with self.lock:desired=set(self.symbols)
                if desired!=current or any(task.done() for task in tasks.values()):
                    current=desired
                    groups=[(r,k,tuple(g),tuple(st)) for r,k,g,st in stream_groups(current)
                            if lane is None or stream_lane((r,k,g,st))==lane] if current else []
                    wanted=set(groups)
                    removed=[g for g,t in tasks.items() if g not in wanted or t.done()]
                    old=[tasks.pop(g) for g in removed]
                    for t in old:t.cancel()
                    if old:await asyncio.gather(*old,return_exceptions=True)
                    with self.lock:
                        for _,kind,g,streams in removed:
                            label=kind+':'+g[0]+(':'+streams[0].split('@')[-1] if kind=='candles' else '')
                            self.conn.pop(label,None);self.shard_health.pop(label,None);self.shard_reconnect_at.pop(label,None)
                    for i,g in enumerate(groups):
                        if g not in tasks:tasks[g]=asyncio.create_task(self.session(*g,i*.4))
                await asyncio.sleep(3)
        finally:
            for t in tasks.values():t.cancel()
            await asyncio.gather(*tasks.values(),return_exceptions=True)
    def run_forever(self,lane=None):
        try:asyncio.run(self.run(lane))
        except Exception as exc:
            with self.lock:self.errors=(self.errors+[str(exc)[:200]])[-20:]
