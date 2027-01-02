"""Causal paper scanner. Pure scoring and bounded, window-specific feature reuse."""
from collections import OrderedDict
import hashlib
import json
import math
import statistics

from scanner import experimental as old
from scan_math import atr, ema, rsi, relative_volume, price_return, directional_movement, price_zones
from stream_engine import TF, close_at

M = 60_000
FUT = {'1m':36, '5m':36, '15m':12}
SPOT = {'15m':99, '1h':99, '4h':99}
GOLD = {'XAUUSDT','PAXGUSDT','XAUTUSDT'}
WEIGHTS = (30,20,15,15,10,10)
IMPLEMENTATION = 'momentum-1.0'
FACTORS = {
 'A': ('Balik Arah', '1m:Ret3 1m:ΔRSI14 1m:DI14 1m:CLV 1m:ΔROC5 5m:ATR14', 'Ret3 dan DI berlawanan dengan arah pemulihan'),
 'B': ('Lepas Kompresi', '1m:Range5/20 1m:Ekspansi20 1m:ΔROC5 1m:Trades3/3 1m:RVOL20 5m:ATR14', 'K<1, X≥1, percepatan searah, tren tidak melawan kuat'),
 'C': ('Tren Selaras', '5m:EMA9/21 15m:DI5 1m:Ret3 5m:DI14 5m:ADX14 5m:ATR14', 'EMA, DI5m, DI15m, r1 dan r3 searah'),
 'D': ('Penolakan Wick', '1m:Wick14 1m:CLV 1m:ΔTaker3 1m:Taker3 1m:ΔRSI14 5m:ATR14', 'Tembus ekstrem 10 lalu kembali, close searah'),
 'S1': ('Pullback Swing', '4h:EMA20/50 1h:EMA20 1h:ΔRSI14 4h:ADX14 1h:RVOL20 15m:CLV', 'Tren naik, reclaim EMA20, RSI 45–65 naik'),
 'S2': ('Retest Swing', '1h:Range5/20 1h:Break20 1h:RVOL20 4h:DI14 15m:CLV 1h:ROC3', 'K<0,85, breakout ≤0,5 ATR, DI4h naik'),
}
def roi_policy(data):
    policy=data.get('paper',{}).get('roi')
    if policy is None:return None
    fields={'code','target','stop','defaultLeverage','overrides'}
    if (not isinstance(policy,dict) or set(policy) not in (fields,fields|{'targetMode'})
            or policy.get('targetMode','fixed') not in ('fixed','minimum')
            or policy['code']!='V2' or policy['target']!=30 or policy['stop']!=20
            or type(policy['defaultLeverage']) is not int or not 1<=policy['defaultLeverage']<=150
            or not isinstance(policy['overrides'],dict)
            or any(not isinstance(s,str) or not s.endswith('USDT') or not s[:-4].isalnum()
                   or type(v) is not int or not 1<=v<=150 for s,v in policy['overrides'].items())):
        raise ValueError('Invalid ROI evaluation profile')
    return policy


def archived_codes(data):
    values=data.get('paper',{}).get('archived',[])
    if not isinstance(values,list) or len(set(values))!=len(values) or not set(values)<=set(FACTORS):
        raise ValueError('Invalid archived formulas')
    if set(data.get('paper',{}).get('main',{}).values()) & set(values):
        raise ValueError('Archived formula cannot be main')
    return set(values)


