"""Read-only integration of frozen formula modules with verified native Binance fields."""
import math
import talib
import numpy as np
from filters import multifactor,r11,r12
from scan_math import rsi,atr,parse_klines

def talib_rsi(values,period=14):
    if len(values)<=period:return None
    a=np.asarray(values,dtype=float)
    if np.all(a==a[0]):return 50.0 # preserve existing flat RSI policy
    v=float(talib.RSI(a,timeperiod=period)[-1])
    return v if math.isfinite(v) else None

def talib_atr(rows,period=14):
    if len(rows)<=period:return None
    h,l,c=[np.asarray([r[k] for r in rows],dtype=float) for k in ("high","low","close")]
    v=float(talib.ATR(h,l,c,timeperiod=period)[-1])
    return v if math.isfinite(v) else None

def aggregate5(raw,cut):
    groups={}
    for r in raw:groups.setdefault(r[0]//300000*300000,[]).append(r)
    out=[]
    for start,rs in sorted(groups.items()):
        if len(rs)!=5 or start+300000>cut or [r[0] for r in rs]!=[start+i*60000 for i in range(5)]:continue
        out.append([start,rs[0][1],max(r[2] for r in rs),min(r[3] for r in rs),rs[-1][4],sum(r[5] for r in rs),start+299999,sum(r[7] for r in rs),sum(r[8] for r in rs),sum(r[9] for r in rs),sum(r[10] for r in rs),0])
    return out

def research(raw,cut):
    cut_inclusive=cut-1
    raw5=aggregate5(raw,cut)
    rows5=parse_klines(raw5,cut)
    old=multifactor.extract(rows5,rsi,atr)
    new=multifactor.extract(rows5,talib_rsi,talib_atr)
    diffs={}
    if old and new:
        for key,value in old.items():
            other=new.get(key)
            if isinstance(value,bool):
                if value!=other:diffs[key]=[value,other]
            elif isinstance(value,(int,float)) and isinstance(other,(int,float)):
                if not math.isclose(value,other,rel_tol=1e-9,abs_tol=1e-9):diffs[key]=[value,other]
            elif value!=other:diffs[key]=[value,other]
    f11=r11.features(raw,cut_inclusive)
    f12=r12.features(raw,cut_inclusive,raw5=raw5)
    return {"r08":{"scope":"EXTRACT_ONLY_NO_MULTITF_GATE","legacy":old,"talib":new,"differences":diffs},
            "r11":{"scope":"FEATURES_ONLY_NO_ENTRY","features":f11},
            "r12":{"scope":"CANDLE_FEATURES_ONLY_NO_FRESH_BOOK","features":f12,"tags":r12.candidates(f12)},
            "signalAvailable":False}
