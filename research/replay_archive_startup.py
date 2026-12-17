"""Reconstruct the first local seed with source and receipt bounds. No live writer."""
import argparse
import json
import os
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from candle_recovery import GRACE_MS
from market_archive import MarketArchive, MarketContextReader
from stream_engine import StreamEngine, TF, LIMIT


class ReadOnlyArchive(MarketContextReader):
    # Do not call MarketArchive.__init__ or offer a writable connection.
    cached_windows=MarketArchive.cached_windows


def replay(snapshot, database):
    last=snapshot['lastScan']
    if not last or last['symbolsTruncated'] or len(last['symbols'])!=last['denominator']:
        raise ValueError('need a complete symbol census')
    symbols=sorted(last['symbols'])
    now=snapshot['startedMs']
    reader=ReadOnlyArchive(database)
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,
            SCANNER_DB=str(Path(tmp)/'offline.sqlite3'),SCANNER_OVERNIGHT='0',SCANNER_WEBSOCKET='0'):
        import app
        stream=StreamEngine()
        stream.set_symbols(symbols)
        stream.set_listing_times({s:last['symbols'][s]['timeframes']['5m']['listingMs'] for s in symbols})
        out={'source':'Read-only archived native rows available at scan process start. Later session symbols and listing metadata. Fixed replay clock, no WS or REST.',
             'startMs':now,'symbols':len(symbols)}
        with patch.object(app,'STREAM',stream),patch.object(app,'ARCHIVE',reader), \
                patch.object(app.time,'time',return_value=now/1000), \
                patch.object(app,'request_market',side_effect=AssertionError('unexpected network')) as net:
            restored,errors=app.local_seed_pass(symbols,now)
            out.update(readyWindows=restored,readErrors=len(errors),requests=net.call_count)
            if errors or net.called:raise RuntimeError('incomplete local pass')
            for tf in ('5m','15m','1h','4h','1m'):
                n=LIMIT[tf]-1
                rows=[stream.window_status(s,tf,n,now-GRACE_MS,now) for s in symbols]
                out[tf]={'requiredSlots':n*len(symbols),'loaded':sum(n-i['missingCount'] for i in rows),
                         'windows':dict(Counter(i['reason'] for i in rows)),
                         'wsReceipts':sum(len(stream.candle_received.get((s,tf),{})) for s in symbols)}
                if out[tf]['wsReceipts']:raise ValueError('unexpected WS receipt')
            out['readyAllCore']=sum(all(stream.candles(s,tf,LIMIT[tf]-1,now-GRACE_MS,observed_at=now)
                                         is not None for tf in TF if tf!='1m') for s in symbols)
        return out


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('database',type=Path)
    args=parser.parse_args()
    with zipfile.ZipFile(args.archive) as z:
        snapshot=json.loads(z.read('candle-recovery-session.json'))
    print(json.dumps(replay(snapshot,args.database),indent=2))
