"""Read-only OFFICE export. python -m tools.paper_export database [--out exports]."""
import argparse
import csv
import gzip
import hashlib
import io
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

# Read-only dashboard projections. Never expose payloads, configuration or paths.
HOUR=60*M
CSV_LIMIT=500
AUDIT_FIELDS=('timeWib','symbol','formula','version','horizonMin','predicted','actual','maxUpPct','maxDownPct','correct','ambiguous','probability')
DATA_FIELDS=('timeWib','symbol','formula','version','venue','direction','score','entry','tp','sl','targetPct','stopPct','outcome','durationMin','source','outcomePolicy','tp1Price','tp1AtWib','tp1DurationMin',
             'continuationState','continuationTP','continuationInvalidation','gapAtWib')


def stamp(t):
    return dt.datetime.fromtimestamp(t/1000,WIB).isoformat(timespec='milliseconds')


def csv_bytes(rows,fields):
    out=io.StringIO(newline='')
    writer=csv.writer(out)
    writer.writerow(fields)
    for r in rows:
        values=[]
        for key in fields:
            v=r.get(key)
            if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')):
                v="'"+v
            values.append(v)
        writer.writerow(values)
    return out.getvalue().encode('utf-8-sig')


def page_number(q):
    n=int(q.get('page','1'))
    if not 1<=n<=200:raise ValueError('page')
    return n


def data_rows(history,paper,preset,revision,profile,now,page,limit=CSV_LIMIT):
    if preset not in ('futures','experimental'):raise ValueError('preset')
    if not history:return []
    rows=[]
    with closing(read(history.path)) as db:
        db.execute('PRAGMA busy_timeout=500')
        start=time.monotonic()
        db.set_progress_handler(lambda: int(time.monotonic()-start>1),2000)
        bounds=(now-6*HOUR,now)
        window=(limit+1,(page-1)*limit)
        if paper:
            # Match the recorded main code or the explicit experimental flag.
            if paper.ephemeral and preset=='experimental':return []
            for rec in db.execute("""SELECT payload FROM paper_events WHERE
                    (decision BETWEEN ? AND ? OR (json_extract(payload,'$.state')='OPEN' AND
                     json_extract(payload,'$.outcomePolicy')='first-touch-v1'))
                    AND json_extract(payload,'$.market')='futures'
                    AND CASE WHEN ?='experimental' THEN json_extract(payload,'$.experiment')=1
                             ELSE json_extract(payload,'$.code')=? END
                    ORDER BY decision DESC,id LIMIT ? OFFSET ?""",(*bounds,preset,paper.main['futures'],*window)):
                e=json.loads(rec[0])
                p=e['plan']
                duration=None
                if e.get('entryAt') and e.get('lastBar'):
                    duration=(e['lastBar']+e['step']-e['entryAt'])/M
                tp1=e.get('tp1') or {}
                follow=e.get('follow') or {}
                rows.append(dict(timeWib=stamp(e['decision']),symbol=e['symbol'],formula=e['code'],version=e['version'],
                    venue=p.get('venue') or ('Binance' if not paper.ephemeral else None),
                    native=p.get('native'),direction=p.get('state'),score=p.get('score'),entry=e.get('entry'),
                    tp=e.get('tpPrice'),sl=e.get('slPrice'),targetPct=p.get('tp'),stopPct=p.get('sl'),
                    outcome=e['state'],durationMin=duration,source='paper_events',
                    outcomePolicy=e.get('outcomePolicy'),tp1Price=tp1.get('price'),
                    tp1AtWib=stamp(tp1['at']) if tp1 else None,
                    tp1DurationMin=(tp1['bar']+e['step']-e['entryAt'])/M if tp1 else None,
                    continuationState=follow.get('state'),continuationTP=follow.get('target'),
                    continuationInvalidation=follow.get('invalidation'),
                    gapAtWib=stamp(e['gapAt']) if e.get('gapAt') is not None else None))
        elif revision:
            for e in db.execute("""SELECT decision,symbol,side,state,plan,result FROM entry_episodes
                    WHERE revision=? AND profile=? AND decision BETWEEN ? AND ?
                    ORDER BY decision DESC,symbol LIMIT ? OFFSET ?""",(revision,profile,*bounds,*window)):
                p=json.loads(e['plan'])
                r=json.loads(e['result'] or '{}')
                rows.append(dict(timeWib=stamp(e['decision']),symbol=e['symbol'],formula=preset,version=revision,
                    direction=e['side'],score=p.get('mtfScore',{}).get('average'),entry=r.get('entry'),
                    tp=r.get('tp'),sl=r.get('sl'),targetPct=p.get('target'),stopPct=p.get('stop'),
                    outcome=e['state'],durationMin=30 if e['state']=='TIMEOUT' else r.get('hitMinute'),source='entry_episodes'))
    return rows


