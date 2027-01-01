"""Read-only OFFICE export. python -m tools.paper_export database [--out exports]."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import datetime as dt
import json
from pathlib import Path
import sqlite3
import time
import zipfile
import zlib

from scanner.forward import M, WIB, episode, settle, gross, encode
from scanner.screening_history import evaluate

def read(path):
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=10)
    db.row_factory=sqlite3.Row
    db.execute('pragma query_only=on')
    return db

def paired(db,s,c,now,h):
    at=c['decision'];t=(at//M+1)*M
    rows={k+1-M:(r,json.loads(b)) for k,r,b in db.execute(
        "SELECT source_ts,received_at,payload FROM market_observations WHERE kind='kline_1m' AND symbol=? AND source_ts BETWEEN ? AND ? AND received_at<=?",
        (s,t,min(t+h*M-1,now-1),now))}
    out=dict(id=c['id'],version=c['version'],symbol=s,horizon=h,decision=at,
             candidate=c,netPct=None,cost='UNKNOWN')
    for label,tp,sl in [('fixed',3,1.5),('adaptive',c['tp'],c['sl'])]:
        if not tp or tp<3:
            out[label]={'state':'BELOW_CAPACITY'}
            continue
        e=episode(dict(symbol=s,state=c['side'],tp=tp,sl=sl,horizon=h,zone=c['zone']),
                  dict(market='futures',code=c['version'].split('-')[0],id=c['version']),at,True)
        settle(e,rows,now)
        out[label]={k:v for k,v in e.items() if k in ('state','entry','entryAt','lastBar','mfe','mae','signedClose')}
        out[label]['grossPct']=gross(e)
    out['filled']=out['fixed'].get('entry')
    if out['filled'] and len(rows)==h:
        full=evaluate({k:v[1] for k,v in rows.items()},t,'UP' if c['side']=='LONG' else 'DOWN',h,3,1.5)
        if full:out.update(pathMfe=full[4],pathMae=full[5],returnPct=full[3])
    out['admitted']=c.get('reject') is None
    return out

def line(stream,obj):
    stream.write((encode(obj)+'\n').encode())

def export(folder,dest):
    now=int(time.time()*1000)
    dest.mkdir(parents=True,exist_ok=True)
    path=dest/f'Paper-Futures-{now}.zip'
    summary=defaultdict(Counter)
    def count(rev,decision,arm,h,status,value=None):
        group=dt.datetime.fromtimestamp(decision/1000,WIB).strftime('%Y-%m-%d %H')
        x=summary[rev,group,arm,h];x['total']+=1;x[status]+=1
        if value is not None:x['knownGross']+=1;x['sumGross']+=value
    with closing(read(folder/'signals.sqlite3')) as db,closing(read(folder/'market.sqlite3')) as raw,zipfile.ZipFile(path,'x',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        run=db.execute('SELECT * FROM paper_runs ORDER BY started DESC LIMIT 1').fetchone()
        if not run:raise ValueError('OFFICE run missing')
        start,cut=run['started'],run['cut']
        z.writestr('metadata.json',encode(dict(asOf=now,run=dict(run),fee='UNKNOWN',netEV=None,
            note='Paper open proxy. Unknown gross excluded from mean. Candidate diagnostics overlap. WATCH is separate.')))
        z.writestr('formulas.json',encode([dict(x) for x in db.execute('SELECT * FROM screening_formulas')]))
        with z.open('episodes.jsonl','w',force_zip64=True) as fp:
            cursor=''
            while True:
                page=db.execute('SELECT id,payload FROM paper_events WHERE id>? AND decision>=? AND decision<? ORDER BY id LIMIT 400',(cursor,start,min(now,cut))).fetchall()
                if not page:break
                for cursor,payload in page:
                    e=json.loads(payload)
                    if not e['experiment']:continue
                    line(fp,e)
                    arm='watch' if cursor.startswith('watch/') else 'published'
                    count(e['version'],e['decision'],arm,60,e['state'],e.get('grossPct'))
                    if arm=='watch':
                        group=dt.datetime.fromtimestamp(e['decision']/1000,WIB).strftime('%Y-%m-%d %H')
                        x=summary[e['version'],group,arm,60]
                        for key in ('touch','transition','beforeOnset'):
                            if e.get(key):x[key]+=1
        anchors=[x[0] for x in db.execute("SELECT at FROM paper_ticks WHERE market='futures' AND decision>=? AND decision<? ORDER BY at",(start,min(now,cut)))]
        with z.open('scores.jsonl','w',force_zip64=True) as fp:
            for t in anchors:
                decision,blob=db.execute("SELECT decision,payload FROM paper_ticks WHERE market='futures' AND at=?",(t,)).fetchone()
                tick=json.loads(zlib.decompress(blob));line(fp,dict(at=t,decision=decision,**tick))
        def candidates():
            # Re-read one tick at a time instead of holding an entire day of candidates.
            for t in anchors:
                blob=db.execute("SELECT payload FROM paper_ticks WHERE market='futures' AND at=?",(t,)).fetchone()[0]
                tick=json.loads(zlib.decompress(blob))
                for s,items in tick['rows'].items():
                    for k,r in items.items():
                        c=r.get('candidate')
                        if not c or 'decision' not in c:continue
                        yield s,dict(c,score=r['score'],capacity=r.get('capacity'),points=r.get('points'),at=t)
        with z.open('paired.jsonl','w',force_zip64=True) as fp:
            for s,c in candidates():
                for h in (15,30,60):
                    pair=paired(raw,s,c,now,h)
                    line(fp,pair)
                    for arm in ('fixed','adaptive'):
                        result=pair[arm]
                        count(c['version'],c['decision'],arm,h,result['state'],result.get('grossPct'))
                        if pair['admitted']:
                            count(c['version'],c['decision'],arm+'_admitted',h,result['state'],result.get('grossPct'))
        with z.open('hourly.jsonl','w') as fp:
            for (rev,hour,arm,h),x in sorted(summary.items()):
                line(fp,dict(version=rev,hourWIB=hour,arm=arm,horizon=h,counts=dict(x),
                             grossEV=x['sumGross']/x['knownGross'] if x['knownGross'] else None,netEV=None))
        with z.open('native.jsonl','w',force_zip64=True) as fp:
            for tf in ('1m','5m','15m'):
                for t in range(start-200*M,min(now,cut+62*M),5*M):
                    rows=raw.execute("""SELECT o.symbol,o.source_ts,o.received_at AS recorded_at,o.payload,
                        r.received_at,r.available_at,r.exchange_at,r.route FROM market_observations o
                        LEFT JOIN paper_receipts r ON r.tf=? AND r.symbol=o.symbol AND r.source_ts=o.source_ts
                        WHERE o.kind=? AND o.source_ts>=? AND o.source_ts<? AND o.received_at<=?""",
                        (tf,'kline_'+tf,t,min(t+5*M,now,cut+62*M),now)).fetchall()
                    for row in rows:
                        d=dict(row);d['payload']=json.loads(d['payload']);d['tf']=tf
                        line(fp,d)
    return path

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('folder',type=Path)
    ap.add_argument('--out',type=Path,default=Path('exports'))
    args=ap.parse_args()
    print(export(args.folder,args.out))
