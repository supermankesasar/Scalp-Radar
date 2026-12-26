"""Read-only extraction of frozen OFFICE exports. No connection to a running scanner."""
from __future__ import annotations
from pathlib import Path
import hashlib, io, json, zipfile
import numpy as np
import pandas as pd

M=60000
FRAMES={1:'1m',5:'5m',15:'15m',60:'1h'}
F=['symbol','closeMs','receivedMs','open','high','low','close','quoteVolume','takerBuyQuote','trades']
C=['s','t','r','o','h','l','c','q','b','n']
SYMBOL='PERPETUAL'
def parts(src,prefix,tag,cols):
    meta=json.loads((src/'INDEX.json').read_text(encoding='utf-8-sig'))
    if meta['status']!='complete' or meta['schema']!='complete-evidence-v1':
        raise ValueError("Need a completed FULL export")
    for part in meta['archives']:
        if not part['name'].startswith(prefix): continue
        if Path(part['name']).name!=part['name']: raise ValueError('invalid member')
        with zipfile.ZipFile(src/part['name']) as z:
            for member in part['members']:
                if not member['file'].startswith(tag+'-') or not member['file'].endswith('.csv'): continue
                b=z.read(member['file'])
                if hashlib.sha256(b).hexdigest()!=member['sha256']: raise ValueError(member['file'])
                d=pd.read_csv(io.BytesIO(b),usecols=cols)
                if len(d)!=member['rows']: raise ValueError("Row count mismatch")
                yield d[cols]

def extract(src,out):
    meta=json.loads((src/'INDEX.json').read_text(encoding='utf-8-sig'))
    end=meta['to_inclusive_ms']
    out.mkdir(parents=True,exist_ok=True)
    cols=['symbol','recordedMs','closeMs','contractType','underlyingType','turnover24h','rsi15m','atr5mPct','ema15mDistancePct','researchCandidates']
    tech=pd.concat(parts(src,'01-TECHNICAL','technical',cols),ignore_index=True)
    tech=tech[(tech.contractType==SYMBOL)&(tech.underlyingType=='COIN')&(tech.recordedMs>tech.closeMs)&(tech.recordedMs<=end)].copy()
    tech['c5long']=[any(x.get('id')=='R08_MULTI_CORE' and x.get('version')=='r08-multi-v1' and x.get('direction') in ('UP','LONG') for x in json.loads(row or '[]')) for row in tech.researchCandidates.fillna('[]')]
    tech['c5long'] &= (tech.recordedMs-tech.closeMs<=M)&(tech.turnover24h>=5e6)&(tech.atr5mPct>0)&(tech.ema15mDistancePct.abs()<=3*tech.atr5mPct)
    tech.drop(columns=['researchCandidates','contractType','underlyingType'],inplace=True)
    tech=tech.sort_values(['symbol','recordedMs'])
    symbols=set(tech.symbol)
    tech.to_pickle(out/'technical.pkl')
    print("Crypto",len(symbols),len(tech),"C5",tech.c5long.sum(),flush=True)
    for minutes,tf in FRAMES.items():
        x=pd.concat(parts(src,'05-MARKET','kline_'+tf,F),ignore_index=True)
        x.columns=C
        x=x[x.s.isin(symbols)&(x.r<=end)].sort_values(['s','t'])
        if x.duplicated(['s','t']).any(): raise ValueError('duplicated market row')
        print(tf,len(x),x.t.min(),x.t.max(),(x.r-x.t).median(),x.groupby('s').size().describe().round(2).to_dict(),flush=True)
        x.to_pickle(out/(tf+'.pkl'))
    use=['symbol','closeMs','observedMs','tradeQuote','cvdQuote','weightedObiQuote','spreadPct','liqBuy','liqSell','payload']
    frames=[]
    for d in parts(src,'02-MICRO','micro_1m',use):
        d=d.loc[d.symbol.isin(symbols)&(d.observedMs<=end)].copy()
        rec=[]
        for v in d.pop('payload'):
            m=json.loads(v)['micro']
            rec.append([m.get(k) for k in ['bigBuy','bigSell','tradeCount']])
        if len(rec):d[['buy','sell','nt']]=np.asarray(rec,dtype=float)
        frames.append(d)
    micro=pd.concat(frames,ignore_index=True).sort_values(['symbol','closeMs'])
    if micro.duplicated(['symbol','closeMs']).any():raise ValueError('duplicate micro')
    micro.to_pickle(out/'micro.pkl')
    print("Micro",len(micro),micro.count().to_dict(),flush=True)
    aux=pd.concat(parts(src,'05-MARKET','oi',['symbol','source_ts','received_at','payload']),ignore_index=True)
    aux=aux[aux.symbol.isin(symbols)&(aux.received_at<=end)].copy()
    aux['oi']=[float(json.loads(x)['sumOpenInterest']) for x in aux.pop('payload')]
    aux.sort_values(['symbol','source_ts']).to_pickle(out/'oi.pkl')
    (out/'meta.json').write_text(json.dumps({'from':meta['from_inclusive_ms'],'end':end,'full_index_sha256':hashlib.sha256((src/'INDEX.json').read_bytes()).hexdigest()}))

def public_data(root,symbols):
    frames=[]
    for s in sorted(symbols):
        if not s.replace('_','').isalnum():raise ValueError("Invalid symbol")
        a=json.loads((root/(s+'.json')).read_text())
        d=pd.DataFrame([[s,int(r[6]),int(r[6])+1,*[float(r[i]) for i in (1,2,3,4,7,10,8)]] for r in a
                        if int(r[0])+M-1==int(r[6])],columns=C)
        if len(d)!=418 or not np.array_equal(d.t.to_numpy(),np.arange(1797901320000,1797926400000,M)+M-1):
            raise ValueError("Invalid external window "+s)
        frames.append(d)
    return pd.concat(frames,ignore_index=True)

if __name__=='__main__':
    import sys
    extract(Path(sys.argv[1]),Path(sys.argv[2]))
