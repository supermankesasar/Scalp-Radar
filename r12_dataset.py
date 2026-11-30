"""Immutable compressed R12 feature rows, plus offline causal target labels.
No training, trading or live database deletion. Export only on explicit invocation.
"""
import argparse,gzip,json,math,sqlite3,time,zlib
from pathlib import Path
STEP=60000
HORIZONS=(15,30,60)
TARGETS=(3,5,8,10)

def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS r12_feature_samples(
        exchange TEXT NOT NULL,symbol TEXT NOT NULL,cutoff INTEGER NOT NULL,
        version TEXT NOT NULL,decision INTEGER,reason TEXT NOT NULL,payload BLOB,
        PRIMARY KEY(exchange,symbol,cutoff,version));
    CREATE INDEX IF NOT EXISTS r12_feature_time ON r12_feature_samples(cutoff);
    """)

def encode(f,tags):
    # Rotation is calculated after all decisions for a cycle, so keep it out of the causal feature vector.
    features=dict(f);diagnostics={}
    if features.get('rotationDiagnosticOnly'):
        for key in ('rotationRatio','rotationSample','rotationDiagnosticOnly'):
            diagnostics[key]=features.pop(key,None)
    return zlib.compress(json.dumps({'features':features,'tags':tags,'postDecisionDiagnostics':diagnostics},allow_nan=False,separators=(',',':')).encode(),1)

def records(symbols,rows,reasons,cut,version):
    for s in symbols:
        if s in rows:
            f,tags,_=rows[s]
            yield ('BINANCE',s,cut,version,f['decisionAt'],'OK',encode(f,tags))
        else:
            yield ('BINANCE',s,cut,version,None,reasons.get(s,'PROCESSING_DEADLINE'),None)

def labels(by,entry,asof):
    """OHLC touch, not fill; same-bar target/adverse is ambiguous, not a success."""
    out={}
    for h in HORIZONS:
        end=entry+h*STEP-1
        if end>=asof:
            out[str(h)]={'state':'PENDING'};continue
        seq=[by.get(entry+i*STEP-1) for i in range(1,h+1)]
        if not all(seq):
            out[str(h)]={'state':'UNOBSERVED'};continue
        try:
            p=float(seq[0][1])
            if not math.isfinite(p) or p<=0:raise ValueError('entry')
            extremes=[(100*(float(r[2])/p-1),100*(float(r[3])/p-1)) for r in seq]
            if not all(math.isfinite(a) and math.isfinite(b) and a>=b for a,b in extremes):raise ValueError('range')
            d={}
            for direction in ('UP','DOWN'):
                favorable=[a if direction=='UP' else -b for a,b in extremes]
                adverse=[-b if direction=='UP' else a for a,b in extremes]
                stop=next((i for i,v in enumerate(adverse) if v>=3),None)
                hits={}
                for k in TARGETS:
                    hit=next((i for i,v in enumerate(favorable) if v>=k),None)
                    hits[str(k)]={'touch':hit is not None,'first':hit is not None and (stop is None or hit<stop),
                        'ambiguous':hit is not None and hit==stop,'touchMinute':hit+1 if hit is not None else None}
                d[direction]={'mfe':max(0.,*favorable),'mae':max(0.,*adverse),'targets':hits}
            out[str(h)]={'state':'OBSERVED','entry':p,'directions':d}
        except (TypeError,ValueError,IndexError,OverflowError):out[str(h)]={'state':'INVALID'}
    return out

def export(path,destination,start,end,asof):
    """Bounded daily export. One symbol at a time. Read-only point-in-time snapshot."""
    if not 0<end-start<=86400000 or end>asof:raise ValueError('select at most one completed day')
    path=Path(path).resolve();destination=Path(destination).resolve()
    if destination==path or destination.exists():raise ValueError('choose a new export filename')
    db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=10)
    db.row_factory=sqlite3.Row
    count=0
    tmp=destination.with_name(destination.name+'.partial')
    try:
        db.execute('BEGIN')
        pairs=db.execute("SELECT DISTINCT symbol FROM r12_feature_samples WHERE cutoff>=? AND cutoff<? AND exchange='BINANCE'",(start,end)).fetchall()
        archive=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='market_observations'").fetchone()
        with gzip.open(tmp,'xt',encoding='utf-8') as f:
            for (s,) in pairs:
                by={}
                if archive:
                    for row in db.execute("SELECT source_ts,payload FROM market_observations WHERE kind='kline_1m' AND symbol=? AND source_ts>=? AND source_ts<=? AND received_at<=? ORDER BY source_ts",(s,start,end+62*STEP,asof)):
                        try:by[row['source_ts']]=json.loads(row['payload'])
                        except (TypeError,ValueError):pass
                for row in db.execute("SELECT * FROM r12_feature_samples WHERE exchange='BINANCE' AND symbol=? AND cutoff>=? AND cutoff<? ORDER BY cutoff",(s,start,end)):
                    obj=dict(row);payload=obj.pop('payload')
                    obj['sample']=json.loads(zlib.decompress(payload)) if payload else None
                    decision=obj['decision']
                    if decision is not None and decision<=asof:
                        entry=(decision//STEP+1)*STEP
                        obj['entryAt']=entry;obj['labels']=labels(by,entry,asof)
                    else:obj['labels']=None
                    obj['labelAsOf']=asof
                    f.write(json.dumps(obj,allow_nan=False,separators=(',',':'))+'\n');count+=1
        tmp.rename(destination)
    finally:db.close()
    return count

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('db');p.add_argument('output');p.add_argument('--start-ms',type=int,required=True);p.add_argument('--end-ms',type=int,required=True)
    a=p.parse_args()
    print('Exported rows:',export(a.db,a.output,a.start_ms,a.end_ms,int(time.time()*1000)))
