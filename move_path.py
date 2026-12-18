"""Closed-minute evidence shared by the live monitor and R08 outcome export."""
from collections import Counter
from decimal import Decimal
import threading
import time

from candle_recovery import GRACE_MS, valid_kline

MINUTE = 60_000
HORIZONS = (15, 30, 60)
COST_PP = Decimal('0.20')
STATES = ('HELD', 'FADED', 'BRIEF', 'WICK_ONLY')
GOLD = {'XAUUSDT','XAUUSDUSDT','XAUTUSDT','PAXGUSDT'}


def classify(symbol, contract, underlying):
    if symbol in GOLD and contract in ('PERPETUAL', 'TRADIFI_PERPETUAL'):
        return 'GOLD'
    if contract == 'PERPETUAL' and underlying in ('COIN', 'CRYPTO'):
        return 'CRYPTO'
    return 'OTHER'


def signed_pct(value, base, sign):
    return (value-base)*100*sign/base


def path5(path, side):
    """One contiguous OHLC Decimal window. Minutes are 1-based. No live entry rule."""
    if side not in ('UP', 'DOWN') or not path:
        raise ValueError('invalid path or direction')
    sign, col = (1,1) if side=='UP' else (-1,2)
    base = path[0][0]
    barrier = base*5
    extreme = max((r[col]-base)*sign for r in path)
    if extreme*100 < barrier:
        return None
    first_touch = next(i for i,r in enumerate(path,1) if (r[col]-base)*sign*100>=barrier)
    closes = 0
    streak = 0
    longest = 0
    confirm = None
    for minute,row in enumerate(path,1):
        if (row[3]-base)*sign*100 >= barrier:
            closes += 1
            streak += 1
            longest = max(longest,streak)
            if streak==2 and confirm is None:
                confirm = minute
        else:
            streak = 0
    state = ('HELD' if streak>=2 else 'FADED' if confirm is not None
             else 'BRIEF' if closes else 'WICK_ONLY')
    # Wait an entire minute after the second close. A horizon ending before
    # the following open has no delayed observation, never a zero return.
    delayed = None
    if confirm is not None and confirm+1<len(path):
        entry = path[confirm+1][0]
        delayed = round(float(signed_pct(path[-1][3],entry,sign)-COST_PP),6)
    return dict(state=state,touchMinute=first_touch,confirmationMinute=confirm,
                closes=closes,longestRun=longest,currentRun=streak,
                peakPct=round(float(extreme*100/base),6),
                endPct=round(float(signed_pct(path[-1][3],base,sign)),6),
                delayedNetPct=delayed)


def prices(rows, end, horizon):
    """Reject missing, off-grid, malformed, or duplicate minutes."""
    if rows is None or len(rows)!=horizon:
        return None
    first=end-(horizon-1)*MINUTE
    out=[]
    for i,row in enumerate(rows):
        if not valid_kline(row,MINUTE) or row[6]!=first+i*MINUTE:
            return None
        out.append(tuple(Decimal(str(x)) for x in row[1:5]))
    return out


class MoveWatch:
    """Bounded shared cache. No HTTP, historical DB access, or scan scheduling."""
    def __init__(self):
        self.lock=threading.Lock()
        self.cache={}
        self.focus={}
        self.universe=0

    def set_market(self,metadata):
        focus={}
        for symbol,meta in metadata.items():
            group=classify(symbol,meta.get('contractType'),meta.get('underlyingType'))
            if group!='OTHER':
                focus[symbol]=group
        with self.lock:
            if self.focus!=focus or self.universe!=len(metadata):
                self.focus=focus
                self.universe=len(metadata)
                self.cache.clear()

    def snapshot(self,engine,horizon,now=None):
        if horizon not in HORIZONS:
            raise ValueError('invalid horizon')
        if engine is None:
            return {'enabled':False,'moves':[]}
        with self.lock:
            now=int(time.time()*1000) if now is None else now
            end=(now-GRACE_MS)//MINUTE*MINUTE-1
            old=self.cache.get(horizon)
            if old and old['cutoffMs']==end and 0<=now-old['observedMs']<10000:
                return old
            ready=0
            moves=[]
            touched=set()
            for symbol,group in self.focus.items():
                rows=engine.candles(symbol,'1m',horizon,end+1,observed_at=now)
                path=prices(rows,end,horizon)
                if not path:
                    continue
                ready+=1
                for side in ('UP','DOWN'):
                    result=path5(path,side)
                    if result:
                        touched.add(symbol)
                        moves.append(dict(symbol=symbol,group=group,side=side,
                                          reference=str(path[0][0]),last=str(path[-1][3]),**result))
            moves.sort(key=lambda m:(STATES.index(m['state']),-m['endPct'],-m['peakPct'],m['symbol']))
            counts=Counter(m['state'] for m in moves)
            report=dict(enabled=True,minutes=horizon,cutoffMs=end,observedMs=now,
                        universe=self.universe,focus=len(self.focus),ready=ready,
                        incomplete=len(self.focus)-ready,touchedSymbols=len(touched),
                        counts={k:counts[k] for k in STATES},moves=moves)
            self.cache[horizon]=report
            return report
