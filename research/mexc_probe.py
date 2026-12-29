"""Opt-in bounded MEXC public data probe; no orders, API keys, scanner DB or Binance injection."""
import argparse,asyncio,json,time,re,urllib.request
from collections import Counter
from research.python_wasp.mexc_proto import URL,decode,number

def contract_sizes(symbols):
    with urllib.request.urlopen('https://api.mexc.com/api/v1/contract/detail',timeout=15) as r:
        payload=json.load(r)
    if not payload.get('success'):raise RuntimeError('MEXC contract metadata unavailable')
    data=payload.get('data',[])
    if isinstance(data,dict):data=[data]
    result={}
    for x in data:
        s=x.get('symbol');size=number(x.get('contractSize'),True)
        if s in symbols and x.get('quoteCoin')=='USDT' and x.get('settleCoin')=='USDT' and size:
            result[s]=size
    missing=set(symbols)-set(result)
    if missing:raise RuntimeError('Unverified linear contract metadata: '+','.join(sorted(missing)))
    return result

def subscriptions(symbol):
    return [{'method':'sub.deal','param':{'symbol':symbol,'reduce':False},'gzip':False},
            {'method':'sub.ticker','param':{'symbol':symbol},'gzip':False},
            {'method':'sub.depth','param':{'symbol':symbol},'gzip':False},
            *[{'method':'sub.kline','param':{'symbol':symbol,'interval':tf},'gzip':False} for tf in ('Min1','Min5','Min15','Min60','Hour4')]]

async def probe(symbols,seconds):
    from websockets.asyncio.client import connect
    sizes=await asyncio.to_thread(contract_sizes,symbols)
    counts=Counter();flow={s:{'buy':0.,'sell':0.} for s in symbols};last={};controls=[];errors=Counter()
    end=time.monotonic()+seconds
    async with connect(URL,open_timeout=15,ping_interval=None,max_size=4*1024*1024,max_queue=64) as ws:
        for s in symbols:
            for sub in subscriptions(s):
                await ws.send(json.dumps(sub));await asyncio.sleep(.05)
        next_ping=0.
        while time.monotonic()<end:
            now=time.monotonic()
            if now>=next_ping:
                await ws.send(json.dumps({'method':'ping'}));next_ping=now+15
            try:frame=await asyncio.wait_for(ws.recv(),timeout=min(2.,max(.01,end-now)))
            except asyncio.TimeoutError:continue
            if isinstance(frame,str):
                counts['control']+=1
                if len(controls)<20:controls.append(frame[:300])
                continue
            counts['binaryFrames']+=1
            try:events=decode(frame,int(time.time()*1000),sizes)
            except (ValueError,TypeError,OverflowError) as e:errors[type(e).__name__]+=1;continue
            except Exception as e:errors[type(e).__name__]+=1;continue
            if not events:counts['unrecognizedOrInvalid']+=1
            for event in events:
                s,k=event['symbol'],event['kind'];counts[k]+=1
                last[s+':'+k]=event
                if k=='trade':flow[s][event['side'].lower()]+=event['quoteQty']
    return {'exchange':'MEXC','mode':'DIAGNOSTIC_ONLY','counts':dict(counts),'errors':dict(errors),
            'contractSizes':sizes,'controls':controls,'latest':last,
            'observedFlow':{s:dict(v,net=v['buy']-v['sell']) for s,v in flow.items()},
            'coverage':'UNVERIFIED: no sequence proof/dedup/recovery; observed prints only; no use as R12 signals'}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--symbols',nargs='+',default=['BTC_USDT'])
    p.add_argument('--seconds',type=int,default=30)
    a=p.parse_args()
    if not 1<=len(set(a.symbols))<=3 or not all(re.fullmatch('[A-Z0-9]+_USDT',s) for s in a.symbols) or not 10<=a.seconds<=120:p.error('1–3 explicit USDT contracts and 10–120 seconds')
    result=asyncio.run(probe(sorted(set(a.symbols)),a.seconds))
    print(json.dumps(result,allow_nan=False,indent=2))
    if not result['counts'].get('binaryFrames'):raise SystemExit(2)
if __name__=='__main__':main()
