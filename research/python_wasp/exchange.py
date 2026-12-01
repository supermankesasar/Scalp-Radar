"""Explicit one-shot public CCXT REST diagnostic. No credentials/orders/loop."""
import time
import ccxt

def fetch_public(venue, symbol, timeframe):
    if venue not in ("binanceusdm", "mexc"):
        raise ValueError("Only Binance USD-M and MEXC are allowed")
    exchange = getattr(ccxt, venue)({"enableRateLimit":True, "timeout":10000,
                                    "options":{"defaultType":"swap"}})
    markets = exchange.load_markets()
    market = markets.get(symbol)
    if not market or not (market.get("swap") is True and market.get("linear") is True
                          and market.get("quote") == "USDT" and market.get("settle") == "USDT"
                          and market.get("active") is True):
        raise ValueError("Exact active linear USDT perpetual required")
    rows = exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=300)
    receipt_ms = time.time_ns() // 1_000_000
    return rows, receipt_ms, {"exchange":venue,"symbol":symbol,"rawSymbol":market.get("id"),
                              "contractSize":market.get("contractSize"),"source":"CCXT_PUBLIC_REST",
                              "volumeUnit":"UNVERIFIED_CCXT_OHLCV"}
