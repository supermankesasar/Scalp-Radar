"""Offline replay with real native USD-M bars and a simulated pair of clocks."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from candle_recovery import valid_kline
from stream_engine import StreamEngine, TF, close_at


def replay(data):
    counts={}
    if not data['rows']:
        raise ValueError('empty capture')
    for symbol,windows in data['rows'].items():
        if set(windows)!=set(TF):
            raise ValueError('missing timeframe')
        for tf,rows in windows.items():
            step=TF[tf]
            end=close_at(data['asOfMs']-15000,step)
            if len(rows)!=3 or not all(valid_kline(r,step) and r[6]==end-(2-i)*step
                                       for i,r in enumerate(rows)):
                raise ValueError('not a complete closed native window')
            e=StreamEngine()
            e.set_symbols({symbol})
            for i,r in enumerate(rows):
                t=r[6]
                early=t-(1,500,1750)[i]
                k=dict(zip(('t','o','h','l','c','v','T','q','n','V','Q'),r[:11]))
                k.update(x=True,i=tf,s=symbol)
                event={'e':'kline','s':symbol,'E':t+150,'k':k}
                e.ingest(event,early)
                with patch('stream_engine.ms',return_value=t+149):
                    e.release_finals()
                if e.candles(symbol,tf,1,t+1) is not None:
                    raise ValueError('visible before event time')
                with patch('stream_engine.ms',return_value=t+2500):
                    e.release_finals()
                if (e.candles(symbol,tf,1,t+1,observed_at=t+2499) is not None or
                        e.receipt(symbol,tf,t) is not None or
                        e.candle_origins[symbol,tf][t]!=('ws_held',t+2500,early)):
                    raise ValueError('backdated candle or fabricated WS receipt')
                counts[tf]=counts.get(tf,0)+1
            actual=e.candles(symbol,tf,3,end+1,observed_at=end+15000)
            if (not actual or [r[:11] for r in actual]!=[r[:11] for r in rows] or
                    e.missing_span(symbol,tf,3,end+1) is not None):
                raise ValueError('raw or timing mismatch')
            if tf=='5m' and e.window_status(symbol,tf,3,end+1,end+15000)['wsFinal']!='HELD':
                raise ValueError('incorrect 5m attribution')
    return dict(asOfMs=data['asOfMs'],finishedMs=data['finishedMs'],symbols=sorted(data['rows']),
                rawSha256=hashlib.sha256(json.dumps(data['rows'],sort_keys=True,separators=(',',':')).encode()).hexdigest(),
                released=counts,windows=len(TF)*len(data['rows']),falseTimelyReceipts=0,earlyVisible=0,
                note='Native Binance USD-M rows, simulated early arrivals and exchange event times. '
                     'Fault replay only. No live coverage inference.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture',type=Path)
    args=parser.parse_args()
    print(json.dumps(replay(json.loads(args.capture.read_text(encoding='utf8'))),indent=2))