def registry(data,venues=None):
    entries = {}
    roi=roi_policy(data)
    archived_codes(data)
    for code in ('V1','V2',*FACTORS):
        spot = code.startswith('S')
        market = 'spot' if spot else 'futures'
        legacy = code in ('V1','V2')
        if legacy:
            preset = old.load_formula(data=data, selection='active' if code=='V1' else 'experimental')
            title, slots, windows = 'Scalp '+code+' · paper', preset['slots'], preset['windows']
            rule = 'AVG 3 TF, 2×|AVG−50|≥20, kebijakan paper terpisah'
        else:
            title, spec, rule = FACTORS[code]
            windows = SPOT if spot else FUT
            slots = [dict(id=k,weight=w,group='PRIMARY' if i<3 else 'SECONDARY')
                     for i,(k,w) in enumerate(zip(spec.split(),WEIGHTS))]
        ref = dict(code=code,name=title,market=market,venue=(venues or {}).get(market,'Binance'),windows=windows,
                   side='BELI' if spot else 'LONG/SHORT',slots=slots,rule=rule,
                   threshold=20 if legacy else 72 if code=='S1' else 75 if spot else 65,
                   horizon=2880 if code=='S1' else 1440 if spot else 60,
                   expiry=120 if code=='S1' else 60 if spot else 1,
                   risk='swing-structure-v1' if spot else 'range-ladder-3/5/8/10/20-v1',
                   provisional=spot,implementation=IMPLEMENTATION)
        ref['policy']=dict(normalization='paper-v1',weights='clip 0..1 × weight' if not legacy else 'recorded frame scoring',
            target='swing 3Q/4Q' if spot else 'largest feasible 3/5/8/10/20',
            antiLate='1h>1.5Q or 4h>3Q' if spot else 'abs(r1)<1, abs(r3)<1.5, subtract prior on continuation',
            rrMin=1.5,quoteMaxMs=10000,decisionMaxMs=15000,
            capacity='ATR1h' if spot else '.55 ATR5% sqrt(12) + .45 ATR1% sqrt(60), mechanism boost',
            entry='swing zone' if spot else 'next full open ±min(.45,.5 ATR5%)',
            risk='structural' if spot else 'max(1.5, adverse5 + max(wick90,0.1A))',
            reference='scanner/momentum.py@'+IMPLEMENTATION)
        if legacy:
            ref.update(source=preset['version'],scoring=preset['scoring'],original=data['evaluation'])
        if roi and code==roi['code']:
            # The prior decision gate/entry is immutable. A distinct revision isolates exit labels.
            minimum=roi.get('targetMode')=='minimum'
            ref['risk']='roi-minimum-first-touch-v2' if minimum else 'roi-first-touch-v1'
            ref['roi']=roi
            ref['policy'].update(exit='initial margin ROI proxy; first touch; no outcome timeout',
                                 target='engine range ladder; minimum ROI gate' if minimum else 'ROI profile after legacy entry gate',
                                 risk='ROI profile after legacy entry gate')
        ref['id']=code+'-'+hashlib.sha256(json.dumps(ref,sort_keys=True).encode()).hexdigest()[:12]
        entries[code]=ref
    return entries

def clip(x):
    return max(0., min(1., x))

def sign(x):
    return (x>0)-(x<0)

def ratio(a,b):
    return a/b if b else None

