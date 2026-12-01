"""Read-only diagnostic: feed Node transport into the existing Python StreamEngine.
No database, no live scanner changes. Run from repository root.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from collections import Counter

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from stream_engine import StreamEngine

SCRIPT=Path(__file__).with_name('collector.mjs')

def consume(stream,engine):
    seq=0;counts=Counter();lag=[];max_lag=0;groups={}
    for raw in stream:
        if len(raw)>5*1024*1024:raise ValueError('oversize IPC line')
        row=json.loads(raw)
        if row.get('version')!=1 or row.get('seq')!=seq+1:
            raise ValueError('IPC version or sequence gap')
        seq+=1
        t=row['received'];kind=row['kind'];symbols=row['symbols']
        counts[row['type']]+=1
        if row['type']=='connection':
            online=row['online']
            engine.connection(kind,symbols,online,t)
            groups[(kind,tuple(symbols))]=online
        elif row['type']=='event':
            engine.ingest(row['event'],t)
            # Local transport + Python pipe queue lag, not exchange RTT.
            delay=max(0,int(time.time()*1000)-t)
            max_lag=max(max_lag,delay)
            if len(lag)<100000:lag.append(delay)
        else:raise ValueError('unknown IPC type')
    for kind,symbols in groups:
        engine.connection(kind,symbols,False,int(time.time()*1000))
    lag.sort()
    return {'frames':seq,'counts':dict(counts),'engineMessages':engine.messages,
            'engineGaps':engine.gaps,'engineLate':engine.late,'engineErrors':list(engine.errors),
            'pipeLagP95First100kMs':lag[int(.95*(len(lag)-1))] if lag else None,
            'pipeLagMaxMs':max_lag}

def run(mode,symbols,n,seconds):
    engine=StreamEngine();engine.set_symbols(symbols)
    cmd=['node',str(SCRIPT),mode,str(n)] if mode=='synthetic' else ['node',str(SCRIPT),mode,','.join(symbols),str(seconds)]
    started=time.perf_counter()
    proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,text=True,encoding='utf-8')
    try:
        result=consume(proc.stdout,engine)
        code=proc.wait(timeout=10)
        if code:raise RuntimeError('Node transport failed; discard diagnostic session')
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
        proc.stdout.close()
    result['wallMs']=1000*(time.perf_counter()-started)
    if mode=='synthetic':
        # Deterministic known-input check, not market coverage. Ignore historical pipe timing.
        result['pipeLagP95First100kMs']=result['pipeLagMaxMs']=None
        result['quoteBuy']=sum(b['buy'] for b in engine.buckets.values())
        result['quoteSell']=sum(b['sell'] for b in engine.buckets.values())
        assert result['frames']==result['engineMessages']==n
        assert result['quoteBuy']==200*(n//2)
        assert result['quoteSell']==200*((n+1)//2)
        assert not result['engineGaps'] and not result['engineErrors']
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--live',action='store_true',help='explicitly connect to public Binance WS')
    p.add_argument('--symbols',default='BTCUSDT,ETHUSDT')
    p.add_argument('--count',type=int,default=10000)
    p.add_argument('--seconds',type=int,default=120)
    args=p.parse_args()
    print(json.dumps(run('live' if args.live else 'synthetic',
        args.symbols.upper().split(',') if args.live else ['BTCUSDT'],args.count,args.seconds),indent=2))
