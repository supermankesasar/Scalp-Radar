"""OFFICE-only diagnostic history. No order endpoints or live DB connections."""
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import urlopen
from urllib.error import HTTPError
import json,os,sqlite3,time,math,shutil
from swing_backfill import PublicClient,HOUR,schema,synchronize,verify_metrics_archive

DAY=24*HOUR
PILOT=('BTCUSDT','ETHUSDT','SOLUSDT','BNBUSDT','XRPUSDT')
ARCHIVE='https://data.binance.vision/data/futures/um/daily/metrics/'

def download(key):
    with urlopen(ARCHIVE+key,timeout=15) as f:
        b=f.read(2_000_001)
        if len(b)>2_000_000:raise ValueError('Oversized archive')
        return b

def parity_rows(raw,symbol,start,end):
    parity={}
    for row in raw:
        stamp=int(row['timestamp'])
        pair=float(row['sumOpenInterest']),float(row['sumOpenInterestValue'])
        if (row['symbol']!=symbol or not start<=stamp<end or stamp%(4*HOUR)
            or stamp in parity or not all(math.isfinite(v) and v>0 for v in pair)):
            raise ValueError('Invalid REST OI boundary')
        parity[stamp]=pair
    return parity

def sync_symbol(folder,db,client,symbol,end,stop,fetch=download):
    # 200-bar warmup before the 56-day path. OI parity only where REST overlaps.
    synchronize(db,client,symbol,end-92*DAY,end)
    start=end-27*DAY
    raw=client.get('/futures/data/openInterestHist',dict(symbol=symbol,period='4h',
                   startTime=start,endTime=end-1,limit=200))
    parity=parity_rows(raw,symbol,start,end)
    result=dict(verifiedDays=0,missingRestDays=0,rejectedDays=0,missingFileDays=0,
                regularFunding=db.execute("SELECT COUNT(*) FROM swing_funding WHERE symbol=? AND dq_status='OK' AND rate_type='Regular' AND funding_time>=?",(symbol,start)).fetchone()[0])
    for t in range(start,end,DAY):
        if stop.is_set():raise InterruptedError()
        if db.execute("""SELECT COUNT(*) FROM swing_metrics_4h WHERE symbol=? AND
            close_ts>=? AND close_ts<? AND checksum_ok=1 AND dq_status='OK' AND source='ARCHIVE_PARITY'""",(symbol,t,t+DAY)).fetchone()[0]==6:
            result['verifiedDays']+=1
            continue
        if any(x not in parity for x in range(t,t+DAY,4*HOUR)):
            result['missingRestDays']+=1
            continue
        if stop.wait(.5):raise InterruptedError()
        date=datetime.fromtimestamp(t/1000,timezone.utc).date()
        archive=folder/f'{symbol}-metrics-{date}.zip'
        checksum=archive.with_suffix('.zip.CHECKSUM')
        try:
            for path in (checksum,archive):
                if not path.is_file():
                    blob=fetch(symbol+'/'+path.name)
                    tmp=path.with_suffix(path.suffix+'.tmp')
                    tmp.write_bytes(blob);os.replace(tmp,path)
        except HTTPError as e:
            if e.code!=404:raise
            result['missingFileDays']+=1
            continue
        day_parity={k:v for k,v in parity.items() if t<=k<t+DAY}
        with db:
            ok=verify_metrics_archive(db,symbol,archive,checksum,day_parity)
        if ok and db.execute("SELECT COUNT(*) FROM swing_metrics_4h WHERE symbol=? AND close_ts>=? AND close_ts<? AND checksum_ok=1 AND dq_status='OK' AND source='ARCHIVE_PARITY'",(symbol,t,t+DAY)).fetchone()[0]==6:
            result['verifiedDays']+=1
        else:result['rejectedDays']+=1
    return result

def run(trial,stop):
    out=trial/'office-monitor'
    folder=trial/'swing-pilot'
    def publish(status):
        temp=out/'swing-sync.tmp'
        temp.write_text(json.dumps(dict(data,status=status,timeMs=int(time.time()*1000))),encoding='utf8')
        os.replace(temp,out/'swing-sync.json')
    while not stop.is_set():
        data=dict(symbols={},scope='OFFICE pilot, active contracts only, not a historical universe')
        try:
            if (trial/'pause-swing.flag').exists():
                publish('PAUSED')
                if stop.wait(300):return
                continue
            if shutil.disk_usage(trial).free<12*1024**3:raise OSError('Low free space')
            folder.mkdir(exist_ok=True)
            dbpath=folder/'swing_history.sqlite'
            if folder.resolve().parent!=trial.resolve() or dbpath.is_symlink() or (dbpath.exists() and dbpath.stat().st_nlink!=1):
                raise ValueError('Expected separate trial history')
            client=PublicClient()
            end=int(time.time()*1000)//DAY*DAY
            data['endExclusiveMs']=end
            publish('SYNCING')
            info=client.get('/fapi/v1/exchangeInfo',{})
            allowed={r['symbol'] for r in info['symbols'] if r.get('contractType')=='PERPETUAL' and r.get('quoteAsset')=='USDT' and r.get('underlyingType') in ('COIN','CRYPTO') and r.get('status')=='TRADING'}
            with closing(sqlite3.connect(dbpath,timeout=3)) as db:
                schema(db)
                for symbol in PILOT:
                    if stop.is_set():return
                    if symbol not in allowed:continue
                    data['symbols'][symbol]=sync_symbol(folder,db,client,symbol,end,stop)
                    publish('SYNCING')
            rows=list(data['symbols'].values())
            publish('PARTIAL_PARITY' if any(r['verifiedDays'] and r['regularFunding'] for r in rows) else 'UNVERIFIED')
        except InterruptedError:return
        except Exception as e:
            data['error']=str(e)[:180]
            publish('BLOCKED')
        if stop.wait(6*3600):return