class Windows:
    """One record per native frame. Any payload/availability change invalidates all its derived values."""
    def __init__(self, revision, limit=5400):
        self.revision=revision
        self.limit=limit
        self.items=OrderedDict()
        self.hits=self.misses=0
        self.stats={tf:dict(hit=0,miss=0,evicted=0) for tf in TF}

    def hit(self,tf):
        self.hits+=1
        self.stats[tf]['hit']+=1

    def store(self,key,state,value):
        self.items[key]=(state,value)
        if len(self.items)>self.limit:
            evicted,_=self.items.popitem(last=False)
            self.stats[evicted[3]]['evicted']+=1

    def trend(self,stream,symbol,tf,now):
        """Reuse the dashboard's original 220-close EMA regime until its native window changes."""
        from candle_recovery import valid_kline
        key=(getattr(stream,'venue','Binance'),'futures',getattr(stream,'native',{}).get(symbol,symbol),tf,220,'EMA200-6',self.revision)
        with stream.lock:
            rows=stream.candles(symbol,tf,220,now,observed_at=now)
            origins=stream.candle_origins.get((symbol,tf),{})
            state=tuple((tuple(r),origins[r[6]]) for r in rows) if rows else None
        if not state:
            self.items.pop(key,None)
            return None
        prev=self.items.get(key)
        if prev and prev[0]==state:
            self.hit(tf)
            self.items.move_to_end(key)
            return prev[1]
        self.misses+=1
        self.stats[tf]['miss']+=1
        if getattr(stream,'venue','Binance') != 'Binance':
            from scanner.venues import valid_native as valid_kline
        if not all(valid_kline(r,TF[tf]) for r in rows):
            self.items.pop(key,None)
            return None
        closes=[float(r[4]) for r in rows]
        series=ema(closes,200)
        result=old.regime(dict(close=closes[-1],ema200=series[-1],ema200Prev6=series[-7]))
        if not hasattr(stream,'derived'):self.store(key,state,result)
        return result

    def frame(self, stream, market, symbol, tf, n, now):
        key=(getattr(stream,'venue','Binance'),market,getattr(stream,'native',{}).get(symbol,symbol),tf,n,self.revision)
        prev=self.items.get(key)
        with stream.lock:
            # A native Feed owns revisions under this lock, including withdrawal and repair.
            revision=getattr(stream,'revision',{}).get((symbol,tf))
            token=(stream.generation,close_at(now,TF[tf]),revision) if revision else None
            if token and prev and prev[0]==token and max(prev[1][2:])<=now:
                self.hit(tf)
                self.items.move_to_end(key)
                return prev[1]
            rows=stream.candles(symbol,tf,n,now,observed_at=now)
            origins=stream.candle_origins.get((symbol,tf),{})
            stamps=tuple(origins[int(b[6])] for b in rows) if rows else ()
        if not rows or any(max(t,r)>now for _,t,r in stamps):
            self.items.pop(key,None)
            return None
        snapshot=token or (tuple(tuple(b) for b in rows),stamps)
        if not token and prev and prev[0]==snapshot:
            self.hit(tf)
            self.items.move_to_end(key)
            return prev[1]
        self.misses+=1
        self.stats[tf]['miss']+=1
        self.items.pop(key,None)
        if getattr(stream,'venue','Binance') != 'Binance':
            from scanner.venues import valid_native
            if len(rows)!=n or any(not valid_native(b,TF[tf]) or b[6]!=close_at(now,TF[tf])-i*TF[tf]
                                   for i,b in enumerate(reversed(rows))):
                return None
            parsed={tf:old.parse_klines(rows,now)}
        else:
            parsed=old.prepare_frames({tf:rows},now,(tf,),{tf:n})
        if not parsed:
            return None
        result=(parsed[tf],{},max(t for _,t,_ in stamps),max(r for _,_,r in stamps))
        self.store(key,snapshot,result)
        return result

def cached(frame,k,compute):
    cache=frame[1]
    if k not in cache:
        cache[k]=compute(frame[0])
    return cache[k]

def frame_stats(b,n,fast=None,slow=None):
    ad,x,y=directional_movement(b,n)
    if x is None:
        raise ValueError('DMI tidak tersedia')
    z=dict(di=x-y,adx=ad)
    if fast:
        c=[i['close'] for i in b]
        v=atr(b)
        if not v:
            raise ValueError('ATR tidak tersedia')
        z.update(atr=v,ema=(ema(c,fast)[-1]-ema(c,slow)[-1])/v)
    return z

def position(b):
    return ratio(2*b['close']-b['high']-b['low'],b['high']-b['low'])

def compression(b):
    ranges=[i['high']-i['low'] for i in b[-21:-1]]
    med=statistics.median(ranges)
    return ratio(statistics.median(ranges[-5:]),med),ratio(b[-1]['high']-b[-1]['low'],med)

