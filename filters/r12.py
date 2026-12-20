"""R12 quantitative shadow features. No orders, I/O, fitting or live score changes.
All windows are trailing closed bars; missing values remain None. Thresholds exploratory.
"""
import math
from statistics import mean,median,pstdev,variance
from filters import r12_micro
VERSION='r12-quant-v3-dataset'
STEP=60000
FORMULAS={
 1:'tfiZ',2:'cvdSlope',3:'vpinTimeProxy',4:'hawkesIntensity',5:'weightedObi',6:'askLtr',
 7:'amihud',8:'csSpreadPct',9:'gkVol',10:'vcs',11:'chop',12:'ker',13:'effortResult',
 14:'clv',15:'oiZ',16:'oiRegime',17:'basisPct',18:'spotPerpCvdZ',19:'liqShortRatio',
 20:'liquidationScenario',21:'vwapZ',22:'avwap',23:'longChaseAtr',24:'btcResidualZ',25:'rotationRatio'}
def div(a,b):
    return a/b if a is not None and b is not None and b>1e-14 else None
def zscore(x,history):
    if x is None or len(history)<10:return None
    return div(x-mean(history),pstdev(history))
def parse(raw,cut):
    try:
        rows=[(int(r[6]),*(float(r[i]) for i in (1,2,3,4,5,7,10,8))) for r in raw if int(r[6])<=cut]
        rows.sort()
        if not rows or any(not all(math.isfinite(v) for v in r[1:]) or min(r[1:5])<=0 or r[2]<max(r[1],r[3],r[4]) or r[3]>min(r[1],r[4]) or r[5]<0 or not 0<=r[7]<=r[6]+1e-6 for r in rows):return []
        return rows
    except (ValueError,TypeError,IndexError,OverflowError):return []
def contiguous(rows,step,cut):
    return bool(rows) and rows[-1][0]==cut and all(b[0]-a[0]==step for a,b in zip(rows,rows[1:]))
def trs(rows):
    return [max(b[2]-b[3],abs(b[2]-a[4]),abs(b[3]-a[4])) for a,b in zip(rows,rows[1:])]
def atr(rows,n=14):
    t=trs(rows)
    if len(t)<n:return None
    a=mean(t[:n])
    for v in t[n:]:a=(a*(n-1)+v)/n
    return a
def chopker(rows,n=14):
    if len(rows)<n+1:return None,None
    x=rows[-n-1:];t=trs(x);rng=max(r[2] for r in x[1:])-min(r[3] for r in x[1:])
    c=div(sum(t),rng)
    k=div(abs(x[-1][4]-x[0][4]),sum(abs(b[4]-a[4]) for a,b in zip(x,x[1:])))
    return (100*math.log10(c)/math.log10(n) if c and c>0 else None),k
def vol(rows,n=20):
    if len(rows)<n+1:return None,None
    p=rows[-n-1:];x=p[1:]
    gk=mean(.5*math.log(r[2]/r[3])**2-(2*math.log(2)-1)*math.log(r[4]/r[1])**2 for r in x)
    op=[math.log(b[1]/a[4]) for a,b in zip(p,p[1:])]
    cl=[math.log(r[4]/r[1]) for r in x]
    rs=mean(math.log(r[2]/r[4])*math.log(r[2]/r[1])+math.log(r[3]/r[4])*math.log(r[3]/r[1]) for r in x)
    k=.34/(1.34+(n+1)/(n-1))
    return math.sqrt(max(0,gk)),math.sqrt(max(0,variance(op)+k*variance(cl)+(1-k)*rs))
def vwap(rows):
    q=sum(r[5] for r in rows)
    if q<=0:return None,None
    values=[(r[2]+r[3]+r[4])/3 for r in rows]
    v=sum(r[5]*p for r,p in zip(rows,values))/q
    sd=math.sqrt(sum(r[5]*(p-v)**2 for r,p in zip(rows,values))/q)
    return v,div(rows[-1][4]-v,sd)
def ret(rows,n):
    return 100*(rows[-1][4]/rows[-1-n][4]-1) if len(rows)>n else None
