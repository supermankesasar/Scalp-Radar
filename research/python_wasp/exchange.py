"""Public CCXT REST only; keep one exchange instance per venue for rate limiting."""
import time
import ccxt

class PublicClient:
    def __init__(self, venue):
        if venue not in ("binanceusdm", "mexc"):
            raise ValueError("Only Binance USD-M and MEXC are allowed")
        self.venue = venue
        self.exchange = getattr(ccxt, venue)({"enableRateLimit":True, "timeout":10000,
            "options":{"defaultType":"swap","fetchCurrencies":False}})
        self.exchange.has["fetchCurrencies"] = False
        self.markets = None

    def fetch(self, symbol, timeframe):
        if self.markets is None:
            self.markets = self.exchange.load_markets()
        market = self.markets.get(symbol)
        if not market or not (market.get("swap") is True and market.get("linear") is True
                              and market.get("quote") == "USDT" and market.get("settle") == "USDT"
                              and market.get("active") is True):
            raise ValueError("Exact active linear USDT perpetual required")
        rows = self.exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=300)
        receipt_ms = time.time_ns() // 1_000_000
        return rows, receipt_ms, {"exchange":self.venue,"symbol":symbol,"rawSymbol":market.get("id"),
                                 "contractSize":market.get("contractSize"),"source":"CCXT_PUBLIC_REST",
                                 "volumeUnit":"UNVERIFIED_CCXT_OHLCV"}

def fetch_public(venue, symbol, timeframe):
    return PublicClient(venue).fetch(symbol,timeframe)