def audit_lines(path,expected,limit):
    if path.is_symlink() or path.stat().st_size>16*1024**2:raise ValueError('archive size')
    data=path.read_bytes()
    if expected and hashlib.sha256(data).hexdigest()!=expected:raise ValueError('archive hash')
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        size=0
        for n,line in enumerate(stream):
            size+=len(line)
            if n>=limit or size>48*1024**2:raise ValueError('archive bound')
            yield json.loads(line)


def audit_hour(root,hour,now):
    day=stamp(hour)[:10]
    folder=root/day
    if folder.is_symlink():raise ValueError('archive folder')
    block=folder/f'block-{hour}.json.gz'
    if not block.is_file():return []
    meta=next(audit_lines(block,None,1))
    if (meta['schema']!='office-binance-usdt-perp-1' or meta['venue']!='Binance' or meta['market']!='futures'
            or meta['hour']!=hour or not hour+2*HOUR+6*M<=meta['sealed']<=now
            or meta['horizonMinutes']!=30 or meta['thresholdPct']!=3):raise ValueError('archive metadata')
    def part(name,limit):
        path=folder/f'{name}-{hour}.json.gz'
        expected=meta['hashes'][day+'/'+path.name]
        if not expected:raise ValueError('missing hash')
        return audit_lines(path,expected,limit)
    rows=[]
    index=defaultdict(list)
    for e in part('episodes',10000):
        p=e['plan']
        side=p.get('state')
        t=e['decision']
        if side not in ('LONG','SHORT','PANTAU') or e['market']!='futures':continue
        if not hour<=t<hour+HOUR or p.get('observedAt',t)>t:raise ValueError('decision')
        row=dict(timeWib=stamp(t),symbol=e['symbol'],formula=e['code'],version=e['version'],horizonMin=30,
                 venue=meta['venue'],native=p.get('native'),score=p.get('score'),
                 predicted=side,actual='MISSING',maxUpPct=None,maxDownPct=None,correct=None,ambiguous=None,probability=None)
        index[e['symbol'],t].append(row)
        rows.append(row)
    if not rows:return []
    seen=set()
    for label in part('labels',100000):
        key=label['symbol'],label['decision']
        if key not in index:continue
        if key in seen:raise ValueError('duplicate label')
        seen.add(key)
        if label['status']!='COMPLETE':continue
        first=(key[1]//M+1)*M
        if label['first']!=first or label['end']!=first+30*M or label['end']>meta['sealed']:raise ValueError('label horizon')
        up,down=label['up'],label['down']
        if type(up)!=bool or type(down)!=bool:raise ValueError('label')
        actual='BOTH' if up and down else 'UP' if up else 'DOWN' if down else 'NO_MOVE'
        for row in index[key]:
            row.update(actual=actual,maxUpPct=label['maxUp'],maxDownPct=label['maxDown'],ambiguous=label['ambiguous'])
            if actual!='BOTH' and row['predicted']!='PANTAU':
                row['correct']=actual==('UP' if row['predicted']=='LONG' else 'DOWN')
    return rows


def calibration(root,q,now):
    page=page_number(q)
    latest=None
    if root and (root/'watermark.json').is_file():
        latest=json.loads((root/'watermark.json').read_text())['next']-HOUR
    hour=latest
    if q.get('date'):
        date=dt.datetime.strptime(q['date'],'%Y-%m-%d').replace(tzinfo=WIB,hour=int(q.get('hour') or 0))
        hour=int(date.timestamp()*1000)
    rows=audit_hour(root,hour,now) if latest is not None and hour<=latest else []
    total=len(rows)
    symbol=q.get('symbol','').strip().upper()
    formula=q.get('formula','').strip().upper()
    direction=q.get('direction','')
    sort=q.get('sort','new')
    if direction not in ('','LONG','SHORT','PANTAU') or sort not in ('new','old','symbol','move'):raise ValueError('filter')
    rows=[r for r in rows if symbol in r['symbol'] and (not direction or direction==r['predicted'])
          and (not formula or formula in (r['formula'].upper(),r['version'].upper()))]
    rows.sort(key=lambda r:(r['timeWib'],r['symbol'],r['version']),reverse=sort!='old')
    if sort=='symbol':rows.sort(key=lambda r:r['symbol'])
    if sort=='move':rows.sort(key=lambda r:max(r['maxUpPct'] or 0,r['maxDownPct'] or 0),reverse=True)
    counts=Counter(r['actual'] for r in rows)
    at=(page-1)*50
    return dict(hour=stamp(hour) if hour is not None else None,available=latest is not None,total=total,
                matched=len(rows),complete=len(rows)-counts['MISSING'],counts=counts,
                assessed=sum(r['correct'] is not None for r in rows),correct=sum(r['correct'] is True for r in rows),
                watch=sum(r['predicted']=='PANTAU' for r in rows),page=page,more=len(rows)>at+50,rows=rows[at:at+50])

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('folder',type=Path)
    ap.add_argument('--out',type=Path,default=Path('exports'))
    args=ap.parse_args()
    print(export(args.folder,args.out))