def futures(frames):
    b=frames['1m'][0][-36:]
    b5=frames['5m'][0]
    five=cached(frames['5m'],'DMI14 EMA9/21 ATR14',lambda x:frame_stats(x,14,9,21))
    higher=cached(frames['15m'],'DMI5',lambda x:frame_stats(x,5))
    l=b[-1];p=l['close'];u=atr(b);v=five['atr']
    if not u or not p:
        raise ValueError('Harga/ATR kosong')
    c=[i['close'] for i in b]
    def flow(rows):
        q=sum(i['quoteVolume'] for i in rows)
        if any(i['takerBuyQuote'] is None for i in rows):return None
        buy=sum(i['takerBuyQuote'] for i in rows)
        return 2*buy/q-1 if q and 0<=buy<=q else None
    def growth(k):
        if any(i[k] is None for i in b[-6:]):return None
        return ratio(sum(i[k] for i in b[-3:]),sum(i[k] for i in b[-6:-3]))
    f,f0=flow(b[-3:]),flow(b[-6:-3])
    comp,rng=compression(b)
    lo=min(i['low'] for i in b[-15:]);hi=max(i['high'] for i in b[-15:])
    start=b[-15]['open']
    wick=sorted(100*max(i['high']-max(i['open'],i['close']),min(i['open'],i['close'])-i['low'])/p for i in b[-20:])[17]
    return dict(p=p,A=100*v/p,z=100*u/p,atr=v,prior=100*max(hi/start-1,1-lo/start),
        r60=price_return(b5,12),r1=price_return(b,1),r3=price_return(b,3),r5=price_return(b,5),
        drsi=rsi(c)-rsi(c[:-1]),di=frame_stats(b,14)['di'],di5=five['di'],di15=higher['di'],
        ad5=five['adx'],ema5=five['ema'],accel=price_return(b,5)-price_return(b[:-1],5),
        comp=comp,rng=rng,rv=relative_volume(b),va=growth('quoteVolume'),ta=growth('tradeCount'),
        flow=f,df=f-f0 if None not in (f,f0) else None,clv=position(l),
        lower=(min(l['open'],p)-l['low'])/u,upper=(l['high']-max(l['open'],p))/u,
        prevlo=min(i['low'] for i in b[-11:-1]),prevhi=max(i['high'] for i in b[-11:-1]),
        low=l['low'],high=l['high'],min5=min(i['low'] for i in b[-5:]),
        max5=max(i['high'] for i in b[-5:]),wick=wick)

def score(g,n):
    if n in ('V1','V2'):
        b=g[n.lower()]-50
        return (sign(b),2*abs(b),g[n+'points'],bool(b),'ok')
    z=g['z']; r=g['r1']; j=g['r3']
    required={'A':['di','clv'],'B':['comp','rng','ta','rv'],'C':['di5','di15','ad5'],'D':['clv','flow','df']}
    if any(g[k] is None for k in required[n]):return 0,None,[],False,'missing'
    if n=='A':
        u=-sign(j)
        ok=u*r>0 and u*g['di']<0
        x=[-u*j/(1.5*z),u*g['drsi']/5,-u*g['di']/15,(1+u*g['clv'])/2,u*g['accel']/z,g['A']/1.8]
    elif n=='B':
        u=sign(r)
        ok=g['comp']<1 and g['rng']>=1 and u*g['accel']>0
        x=[(1.2-g['comp'])/.6,(g['rng']-.8)/1.2,u*g['accel']/z,g['ta']/2,g['rv']/2,g['A']/1.8]
    elif n=='C':
        u=sign(g['ema5'])
        ok=u*g['di15']>0 and u*g['di5']>0 and u*j>0 and u*r>0
        x=[u*g['ema5']/.8,u*g['di15']/25,u*j/(1.5*z),u*g['di5']/15,g['ad5']/40,g['A']/1.8]
    else:
        low=g['low']<g['prevlo']; hi=g['high']>g['prevhi']
        u=int(low)-int(hi)
        ok=(g['p']>g['prevlo'] if u>0 else g['p']<g['prevhi']) and u*g['clv']>0
        x=[(g['lower'] if u>0 else g['upper'])/.6,u*g['clv'],u*g['df']/.4,-u*g['flow']/.3,u*g['drsi']/5,g['A']/1.8]
    pts=[w*clip(v) for w,v in zip(WEIGHTS,x)]
    return u,sum(pts),pts,bool(u and ok),'ok'

def legacy(frames,f,g):
    results=[]
    for tf,n in f['windows'].items():
        frame=frames[tf]
        if not frame or len(frame[0])!=n:
            return
        slots=[dict(x,periods=x.get('periods15m',x['periods'])) if tf=='15m' else x for x in f['slots']]
        def calc(b):
            return old.frame_score(b,slots,frame[1].setdefault('legacy',{}),f['scoring'])
        r=cached(frame,('score',f['id']),calc)
        if not r:
            return
        results.append(r)
    code=f['code']
    g[code.lower()]=statistics.mean(i['score'] for i in results)
    g[code+'points']=[statistics.mean(x['factors'][i]['points'] for x in results) for i in range(6)]
    g[code+'frames']=results

