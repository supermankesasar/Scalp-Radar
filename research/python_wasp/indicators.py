"""TA-Lib is a challenger, not a silent change to frozen Scalp Radar formulas."""
import math
import talib
from scan_math import ema, rsi, atr, macd_hist

def compare(frame):
    c, h, l = (frame[k].to_numpy(dtype="float64") for k in ("close","high","low"))
    macd, signal, hist = talib.MACD(c, fastperiod=12, slowperiod=26, signalperiod=9)
    upper, middle, lower = talib.BBANDS(c, timeperiod=20, nbdevup=2, nbdevdn=2, matype=0)
    challenger = {
        "ema21": talib.EMA(c,timeperiod=21)[-1],
        "ema200": talib.EMA(c,timeperiod=200)[-1],
        "rsi14": talib.RSI(c,timeperiod=14)[-1],
        "atr14": talib.ATR(h,l,c,timeperiod=14)[-1],
        "macdHistogram": hist[-1],
        "adx14": talib.ADX(h,l,c,timeperiod=14)[-1],
        "bbUpper20": upper[-1], "bbMiddle20": middle[-1], "bbLower20": lower[-1],
    }
    # Same closed prices and same full batch as the existing reference.
    prices = c.tolist()
    legacy = {"ema21": ema(prices,21)[-1], "ema200": ema(prices,200)[-1],
              "rsi14": rsi(prices), "atr14": atr(frame[["high","low","close"]].to_dict("records")),
              "macdHistogram": macd_hist(prices)}
    def finite(v):
        return float(v) if v is not None and math.isfinite(v) else None
    challenger = {k:finite(v) for k,v in challenger.items()}
    legacy = {k:finite(v) for k,v in legacy.items()}
    delta = {k:(challenger[k]-v if challenger[k] is not None and v is not None else None)
             for k,v in legacy.items()}
    # Pandas descriptive price return only. Generic volume units aren't assumed.
    return {"talib": challenger, "legacy": legacy, "delta": delta,
            "return1Pct": float((frame.close.iloc[-1]/frame.close.iloc[-2]-1)*100)}
