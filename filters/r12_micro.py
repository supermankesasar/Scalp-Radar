"""R12 microstructure extensions: bounded state, public trades, no network or I/O."""
import math
from collections import deque
from statistics import median

VPIN_BUCKETS=50
DEPTH_LEVELS=5
THINNING_CAP=.65
CHASE_ATR_CAP=.4
ADVERSE_ATR_CAP=.25
SPREAD_CAP_PCT=.10
HAWKES_ALPHA=.5
HAWKES_BETA=1.
LIQ_RATIO=.08
OBI_LEVEL=.15 # provisional independent comparator, not a live gate

class VolumeBuckets:
    """Equal BASE-quantity buckets, aggressor side from aggregate trades.
    Fixed size within epoch; reset on transport gap/reconnect. Not BVC VPIN.
    Large prints may fill many buckets; memory and work remain bounded.
    """
    def __init__(self,size,epoch):
        if not math.isfinite(size) or size<=0:raise ValueError('invalid bucket size')
        self.size=size;self.epoch=epoch;self.filled=0.;self.buy=0.;self.completed=0
        self.values=deque(maxlen=VPIN_BUCKETS)
    def _complete(self,value,count=1):
        self.completed+=count
        if count>=VPIN_BUCKETS:self.values.clear()
        self.values.extend([value]*min(count,VPIN_BUCKETS))
    def add(self,qty,is_buy):
        if not math.isfinite(qty) or qty<=0:return
        if self.filled:
            take=min(qty,self.size-self.filled)
            self.filled+=take;self.buy+=take if is_buy else 0.;qty-=take
            if self.filled>=self.size*(1-1e-12):
                self._complete(min(1.,abs(2*self.buy-self.filled)/self.filled))
                self.filled=self.buy=0.
        whole=int(qty/self.size)
        if whole:
            self._complete(1.,whole);qty=max(0.,qty-whole*self.size)
        if qty>0:
            self.filled=qty;self.buy=qty if is_buy else 0.
    def snapshot(self):
        return {'vpin':sum(self.values)/VPIN_BUCKETS if len(self.values)==VPIN_BUCKETS else None,
                'vpinBucketBase':self.size,'vpinCompleted':self.completed,
                'vpinEpoch':self.epoch,'vpinMethod':'EQUAL_BASE_AGGRESSOR_AGGTRADE'}

def bucket_size(closed_rows):
    """One bucket per median minute of 20 contiguous, previously closed base-volume bars."""
    if len(closed_rows)!=20:return None
    try:
        if any(int(b[6])-int(a[6])!=60000 for a,b in zip(closed_rows,closed_rows[1:])):return None
        v=[float(r[5]) for r in closed_rows]
        if any(not math.isfinite(x) or x<0 for x in v):return None
        size=median(v)
        return size if size>0 else None
    except (IndexError,TypeError,ValueError):return None

def book_features(bids,asks):
    """Top-five quote notional by side, rank-weighted OBI, measured sampled spread."""
    b=sorted(bids,reverse=True)[:DEPTH_LEVELS];a=sorted(asks)[:DEPTH_LEVELS]
    if len(b)!=5 or len(a)!=5:return None
    if any(not math.isfinite(p*q) or p<=0 or q<=0 for p,q in b+a) or a[0][0]<b[0][0]:return None
    bn=sum(p*q for p,q in b);an=sum(p*q for p,q in a)
    wb=sum(p*q/(i+1) for i,(p,q) in enumerate(b));wa=sum(p*q/(i+1) for i,(p,q) in enumerate(a))
    return {'bidQuote':bn,'askQuote':an,'weightedObiQuote':(wb-wa)/(wb+wa)}

def chase(reference,atr5,ask,bid,spread,direction):
    """Independent shadow eligibility; signed displacement, separate adverse and spread caps."""
    if direction not in ('UP','DOWN') or any(v is None or not math.isfinite(v) for v in (reference,atr5,ask,bid,spread)):return None
    if reference<=0 or atr5<=0 or not 0<bid<=ask or spread<0:return None
    value=(ask-reference)/atr5 if direction=='UP' else (reference-bid)/atr5
    reason='WIDE_SPREAD' if spread>SPREAD_CAP_PCT else 'CHASE' if value>CHASE_ATR_CAP else 'ADVERSE' if value<-ADVERSE_ATR_CAP else 'ELIGIBLE'
    return {'atrDistance':value,'reason':reason,'eligible':reason=='ELIGIBLE'}

def cash_flow(buy,sell):
    if buy is None or sell is None:return None
    total=buy+sell
    return {'aggressiveBuyQuote':buy,'aggressiveSellQuote':sell,'netAggressiveQuote':buy-sell,
            'turnoverQuote':total,'tfi':(buy-sell)/total if total>0 else None}

def hawkes_fit(events,start,end):
    """Offline bounded exponential Hawkes likelihood grid on COMPLETE arrival timestamps in seconds.
    Conditional on empty prehistory; not used in live collector. No fit on incomplete tape.
    """
    if not 30<=len(events)<=20000 or end<=start or any(not math.isfinite(t) or not start<=t<=end for t in events) or any(b<a for a,b in zip(events,events[1:])):return None
    rate=len(events)/(end-start);best=None
    for beta in (.25,.5,1.,2.,4.):
        for eta in (0.,.1,.25,.5,.75,.9):
            alpha=eta*beta;mu=max(1e-9,rate*(1-eta));kernel=0.;last=start;ll=0.
            for t in events:
                kernel*=math.exp(-beta*(t-last));ll+=math.log(mu+alpha*kernel);kernel+=1.;last=t
            ll-=mu*(end-start)+eta*sum(-math.expm1(-beta*(end-t)) for t in events)
            if best is None or ll>best['logLikelihood']:best={'mu':mu,'alpha':alpha,'beta':beta,'branchingRatio':eta,'logLikelihood':ll}
    return best
