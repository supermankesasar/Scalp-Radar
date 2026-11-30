"""Golden parity: generate exact Python reference outputs and compare native Node on identical input."""
import json, math, subprocess, sys, random
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scan_math import parse_klines,indicators,extra_indicators,regime,utc_vwap,ema,rsi,atr,macd_hist
from filters import multifactor

def reference(raw,now,context):
    b=parse_klines(raw,now);c=[r['close'] for r in b]
    i=indicators(b);m=multifactor.extract(b,rsi,atr)
    f=dict(context,multi=m,close5=i['close'],ema21_5=i['ema21'],rsi5=i['rsi14'],atr_pct=100*i['atr14']/i['close'],vwap=utc_vwap(b)[0])
    return dict(indicators=i,extra=extra_indicators(b),regime=regime(i),vwap=utc_vwap(b),multi=m,up=multifactor.evaluate(f,1),down=multifactor.evaluate(f,-1),ema=ema(c,21),rsi=rsi(c),atr=atr(b),macd=macd_hist(c))

def cases():
    rng=random.Random(420)
    for k in range(64):
        raw=[];price=100.;start=1795903200000
        for j in range(241):
            o=price
            if k==0:price=100.
            elif k==1:price+=.02
            elif k==2:price-=.02
            else:price+=rng.uniform(-.3,.3)+(.08 if k%3==0 else -.08 if k%3==1 else 0)
            vol=0 if k==3 else rng.randint(100,3000)
            q=vol*price;t=start+j*300000
            spread=0 if k==0 else rng.random()*.2
            raw.append([t,str(o),str(max(o,price)+spread),str(min(o,price)-spread),str(price),str(vol),t+299999,str(q),0 if k==4 else rng.randint(10,2000),str(vol*.5),str(q*(.5 if k==0 else rng.uniform(.1,.9))),'0'])
        if k==5:del raw[-12]
        now=start+240*300000  # last unclosed row must be excluded
        context={'trend1h':['BULLISH','BEARISH','MIXED'][k%3]}
        if k%2:context.update(derivatives={'oiDelta15':rng.uniform(-2,2),'oiPriceRet15':rng.uniform(-1,1),'topPositionDeltaPP':rng.uniform(-1,1),'fundingSnapshot':rng.uniform(-.001,.001)},breadth={'upShare':rng.random(),'relativeBTC':rng.uniform(-1,1)})
        if k%4==0:context['minute']={'series':{'9':{'close':[price*.99,price,price*1.01,price*1.02]}}}
        yield dict(raw=raw,now=now,context=context)

def compare(a,b,path=''):
    if isinstance(a,bool) or a is None or isinstance(a,str):
        if type(a)!=type(b) or a!=b:raise AssertionError((path,a,b))
    elif isinstance(a,(int,float)):
        if isinstance(b,bool) or not isinstance(b,(int,float)) or not math.isclose(a,b,abs_tol=1e-9,rel_tol=1e-9):raise AssertionError((path,a,b))
    elif isinstance(a,dict):
        if set(a)!=set(b):raise AssertionError((path,set(a)^set(b)))
        for k in a:compare(a[k],b[k],path+'.'+k)
    else:
        if len(a)!=len(b):raise AssertionError((path,len(a),len(b)))
        for i,(x,y) in enumerate(zip(a,b)):compare(x,y,path+'.'+str(i))

def main():
    data=list(cases())
    script=Path(__file__).with_name('parity_runner.mjs')
    run=subprocess.run(['node',str(script)],input=json.dumps(data),text=True,capture_output=True,check=True)
    actual=json.loads(run.stdout);expected=[reference(**x) for x in data]
    compare(expected,actual)
    print('PASS: 64 synthetic cases; closed-bar indicators, R08 extraction and UP/DOWN evaluation.')
if __name__=='__main__':main()