def btc_residual(rows,btc):
    if len(rows)<22:return None,None,None
    by={r[0]:r[4] for r in btc}
    if any(r[0] not in by for r in rows[-22:]):return None,None,None
    p=rows[-22:];y=[math.log(b[4]/a[4]) for a,b in zip(p,p[1:])]
    x=[math.log(by[b[0]]/by[a[0]]) for a,b in zip(p,p[1:])]
    xs,ys=x[:-1],y[:-1];mx,my=mean(xs),mean(ys)
    den=sum((v-mx)**2 for v in xs)
    if den<1e-12:return None,None,None
    beta=sum((a-mx)*(b-my) for a,b in zip(xs,ys))/den
    alpha=my-beta*mx
    residual=[b-alpha-beta*a for a,b in zip(xs,ys)]
    current=y[-1]-alpha-beta*x[-1]
    return beta,current,zscore(current,residual)
def liquidation_scenario(price,oi_delta):
    # Hypothetical leverage sensitivity only. No position inventory or true liquidation map.
    if oi_delta is None or oi_delta<=0:return None
    return [{'leverage':l,'long':price*(1-1/l+.005),'short':price*(1+1/l-.005)} for l in (10,20,25,50)]
def features(raw,cut,raw5=(),raw1h=(),btc_raw=(),micro=None,derivatives=None,quote_up=None,quote_down=None,spread=None,spot=None,rotation=None):
    m=parse(raw,cut)
    if len(m)<35 or not contiguous(m,STEP,cut):return None
    f={key:None for key in FORMULAS.values()}
    d=derivatives or {};micro=micro or {};r=m[-1];p=r[4];a=atr(m)
    if a is None or a<=0:return None
    f.update(version=VERSION,cutoff=cut,price=p,atr1m=a,ret1=ret(m,1),ret5=ret(m,5),ret15=ret(m,15),spreadPct=spread)
    flows=[div(2*x[7]-x[6],x[6]) for x in m]
    delta=[2*x[7]-x[6] for x in m]
    f['tfi']=flows[-1]
    if all(x is not None for x in flows[-21:]):
        f['tfiZ']=zscore(flows[-1],flows[-21:-1]);f['vpinTimeProxy']=mean(abs(x) for x in flows[-20:])
    f['cvdSlope']=sum(delta[-5:]);f['cvd15']=sum(delta[-15:])
    f['cvdDivergence']=f['ret5']*f['cvdSlope']<0
    f['tradeAcceleration']=div(r[8],mean(x[8] for x in m[-21:-1]))
    f['hawkesIntensity']=micro.get('hawkesIntensity');f['hawkesRatio']=micro.get('hawkesRatio')
    f['weightedObi']=micro.get('weightedObi');f['askLtr']=micro.get('askLtr');f['bidLtr']=micro.get('bidLtr');f['eventOfiProxy']=micro.get('eventOfiProxy')
    for key in ('microVersion','vpin','vpinBucketBase','vpinCompleted','vpinEpoch','vpinMethod','weightedObiQuote',
                'bidDepthQuote5','askDepthQuote5','bidLtrQuote','askLtrQuote','ofiSamplePairs','ofiQuote','ofiNormalized',
                'liquidationSource','liqBuy','liqSell','liqCount','liqBuy3m','liqSell3m','tradeQuote3m','moneyFlow','coverage',
                'hawkesIntensityFixed','hawkesRatioFixed','hawkesAlpha','hawkesBeta'):
        f[key]=micro.get(key)
    # Closed candle taker quote amounts remain a separate source from the observed WS tape.
    f['candleMoneyFlow']={}
    for n in (1,5,15):
        seq=m[-n:];buy=sum(x[7] for x in seq);total=sum(x[6] for x in seq)
        f['candleMoneyFlow'][str(n)]=r12_micro.cash_flow(buy,max(0.,total-buy))
    impacts=[div(abs(math.log(b[4]/a0[4])),b[6]) for a0,b in zip(m[-21:],m[-20:])]
    body=[div(abs(math.log(x[4]/x[1])),x[6]) for x in m[-20:]]
    if all(x is not None for x in impacts):f['amihud']=mean(impacts)
    if all(x is not None for x in body):f['bodyImpactProxy']=mean(body)
    k0,k1=m[-2:];b=sum(math.log(x[2]/x[3])**2 for x in (k0,k1));g=math.log(max(k0[2],k1[2])/min(k0[3],k1[3]))**2
    alpha=max(0,(math.sqrt(2*b)-math.sqrt(b))/(3-2*math.sqrt(2))-math.sqrt(g/(3-2*math.sqrt(2))))
    f['csSpreadPct']=200*math.tanh(alpha/2)
    f['gkVol'],f['yzVol']=vol(m)
    f['chop'],f['ker']=chopker(m);f['prevChop'],f['prevKer']=chopker(m[:-1])
    a20=atr(m,20);f['squeezeRatio']=div(2*pstdev(x[4] for x in m[-20:]),1.5*a20) if a20 else None
    c5=parse(raw5,cut);c1h=parse(raw1h,cut)
    a5=atr(c5) if contiguous(c5,300000,(cut+1)//300000*300000-1) else None
    a1h=atr(c1h) if contiguous(c1h,3600000,(cut+1)//3600000*3600000-1) else None
    f['atr5m']=a5;f['vcs']=div(a5*math.sqrt(12),a1h) if a5 and a1h else None
    f['rvol']=div(r[6],mean(x[6] for x in m[-21:-1]))
    f['effortResult']=div(f['rvol'],abs(r[4]-r[1])/a+.05)
    rng=r[2]-r[3];f['clv']=div(2*p-r[2]-r[3],rng);f['upperWick']=div(r[2]-max(r[1],p),rng);f['lowerWick']=div(min(r[1],p)-r[3],rng)
    f['oiDelta15']=d.get('oiDelta15');f['oiZ']=d.get('oiZ');f['fundingPct']=100*d['fundingSnapshot'] if d.get('fundingSnapshot') is not None else None;f['basisPct']=d.get('basisPct')
    oi=f['oiDelta15']
    if oi is not None:
        f['oiRegime']=('PRICE_UP_' if f['ret15']>0 else 'PRICE_DOWN_')+('OI_UP' if oi>0 else 'OI_DOWN' if oi<0 else 'OI_FLAT')
    f['spotPerpCvdZ']=spot.get('divergenceZ') if spot else None
    f['spotCvdZ']=spot.get('spotZ') if spot else None
    f['spotMoneyFlow']=spot.get('moneyFlow') if spot else None
    f['liqShortRatio']=div(micro.get('liqBuy3m'),micro.get('tradeQuote3m'))
    f['liqLongRatio']=div(micro.get('liqSell3m'),micro.get('tradeQuote3m'))
    f['liquidationScenario']=liquidation_scenario(p,oi)
    f['vwap'],f['vwapZ']=vwap(m[-60:])
    # Anchor only at an already observable prior breakout; never choose future extrema.
    anchor=None
    for i in range(15,len(m)):
        prev=m[i-15:i]
        if m[i][4]>max(x[2] for x in prev) or m[i][4]<min(x[3] for x in prev):anchor=i
    if anchor is not None:
        f['anchorAt']=m[anchor][0];f['avwap'],_=vwap(m[anchor:]);f['anchorPrice']=m[anchor][4]
    if a5:
        f['longChaseAtr']=div(quote_up-p,a5) if quote_up is not None else None
        f['shortChaseAtr']=div(p-quote_down,a5) if quote_down is not None else None
    f['btcBeta'],f['btcResidual'],f['btcResidualZ']=btc_residual(m,parse(btc_raw,cut))
    f['rotationRatio']=rotation
    f['quoteUp']=quote_up;f['quoteDown']=quote_down
    f['adaptiveChaseUp']=r12_micro.chase(p,a5,quote_up,quote_down,spread,'UP')
    f['adaptiveChaseDown']=r12_micro.chase(p,a5,quote_up,quote_down,spread,'DOWN')
    f['breakUp']=p>max(x[2] for x in m[-16:-1]);f['breakDown']=p<min(x[3] for x in m[-16:-1])
    f['sweepUp']=r[3]<min(x[3] for x in m[-16:-1]) and p>min(x[3] for x in m[-16:-1])
    f['sweepDown']=r[2]>max(x[2] for x in m[-16:-1]) and p<max(x[2] for x in m[-16:-1])
    return f
def chase_gate_reason(f, direction):
    """Diagnostic only, mutually exclusive per eligible direction."""
    up=direction=='UP'
    if f.get('quoteUp' if up else 'quoteDown') is None or f.get('spreadPct') is None:
        return 'MISSING_FRESH_QUOTE'
    if not f.get('atr5m'):return 'MISSING_ATR5M'
    if not f.get('price'):return 'NO_TRIGGER_REF_PRICE'
    chase=f.get('longChaseAtr' if up else 'shortChaseAtr')
    if chase is None:return 'MISSING_CHASE_VALUE'
    if f['spreadPct']>r12_micro.SPREAD_CAP_PCT:return 'GATE_REJECTED_SPREAD'
    if chase>r12_micro.CHASE_ATR_CAP:return 'GATE_REJECTED_CHASE'
    if chase<-r12_micro.ADVERSE_ATR_CAP:return 'GATE_REJECTED_ADVERSE'
    return 'PASS'


def candidates(f):
    """Separate ablations; no all-indicator AND wall and no artificial probability."""
    if not f:return []
    def gt(k,v):return f.get(k) is not None and f[k]>v
    def lt(k,v):return f.get(k) is not None and f[k]<v
    out=[]
    compressed=lt('vcs',.65) or lt('squeezeRatio',1.)
    if compressed and gt('chop',61.8):out.append(('R12_0_COMPRESSION','WATCH','NONE'))
    if gt('vpin',.60):out.append(('R12_VPIN_ACTIVITY','WATCH','NONE'))
    for di,sign in (('UP',1),('DOWN',-1)):
        up=sign==1
        def aligned(k,v):return f.get(k) is not None and sign*f[k]>v
        def add(id,state='READY'):out.append((id,state,di))
        trigger=f['breakUp' if up else 'breakDown']
        flow=aligned('tfiZ',2)
        chase=f.get('longChaseAtr' if up else 'shortChaseAtr')
        gate=chase is not None and -r12_micro.ADVERSE_ATR_CAP<=chase<=r12_micro.CHASE_ATR_CAP and f.get('spreadPct') is not None and f['spreadPct']<=r12_micro.SPREAD_CAP_PCT
        if aligned('weightedObiQuote',r12_micro.OBI_LEVEL):add('R12_WEIGHTED_OBI','READY' if gate else 'WAIT')
        if aligned('ofiNormalized',.15) and gt('ofiSamplePairs',2):add('R12_SAMPLED_OFI','READY' if gate else 'WAIT')
        if lt('askLtrQuote' if up else 'bidLtrQuote',r12_micro.THINNING_CAP) and aligned('tfi',.10):
            add('R12_QUOTE_THINNING','READY' if gate else 'WAIT')
        if trigger and flow:
            add('R12_1_IGNITION','READY' if gate else 'WAIT')
            if lt('askLtr' if up else 'bidLtr',.65):add('R12_1_THINNING','READY' if gate else 'WAIT')
        if f['sweepUp' if up else 'sweepDown'] and aligned('tfi',.10) and gt('rvol',1.5):
            add('R12_1_SWEEP','READY' if gate else 'WAIT')
        if aligned('ret5',.15) and gt('ker',.55) and lt('chop',38.2) and aligned('tfi',.15):
            add('R12_2_CONTINUATION','READY' if gate else 'WAIT')
        if aligned('ret15',.2) and ((gt('rvol',1.5) and gt('effortResult',3) and gt('upperWick' if up else 'lowerWick',.45)) or (aligned('vwapZ',2.5) and lt('ker',.45))):
            add('R12_3_MARKET_TRANSITION','WATCH')
        if aligned('ret5',.1) and gt('oiDelta15',1) and aligned('tfi',.15):
            add('R12_4_OI_FLOW','READY' if gate else 'WAIT')
        if aligned('ret5',.1) and gt('liqShortRatio' if up else 'liqLongRatio',.08):
            add('R12_4_LIQ_FLOW','READY' if gate else 'WAIT')
        if aligned('ret5',.1) and aligned('spotCvdZ',1.) and aligned('tfi',.10):
            add('R12_4_SPOT_CONFIRM','READY' if gate else 'WAIT')
        if trigger and flow and gt('hawkesRatio',2.5):
            add('R12_1_ARRIVAL_BURST','READY' if gate else 'WAIT')
        if trigger and flow and gt('hawkesRatioFixed',2.5):
            add('R12_HAWKES_FIXED','READY' if gate else 'WAIT')
        if aligned('btcResidualZ',2) and aligned('tfi',.10):
            add('R12_0_BTC_RESIDUAL','READY' if gate else 'WAIT')
    return out