def capacity(g,n):
    # Range budget, not a probability. No universal ATR5 floor.
    z=g['z']*math.sqrt(60)
    a=g['A']*math.sqrt(12)
    impulse=clip((g['rng'] or 0)-1)
    activity=clip(min(g['ta'] or 0,g['va'] or 0)-1)
    if n=='B':
        boost=.20*impulse+.15*activity+.15*clip((1-(g['comp'] or 1))/.5)
    elif n=='C':
        boost=.15*clip(g['ad5']/40)+.10*clip(abs(g['r3'])/g['z'])
    elif n=='D':
        boost=.20*clip(max(g['lower'],g['upper']))+.10*abs(g['df'] or 0)/2
    else:
        boost=.15*clip(abs(g['accel'])/g['z'])+.10*activity
    return (.55*a+.45*z)*(1+boost)

def levels(g,u,budget):
    # Floor for stop is the research control. Reject excessive structural risk.
    swing=abs(100*((g['min5'] if u>0 else g['max5'])/g['p']-1))
    adverse=swing+max(g['wick'],.1*g['A'])
    stop=max(1.5,adverse)
    target=max((k for k in (3,5,8,10,20) if budget>=k),default=0)
    return target,stop,adverse

def result(f,g,side,value,points,cap,bias,reason,watch,zone=None,tp=None,sl=None):
    r=dict(code=f['code'],score=value,points=points,capacity=cap,bias=bias,
           state=('PANTAU' if watch else 'WAIT') if reason else side,reason=reason or f['rule'],
           reference=g['p'],horizon=f['horizon'],riskFlag='Volume relatif rendah' if (g.get('rv') or 0)<.4 else None)
    if points:
        i=max(range(6),key=lambda i:points[i])
        r['dominant']=f['slots'][i]['id']
    if not reason:
        r.update(zone=zone,tp=tp,sl=sl)
    return r

def decide(f,g):
    n=f['code']
    if n.startswith('V') and n.lower() not in g:
        return dict(code=n,state='WAIT',reason='Riwayat 180 bar belum lengkap')
    u,w,pts,ok,status=score(g,n)
    # With quote growth <= 1, clip(min(trades, volume)-1) is exactly zero for every count.
    if f.get('venue','Binance')!='Binance' and (
        status!='ok' or (n in ('A','V1','V2') and g['ta'] is None and (g['va'] or 0)>1)):
        return dict(code=n,state='WAIT',score=w,points=pts,reason='Input aktivitas tidak tersedia',incomplete=True)
    trend=sign(g['ema5']) if g['ema5']*g['di15']>0 and g['di5']*g['ema5']>0 else 0
    budget=capacity(g,n)
    late=abs(g['r60'])>=2 or g['prior']>=3
    over=abs(g['r1'])>=1 or abs(g['r3'])>=1.5
    remaining=budget-(max(abs(g['r3']),g['prior']) if late else abs(g['r1']))
    remaining=max(0.,remaining)
    tp,sl,adverse=levels(g,u,remaining)
    band=min(.45,.5*g['A'])
    zone=[g['p']*(1-band/100),g['p']*(1+band/100)]
    conflict=trend*u<0 and n not in ('A','D')
    reason=None
    if status!='ok': reason='Input indikator tidak tersedia'
    elif over or (late and (not tp or u!=trend or u*g['r3']<=0)): reason='Jangan kejar · gerak sudah jauh'
    elif not tp: reason='Sisa range di bawah 3%'
    elif not ok or not u: reason='Arah belum terkonfirmasi'
    elif conflict: reason='Arah berlawanan dengan tren 5m dan 15m'
    elif w<f['threshold']: reason='Konfirmasi di bawah ambang'
    candidate=bool(u and ok and not conflict and not over and w is not None and w>=f['threshold'] and
                   not (late and (u!=trend or u*g['r3']<=0)))
    if not reason and sl>tp/1.5: reason='Risiko swing dan wick terlalu besar'
    watch=status=='ok' and budget>=3 and (remaining>=3 or budget>=3.5)
    r=result(f,g,'LONG' if u>0 else 'SHORT',w,pts,remaining,
             {1:'Naik',-1:'Turun',0:'Campuran'}[trend],reason,watch,zone,tp,sl)
    if candidate:
        r['candidate']=dict(side='LONG' if u>0 else 'SHORT',zone=zone,tp=tp or None,sl=sl)
    r.update(structuralRisk=adverse,wickRisk=g['wick'],continuation=late and not reason)
    if 'roi' in f:
        policy=f['roi']
        leverage=policy['overrides'].get(g.get('symbol'),policy['defaultLeverage'])
        minimum=policy.get('targetMode')=='minimum'
        # The original engine selects price target; ROI is a floor, never a cap.
        projected=tp*leverage if tp else None
        info=dict(leverage=leverage,targetROI=projected if minimum else policy['target'],
                  stopROI=policy['stop'],leverageBasis='SCENARIO',roiCost='GROSS_ONLY')
        if minimum:info['minTargetROI']=policy['target']
        r.update(info)
        if minimum and not reason and (projected is None or projected+1e-9<policy['target']):
            reason='Proyeksi ROI di bawah batas minimum'
            r.update(state='PANTAU' if watch else 'WAIT',reason=reason,continuation=False)
            for field in ('zone','tp','sl'):r.pop(field,None)
        if not reason:r.update(tp=tp if minimum else policy['target']/leverage,sl=policy['stop']/leverage)
        if r.get('candidate'):
            r['candidate'].update(info)
            if r['candidate']['tp'] is not None:
                r['candidate'].update(tp=tp if minimum else policy['target']/leverage,sl=policy['stop']/leverage)
    return r

