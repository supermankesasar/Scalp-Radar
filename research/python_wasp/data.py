"""Pandas owns candle validation and normalization; no exchange I/O."""
import math
import pandas as pd

FIELDS = ["open_ms", "open", "high", "low", "close", "volume_raw"]
STEPS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}

def normalize(rows, timeframe, asof_ms):
    if timeframe not in STEPS or type(asof_ms) is not int or asof_ms <= 0:
        raise ValueError("Unsupported timeframe or invalid cutoff")
    step = STEPS[timeframe]
    if not isinstance(rows, (list, tuple)) or len(rows) > 1000:
        raise ValueError("Expected a bounded OHLCV batch")
    clean = []
    for row in rows:
        if len(row) != 6:
            raise ValueError("Expected CCXT OHLCV six fields")
        t, *values = row
        if type(t) is not int or t < 0 or t % step:
            raise ValueError("Invalid candle timestamp")
        # Never use a candle whose exclusive end is after decision cutoff.
        if t + step > asof_ms:
            continue
        if any(isinstance(v, bool) or v is None for v in values):
            raise ValueError("Missing or invalid OHLCV")
        o, h, l, c, v = map(float, values)
        if not all(map(math.isfinite, (o,h,l,c,v))) or min(o,h,l,c) <= 0 or v < 0 or h < max(o,c,l) or l > min(o,c,h):
            raise ValueError("Invalid OHLCV")
        clean.append((t,o,h,l,c,v))
    frame = pd.DataFrame(clean, columns=FIELDS)
    if len(frame) < 220:
        raise ValueError("Insufficient closed bars (need 220)")
    if not frame.open_ms.diff().iloc[1:].eq(step).all():
        raise ValueError("Gap, duplicate or out-of-order bar; no interpolation")
    expected = (asof_ms // step) * step - step
    if int(frame.open_ms.iloc[-1]) != expected:
        raise ValueError("Latest closed bar missing; no stale signal")
    frame["close_ms_exclusive"] = frame.open_ms + step
    return frame

def fixture(timeframe="5m", count=240):
    step = STEPS[timeframe]
    start = (1_800_000_000_000 // step) * step
    rows = []
    previous = 100.
    for i in range(count):
        close = 100 + .025*i + 2*math.sin(i/7)
        rows.append([start+i*step, previous, max(previous,close)+.2,
                     min(previous,close)-.2, close, 100+i])
        previous = close
    return rows, start+count*step
