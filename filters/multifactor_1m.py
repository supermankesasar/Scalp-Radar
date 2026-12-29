"""Native 1m R8 Signal Engine candidate; research only, no I/O or promotion.

R08 5m implementation and R8 Research Frozen remain unchanged.
The original score/gates are reused through a private compatibility adapter.
All candidate outputs use their own version and 1m cutoff.
"""
import math
from filters import multifactor as legacy

VERSION = 'r08-multi-1m-v1'
CORE_ID = 'R08_1M_CORE'
FULL_ID = 'R08_1M_FULL'
STEP = 60_000
MAX_AGE_MS = 15_000
from filters.multifactor import mean, ratio, change, z

def extract(rows, rsi, atr):
    if len(rows)<61: return None
    b=rows[-61:]
    if any(y['closeTime']-x['closeTime']!=60000 for x,y in zip(b,b[1:])):return None
    c=b[-1]; p=b[-2]; a=atr(b); prevatr=atr(b[:-12])
    if not a or not c['close']:return None
    q=[x['quoteVolume'] for x in b]
    n=[x.get('tradeCount') for x in b]
    delta=[2*x['takerBuyQuote']-x['quoteVolume'] for x in b]
    flow=lambda seq:ratio(sum(delta[seq]),sum(q[seq]))
    h=max(x['high'] for x in b[-13:-1]);l=min(x['low'] for x in b[-13:-1])
    h6=max(x['high'] for x in b[-7:-1]);l6=min(x['low'] for x in b[-7:-1])
    highs=[];lows=[]
    for i in range(2,len(b)-2):
        w=b[i-2:i+3]
        if all(b[i]['high']>v['high'] for j,v in enumerate(w) if j!=2):highs.append(i)
        if all(b[i]['low']<v['low'] for j,v in enumerate(w) if j!=2):lows.append(i)
    def neckline(ids,k,fn):
        if len(ids)<2:return None
        seq=[v[k] for v in b[ids[-2]+1:ids[-1]]]
        return fn(seq) if seq else None
    def near(ids,k):
        return len(ids)>=2 and ids[-1]-ids[-2]>=4 and abs(b[ids[-1]][k]-b[ids[-2]][k])<=.6*a
    def hs(ids,k,s):
        if len(ids)<3:return False
        x,y,z0=[b[i][k] for i in ids[-3:]]
        return abs(x-z0)<=a and s*(y-max(x,z0) if s==1 else y-min(x,z0))>.7*a
    nt=neckline(highs,'low',min);nb=neckline(lows,'high',max)
    def divergence(ids,k,s):
        if len(ids)<2:return False
        i,j=ids[-2:];ri=rsi([v['close'] for v in b[:i+1]]);rj=rsi([v['close'] for v in b[:j+1]])
        return ri is not None and rj is not None and s*(b[j][k]-b[i][k])>0 and s*(ri-rj)>=3
    def slopes(ids,k):
        return (b[ids[-1]][k]-b[ids[-2]][k])/(ids[-1]-ids[-2]) if len(ids)>=2 else None
    sh,sl=slopes(highs,'high'),slopes(lows,'low')
    compression=sh is not None and sl is not None and sh<0<sl
    width=max(c['high']-c['low'],1e-12)
    rvol=ratio(q[-1],mean(q[-21:-1]))
    validcounts=all(v is not None and v>0 for v in n[-21:])
    sizes=[v/t for v,t in zip(q[-21:],n[-21:])] if validcounts else []
    return {'cutoff':c['closeTime'],'rvol':rvol,'volumeZ':z(q[-1],q[-21:-1]),
      'tradeZ':z(n[-1],n[-21:-1]) if validcounts else None,
      'avgTradeSizeZ':z(sizes[-1],sizes[:-1]) if sizes else None,
      'atrRatio':ratio(a,prevatr),'rangeATR':width/a,'bodyATR':(c['close']-c['open'])/a,
      'flow1':flow(slice(-1,None)),'flow15':flow(slice(-15,None)),'flow60':flow(slice(-60,None)),
      'priorFlow15':flow(slice(-30,-15)),'ret1':change(c['close'],p['close']),
      'ret15':change(c['close'],b[-16]['close']),'ret60':change(c['close'],b[-61]['close']),
      'priorRet15':change(p['close'],b[-17]['close']),
      'priceEfficiency':ratio(abs(c['close']-b[-16]['close']),sum(abs(b[i]['close']-b[i-1]['close']) for i in range(len(b)-15,len(b)))),
      'upperWick':(c['high']-max(c['open'],c['close']))/width,
      'lowerWick':(min(c['open'],c['close'])-c['low'])/width,
      'breakUp':c['close']>h,'breakDown':c['close']<l,
      'breakUp6':c['close']>h6,'breakDown6':c['close']<l6,
      'sweepUp':c['low']<l6 and c['close']>l6,'sweepDown':c['high']>h6 and c['close']<h6,
      'doubleTop':near(highs,'high') and nt is not None and c['close']<nt<=p['close'],
      'doubleBottom':near(lows,'low') and nb is not None and c['close']>nb>=p['close'],
      'headShoulders':hs(highs,'high',1) and nt is not None and c['close']<nt<=p['close'],
      'inverseHS':hs(lows,'low',-1) and nb is not None and c['close']>nb>=p['close'],
      'bearDiv':divergence(highs,'high',1),'bullDiv':divergence(lows,'low',-1),
      'compression':compression,'hhhl':sh is not None and sl is not None and sh>0 and sl>0,
      'lhll':sh is not None and sl is not None and sh<0 and sl<0}