def spot_features(frames):
    def hour(b):
        p=b[-1]['close'];c=[x['close'] for x in b]
        a=atr(b);m=ema(c,20)
        return dict(p=p,atr=a,A=100*a/p,rv=relative_volume(b),rsi=rsi(c),
                    drsi=rsi(c)-rsi(c[:-1]),ema20=m[-1],cross=c[-2]<=m[-2] and p>m[-1],
                    comp=compression(b)[0],res=max(i['high'] for i in b[-21:-1]),
                    r1=price_return(b,1),r3=price_return(b,3),r4=price_return(b,4),
                    lo=min(i['low'] for i in b[-6:]))
    high=cached(frames['4h'],'DMI14 EMA20/50 ATR14',lambda x:frame_stats(x,14,20,50))
    b=frames['15m'][0]
    return dict(**cached(frames['1h'],'swing-20/14',hour),**{'di4':high['di'],'ema4':high['ema'],
                'ad4':high['adx'],'clv':position(b[-1]),'lo15':min(i['low'] for i in b[-4:])})

def buy(f,g):
    n=f['code'];p=g['p'];a=g['atr'];q=g['A']
    if not a or None in (g['rv'],g['clv']) or (n=='S2' and g['comp'] is None):
        return dict(code=n,state='WAIT',reason='Volume atau range belum tersedia')
    if n=='S1':
        vals=[g['ema4']/2,1-abs(p-g['ema20'])/a,g['drsi']/6,g['ad4']/35,g['rv']/2,(1+g['clv'])/2]
        ok=g['ema4']>0 and g['cross'] and 45<=g['rsi']<=65 and g['drsi']>0
        zone=[p-.35*a,p+.1*a];stop=g['lo']-.25*a;cap=min(8,4*q);floor=4
    else:
        delta=(p-g['res'])/a
        vals=[(1.1-g['comp'])/.6,delta/.5,g['rv']/2,g['di4']/20,(1+g['clv'])/2,g['r3']/(2*q)]
        ok=g['comp']<.85 and 0<delta<=.5 and g['di4']>0
        zone=[g['res']-.15*a,g['res']+.15*a];stop=g['lo15']-.25*a;cap=min(6,3*q);floor=3
    pts=[w*clip(x) for x,w in zip(vals,WEIGHTS)]
    sl=100*(1-stop/zone[1])
    reason=None
    if g['r1']>1.5*q or g['r4']>3*q: reason='Jangan kejar · kenaikan terlalu jauh'
    elif cap<floor: reason='Range swing terbatas'
    elif not ok: reason='Menunggu pullback dan RSI' if n=='S1' else 'Menunggu breakout dan retest'
    elif sum(pts)<f['threshold']: reason='Konfirmasi belum cukup'
    elif not 0<stop<zone[0] or cap<1.5*sl: reason='Risiko struktur terlalu tinggi'
    return result(f,g,'BELI',sum(pts),pts,cap,'Mendukung' if g['ema4']>0 else 'Netral',
                  reason,False,zone,cap,sl)
