"""Offline native-window replay using real USD-M rows and isolated SQLite."""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from candle_recovery import GRACE_MS, RecoveryAudit, repair_window, valid_kline
from export_lite import export
from market_archive import MarketArchive
from scan_math import compute_scan_math
from stream_engine import LIMIT, TF, StreamEngine, close_at

SYMBOLS = ('BTCUSDT','BNBUSDT','AVAXUSDT','XAUUSDT','ETHUSDT','SOLUSDT')


def fetch(asof):
    samples = {}
    for s in SYMBOLS:
        samples[s] = {}
        for tf, step in TF.items():
            query = urlencode(dict(symbol=s,interval=tf,endTime=close_at(asof-GRACE_MS,step),
                                   limit=LIMIT[tf]-1))
            request = Request('https://fapi.binance.com/fapi/v1/klines?'+query,
                              headers={'User-Agent':'ScalpRadar-native-validation/1.0'})
            with urlopen(request,timeout=20) as response:
                rows = json.load(response)
            samples[s][tf] = {'rows':rows,'receivedMs':int(time.time()*1000)}
            time.sleep(.8)
    return {'asOfMs':asof,'completedMs':int(time.time()*1000),'samples':samples}


def math_output(rows, cutoff):
    result=compute_scan_math({tf:bars for tf,bars in rows.items() if tf!='1m'},rows['1m'],cutoff,True)
    result.pop('calcMs')
    return result


def run(data, root):
    # All imports that could initialize scanner storage occur under a disposable DB.
    with patch.dict(os.environ,SCANNER_DB=str(root/'isolated.sqlite3'),
                    SCANNER_WEBSOCKET='0',SCANNER_OVERNIGHT='0'):
        import app
    samples=data['samples']
    if set(samples)!=set(SYMBOLS):raise ValueError('unexpected universe')
    now=data['asOfMs']
    cutoff=now-GRACE_MS
    expected={}
    for s in SYMBOLS:
        expected[s]={}
        for tf,step in TF.items():
            rows=samples[s][tf]['rows']
            end=close_at(cutoff,step)
            if (len(rows)!=LIMIT[tf]-1 or any(not valid_kline(r,step) or int(r[6])!=end-(len(rows)-i-1)*step
                                                for i,r in enumerate(rows))):
                raise ValueError('invalid or incomplete native input '+s+' '+tf)
            expected[s][tf]=rows
    report={'asOfMs':now,'captureFinishedMs':data['completedMs'],
            'nativeRows':sum(len(r) for tfs in expected.values() for r in tfs.values()),
            'rowsSha256':hashlib.sha256(json.dumps(expected,sort_keys=True,separators=(',',':')).encode()).hexdigest(),
            'cases':[], 'symbols':list(SYMBOLS),
            'limits':'Real closed rows. The decision clock, outages, receipts and REST replies are simulated. '
                     'No live transport, exchange capacity or trading conclusion.'}
    for scenario in ('archive_only','restart','mixed','unavailable'):
        db=root/(scenario+'.sqlite3')
        archive=MarketArchive(db,threading.RLock())
        engine=StreamEngine()
        engine.set_symbols(set(SYMBOLS))
        calls=[]
        holes={'archive_only':{},'restart':{'5m':range(5),'15m':range(6),'1h':range(2),'1m':range(4)},
               'mixed':{'5m':(0,8,12),'15m':(0,7),'1h':(0,),'4h':(2,)},
               'unavailable':{'5m':(0,),'15m':(0,)}}[scenario]
        for s,tfs in expected.items():
            for tf,rows in tfs.items():
                items=[(r[6],r) for i,r in enumerate(reversed(rows)) if i not in holes.get(tf,())]
                archive.put('kline_'+tf,s,items,now-1)
        def reply(params):
            calls.append(dict(params))
            if scenario=='unavailable':return []
            return [r for r in expected[params['symbol']][params['interval']]
                    if params['startTime']<=r[0] and r[6]<=params['endTime']]
        with patch.object(app,'STREAM',engine),patch.object(app,'ARCHIVE',archive), \
                patch.object(app,'RUNTIME',None),patch.object(app.time,'time',return_value=now/1000), \
                patch.object(app,'paced_recovery_request',side_effect=reply), \
                patch.object(app,'request_market',side_effect=AssertionError('unexpected network')):
            restored,errors=app.local_seed_pass(list(SYMBOLS),now)
            if errors:raise ValueError(errors)
            audit=RecoveryAudit(root/'candle-recovery-session.json',{'commit':'replay'},now)
            audit.start()
            status={}
            for s in SYMBOLS:
                for _ in range(2):
                    result=repair_window(engine,archive,reply,s,now,lambda:now)
                    audit.repair(s,result,now)
                    if result['errors']:raise ValueError(result['errors'])
                    if not result['remaining'] or not result['restUsed']:break
                app.seed_other_windows(s,{}, {})
                status[s]={tf:engine.window_status(s,tf,LIMIT[tf]-1,cutoff,now) for tf in TF if tf!='1m'}
                actual={tf:engine.candles(s,tf,LIMIT[tf]-1,cutoff,observed_at=now) for tf in TF}
                ready=all(v['reason']=='READY' for v in status[s].values())
                parity=actual==expected[s] and math_output(actual,cutoff)==math_output(expected[s],cutoff)
                fake_ws=any(engine.receipt(s,tf,close_at(cutoff,step)) is not None for tf,step in TF.items())
                correct=(ready==parity==(scenario!='unavailable') and not fake_ws and
                         (ready or (actual['5m'] is None and actual['15m'] is None)))
                report['cases'].append(dict(symbol=s,scenario=scenario,ready=ready,rawAndMathParity=parity,
                                             fakeWsReceipt=fake_ws,passed=correct))
            ready_count=sum(all(v['reason']=='READY' for v in t.values()) for t in status.values())
            audit.scan(close_at(cutoff,TF['5m']),now,status,ready_count)
        out=root/(scenario+'.zip')
        export(db,out,now=now,complete=True,daily_only=True)
        with zipfile.ZipFile(out) as z:
            check=json.loads(z.read(audit.path.name))
            if (check['readyAll']!=ready_count or check['opportunities']!=len(SYMBOLS) or
                    json.loads(z.read('manifest.json'))['runtimeSnapshot']['sessionId']!=check['sessionId']):
                raise ValueError('invalid exported session')
        report[scenario]={'restCalls':len(calls),'requestedSlots':sum(p['limit'] for p in calls),
                          'archiveCompleteWindows':restored,'exportReadyAll':ready_count}
    report['passed']=sum(r['passed'] for r in report['cases'])
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--input',type=Path)
    source.add_argument('--fetch-asof-ms',type=int)
    args=parser.parse_args()
    data=json.loads(args.input.read_bytes()) if args.input else fetch(args.fetch_asof_ms)
    with tempfile.TemporaryDirectory() as tmp:
        report=run(data,Path(tmp))
    print(json.dumps(report,indent=2))
    sys.exit(0 if report['passed']==len(report['cases']) else 1)