def evaluate_at(rows, *, cutoff, decision_ms, receipts, trend1h, derivatives=None, breadth=None):
    """Evaluate final parsed 1m bars with actual receipt timestamps.

    Caller supplies causal 1h regime and optional derivative/breadth context as of
    this cutoff. No implicit fallback to a preceding 5m close. Research only.
    VWAP score is unavailable if full UTC-day 1m history is not present.
    12/6-bar structure and 20-bar RVOL use 1m bars; flow and returns retain
    elapsed 15/60-minute windows. Original thresholds are unvalidated at 1m.
    """
    from scan_math import ema, rsi, atr, utc_vwap
    def unavailable(reason):
        return {'version': VERSION, 'cutoff': cutoff, 'status': 'WAIT',
                'reason': reason, 'directions': {}}

    if cutoff % STEP != STEP - 1 or not 0 <= decision_ms - cutoff <= MAX_AGE_MS:
        return unavailable('STALE_OR_INVALID_CUTOFF')
    if trend1h not in ('BULLISH', 'BEARISH', 'MIXED'):
        return unavailable('MISSING_TREND_CONTEXT')
    try:
        # Exclude later and not-yet-available observations; no future substitution.
        eligible = [r for r in rows if r['closeTime'] <= cutoff]
        eligible.sort(key=lambda r: r['closeTime'])
        if len({r['closeTime'] for r in eligible}) != len(eligible):
            return unavailable('DUPLICATE_CANDLE')
        if not eligible or eligible[-1]['closeTime'] != cutoff:
            return unavailable('MISSING_FINAL')
        # Use only contiguous, received tail. A gap inside the required 61 bars is fatal.
        tail = []
        for i, row in enumerate(reversed(eligible)):
            ts = row['closeTime']
            receipt = receipts.get(ts)
            if ts != cutoff - i * STEP or receipt is None or not ts <= receipt <= decision_ms:
                break
            o,h,l,c,v,q,t,n = (row[k] for k in ('open','high','low','close','volume','quoteVolume','takerBuyQuote','tradeCount'))
            if not all(math.isfinite(x) for x in (o,h,l,c,v,q,t,n)) or min(o,h,l,c) <= 0 or h < max(o,c,l) or l > min(o,c,h) or min(v,q,t,n) < 0 or t > q:
                return unavailable('INVALID_CANDLE')
            tail.append(row)
        if len(tail) < 61:
            return unavailable('GAP_OR_UNRECEIVED_HISTORY')
        bars = tail[::-1]
        # Deterministic 61-bar seed for candidate EMA, RSI and ATR.
        window = bars[-61:]
        m = extract(window, rsi, atr)
        if m is None:
            return unavailable('INDICATOR_UNAVAILABLE')
        close = [b['close'] for b in window]
        e = ema(close, 21)[-1]
        r = rsi(close)
        a = atr(window)
        if e is None or r is None or not a:
            return unavailable('INDICATOR_UNAVAILABLE')
        # No partial-day VWAP pretending to be the UTC anchor.
        midnight = (cutoff // 86_400_000) * 86_400_000
        vwap = utc_vwap(bars)[0] if bars[0]['closeTime'] <= midnight + STEP - 1 else None
        # Private compatibility field names only: current bar is truly 1m.
        compat = dict(m, flow5=m['flow1'], ret5=m['ret1'])
        context = {'multi': compat, 'trend1h': trend1h,
                   'close5': close[-1], 'ema21_5': e, 'rsi5': r,
                   'atr_pct': 100*a/close[-1], 'vwap': vwap,
                   'minute': {'series': {'9': {'close': close[-4:]}}},
                   'derivatives': derivatives or {}, 'breadth': breadth or {}}
        scores = {}
        for sign, side in ((1, 'UP'), (-1, 'DOWN')):
            result = legacy.evaluate(context, sign)
            tags = []
            for tag in result['tags']:
                tags.append(CORE_ID if tag == 'R08_MULTI_CORE' else FULL_ID if tag == 'R08_MULTI_FULL' else tag.replace('R08_', 'R08_1M_', 1))
            scores[side] = dict(result, tags=tags, version=VERSION,
                                cutoff=cutoff)
        return {'version': VERSION, 'cutoff': cutoff, 'status': 'OK',
                'features': dict(m, ema21_1m=e, rsi14_1m=r,
                                 atr14_1m=a, utcVwap=vwap),
                'directions': scores}
    except (KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError):
        return unavailable('INVALID_OR_INCOMPLETE_INPUT')
