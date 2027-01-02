#!/usr/bin/env python3
"""Scalp Radar v0.5 — Top 10 active journeys, fast watch, read-only."""
from __future__ import annotations

import gzip
import json
import math
import os
import signal
import threading
import time
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor, as_completed, wait, FIRST_COMPLETED
from concurrent.futures.process import BrokenProcessPool
import multiprocessing
from scan_math import (price_zones,ema,rsi,atr,macd_hist,parse_klines,indicators,detail_indicators,extra_indicators,regime,utc_vwap,price_return,rsi_reversal_watch,compute_scan_math)
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from signals import SignalStore, ACTIVE_LIMIT, TRACKING_LIMIT
from scanner import experimental
from scanner.research_history import ResearchHistory
from market_archive import MarketArchive, crypto_universe, usdt_perpetual_metadata
from scan_worker import compute_full_scan,evaluate_scan_features
from stream_engine import StreamEngine, LIMIT as WS_LIMIT, TF as WS_TF, close_at
from move_path import MoveWatch, HORIZONS as MOVE_HORIZONS
from scanner.stream_research import StreamResearch
from scanner.research_r10 import ResearchR10
from scanner.radar_r11 import RadarR11
from scanner.radar_r111 import RadarR111, restore_minutes
from radar_r12 import RadarR12
from spot_flow import SpotFlow
from scanner.live_publish import Publisher
from scanner.adaptive_depth import AdaptiveDepth
from scanner.runtime_r10 import Runtime
from rest_guard import REST_GUARD
from scanner.hybrid_trial_status import trial_status
from candle_recovery import (GRACE_MS, WINDOW as RECOVERY_WINDOW, RecoveryAudit,
                             RecoveryPacer, RepairQueue, repair_window, source_identity, valid_kline)
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
PAPER = None
COMPACT = os.getenv('SCANNER_COMPACT', '0') == '1'
OVERNIGHT = COMPACT or os.getenv('SCANNER_OVERNIGHT', '0') == '1'
USE_STREAM = COMPACT or os.getenv('SCANNER_WEBSOCKET', '0') == '1'
LIVE_FILTER = os.getenv('SCANNER_LIVE_FILTER', 'BASELINE').upper()
if LIVE_FILTER not in ('BASELINE','SCALP_V2','R08_MULTI_CORE','R08_MULTI_FULL','R09_HYBRID'):
    raise ValueError('Unknown SCANNER_LIVE_FILTER')
# Windows spawn imports the main script as __mp_main__; do not open/mutate SQLite in CPU children.
if __name__!='__mp_main__':
    from database_location import scanner_database
    # Offline replay imports may supply a fixture database through SCANNER_DB.
    db_path = scanner_database(ROOT) if __name__ == '__main__' else os.getenv('SCANNER_DB') or ROOT / 'data' / 'signals.sqlite3'
    if COMPACT:
        from market_archive import MARKET_LIMIT
        from scanner.screening_history import ScreeningHistory
        if not os.getenv('SCANNER_DB'):
            raise RuntimeError('Fresh profile requires explicit SCANNER_DB')
        db_path=Path(db_path).resolve()
        market_path=db_path.with_name('market.sqlite3')
        from tools.start_fresh import validate_pair
        if db_path.name!='signals.sqlite3':
            raise RuntimeError('Fresh profile requires signals.sqlite3')
        validate_pair(db_path.parent)
        STORE=SignalStore(db_path)
        ARCHIVE=MarketArchive(market_path,threading.RLock(),max_bytes=MARKET_LIMIT)
        STORE.outcome_archive=ARCHIVE
        SCREEN_HISTORY=ScreeningHistory(STORE.path, STORE.lock)
        HISTORY=None
    else:
        STORE = SignalStore(db_path)
        HISTORY = ResearchHistory(STORE.path, STORE.lock)
        ARCHIVE = MarketArchive(STORE.path, STORE.lock) if OVERNIGHT else None
        SCREEN_HISTORY=None
    STREAM = StreamEngine() if USE_STREAM else None
    STORE.outcome_stream = STREAM
    WS_HISTORY = StreamResearch(STORE.path, STORE.lock) if STREAM is not None and not COMPACT else None
    R10 = ResearchR10(STORE.path, STORE.lock) if not COMPACT and os.getenv('SCANNER_R10','0')=='1' and STREAM is not None else None
    R11 = RadarR11(STORE.path, STORE.lock, STREAM) if not COMPACT and STREAM is not None and os.getenv('SCANNER_R11','0')=='1' else None
    R111 = RadarR111(STORE.path, STORE.lock, STREAM) if R11 is not None and os.getenv('SCANNER_R111','0')=='1' else None
    SPOT_FLOW=SpotFlow(STREAM,ARCHIVE) if not COMPACT and STREAM is not None and os.getenv('SCANNER_R12','0')=='1' and os.getenv('SCANNER_R12_SPOT','1')=='1' else None
    R12=RadarR12(STORE.path,STORE.lock,STREAM,SPOT_FLOW) if not COMPACT and STREAM is not None and os.getenv('SCANNER_R12','0')=='1' else None
else:
    STORE=HISTORY=ARCHIVE=STREAM=WS_HISTORY=R10=R11=R111=R12=SPOT_FLOW=SCREEN_HISTORY=None
RUNTIME = None
PUBLISHER = None
ADAPTIVE_DEPTH = None
PUBLISH_PORT = None
RECOVERY_AUDIT = None
MOVE_WATCH = MoveWatch()
# Research cohort is a historical experiment only; live shadow rules apply to all scanned crypto pairs.
BASE = "https://fapi.binance.com"
MAJOR_SYMBOLS=('BTCUSDT','ETHUSDT','BNBUSDT','SOLUSDT','XRPUSDT','DOGEUSDT','ADAUSDT','AVAXUSDT','LINKUSDT','XAUUSDT','PAXGUSDT','XAUTUSDT')
SCAN_MODES = ('all', 'liquid', 'top80')
DEFAULT_MODE = 'all'
DEFAULT_TURNOVER = 30000000
SCAN_MIN_TURNOVER = (10000000, 30000000, 100000000)
# 20 symbols x four kline calls (~8 weight/symbol), separated by >= 7 seconds.
# These are conservative baseline limits; inspect Binance response headers/logs on hosting.
SCAN_BATCH_SIZE = 20
SCAN_BATCH_INTERVAL = 7.0
SCAN_MAX_WORKERS = 4  # retain bounded legacy REST concurrency

def cpu_workers(value=None,cores=None):
    cores=max(1,cores if cores is not None else (os.cpu_count() or 1))
    default=min(32,cores)
    try:requested=int(value) if value is not None else default
    except (ValueError,TypeError):requested=default
    return max(1,min(requested,48,cores))

SCAN_CPU_WORKERS=cpu_workers(os.getenv('SCANNER_CPU_WORKERS'))
CPU_POOL=None
LOCAL_CACHE_READY=threading.Event()
DRAIN_REQUEST=threading.Event()
APP_STOP=threading.Event()
SCAN_THREAD=None
# Only successfully published rows from the current closed 5m candle are reusable.
SCAN_REUSE={}
EXPERIMENTAL = {'rows': [], 'status': 'WARMUP'}
FUTURES_SCORE = {'rows': [], 'status': 'WARMUP'}
PUBLISH_WINDOW_SECONDS=3
SCAN_REFRESH_MS = 180000
ACTIVE_FAST_POLL_SECONDS = 30
FRESH_CANDLE_MS = 8 * 60_000
PROMOTION_MIN_TURNOVER = 10_000_000
# A live move this far in the proposed trade direction is too extended to promote.
MAX_CHASE_PCT = 0.30
CACHE = {}
CACHE_LIMIT = 512
CACHE_LOCK = threading.Lock()
RECOVERY_PACER = RecoveryPacer()


def request_market(endpoint: str, params: dict, ttl: int = 20):
    ws_kline=STREAM is not None and endpoint=='/fapi/v1/klines' and params.get('interval') in WS_LIMIT and 'startTime' not in params and 'endTime' not in params
    if ws_kline:
        sym,tf=params['symbol'],params['interval']
        rows=STREAM.candles(sym,tf,max(1,int(params['limit'])-1),int(time.time()*1000))
        if rows is not None:
            with STREAM.lock:STREAM.cache_hits+=1
            return rows
    # A REST response may include an unfinished last candle. Never reuse it
    # after its close, even if the request TTL spans the interval boundary.
    requested_at = int(time.time() * 1000)
    step = WS_TF.get(params.get('interval')) if endpoint == '/fapi/v1/klines' else None
    boundary = None
    if step and int(params.get('endTime', requested_at)) > close_at(requested_at, step):
        boundary = close_at(requested_at, step)
    key = (endpoint, urlencode(sorted(params.items())), boundary)
    with CACHE_LOCK:
        hit = CACHE.get(key)
        if ttl>0 and hit and hit[0] > time.monotonic() and not ws_kline:
            return hit[1]
    REST_GUARD.check()
    if REST_GUARD.history_delay(endpoint)>0:raise RuntimeError('Binance history request budget active')
    url = BASE + endpoint + "?" + urlencode(params)
    req = Request(url, headers={"User-Agent": "ScalpMonitor/1.0 (market-data-only)", "Accept": "application/json"})
    try:
        with urlopen(req, timeout=13) as response:
            data = json.loads(response.read().decode("utf-8"))
            REST_GUARD.observe(getattr(response, "headers", None), data if endpoint=="/fapi/v1/exchangeInfo" else None)
    except HTTPError as e:
        detail = e.read(600).decode("utf-8", "replace")
        if e.code in (403, 451):
            raise RuntimeError("Akses Binance dibatasi dari jaringan/server ini (HTTP %s). Coba jaringan yang mengizinkan akses resmi Binance." % e.code) from e
        if e.code in (418, 429):
            REST_GUARD.pause(e.headers)
            raise RuntimeError("Binance rate limit (HTTP %s). Kurangi refresh dan coba lagi." % e.code) from e
        raise RuntimeError("Binance API HTTP %s: %s" % (e.code, detail)) from e
    except (URLError, TimeoutError) as e:
        raise RuntimeError("Gagal menghubungi Binance: %s" % str(e)) from e
    if isinstance(data, dict) and "code" in data and int(data["code"]) < 0:
        raise RuntimeError("Binance API error: %s" % str(data.get("msg", data["code"])))
    if ttl > 0 and not ws_kline:
        with CACHE_LOCK:
            now = time.monotonic()
            if len(CACHE) >= CACHE_LIMIT:
                for old in [k for k, (until, _) in CACHE.items() if until <= now]:
                    del CACHE[old]
                if len(CACHE) >= CACHE_LIMIT:
                    CACHE.pop(next(iter(CACHE)))
            CACHE[key] = (now + ttl, data)
    if ws_kline and isinstance(data,list):
        STREAM.seed(sym,tf,[r for r in data if int(r[6]) < requested_at],int(time.time()*1000),source='rest')
        with STREAM.lock:STREAM.rest_hits+=1
    return data


def interest_metrics(hist):
    valid = [r for r in hist if float(r.get('sumOpenInterest', '0')) > 0]
    if len(valid) < 13:
        return {"available": False, "reason": "Riwayat OI kurang dari 13 titik 5m"}
    def delta(a, b):
        den = float(valid[a]['sumOpenInterest'])
        return ((float(valid[b]['sumOpenInterest']) / den) - 1) * 100 if den else None
    return {
        "available": True,
        "timestamp": int(valid[-1]['timestamp']),
        "openContractsBase": float(valid[-1]['sumOpenInterest']),
        "notionalUSDT": float(valid[-1].get('sumOpenInterestValue', 0)),
        "delta5mPct": delta(-2,-1), "delta15mPct": delta(-4,-1), "delta60mPct": delta(-13,-1),
    }


def detail_risk_levels(close, atr5, side):
    """Illustrative 5m close-based plan; no orders or R08 promotion."""
    if side not in ("LONG", "SHORT") or not all(
            isinstance(v, (int, float)) and math.isfinite(v) and v > 0
            for v in (close, atr5)):
        return None
    sign = 1 if side == "LONG" else -1
    distance = atr5 * 1.5
    sl = close - sign * distance
    tp = close + sign * distance * 1.5
    if not all(math.isfinite(v) and v > 0 for v in (sl, tp)):
        return None
    if not (sl < close < tp if sign == 1 else tp < close < sl):
        return None
    return {
        "direction": side, "referenceClose": close, "stopCandidate": sl,
        "targetCandidate": tp, "rr": 1.5,
        "warning": "Acuan candle 5m tertutup; level indikatif, belum diuji sebagai aturan entry."
    }


def build_analysis(data):
    ind = data['indicators']
    trend1 = regime(ind['1h'])
    trend4 = regime(ind['4h'])
    mode = trend1 if trend1 == trend4 and trend1 != "MIXED" else "MIXED"
    i5, i15 = ind['5m'], ind['15m']
    close = i5['close']
    vwap = data['vwap']['value']
    oi = data['openInterest']
    reasons = []
    rsi15 = i15['rsi14']
    vrel = i5['volumeRatio']
    enough_volume = vrel is not None and vrel >= 1.1
    long_ok = (mode == "BULLISH" and close > i5['ema21'] and (vwap is not None and close > vwap)
        and 50 <= rsi15 <= 70 and i5['macdHistogram'] > 0 and enough_volume)
    short_ok = (mode == "BEARISH" and close < i5['ema21'] and (vwap is not None and close < vwap)
        and 30 <= rsi15 <= 50 and i5['macdHistogram'] < 0 and enough_volume)
    if mode == "MIXED":
        reasons.append("Tren EMA200 1H dan 4H belum searah; hindari memaksakan entry.")
    else:
        reasons.append("Tren EMA200 1H dan 4H searah: %s." % mode)
    reasons.append("RSI 15m %.1f. " % rsi15 + (
        "Volume 5m %.2fx rata-rata 20 candle sebelumnya." % vrel
        if vrel is not None else "Rasio volume 5m belum tersedia."))
    if vwap is not None:
        reasons.append("Candle 5m terakhir %s VWAP harian UTC." % ("di atas" if close > vwap else "di bawah"))
    if oi.get('available'):
        d15 = oi['delta15mPct']
        reasons.append("OI 15m %+.2f%%; menunjukkan perubahan total posisi, bukan arah LONG/SHORT." % d15)
    else:
        reasons.append("Data OI tidak tersedia, hindari menyimpulkan arah posisi futures.")
    state = "WATCH LONG" if long_ok else "WATCH SHORT" if short_ok else "WAIT"
    atr5 = i5['atr14']
    risk = detail_risk_levels(close, atr5, "LONG" if long_ok else "SHORT" if short_ok else None)
    return {"trend1h":trend1,"trend4h":trend4,"marketRegime":mode,"status":state,"reasons":reasons,"riskIllustration":risk}


def detail_bars(rows, tf, now, validator=valid_kline):
    """Keep gaps visible. Only the last unbroken segment feeds current indicators."""
    step = WS_TF[tf]
    valid = [r for r in rows if validator(r, step) and int(r[6]) < now]
    bars = parse_klines(valid, now)
    start = 0
    for i in range(1, len(bars)):
        if bars[i]['time'] - bars[i-1]['time'] != step:
            start = i
    tail = bars[start:]
    averages = ema([b['close'] for b in tail], 21)
    for bar, avg in zip(tail, averages):
        bar['ema21'] = avg
    return tail, [dict(c, t=c['time']) for c in bars[-120:]]


def cached_snapshot(paper, query, now):
    """Inspector outside the Futures workspace. Never request or mix external bars."""
    symbol, market = query.get('symbol'), query.get('market')
    code, venue = query.get('code'), query.get('venue')
    feed = paper.streams.get(market) if market in ('spot', 'futures') else None
    if 'code' in query or 'version' in query:
        formula = paper.formulas.get(code, {})
        if formula.get('market') != market or formula.get('id') != query.get('version'):
            raise ValueError('Versi formula sudah berubah.')
    if not feed or getattr(feed, 'market', market) != market or venue != getattr(feed, 'venue', 'Binance'):
        raise ValueError('Venue asal tidak tersedia.')
    if hasattr(feed, 'metadata_current') and not feed.metadata_current():
        raise ValueError('Metadata pasar belum terverifikasi.')
    native = getattr(feed, 'native', {}).get(symbol, symbol)
    if not symbol or symbol not in feed.symbols or query.get('native', native) != native:
        raise ValueError('Instrumen asal tidak tersedia.')
    frames = ('15m', '1h', '4h') if market == 'spot' else tuple(WS_LIMIT)
    charts, ind, issues = {}, {}, []
    validator = valid_kline
    if venue != 'Binance':
        from scanner.venues import valid_native
        validator = valid_native
    with feed.lock:
        price, stamp = feed.quotes.get(symbol, (None, 0))
        if hasattr(feed, 'metadata_current'):
            receipt = feed.tickers.get(symbol, {}).get('quoteReceived')
            if not receipt or not 0 <= now-receipt < 10000:
                price = None
        blocked = {tf for s, tf, end in getattr(feed, 'blocked', ()) if s == symbol
                   and tf in frames and end > close_at(now, WS_TF[tf])-WS_LIMIT[tf]*WS_TF[tf]}
        raw = {tf: feed.candles(symbol, tf, WS_LIMIT[tf], now, require=False, observed_at=now)
               for tf in frames if tf not in blocked}
    for tf in WS_LIMIT:
        bars, chart = detail_bars(raw.get(tf) or [], tf, now, validator)
        if tf in frames and (not bars or bars[-1]['closeTime'] != close_at(now, WS_TF[tf])):
            bars, chart = [], []
            issues.append(tf + ' belum tersedia')
        charts[tf], ind[tf] = chart, detail_indicators(bars)
    if not any(charts.values()):
        raise ValueError('Belum ada candle tertutup terbaru dari venue asal.')
    return dict(symbol=symbol, native=native, market=market, venue=venue, generatedAt=now,
                source=venue+' · '+native, indicators=ind, chart5m=charts.pop('5m'), charts=charts,
                lastPrice=price if 0 <= now-stamp < 10000 else None, issues=issues,
                fundingRatePct=None, markPrice=None, openInterest=dict(available=False), vwap=dict(value=None),
                analysis=dict(status='Snapshot', marketRegime=market.title(), riskIllustration=None,
                              trend1h='—', trend4h='—', reasons=['Grafik pasar dari candle tertutup.']))


def snapshot(symbol):
    if not (3 <= len(symbol) <= 30 and symbol.isalnum()) or symbol not in active_symbols():
        raise ValueError("Pair tidak aktif sebagai USDT perpetual di Binance Futures.")
    now_ms = int(time.time() * 1000)
    endpoints = {
        "oiHist": ("/futures/data/openInterestHist", {"symbol":symbol,"period":"5m","limit":30}, 45),
        "premium": ("/fapi/v1/premiumIndex", {"symbol":symbol}, 45),
        "price": ("/fapi/v1/ticker/price", {"symbol":symbol}, 15),
    }
    data = {}
    errors = []
    # A cached response containing an unfinished bar must never become a final
    # candle just because the local clock crossed the next interval boundary.
    for tf, limit, ttl in (('5m',400,24), ('15m',260,60), ('1h',260,110), ('4h',260,160)):
        if COMPACT and STREAM is not None:
            cached = STREAM.candles(symbol, tf, WS_LIMIT[tf]-1, now_ms, observed_at=now_ms)
            if cached:
                data[tf] = cached
                continue
        endpoints[tf] = ('/fapi/v1/klines', dict(symbol=symbol, interval=tf, limit=limit,
                                               endTime=close_at(now_ms, WS_TF[tf])), ttl)
    if STREAM is not None:
        # Use the existing native minute cache only. No additional REST request.
        minutes = STREAM.candles(symbol, '1m', WS_LIMIT['1m'], now_ms, require=False, observed_at=now_ms)
        if minutes:
            data['1m'] = minutes
    with ThreadPoolExecutor(max_workers=7) as pool:
        pending = {name: pool.submit(request_market, path, args, ttl) for name, (path,args,ttl) in endpoints.items()}
        for name, task in pending.items():
            try:
                data[name] = task.result()
            except Exception as e:
                if name == "5m":
                    raise RuntimeError("Gagal mengambil candle %s: %s" % (name, e)) from e
                errors.append(name + ": " + str(e))
    kline, charts = {}, {}
    for tf in ("1m","5m","15m","1h","4h"):
        kline[tf], charts[tf] = detail_bars(data.get(tf) or [], tf, now_ms)
    if not kline['5m']:
        raise RuntimeError("Belum ada candle 5m yang sudah ditutup.")
    ind = {tf:detail_indicators(kline[tf]) for tf in kline}
    vwap, reset_date = utc_vwap(kline['5m'])
    if kline['5m'][0]['time'] > kline['5m'][-1]['time']//86400000*86400000:
        vwap = None
        errors.append('Riwayat 5m sejak 00.00 UTC belum lengkap untuk VWAP.')
    oi = interest_metrics(data['oiHist']) if 'oiHist' in data else {"available":False,"reason":"Data OI tidak dapat diambil"}
    premium = data.get('premium') or {}
    funding = float(premium['lastFundingRate'])*100 if 'lastFundingRate' in premium else None
    current = float(data['price']['price']) if 'price' in data and 'price' in data['price'] else None
    obj = {
        "symbol": symbol, "generatedAt":now_ms, "source":"Binance USD-M Futures public API",
        "indicators":ind, "vwap":{"value":vwap,"anchor":"00:00 UTC","date":reset_date},
        "openInterest":oi, "fundingRatePct":funding, "markPrice":float(premium['markPrice']) if 'markPrice' in premium else None,
        "lastPrice":current, "issues":errors,
        "chart5m": charts.pop('5m'), "charts": charts,
    }
    if COMPACT:
        obj['zones'] = {}
        for name, frames in (('scalping', experimental.FRAMES), ('swing', experimental.SWING_FRAMES)):
            try:
                limits = experimental.frame_windows(experimental.load_formula(), frames)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            windows = {tf: kline[tf][-limits[tf]:] for tf in frames
                       if len(kline[tf]) >= limits[tf] and
                       kline[tf][-1]['closeTime'] == close_at(now_ms, WS_TF[tf])}
            if len(windows) == len(frames):
                reference = current or windows[frames[0]][-1]['close']
                volatility = atr(windows[frames[1]], 14)
                obj['zones'][name] = dict(reference=reference, quote=bool(current),
                                          **price_zones(windows, reference, volatility))
    if all(len(kline[tf]) >= 220 and kline[tf][-1]['closeTime'] == close_at(now_ms, WS_TF[tf])
           for tf in ('5m','15m','1h','4h')):
        obj['analysis'] = build_analysis(obj)
    else:
        obj['analysis'] = {
            'status': 'WAIT', 'marketRegime': 'Data terbatas',
            'trend1h': '—', 'trend4h': '—', 'riskIllustration': None,
            'reasons': ['Riwayat di sebagian interval belum cukup atau candle terakhir belum tersedia.'],
        }
    return obj


# --------------------- Scanner otomatis: universe & kategori ---------------------
CATEGORIES = ("POTENSI_NAIK", "SUDAH_NAIK", "POTENSI_TURUN", "SUDAH_TURUN", "NETRAL")
SCAN_LOCK = threading.Lock()
SCAN_STATE = {
    'running': False, 'rows': [], 'processed': 0, 'total': 0, 'eligible': 0,
    'universe': 0, 'missingTicker': 0, 'trackedExtra': 0,
    'errors': [], 'startedAt': None, 'completedAt': None,
    'mode': DEFAULT_MODE, 'minTurnover': DEFAULT_TURNOVER,
    'requestedMode': DEFAULT_MODE, 'requestedMinTurnover': DEFAULT_TURNOVER,
    'generation': 0, 'message': 'Belum dipindai', 'cacheSkipped':0,'cacheSkippedSymbols':[],
}


def active_symbols():
    """USDT-margined perpetual in TRADING status; no predefined watchlist."""
    return crypto_universe(scanner_exchange())


def validate_scan_options(mode, min_turnover):
    if mode not in SCAN_MODES:
        raise ValueError('Mode scan harus ALL PAIRS, LIQUID, atau TOP 80.')
    if min_turnover not in SCAN_MIN_TURNOVER:
        raise ValueError('Volume minimum LIQUID harus $10M, $30M, atau $100M.')


LAST_COIN_EXCHANGE = None


def scanner_exchange():
    global LAST_COIN_EXCHANGE
    if not COMPACT:
        return request_market('/fapi/v1/exchangeInfo',{},ttl=3600)
    from market_archive import signal_symbols
    try:
        exchange = request_market('/fapi/v1/exchangeInfo',{},ttl=3600)
        allowed = signal_symbols(exchange)
        if PAPER is not None:
            from scanner.momentum import GOLD
            allowed-=GOLD
        if not allowed:
            raise ValueError("No confirmed crypto or XAUUSDT perpetuals")
        LAST_COIN_EXCHANGE = dict(symbols=[s for s in exchange["symbols"] if s["symbol"] in allowed])
    except (OSError, RuntimeError, KeyError, ValueError, TypeError, AttributeError):
        if LAST_COIN_EXCHANGE is None:
            raise
        print("exchangeInfo unavailable, retaining last verified crypto and gold list",flush=True)
    return LAST_COIN_EXCHANGE


def active_tickers(mode=DEFAULT_MODE, min_turnover=DEFAULT_TURNOVER, tracked=None):
    """Return selected perpetual contracts and transparent counts for each scan mode.

    ALL never silently filters low-volume symbols. Tracked symbols are retained
    outside the LIQUID/TOP80 cut, so potential->reached history is not lost.
    """
    validate_scan_options(mode, min_turnover)
    exchange=scanner_exchange()
    metadata=usdt_perpetual_metadata(exchange)
    available=set(metadata)
    if STREAM is not None:
        STREAM.set_symbols(available)
        if SPOT_FLOW is not None:SPOT_FLOW.set_futures_metadata(exchange)
        STREAM.set_alert_market(metadata)
        MOVE_WATCH.set_market(metadata)
        if R12 is not None:R12.set_market(metadata)
        listings={}
        for item in exchange.get('symbols',[]):
            try:
                stamp=int(item.get('onboardDate',0))
                if item.get('symbol') in available and 0<stamp<=int(time.time()*1000):
                    listings[item['symbol']]=stamp
            except (ValueError,TypeError,OverflowError):pass
        STREAM.set_listing_times(listings)
    tickers = request_market('/fapi/v1/ticker/24hr', {}, ttl=120)
    by_symbol = {}
    if not isinstance(tickers, list):
        raise RuntimeError('Format ticker 24h Binance tidak dikenali')
    for t in tickers:
        symbol = t.get('symbol')
        if symbol not in available:
            continue
        try:
            quote_volume = max(0, float(t['quoteVolume']))
            last = float(t.get('lastPrice', 0))
            pct24h = float(t.get('priceChangePercent', 0))
        except (KeyError, ValueError, TypeError):
            continue
        if not all(map(math.isfinite, (quote_volume, last, pct24h))) or last <= 0:
            continue
        by_symbol[symbol] = {
            'symbol': symbol, 'turnover24h': quote_volume, 'change24h': pct24h,
            'tickerAvailable': True,
        }
    # Missing 24h tickers are still scanned in ALL mode; candle history may
    # be insufficient, which gets counted as a per-symbol failure rather than hidden.
    all_tickers = [by_symbol.get(sym, {
        'symbol': sym, 'turnover24h': 0.0, 'change24h': None,
        'tickerAvailable': False,
    }) for sym in available]
    for row in all_tickers:
        row['_universe_size']=len(available)
        row['contractType']=metadata[row['symbol']]['contractType']
        row['underlyingType']=metadata[row['symbol']]['underlyingType']
        row['universeVersion']='COIN_XAU_PERP_V2' if COMPACT else 'USDT_PERP_ALL_V2'
    all_tickers.sort(key=lambda r:(-r['turnover24h'], r['symbol']))
    if mode == 'all':
        selected = list(all_tickers)
    elif mode == 'liquid':
        selected = [r for r in all_tickers if r['tickerAvailable'] and r['turnover24h'] >= min_turnover]
    else:
        selected = [r for r in all_tickers if r['tickerAvailable']][:80]
    eligible = len(selected)
    seen = {x['symbol'] for x in selected}
    extras = [r for r in all_tickers if r['symbol'] in (tracked or set()) and r['symbol'] not in seen]
    selected.extend(extras)
    return selected, {
        'universe': len(available), 'eligible': eligible,
        'missingTicker': len(available) - len(by_symbol),
        'trackedExtra': len(extras),
    }


def scan_symbol(ticker, is_tracked=False, cache_only=False, scan_now=None):
    """Closed candles only; OI intentionally optional and queried for classified rows."""
    symbol = ticker['symbol']
    now = int(time.time() * 1000) if scan_now is None else scan_now
    raw_sets={}
    for tf in ('5m','15m','1h','4h'):
        limit = WS_LIMIT[tf]
        if cache_only:
            candles=STREAM.candles(symbol,tf,limit-1,now,observed_at=now+GRACE_MS)
            if candles is None:raise ValueError('CACHE_GAP '+tf)
        else:
            candles=request_market('/fapi/v1/klines',{'symbol':symbol,'interval':tf,'limit':limit},ttl=140)
            if ARCHIVE is not None:ARCHIVE.warmup(symbol,tf,candles,int(time.time()*1000))
        raw_sets[tf]=candles
    raw=None;minute_error=None
    want_minute=OVERNIGHT or LIVE_FILTER!='BASELINE'
    if want_minute:
        try:
            if cache_only:
                raw=STREAM.candles(symbol,'1m',WS_LIMIT['1m']-1,now,observed_at=now+GRACE_MS)
                if raw is None:raise ValueError('CACHE_GAP 1m')
            else:
                raw=request_market('/fapi/v1/klines',{'symbol':symbol,'interval':'1m','limit':WS_LIMIT['1m']},ttl=30)
                if ARCHIVE is not None:ARCHIVE.warmup(symbol,'1m',raw,int(time.time()*1000))
        except Exception as exc:
            if any(t in str(exc).lower() for t in ('rate limit','http 429','http 418')):raise
            minute_error=str(exc)[:140]
    args=(raw_sets,raw,now,want_minute,minute_error)
    cpu_fallback=None;cpu_started=time.perf_counter()
    if cache_only and CPU_POOL is not None:
        cut=close_at(now,300000)
        micro_at=int(time.time()*1000)
        receipt=STREAM.receipt(symbol,'1m',cut)
        micro=STREAM.minute(symbol,cut,micro_at) if receipt is not None and receipt<=micro_at and 0<=micro_at-cut<=15000 else {}
        db_path=str(ARCHIVE.path) if ARCHIVE is not None else None
        breadth=None
        if ARCHIVE is not None:
            try:
                breadth=ARCHIVE.breadth_for(symbol,cut,ticker.get('_universe_size',0),ARCHIVE.breadth_returns(cut,micro_at,ticker.get('_universe_size',0)))
            except Exception:
                breadth={'sampleCount':0,'universeSize':ticker.get('_universe_size',0),'cutoff':cut}
        worker_args=(*args,symbol,ticker.get('_universe_size',0),db_path,micro,micro_at,LIVE_FILTER,breadth)
        try:result,evaluation,hybrid,selected,context_error,context_ms,worker_ms=CPU_POOL.submit(compute_full_scan,*worker_args).result()
        except BrokenProcessPool as exc:
            cpu_fallback=str(exc)[:140]
            result,evaluation,hybrid,selected,context_error,context_ms,worker_ms=compute_full_scan(*worker_args)
    else:
        result=compute_scan_math(*args)
        features=result['features'];i5=result['i5']
        features['derivatives'],features['breadth']={},{}
        context_error=None;context_started=time.perf_counter()
        if ARCHIVE is not None:
            try:
                features['derivatives'],features['breadth']=ARCHIVE.research_context(symbol,i5['time'],int(time.time()*1000),ticker.get('_universe_size',0))
            except Exception as exc:
                context_error=str(exc)[:140]
        if STREAM is not None:
            decision=int(time.time()*1000)
            receipt=STREAM.receipt(symbol,'1m',i5['time'])
            features['micro']=STREAM.minute(symbol,i5['time'],decision) if receipt is not None and receipt<=decision and 0<=decision-i5['time']<=15000 else {}
        else:features['micro']={}
        context_ms=1000*(time.perf_counter()-context_started)
        evaluation,hybrid,selected=evaluate_scan_features(features,LIVE_FILTER)
        worker_ms=result['calcMs']+context_ms
    cpu_elapsed=1000*(time.perf_counter()-cpu_started)
    features=result['features'];i5=result['i5'];t1=result['t1'];t4=result['t4']
    ret5=result['ret5'];ret15=result['ret15'];ret60=result['ret60'];atr_pct=result['atr_pct']
    threshold15=result['threshold15'];threshold60=result['threshold60'];vwap=result['vwap'];px=result['px']
    vratio=result['vratio'];rsi15=result['rsi15'];dist_ema=result['dist_ema']
    previous_rsi15=result['previous_rsi15'];reversal_rsi70=result['reversal_rsi70'];minute_error=result['minute_error']
    long_score = selected['UP']['score']
    short_score = selected['DOWN']['score']
    potential_up = selected['UP']['potential']
    potential_down = selected['DOWN']['potential']
    # OI intentionally not used to assign direction. It simply provides confirmation context.
    oi = {'available': False, 'reason': 'Hanya diambil untuk hasil terklasifikasi'}
    if STREAM is not None:
        d=features['derivatives']
        if d.get('oiDelta15') is not None:oi={'available':True,'delta15mPct':d['oiDelta15']}
    elif potential_up or potential_down or is_tracked:
        try:
            oi = interest_metrics(request_market('/futures/data/openInterestHist',
                {'symbol': symbol, 'period': '5m', 'limit': 15}, ttl=90))
        except Exception as e:
            oi = {'available': False, 'reason': str(e)[:140]}
    return {
        'symbol': symbol, 'contractType':ticker.get('contractType'), 'underlyingType':ticker.get('underlyingType'),
        'universeVersion':ticker.get('universeVersion'), 'potentialUp': bool(potential_up), 'potentialDown': bool(potential_down),
        'longScore': long_score, 'shortScore': short_score,
        'price': px, 'pct5m': ret5, 'pct15m': ret15, 'pct60m': ret60,
        'pct24h': ticker['change24h'], 'turnover24h': ticker['turnover24h'],
        'atr5mPct': atr_pct, 'trigger15mPct': threshold15, 'trigger60mPct': threshold60,
        'trend1h': t1, 'trend4h': t4, 'rsi15m': rsi15,
        'relVolume5m': vratio, 'ema15mDistancePct': dist_ema,
        'vwapBias': 'ABOVE' if vwap is not None and px > vwap else 'BELOW' if vwap is not None else 'N/A',
        'oi15mPct': oi.get('delta15mPct') if oi.get('available') else None,
        'oiAvailable': oi.get('available', False),
        'rsiPrevious15m': previous_rsi15, 'rsiReversalWatch': bool(reversal_rsi70),
        'oiNote': oi.get('reason') if not oi.get('available') else None,
        'lastClosed5m': i5['time'],
        'researchCandidates':evaluation['candidates'],
        'researchFeatures':features, 'filterBreakdown':evaluation['baseline'],
        'v2Breakdown':evaluation['v2'], 'liveFilter':LIVE_FILTER,
        'minuteError':minute_error, 'contextError':context_error,
        'r08Breakdown':evaluation['r08'], 'r09Breakdown':hybrid,
        'candleSource':STREAM.candle_source(symbol,'5m',i5['time']) if cache_only else 'rest',
        'volumePhase':evaluation['volumePhase'], 'vwapDistanceATR':evaluation['vwapDistanceATR'],
        'computedAt':int(time.time()*1000),
        'cpuCalcMs':result['calcMs'],'cpuElapsedMs':cpu_elapsed,'cpuFallback':cpu_fallback,
        'contextMs':context_ms,'workerMs':worker_ms,
        '_recent5m':result['recent5m'],
    }


def promotion_candidates(rows, now_ms=None, quote_prices=None, diagnostics=None):
    """Rank eligible fresh candidates; record one mutually exclusive reason per direction."""
    now_ms=int(time.time()*1000) if now_ms is None else now_ms
    quote_prices=quote_prices or {}
    counts={} if diagnostics is None else diagnostics
    candidates=[]
    for r in rows:
        reasons={}
        for direction,flag,score in (('UP',r.get('potentialUp'),r.get('longScore',0)),
                                     ('DOWN',r.get('potentialDown'),r.get('shortScore',0))):
            closed=r.get('lastClosed5m') or 0
            px=r.get('price');quote=quote_prices.get(r['symbol'])
            if not flag:reason='NO_SETUP'
            elif (r.get('turnover24h') or 0)<PROMOTION_MIN_TURNOVER:reason='LOW_TURNOVER'
            elif closed>now_ms or now_ms-closed>FRESH_CANDLE_MS:reason='STALE_CANDLE'
            elif not px or not quote or quote<=0:reason='NO_FRESH_QUOTE'
            else:
                chase=100*(quote/px-1)*(1 if direction=='UP' else -1)
                if chase>MAX_CHASE_PCT:reason='CHASE'
                elif chase < -max(.40,r['atr5mPct']):reason='ADVERSE'
                else:
                    reason='ELIGIBLE'
                    candidates.append((int(score),r.get('turnover24h') or 0,direction,r))
            reasons[direction]=reason
            counts[reason]=counts.get(reason,0)+1
        if diagnostics is not None:r['promotionReasons']=reasons
    candidates.sort(key=lambda e:(-e[0],-e[1],e[3]['symbol'],e[2]))
    return candidates


def latest_quotes(symbols=None):
    """Binance bulk lightweight current price endpoint; quote only, not fill."""
    if STREAM is not None:
        result=STREAM.prices(symbols,int(time.time()*1000))
        # Never use stale WS prices. REST fallback only when a requested quote is absent.
        if symbols is not None and set(symbols)<=set(result):return result
    response = request_market('/fapi/v1/ticker/price', {}, ttl=15)
    if not isinstance(response, list):
        raise RuntimeError('Harga terkini bulk tidak tersedia')
    keep = None if symbols is None else set(symbols)
    result = {}
    for t in response:
        sym = t.get('symbol')
        if keep is not None and sym not in keep:
            continue
        try:
            result[sym] = float(t['price'])
        except (KeyError,ValueError,TypeError):
            pass
    return result


def _same_generation(generation):
    with SCAN_LOCK:
        return generation == SCAN_STATE['generation']


def scan_cached_universe(generation,tickers,tracked,scan_now):
    """Submit all ready coins; publish completed groups without a whole-market barrier."""
    started=time.perf_counter()
    cold=[];cache_miss={};window_statuses={}
    for t in tickers:
        symbol=t['symbol']
        status=window_statuses[symbol]={}
        for tf in ('5m','15m','1h','4h'):
            status[tf]=STREAM.window_status(symbol,tf,WS_LIMIT[tf]-1,scan_now,scan_now+GRACE_MS)
        first=next((tf for tf,v in status.items() if v['reason']!='READY'),None)
        if first:
            cold.append(symbol);cache_miss[first]=cache_miss.get(first,0)+1
    cold_set=set(cold)
    cut=close_at(scan_now,300000)
    # Reuse only the same decision inputs. A changed turnover can cross the
    # promotion minimum, and breadth depends on the size of the universe.
    by_symbol = {t['symbol']: t for t in tickers}
    for sym, row in list(SCAN_REUSE.items()):
        ticker = by_symbol.get(sym)
        if (not ticker or row.get('lastClosed5m') != cut or row.get('liveFilter') != LIVE_FILTER
                or row.get('researchFeatures', {}).get('breadth', {}).get('universeSize', ticker.get('_universe_size')) != ticker.get('_universe_size')
                or (row.get('turnover24h', 0) >= PROMOTION_MIN_TURNOVER) != (ticker['turnover24h'] >= PROMOTION_MIN_TURNOVER)):
            del SCAN_REUSE[sym]
        else:
            SCAN_REUSE[sym] = dict(row, turnover24h=ticker['turnover24h'], pct24h=ticker.get('change24h'))
    eligible=[t for t in tickers if t['symbol'] not in cold_set]
    reused=[SCAN_REUSE[t['symbol']] for t in eligible if t['symbol'] in SCAN_REUSE]
    ready=[t for t in eligible if t['symbol'] not in SCAN_REUSE]
    with SCAN_LOCK:
        SCAN_STATE.update(cacheSkipped=len(cold),cacheSkippedSymbols=cold,processed=len(cold)+len(reused),rows=list(reused),reused=len(reused),
            computed=0,phase='COMPUTE',phaseMetrics={'cacheFirstMissingTf':cache_miss},message='Analisis paralel seluruh cache siap',progressAt=int(time.time()*1000))
    cache_ms=1000*(time.perf_counter()-started)
    results=[];pending_rows=[];published=list(reused)
    metrics={'cacheCheckMs':cache_ms,'computeWallMs':0.,'dbLockWaitMs':0.,'dbBatchMs':0.,'researchStageMs':0.,'promotion':{},'publishBatches':0,'cacheFirstMissingTf':cache_miss,'reused':len(reused)}
    compute_started=time.perf_counter();batch_started=None
    def publish():
        nonlocal batch_started
        if not pending_rows:return
        batch=list(pending_rows);pending_rows.clear();batch_started=None
        with SCAN_LOCK:SCAN_STATE.update(phase='PUBLISH',message='Ranking Top 10 dan simpan hasil',progressAt=int(time.time()*1000))
        try:
            rows,db_metrics=STORE.refresh_ranked_batch([r for r,_ in batch],promotion_candidates,STREAM.prices)
            for key in ('dbLockWaitMs','dbBatchMs'):metrics[key]+=db_metrics[key]
            for key,n in db_metrics['promotion'].items():metrics['promotion'][key]=metrics['promotion'].get(key,0)+n
            metrics['publishBatches']+=1
            published.extend(rows)
            with SCAN_LOCK:SCAN_STATE['rows']=list(published)
        except Exception as exc:
            metrics['publicationErrors']=metrics.get('publicationErrors',0)+1
            for r,_ in batch:
                r['promotionReasons']={d:'PUBLICATION_ERROR' for d in ('UP','DOWN') if r.get('potentialUp' if d=='UP' else 'potentialDown')}
            with SCAN_LOCK:SCAN_STATE['errors'].append('Publication failed: '+str(exc)[:200])
        with SCAN_LOCK:
            SCAN_STATE.update(phase='COMPUTE',phaseMetrics=dict(metrics),progressAt=int(time.time()*1000))
    # Submit everything first, but publish completed groups promptly. A slow
    # symbol must not hold every valid candidate until its candle expires.
    with ThreadPoolExecutor(max_workers=min(64,max(8,SCAN_CPU_WORKERS*2))) as executor:
        futures={executor.submit(scan_symbol,t,t['symbol'] in tracked,True,scan_now):t['symbol'] for t in ready}
        outstanding=set(futures)
        while outstanding:
            done,outstanding=wait(outstanding,timeout=.5,return_when=FIRST_COMPLETED)
            for future in done:
                if not _same_generation(generation):return
                errors=[]
                try:
                    row=future.result();record=(row,row.get('computedAt') or int(time.time()*1000))
                    results.append(record);pending_rows.append(record)
                    if batch_started is None:batch_started=time.monotonic()
                    for field,label in (('minuteError','1m'),('contextError','context'),('cpuFallback','CPU fallback')):
                        if row.get(field):errors.append(row['symbol']+': '+label+' '+str(row[field]))
                except Exception as exc:errors.append(futures[future]+': '+str(exc))
                with SCAN_LOCK:
                    SCAN_STATE['processed']+=1
                    SCAN_STATE['computed']=len(results)
                    SCAN_STATE['progressAt']=int(time.time()*1000)
                    SCAN_STATE['errors'].extend(errors)
            if batch_started is not None and (not outstanding or time.monotonic()-batch_started>=PUBLISH_WINDOW_SECONDS):publish()
        publish()
    metrics['computeWallMs']=1000*(time.perf_counter()-compute_started)
    # Durable research queue uses actual feature completion, not publication time.
    with SCAN_LOCK:
        SCAN_STATE.update(phase='STAGE_RESEARCH',message='Simpan antrean penelitian',progressAt=int(time.time()*1000))
    if RUNTIME:RUNTIME.beat('scan-pipeline',phase='STAGE_RESEARCH',**metrics)
    stage_started=time.perf_counter()
    try:
        if HISTORY is not None:HISTORY.stage_scan(results)
        # Only deduplicate after both publication and durable research staging succeed.
        for row in published:
            if row.get('lastClosed5m')==cut and row.get('turnover24h',0)>0 and not row.get('minuteError') and not row.get('contextError') and 'NO_FRESH_QUOTE' not in row.get('promotionReasons',{}).values():
                SCAN_REUSE[row['symbol']]=row
    except Exception as exc:
        with SCAN_LOCK:SCAN_STATE['errors'].append('Research queue: '+str(exc)[:150])
    metrics['researchStageMs']=1000*(time.perf_counter()-stage_started)
    metrics['contextSumMs']=sum(r.get('contextMs',0) for r,_ in results)
    coin_reasons={r['symbol']:{d:v for d,v in r.get('promotionReasons',{}).items() if v!='NO_SETUP'} for r,_ in results if r.get('potentialUp') or r.get('potentialDown')}
    with SCAN_LOCK:SCAN_STATE['promotionCoinReasons']=coin_reasons
    with SCAN_LOCK:SCAN_STATE['phaseMetrics']=metrics
    print('[SCAN] Computed',len(results),'/',len(tickers),'cache skipped',len(cold),'in %.2fs'%(metrics['computeWallMs']/1000),flush=True)
    print('[SCAN] Promotion:',metrics['promotion'],'DB wait %.2fs; publish %.2fs'%(metrics['dbLockWaitMs']/1000,metrics['dbBatchMs']/1000),flush=True)
    if RUNTIME:RUNTIME.beat('scan-pipeline',phase='DONE',**metrics)
    if RECOVERY_AUDIT is not None:
        try:
            with STREAM.lock:finals={tf:dict(v) for tf,v in STREAM.final_counts.items()}
            RECOVERY_AUDIT.scan(cut,scan_now+GRACE_MS,window_statuses,len(published),
                                finals=finals,dispatch=RECOVERY_PACER.snapshot())
        except (OSError,ValueError,TypeError) as exc:
            print('Candle recovery audit:',str(exc)[:160],flush=True)


def scan_job(generation, mode, min_turnover):
    try:
        tracked = set() if STREAM is not None and mode=='all' else STORE.active_symbols()
        research_pending = set() if HISTORY is None or (STREAM is not None and mode=='all') else HISTORY.pending_symbols(int(time.time()*1000))
        tickers, info = active_tickers(mode, min_turnover, tracked | research_pending)
        with SCAN_LOCK:
            if generation != SCAN_STATE['generation']:
                return
            SCAN_STATE['total'] = len(tickers)
            SCAN_STATE.update(info)
            SCAN_STATE['message'] = 'Memindai pair dalam batch, prioritaskan volume besar'
        if not tickers:
            raise RuntimeError('Tidak ditemukan pair USDT perpetual sesuai mode filter.')

        # Compact 3+3 scores are produced by the minute worker. This pass only
        # refreshes universe/ticker metadata; never run R8 promotion in compact mode.
        if COMPACT and STREAM is not None:
            with SCAN_LOCK:
                SCAN_STATE.update(rows=tickers, processed=len(tickers), computed=0, phase='UNIVERSE_READY')
            return
        # In WS mode the live pass never waits on per-symbol REST history.
        if STREAM is not None:
            scan_now=int(time.time()*1000)-GRACE_MS
            scan_cached_universe(generation,tickers,tracked,scan_now)
            return
        # Limited batches avoid flooding futures kline endpoints when ALL is
        # selected. Rate-limit errors interrupt the remaining cycle for safety.
        stop_for_limit = False
        eligible_rows = []  # rolling pool of fresh potential setups
        recent_candles = {}
        with ThreadPoolExecutor(max_workers=SCAN_MAX_WORKERS) as executor:
            for offset in range(0, len(tickers), SCAN_BATCH_SIZE):
                if not _same_generation(generation):
                    return
                started_batch = time.monotonic()
                batch = tickers[offset:offset+SCAN_BATCH_SIZE]
                futures = {executor.submit(scan_symbol,t,t['symbol'] in tracked):t['symbol'] for t in batch}
                for future in as_completed(futures):
                    if not _same_generation(generation):
                        return
                    try:
                        res = future.result()
                        # Advance existing journeys, but don't flood active tab with
                        # first-come events: rank across completed batch candidates.
                        recent_candles[res['symbol']] = res['_recent5m']
                        if res.get('cpuFallback'):
                            with SCAN_LOCK:SCAN_STATE['errors'].append(res['symbol']+': CPU pool fallback '+res['cpuFallback'])
                        if res.get('minuteError'):
                            with SCAN_LOCK:
                                SCAN_STATE['errors'].append(res['symbol']+': '+res['minuteError'])
                        if res.get('contextError'):
                            with SCAN_LOCK:
                                SCAN_STATE['errors'].append(res['symbol']+': context '+res['contextError'])
                        # Ledger records all rules independently of Top10 ranking or journey rotation.
                        # Failure is visible but must not corrupt production tracking.
                        try:
                            if HISTORY is not None:HISTORY.record_and_evaluate(res, res['_recent5m'], int(time.time()*1000))
                        except Exception as history_error:
                            with SCAN_LOCK:
                                SCAN_STATE['errors'].append('Research ledger: '+str(history_error)[:150])
                        res = STORE.refresh(res, res['_recent5m'], allow_new=False)
                        if res.get('potentialUp') or res.get('potentialDown'):
                            eligible_rows.append(res)
                        error = None
                    except Exception as exc:
                        res = None
                        error = '%s: %s' % (futures[future], str(exc))
                        if any(term in str(exc).lower() for term in ('rate limit', 'http 429', 'http 418')):
                            stop_for_limit = True
                    with SCAN_LOCK:
                        if generation != SCAN_STATE['generation']:
                            return
                        SCAN_STATE['processed'] += 1
                        SCAN_STATE['progressAt'] = int(time.time()*1000)
                        if res:
                            SCAN_STATE['rows'].append(res)
                        if error:
                            SCAN_STATE['errors'].append(error)
                if stop_for_limit:
                    with SCAN_LOCK:
                        SCAN_STATE['errors'].append('Rate limit Binance terdeteksi; siklus scan dihentikan untuk melindungi koneksi API.')
                    break
                # Promote highest scores seen SO FAR (rolling Top 10).
                # Fresh quote check stops misleading old candle entries.
                try:
                    wanted={r['symbol'] for r in eligible_rows}
                    quotes=latest_quotes(wanted)
                    for score, turnover, direction, candidate in promotion_candidates(eligible_rows, quote_prices=quotes):
                        sym = candidate['symbol']
                        if STORE.activate_top_candidate(candidate, recent_candles[sym], direction):
                            match = next(iter(STORE.latest_rows(symbol=sym)),None)
                            with SCAN_LOCK:
                                if generation==SCAN_STATE['generation'] and match:
                                    for i, prior in enumerate(SCAN_STATE['rows']):
                                        if prior['symbol']==sym:
                                            SCAN_STATE['rows'][i]=match
                                            break
                except Exception as exc:
                    with SCAN_LOCK:
                        SCAN_STATE['errors'].append('Peringatan ranking/kutipan: '+str(exc)[:120])
                # Track the signal journeys already found while scanning the
                # next batch; no need for the browser to stay open.
                if offset + SCAN_BATCH_SIZE < len(tickers):
                    remaining = SCAN_BATCH_INTERVAL - (time.monotonic() - started_batch)
                    if remaining > 0:
                        time.sleep(remaining)
    except Exception as exc:
        with SCAN_LOCK:
            if generation == SCAN_STATE['generation']:
                SCAN_STATE['errors'].append('Scanner: ' + str(exc))
    finally:
        audit=None
        with SCAN_LOCK:
            if generation == SCAN_STATE['generation']:
                SCAN_STATE['running'] = False
                SCAN_STATE['completedAt'] = int(time.time()*1000)
                stopped = SCAN_STATE['processed'] < SCAN_STATE['total']
                SCAN_STATE['message'] = ('Scan terhenti sebelum selesai' if stopped else
                    ('Pemulihan cache: belum ada pair siap dianalisis' if not SCAN_STATE['rows'] else 'Scan selesai (sebagian menunggu cache)') if SCAN_STATE.get('cacheSkipped') else
                    'Scan selesai' if SCAN_STATE['rows'] else 'Tidak ada data berhasil dianalisis')
                audit={k:SCAN_STATE.get(k) for k in ('startedAt','completedAt','universe','total','processed','cacheSkipped','cacheSkippedSymbols','mode','errors')}
                audit['successful']=len(SCAN_STATE['rows'])
                audit['computed']=SCAN_STATE.get('computed',audit['successful']) if STREAM is not None else audit['successful']
                audit['reused']=SCAN_STATE.get('reused',0)
                audit['phaseMetrics']=dict(SCAN_STATE.get('phaseMetrics',{}))
                audit['promotionCoinReasons']=SCAN_STATE.get('promotionCoinReasons',{})
                audit['universeVersion']='USDT_PERP_ALL_V2'
                SCAN_STATE['phase']='DONE'
                audit['cpuWorkers']=SCAN_CPU_WORKERS if CPU_POOL is not None else 0
                audit['cpuCalcMs']=sum(r.get('cpuCalcMs',0) for r in SCAN_STATE['rows'] if (r.get('computedAt') or 0)>=(audit['startedAt'] or 0))
                audit['cpuElapsedMs']=sum(r.get('cpuElapsedMs',0) for r in SCAN_STATE['rows'] if (r.get('computedAt') or 0)>=(audit['startedAt'] or 0))
                audit['cpuFallbacks']=sum(bool(r.get('cpuFallback')) for r in SCAN_STATE['rows'])
                audit['failed']=max(0,audit['processed']-audit['successful']-(audit['cacheSkipped'] or 0))
                SCAN_STATE['failed']=audit['failed']
        if audit and audit['startedAt']:
            try:
                if HISTORY is not None:HISTORY.record_scan_cycle(audit['startedAt'],audit['completedAt'],audit)
            except Exception as exc:print('Scan cycle audit:',str(exc)[:150],flush=True)


def _saved_visible(rows, mode, min_turnover):
    """Choose already scanned rows without pretending they belong to a new scan."""
    ranked = sorted(rows, key=lambda r:-(r.get('turnover24h') or 0))
    if mode == 'all':
        chosen = ranked
    elif mode == 'liquid':
        chosen = [r for r in ranked if (r.get('turnover24h') or 0) >= min_turnover]
    else:
        chosen = ranked[:80]
    # Always retain rows with ongoing/completed signal journeys in any mode.
    keep = {r['symbol'] for r in chosen}
    return [r for r in ranked if r['symbol'] in keep or r.get('categories')]


def schedule_scan(mode=DEFAULT_MODE, min_turnover=DEFAULT_TURNOVER, force=False, *, background=False):
    global SCAN_THREAD
    now_ms = int(time.time()*1000)
    with SCAN_LOCK:
        # Read the pending selection and start the next job under the same lock.
        # A scheduler tick must not overwrite a newer browser request.
        if background:
            mode, min_turnover = SCAN_STATE['requestedMode'], SCAN_STATE['requestedMinTurnover']
        validate_scan_options(mode, min_turnover)
        if OVERNIGHT:
            mode = 'all'
        SCAN_STATE['requestedMode'] = mode
        SCAN_STATE['requestedMinTurnover'] = min_turnover
        running = SCAN_STATE['running']
        new_filters = (mode, min_turnover if mode == 'liquid' else None) != (
            SCAN_STATE['mode'], SCAN_STATE['minTurnover'] if SCAN_STATE['mode'] == 'liquid' else None)
        elapsed = now_ms - (SCAN_STATE['completedAt'] or 0)
        started_age = now_ms - (SCAN_STATE['startedAt'] or 0)
        new_ws_bar=STREAM is not None and close_at(now_ms-GRACE_MS,300000) > close_at((SCAN_STATE['startedAt'] or 0)-GRACE_MS,300000)
        need_start = (not running and (SCAN_STATE['completedAt'] is None or new_filters or new_ws_bar
                                      or elapsed >= SCAN_REFRESH_MS or (STREAM is not None and SCAN_STATE.get('cacheSkipped',0)>0 and elapsed>=30000) or (force and started_age >= 60000)))
        if need_start and not DRAIN_REQUEST.is_set():
            SCAN_STATE.update({
                'running': True, 'rows': [], 'processed': 0, 'total': 0, 'eligible': 0,
                'universe': 0, 'missingTicker': 0, 'trackedExtra': 0,
                'errors': [], 'cacheSkipped':0,'cacheSkippedSymbols':[], 'computed':0,'reused':0,'failed':0,'phase':'UNIVERSE','phaseMetrics':{},'promotionCoinReasons':{}, 'startedAt': now_ms, 'progressAt':now_ms, 'completedAt': None,
                'mode': mode, 'minTurnover': min_turnover,
                'generation': SCAN_STATE['generation']+1,
                'message': 'Mengambil daftar USDT perpetual Binance',
            })
            job = threading.Thread(target=scan_job, args=(SCAN_STATE['generation'],mode,min_turnover), daemon=True)
            SCAN_THREAD=job
            job.start()
        # Return a shallow immutable-by-convention snapshot without SQLite I/O.
        state=dict(SCAN_STATE,rows=list(SCAN_STATE['rows']),errors=list(SCAN_STATE['errors']))
        return state,new_filters and not need_start,mode,now_ms


def read_scanner(mode=DEFAULT_MODE, min_turnover=DEFAULT_TURNOVER, force=False, *, preset='futures'):
    if PAPER is not None and preset in ('futures','experimental','spot'):
        board=PAPER.dashboard(preset,int(time.time()*1000))
        if preset=='futures':
            # Quotes may refresh between decisions. Never edit logged scores or entry plans.
            with SCAN_LOCK:
                tickers={r['symbol']:r for r in SCAN_STATE['rows']}
            with STREAM.lock:
                quotes=dict(STREAM.quotes)
            item=board['boards'][0]
            live=[]
            for row in item['rows']:
                ticker=tickers.get(row['symbol'],{})
                price,stamp=quotes.get(row['symbol'],(None,None))
                live.append(dict(row,livePrice=price,quoteAt=stamp,
                                 pct24h=ticker.get('change24h',ticker.get('pct24h')),
                                 turnover24h=ticker.get('turnover24h')))
            item['rows']=live
            board.update(total=item['total'],successful=item['scored'])
        return board
    if preset not in ('futures', 'experimental'):
        raise ValueError('Unknown dashboard preset')
    state,new_filters,mode,now_ms=schedule_scan(mode,min_turnover,force)
    from scanner.forward import high_moves
    movers=high_moves(STREAM,now_ms) if preset=='futures' else None
    if COMPACT or preset == 'experimental':
        # Preserve dashboard contract with current 3+3 observations and actual evaluated outcomes.
        quotes = {}
        if STREAM is not None:
            with STREAM.lock:
                quotes = dict(STREAM.quotes)
        rows = []
        for row in state['rows']:
            # Legacy scanner rows can contain R8 scores and journeys. Share only market fields.
            market = {k: row[k] for k in ('symbol', 'turnover24h', 'underlyingType', 'contractType',
                                          'exchange', 'livePrice', 'quoteAt') if k in row}
            market['pct24h'] = row.get('change24h', row.get('pct24h'))
            if row['symbol'] in quotes:
                market['livePrice'], market['quoteAt'] = quotes[row['symbol']]
            rows.append(market)
        scores = EXPERIMENTAL if preset == 'experimental' else FUTURES_SCORE
        if STREAM is None:
            scores = {'status': 'WEBSOCKET_OFF'}
        observed = scores.get('observedAt', 0)
        total = len(rows)
        rows, signals = experimental.dashboard_rows(rows, scores, now_ms)
        ready = sum('mtfScore' in row for row in rows)
        return dict(engine='3+3', preset=preset, highMove=movers, formula=scores.get('formula'), counts=scores.get('counts'),
                    researchReady=bool(scores.get("profile")),
                    status=scores.get('status'), rows=rows, signals=signals, activeSignals=len(signals), activeLimit=3,
                    running=state['running'], mode=mode, total=total, universe=state['universe'] or total,
                    processed=total if observed else 0, successful=ready, cacheSkipped=max(0,total-ready),
                    completedAt=observed or None, startedAt=state['startedAt'],
                    errors=state['errors'][:10], errorCount=len(state['errors']),
                    message='Skor 3+3 dari candle tertutup', phase=state.get('phase'))
    fresh = state['rows']
    from_disk,active = STORE.dashboard_snapshot(now_ms)
    # While the scan progresses, snapshots may be up to 36h old: explicitly
    # mark them stale, never mistake them for fresh candle data.
    visible_disk = _saved_visible(from_disk, state['mode'], state['minTurnover'])
    # Quote watcher updates can be newer than the full scanner result; use
    # persisted quote+journey when its quote timestamp is newer than the row.
    persisted = {x['symbol']: x for x in visible_disk}
    combined = []
    for x in fresh:
        cached = persisted.pop(x['symbol'], None)
        if cached and (cached.get('quoteAt') or 0) > (x.get('quoteAt') or 0):
            combined.append(dict(cached))
        elif cached:
            combined.append(dict(x,journeys=cached['journeys'],categories=cached['categories'],category=cached['category']))
        else:
            combined.append(dict(x))
    combined.extend(dict(x, stale=True) for x in persisted.values())
    # Limit display only; do not terminate journeys outside Top 10.
    ranked=sorted(active,key=lambda e:(-e['lastScore'],e['startedAt'],e['id']))
    top=ranked[:ACTIVE_LIMIT];top_ids={e['id'] for e in top}
    for row in combined:
        all_events=row.get('journeys',[])
        row['trackedOutsideTop']=any(e['status']=='PENDING' and e['id'] not in top_ids for e in all_events)
        row['journeys']=[e for e in all_events if e['status']!='PENDING' or e['id'] in top_ids]
        row['categories']=STORE._categories(row['journeys'])
        row['category']=row['categories'][0] if row['categories'] else 'NETRAL'
    pending = state['running'] and new_filters
    return {
        'running': state['running'], 'rows': combined, 'highMove': movers,
        'activeSignals': len(top), 'activeLimit': ACTIVE_LIMIT,
        'trackedSignals':len(active),'trackingLimit':TRACKING_LIMIT,'signals': top,
        'processed': state['processed'], 'total': state['total'],
        'successful': len(fresh), 'computed':state.get('computed',len(fresh)) if STREAM is not None else len(fresh),
        'phase':state.get('phase'),'phaseMetrics':state.get('phaseMetrics',{}),
        'updatePending':DRAIN_REQUEST.is_set(),
        'reused':state.get('reused',0),
        'failed': max(0,state['processed'] - (state.get('computed',len(fresh))+state.get('reused',0) if STREAM is not None and state['running'] else len(fresh))-state.get('cacheSkipped',0)),
        'cacheSkipped':state.get('cacheSkipped',0),'cacheSkippedSymbols':state.get('cacheSkippedSymbols',[]),
        'eligible': state['eligible'], 'universe': state['universe'],
        'missingTicker': state['missingTicker'], 'trackedExtra': state['trackedExtra'],
        'errors': state['errors'][:10], 'errorCount': len(state['errors']),
        'startedAt': state['startedAt'], 'completedAt': state['completedAt'],
        'mode': state['mode'], 'requestedMode': mode, 'configPending': pending,
        'minTurnover': state['minTurnover'], 'requestedMinTurnover': min_turnover,
        'message': state['message'],
        'source': 'Binance USD-M Futures public API',
        'categories': list(CATEGORIES),
        'tracking': 'SQLite: status Sudah memerlukan sinyal Potensi lebih dulu dan candle berikutnya',
        'scoring': 'Aturan heuristik, bukan probabilitas atau sinyal tervalidasi',
    }


USDT_MARKETS = {
    "IDR": ("Indodax", "https://indodax.com/api/trades/usdtidr"),
    "USD": ("Coinbase", "https://api.exchange.coinbase.com/products/USDT-USD/trades?limit=100"),
    "BTC": ("Binance Spot", "https://api.binance.com/api/v3/trades?symbol=BTCUSDT&limit=100"),
}
USDT_CACHE = {}
USDT_LOCK = threading.Lock()
TRACKER_CLOCK_SKEW_MS = 2000  # Small exchange/local clock offset; preserve source timestamp.


def usdt_trades(currency):
    from datetime import datetime
    _, endpoint = USDT_MARKETS[currency]
    with urlopen(Request(endpoint, headers={"User-Agent": "ScalpRadar/0.5"}), timeout=4) as response:
        trades = json.load(response)
    if not isinstance(trades, list) or not trades:
        raise ValueError("empty feed")
    points = []
    for trade in trades[:100]:
        if currency == "IDR":
            stamp, sequence = int(trade["date"])*1000, int(trade["tid"])
        elif currency == "BTC":
            stamp, sequence = int(trade["time"]), int(trade["id"])
        else:
            stamp = int(datetime.fromisoformat(trade["time"].replace("Z", "+00:00")).timestamp()*1000)
            sequence = int(trade["trade_id"])
        price = float(trade["price"])
        if not math.isfinite(price) or price <= 0 or not 0 < stamp <= time.time()*1000 + TRACKER_CLOCK_SKEW_MS:
            raise ValueError("invalid trade")
        points.append((stamp, sequence, price))
    return [[stamp, price] for stamp, _, price in sorted(points)]


def usdt_tracker():
    # Demand only. One shared refresh for all dashboards, no background collector.
    with USDT_LOCK:
        if time.monotonic() >= USDT_CACHE.get("next", 0):
            with ThreadPoolExecutor(max_workers=len(USDT_MARKETS)) as pool:
                pending = {k: pool.submit(usdt_trades, k) for k in USDT_MARKETS}
                for key, future in pending.items():
                    try:
                        points = future.result()
                        previous = USDT_CACHE.get(key, {}).get("points")
                        if previous and points[-1][0] < previous[-1][0]:
                            raise ValueError("older feed")
                        USDT_CACHE[key] = dict(points=points, error=None)
                    except Exception as exc:
                        USDT_CACHE.setdefault(key, {"points": []})["error"] = type(exc).__name__
            USDT_CACHE["next"] = time.monotonic() + 60
        now = int(time.time()*1000)
        markets = {}
        for key, (source, _) in USDT_MARKETS.items():
            feed = USDT_CACHE[key]
            points = feed["points"]
            stamp, price = points[-1] if points else (None, None)
            change = (price / points[0][1] - 1)*100 if len(points) > 1 else None
            status = "OFFLINE" if feed["error"] else "FRESH" if -TRACKER_CLOCK_SKEW_MS <= now-stamp <= 180000 else "STALE"
            markets[key] = dict(feed, source=source, status=status, at=stamp, price=price, changePct=change)
        return dict(asOf=now, markets=markets)


AUDIT_LOCK=threading.Lock()

class Handler(BaseHTTPRequestHandler):
    def audit_view(self,route):
        from tools import paper_export as ex
        if not AUDIT_LOCK.acquire(False):return self._reply(429,b'{}','application/json')
        try:
            q={k:v[0] for k,v in parse_qs(route.query,max_num_fields=12).items()}
            now=int(time.time()*1000)
            if route.path in ('/api/data.csv','/api/entry-data'):
                preset=q.get('preset','futures')
                snap=EXPERIMENTAL if preset=='experimental' else FUTURES_SCORE
                revision=profile=None
                if not PAPER and COMPACT and 'formula' in snap:
                    from scanner.episodes import profile_id
                    from scanner.screening_history import evaluation_revision
                    revision=evaluation_revision(snap['formula'])
                    profile=profile_id(snap.get('profile'))
                rows=ex.data_rows(PAPER.history if PAPER else SCREEN_HISTORY,PAPER,preset,revision,profile,now,ex.page_number(q),
                                  limit=100 if route.path=='/api/entry-data' else ex.CSV_LIMIT)
                if route.path=='/api/entry-data':
                    return self._reply(200,json.dumps(dict(enabled=False,liveOnly=PAPER.home,
                        episodes=rows[:100]),allow_nan=False).encode(),'application/json')
                fields=ex.DATA_FIELDS
            else:
                root=getattr(PAPER,'learning',None) if not getattr(PAPER,'home',True) else None
                result=ex.calibration(root,q,now)
                if route.path=='/api/calibration':
                    return self._reply(200,json.dumps(result,allow_nan=False).encode(),'application/json')
                rows=result['rows']
                fields=ex.AUDIT_FIELDS
            if not rows:return self._reply(204,b'','text/csv')
            data=ex.csv_bytes(rows[:ex.CSV_LIMIT],fields)
            self.send_response(200)
            self.send_header('Content-Type','text/csv; charset=utf-8')
            self.send_header('Content-Disposition','attachment; filename="'+route.path.split('/')[-1]+'"')
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Next-Page',str(int(len(rows)>ex.CSV_LIMIT)))
            self.send_header('Content-Length',str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (ValueError,TypeError,KeyError,StopIteration,IndexError,OverflowError,OSError,EOFError,ex.sqlite3.Error,ex.zlib.error):
            self._reply(422,b'{"error":"Data tidak tersedia atau belum terverifikasi"}','application/json')
        finally:AUDIT_LOCK.release()

    def _reply(self, code, content, ctype):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if len(content) > 16_384 and ctype.startswith('application/json'):
            self.send_header('Vary', 'Accept-Encoding')
            if 'gzip' in self.headers.get('Accept-Encoding', '').lower().replace(' ', '').split(','):
                content = gzip.compress(content, compresslevel=1)
                self.send_header('Content-Encoding', 'gzip')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        route = urlparse(self.path)
        if route.path in ('/', '/index.html'):
            from office_release import web_file
            page=web_file(ROOT,'index.html')
            if PAPER is not None:
                body=b'<body class="paper" data-pipeline="native">' if getattr(PAPER,'ephemeral',False) else b'<body class="paper">'
                page=page.replace(b'<body>',body)
            self._reply(200, page, 'text/html; charset=utf-8')
        elif route.path == '/manifest.webmanifest':
            self._reply(200, (ROOT/'manifest.webmanifest').read_bytes(), 'application/manifest+json')
        elif route.path == '/ui.js':
            from office_release import web_file
            data=web_file(ROOT,'ui.js',parse_qs(route.query).get('v',[None])[0])
            if data is None:self._reply(409,b'location.reload()', 'text/javascript; charset=utf-8')
            else:self._reply(200,data, 'text/javascript; charset=utf-8')
        elif route.path == '/api/office-status':
            from office_release import dashboard
            self._reply(200,json.dumps(dashboard(ROOT.parent) if ROOT.name.lower()=='main' else {'enabled':False},allow_nan=False).encode(),'application/json')
        elif route.path == '/sw.js':
            self._reply(200, (ROOT/'sw.js').read_bytes(), 'text/javascript; charset=utf-8')
        elif route.path == '/icon.png':
            self._reply(200, (ROOT/'icon.png').read_bytes(), 'image/png')
        elif route.path == '/api/live-config':
            self._reply(200,json.dumps({'enabled':bool(PUBLISHER and PUBLISHER.process.is_alive()),'port':PUBLISH_PORT,
                'adaptiveDepth':ADAPTIVE_DEPTH.status() if ADAPTIVE_DEPTH else {'enabled':False}}).encode(),'application/json')
        elif route.path == '/api/hybrid-v3-validation':
            self._reply(200,json.dumps(trial_status(ROOT),allow_nan=False).encode(),'application/json')
        elif route.path == '/api/health':
            self._reply(200, json.dumps({'ok':True,'version':'0.5','storage':'SQLite','activeTracked':len(STORE.active_symbols())}).encode(), 'application/json')
        elif route.path == '/api/runtime':
            self._reply(200,json.dumps(dict(RUNTIME.status(),scan={k:SCAN_STATE.get(k) for k in ('running','progressAt','processed','total','startedAt','cacheSkipped','cacheSkippedSymbols','computed','reused','failed','phase','phaseMetrics')},restCooldownSeconds=REST_GUARD.remaining(),stream=STREAM.status() if STREAM else None) if RUNTIME else {'enabled':False}).encode(),'application/json')
        elif route.path == '/api/radar/r11':
            self._reply(200,json.dumps(R11.status() if R11 else {'enabled':False},allow_nan=False).encode(),'application/json')
        elif route.path == '/api/radar/r111':
            self._reply(200,json.dumps(R111.status() if R111 else {'enabled':False},allow_nan=False).encode(),'application/json')
        elif route.path == '/api/research/r111':
            self._reply(200,json.dumps(R111.report() if R111 else {'enabled':False},allow_nan=False).encode(),'application/json')
        elif route.path == '/api/radar/r112':
            self._reply(200,json.dumps(R111.impulse_status() if R111 else {'enabled':False},allow_nan=False).encode(),'application/json')
        elif route.path == '/api/research/r112':
            self._reply(200,json.dumps(R111.impulse_report() if R111 else {'enabled':False},allow_nan=False).encode(),'application/json')
        elif route.path == '/api/radar/r12':
            self._reply(200,json.dumps(R12.status() if R12 else {'enabled':False},allow_nan=False).encode(),'application/json')
        elif route.path == '/api/research/r12':
            self._reply(200,json.dumps(R12.report() if R12 else {'enabled':False},allow_nan=False).encode(),'application/json')
        elif route.path == '/api/rest-budget':
            self._reply(200,json.dumps(REST_GUARD.status()).encode(),'application/json')
        elif route.path == '/api/research/r10':
            self._reply(200,json.dumps(R10.status() if R10 else {'enabled':False}).encode(),'application/json')
        elif route.path == '/api/majors':
            result=STREAM.major_status(MAJOR_SYMBOLS) if STREAM is not None else {'enabled':False,'rows':[]}
            self._reply(200,json.dumps(result,allow_nan=False).encode(),'application/json')
        elif route.path == '/api/movement/held':
            values=parse_qs(route.query,keep_blank_values=True).get('minutes',['30'])
            if len(values)!=1 or values[0] not in {str(h) for h in MOVE_HORIZONS}:
                self._reply(400,b'{"error":"minutes must be 15, 30 or 60"}','application/json')
                return
            result=MOVE_WATCH.snapshot(STREAM,int(values[0]))
            self._reply(200,json.dumps(result,allow_nan=False).encode(),'application/json')
        elif route.path == '/api/large-trades':
            values=parse_qs(route.query,keep_blank_values=True).get('minutes',['60'])
            if len(values)!=1 or values[0] not in ('5','15','30','60'):
                self._reply(400,b'{"error":"minutes must be 5, 15, 30 or 60"}','application/json')
                return
            result=STREAM.large_trade_status(minutes=int(values[0])) if STREAM is not None else {'enabled':False,'events':[]}
            self._reply(200,json.dumps(result,allow_nan=False).encode(),'application/json')
        elif route.path == '/api/movement':
            result=STREAM.movement_status() if STREAM is not None else {'enabled':False}
            self._reply(200,json.dumps(result,allow_nan=False).encode(),'application/json')
        elif route.path == '/api/websocket':
            result=STREAM.status() if STREAM is not None else {'enabled':False}
            self._reply(200,json.dumps(result,allow_nan=False).encode(),'application/json')
        elif route.path == '/api/research/1m':
            result=WS_HISTORY.summary() if WS_HISTORY is not None else {'enabled':False}
            self._reply(200,json.dumps(result,allow_nan=False).encode(),'application/json')
        elif route.path == '/api/overnight':
            try:
                result = ARCHIVE.status() if ARCHIVE is not None else {'enabled':False}
                self._reply(200, json.dumps(dict(result, enabled=OVERNIGHT), allow_nan=False).encode(), 'application/json; charset=utf-8')
            except Exception as exc:
                self._reply(502, json.dumps({'error':str(exc)}).encode(), 'application/json; charset=utf-8')
        elif route.path == '/api/research':
            try:
                self._reply(200, json.dumps(HISTORY.summary() if HISTORY is not None else {'enabled':False}, allow_nan=False).encode(), 'application/json; charset=utf-8')
            except Exception as exc:
                self._reply(502, json.dumps({'error':str(exc)}).encode(), 'application/json; charset=utf-8')
        elif route.path in ('/api/calibration','/api/calibration.csv','/api/data.csv'):
            self.audit_view(route)
        elif route.path == '/api/entry-data':
            if PAPER is not None:return self.audit_view(route)
            preset = parse_qs(route.query).get("preset",["futures"])[0]
            snapshot_data = EXPERIMENTAL if preset == "experimental" else FUTURES_SCORE
            payload = {"enabled": False}
            if COMPACT and SCREEN_HISTORY and "formula" in snapshot_data:
                from scanner.episodes import panel
                from scanner.screening_history import evaluation_revision
                rev = evaluation_revision(snapshot_data["formula"])
                payload = panel(SCREEN_HISTORY,rev,int(time.time()*1000),snapshot_data.get("profile"))
            self._reply(200,json.dumps(payload,allow_nan=False).encode(),'application/json')
        elif route.path == '/api/usdt':
            self._reply(200, json.dumps(usdt_tracker(), allow_nan=False).encode(), 'application/json')
        elif route.path == '/api/events':
            if parse_qs(route.query).get('preset') == ['experimental']:
                events = EXPERIMENTAL.get('history', [])
            else:
                events = FUTURES_SCORE.get('history', []) if COMPACT else STORE.audit_events(200)
            self._reply(200, json.dumps({'events': events}).encode(), 'application/json')
        elif route.path == '/api/experimental/history':
            try:
                payload=SCREEN_HISTORY.summary() if SCREEN_HISTORY is not None else {'enabled':False}
                self._reply(200,json.dumps(payload,allow_nan=False).encode(),'application/json')
            except Exception as exc:
                self._reply(502,json.dumps({'error':str(exc)}).encode(),'application/json')
        elif route.path in ('/api/experimental', '/api/futures-score'):
            if route.path == '/api/futures-score':
                snapshot_data = FUTURES_SCORE if COMPACT and STREAM is not None else {'rows': [], 'status': 'NO_PRESET'}
            else:
                snapshot_data = EXPERIMENTAL if STREAM is not None else {'rows': [], 'status': 'WEBSOCKET_OFF'}
            since = parse_qs(route.query).get('since', [''])[0]
            if snapshot_data.get('observedAt') and since == str(snapshot_data['observedAt']):
                self._reply(204, b'', 'application/json')
            else:
                self._reply(200, json.dumps(snapshot_data, allow_nan=False, separators=(',', ':')).encode(), 'application/json')
        elif route.path == '/api/paper/inspect' and PAPER is not None:
            args=parse_qs(route.query)
            code=args.get('code',[''])[0]
            if code not in PAPER.formulas:
                self._reply(404,b'{}','application/json')
            else:
                payload=PAPER.inspect(code,args.get('symbol',[''])[0])
                self._reply(200,json.dumps(payload,allow_nan=False).encode(),'application/json')
        elif route.path == '/api/scan':
            args = parse_qs(route.query)
            try:
                mode = args.get('mode', [DEFAULT_MODE])[0].lower()
                turnover = int(args.get('min_turnover', [str(DEFAULT_TURNOVER)])[0])
                payload = read_scanner(mode, turnover, args.get('force', ['0'])[0] == '1',
                                       preset=args.get('preset', ['futures'])[0])
                self._reply(200, json.dumps(payload, allow_nan=False, separators=(',', ':')).encode(), 'application/json; charset=utf-8')
            except (ValueError, TypeError) as e:
                self._reply(400, json.dumps({'error': str(e)}).encode(), 'application/json; charset=utf-8')
            except Exception as e:
                self._reply(502, json.dumps({'error': str(e)}).encode(), 'application/json; charset=utf-8')
        elif route.path == '/api/snapshot':
            query={k:v[0] for k,v in parse_qs(route.query,keep_blank_values=True).items()}
            try:
                if 'market' in query:
                    if PAPER is None:raise ValueError('Cache pasar belum tersedia.')
                    payload=cached_snapshot(PAPER,query,int(time.time()*1000))
                else:
                    payload=snapshot(query.get('symbol','BTCUSDT'))
                self._reply(200, json.dumps(payload, allow_nan=False).encode(), 'application/json; charset=utf-8')
            except ValueError as e:
                self._reply(400, json.dumps({'error':str(e)}).encode(), 'application/json; charset=utf-8')
            except Exception as e:
                self._reply(502, json.dumps({'error':str(e)}).encode(), 'application/json; charset=utf-8')
        else:
            self._reply(404, b'Not found', 'text/plain; charset=utf-8')

    def log_message(self, fmt, *args):
        if self.path.startswith('/api/') or self.path == '/':
            super().log_message(fmt, *args)


def fast_watch_loop():
    """Update ACTIVE signal price and 5m outcomes every 30s, independently
    of the slower full-market scanner. Closed candle determines outcome.
    """
    while not APP_STOP.is_set():
        try:
            symbols = STORE.watch_symbols(max_symbols=TRACKING_LIMIT+20)
            if symbols:
                quotes = STREAM.prices(symbols,int(time.time()*1000)) if STREAM is not None else latest_quotes(symbols)
                now = int(time.time()*1000)
                with ThreadPoolExecutor(max_workers=4) as pool:
                    def watch_bars(symbol):
                        if STREAM is not None:
                            return STREAM.candles(symbol,'5m',19,now-15000,require=False)
                        return request_market('/fapi/v1/klines',{'symbol':symbol,'interval':'5m','limit':20},12)
                    tasks={pool.submit(watch_bars,s):s for s in symbols}
                    for fut in as_completed(tasks):
                        symbol = tasks[fut]
                        try:
                            raw=fut.result()
                            candles = parse_klines(raw, now) if raw else []
                            if candles:
                                STORE.fast_update(symbol, candles, quotes.get(symbol), now_ms=now)
                        except Exception as exc:
                            print('Fast watch',symbol,str(exc)[:90],flush=True)
        except Exception as exc:
            print('Fast watch error:', str(exc)[:140],flush=True)
        if RUNTIME:RUNTIME.beat('fast-watch')
        APP_STOP.wait(ACTIVE_FAST_POLL_SECONDS)


def scheduler_loop():
    """Always-on server-side scanning independent from whether phone/browser is open."""
    while not APP_STOP.is_set():
        try:
            schedule_scan(background=True)
        except Exception as exc:
            print('Background scheduler:',str(exc),flush=True)
        if RUNTIME:RUNTIME.beat('scan-scheduler')
        # Wake at the next 5m close + grace even when the regular retry tick
        # falls later. schedule_scan owns deduplication and still enforces grace.
        now_ms=int(time.time()*1000)
        remaining=300000-(now_ms-GRACE_MS)%300000
        APP_STOP.wait(min(12,remaining/1000))


def refresh_experimental(now):
    global EXPERIMENTAL, FUTURES_SCORE
    if COMPACT:
        paired = experimental.snapshot_pair(STREAM, now)
        from scanner.screening_history import share_readings
        from scanner.episodes import check_time
        share_readings(paired)
        decision = int(time.time()*1000)
        for key, snapshot in paired.items():
            if SCREEN_HISTORY is not None and 'formula' in snapshot:
                for row in snapshot['rows']:
                    if 'gate' in row:
                        check_time(row['gate'], row['features'], decision)
                SCREEN_HISTORY.record(snapshot, decision)
                if key == 'experimental':
                    snapshot['counts'] = SCREEN_HISTORY.avg_counts(snapshot['formula'])
                snapshot['targets'] = SCREEN_HISTORY.recent_events(snapshot['formula'], decision, targets_only=True)
                snapshot['history'] = SCREEN_HISTORY.recent_events(snapshot['formula'], decision, targets_only=False)
        FUTURES_SCORE, EXPERIMENTAL = paired['futures'], paired['experimental']
        return
    try:
        snapshot = experimental.snapshot(STREAM, now)
        if SCREEN_HISTORY is not None:
            SCREEN_HISTORY.record(snapshot,int(time.time()*1000))
        EXPERIMENTAL = snapshot
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
        EXPERIMENTAL = {'rows': [], 'status': 'CONFIG_ERROR'}
        print('Experimental:', str(exc)[:160], flush=True)


def minute_research_loop():
    last=0
    last_score=0
    while not STREAM.stop.is_set():
        now=int(time.time()*1000)
        cutoff=close_at(now-5000,60000)
        if WS_HISTORY is not None and cutoff>last:
            try:
                if RUNTIME:RUNTIME.beat('ws-coverage',**STREAM.coverage_status(now))
                count=WS_HISTORY.process(STREAM,cutoff,now,ema,atr,parse_klines,r10=R10)
                if RUNTIME:RUNTIME.beat('ws-research',count=count,cutoff=cutoff)
                last=cutoff
            except Exception as exc:
                print('WS research:',str(exc)[:160],flush=True)
        # Separate the 1m score from the reusable 5m production result.
        # Fresh archives/evaluates locally; neither profile adds subscriptions,
        # REST calls or promotion candidates for Experimental.
        if cutoff > last_score:
            try:
                if COMPACT:
                    ARCHIVE.capture(STREAM,now)
                    SCREEN_HISTORY.resolve(ARCHIVE,now)
                if PAPER is not None:
                    PAPER.tick('futures',int(time.time()*1000))
                    PAPER.error=None
                    try:
                        PAPER.tick('spot',int(time.time()*1000))
                    except Exception as exc:
                        PAPER.spot.error=str(exc)[:160]
                else:
                    refresh_experimental(now)
                last_score = cutoff
            except Exception as exc:
                if PAPER is not None:
                    import traceback
                    traceback.print_exc()
                    PAPER.error=str(exc)[:160]
                print('Compact storage:',str(exc)[:160],flush=True)
                STREAM.stop.wait(5)
        STREAM.stop.wait(1)


def scan_research_loop():
    """Drain durable research independently from the live scanner.
    A failed row remains queued and errors are observable; replay uses frozen observation time.
    """
    last_cleanup=0
    while not STREAM.stop.is_set():
        try:
            pending=HISTORY.queued_scan(16)
            for item in pending:
                if STREAM.stop.is_set():return
                row=json.loads(item['payload']);bars=json.loads(item['candles'])
                decision=item['observed_at']
                HISTORY.record_and_evaluate(row,bars,decision)
                if R10 is not None:R10.record5(row,decision)
                HISTORY.ack_scan(item['symbol'],item['candle_time'])
            now=int(time.time()*1000)
            if now-last_cleanup>=60000:
                HISTORY.pending_symbols(now);last_cleanup=now
            if RUNTIME:RUNTIME.beat('scan-research-writer',batch=len(pending),oldestMs=pending[0]['observed_at'] if pending else None,error=None)
            STREAM.stop.wait(.1 if pending else 2)
        except Exception as exc:
            if RUNTIME:RUNTIME.beat('scan-research-writer',error=str(exc)[:160])
            print('Scan research queue:',str(exc)[:160],flush=True)
            STREAM.stop.wait(5)


def local_seed_pass(symbols,now,timeframes=('5m','1m','15m','1h','4h')):
    """Bound SQLite readers and refresh cutoff for each symbol, not a whole pass."""
    def restore(symbol):
        if STREAM.stop.is_set():return 0
        observed=max(now,int(time.time()*1000))
        asof=observed-15000
        limits={tf:WS_LIMIT[tf]-1 for tf in timeframes
                if STREAM.candles(symbol,tf,WS_LIMIT[tf]-1,asof) is None}
        if not limits:return 0
        receipts={}
        local=ARCHIVE.cached_windows(symbol,limits,asof,observed_at=observed,receipts=receipts)
        count=0
        for tf,rows in local.items():
            if STREAM.stop.is_set():break
            available=max(observed,int(time.time()*1000))
            STREAM.seed(symbol,tf,rows,available,source='archive',source_receipts=receipts.get(tf))
            count+=int(STREAM.candles(symbol,tf,limits[tf],asof) is not None)
        return count
    restored=0;errors=[];processed=0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for start in range(0,len(symbols),16):
            if STREAM.stop.is_set():break
            futures={pool.submit(restore,s):s for s in symbols[start:start+16]}
            for fut in as_completed(futures):
                try:restored+=fut.result()
                except Exception as exc:errors.append(futures[fut]+': '+str(exc)[:100])
                processed+=1
            if RUNTIME:RUNTIME.beat('local-cache-seed',restoredTimeframes=restored,
                processed=processed,total=len(symbols),errors=errors[:10],errorCount=len(errors))
    return restored,errors


def local_seed_loop():
    while not STREAM.stop.is_set():
        with STREAM.lock:symbols=sorted(STREAM.symbols)
        if symbols:
            try:
                # Read the full 5m archive once at startup, without waiting for
                # a REST round trip per symbol. Later 5m repairs read gaps only.
                tfs=('5m','15m','1h','4h','1m') if not LOCAL_CACHE_READY.is_set() else ('1m','15m','1h','4h')
                count,errors=local_seed_pass(symbols,int(time.time()*1000),tfs)
                if RUNTIME:RUNTIME.beat('local-cache-seed',restoredTimeframes=count,errors=errors[:10],errorCount=len(errors))
            except Exception as exc:
                print('Local cache restore:',str(exc)[:150],flush=True)
                if RUNTIME:RUNTIME.beat('local-cache-seed',error=str(exc)[:150])
            finally:LOCAL_CACHE_READY.set()
        STREAM.stop.wait(300 if symbols else 1)


def paced_recovery_request(params):
    """Recheck the actual range at dispatch, after any wait for a shared slot."""
    def needed():
        if 'endTime' not in params:return True
        with STREAM.lock:
            if params['symbol'] not in STREAM.symbols:return False
        return STREAM.missing_span(params['symbol'],params['interval'],params['limit'],params['endTime']+1) is not None
    if not RECOVERY_PACER.reserve(params,REST_GUARD,STREAM.stop,needed):return None
    return request_market('/fapi/v1/klines',params,ttl=0)


def wait_for_local_seed():
    if ARCHIVE is None:return
    deadline=time.monotonic()+30
    while not LOCAL_CACHE_READY.wait(1):
        if STREAM.stop.is_set() or time.monotonic()>=deadline:return


def five_minute_recovery_loop():
    """One scheduler owns fairness and reserves each symbol until completion."""
    wait_for_local_seed()
    queue=RepairQueue()
    last_refresh=0.
    candidates={}
    busy={}
    def clock_ms():return int(time.time()*1000)
    def repair(symbol):
        return repair_window(STREAM,ARCHIVE,paced_recovery_request,symbol,clock_ms(),clock_ms)
    with ThreadPoolExecutor(max_workers=3,thread_name_prefix='repair-5m') as pool:
        while not STREAM.stop.is_set():
            now=clock_ms()
            if time.monotonic()-last_refresh>=5 or not candidates:
                with STREAM.lock:symbols=sorted(STREAM.symbols)
                candidates={s:STREAM.window_status(s,'5m',RECOVERY_WINDOW,now-GRACE_MS,now) for s in symbols}
                last_refresh=time.monotonic()
            while len(busy)<3 and not STREAM.stop.is_set():
                symbol=queue.choose(candidates,time.monotonic(),busy)
                if symbol is None:break
                busy[symbol]=pool.submit(repair,symbol)
            if not busy:
                if RUNTIME:RUNTIME.beat('five-minute-recovery',state='waiting',
                    universe=len(candidates),pending=sum(v['reason'] not in ('READY','LISTING_TOO_YOUNG') for v in candidates.values()))
                STREAM.stop.wait(1)
                continue
            done,_=wait(busy.values(),timeout=1,return_when=FIRST_COMPLETED)
            for symbol,future in list(busy.items()):
                if future not in done:continue
                del busy[symbol]
                result=future.result()
                current=clock_ms()
                if RECOVERY_AUDIT:RECOVERY_AUDIT.repair(symbol,result,current)
                progress=bool(result['archiveUsed'] or result['restUsed'] or not result['remaining'])
                queue.finish(symbol,time.monotonic(),progress)
                if symbol in candidates:
                    candidates[symbol]=STREAM.window_status(symbol,'5m',RECOVERY_WINDOW,current-GRACE_MS,current)
                if RUNTIME:RUNTIME.beat('five-minute-recovery',state='repairing',symbol=symbol,
                                        remaining=result['remaining'],errors=result['errors'][:3])


def seed_other_windows(symbol,archived,last_attempt):
    for tf in ('5m','15m','1h','4h','1m'):
        step=WS_TF[tf];limit=WS_LIMIT[tf]
        if STREAM.stop.is_set():return
        now=int(time.time()*1000);asof=now-15000
        if asof<step:continue
        cached=STREAM.candles(symbol,tf,limit-1,asof)
        # The dedicated 5m worker owns missing-window repair. Keep the
        # existing archive write below for already complete windows.
        if tf=='5m' and cached is None:continue
        if cached is None:
            try:
                key=(symbol,tf)
                if time.monotonic()-last_attempt.get(key,-1e12)<20:continue
                last_attempt[key]=time.monotonic()
                gap=STREAM.missing_span(symbol,tf,limit-1,asof) if hasattr(STREAM,'missing_span') else None
                if ARCHIVE is not None:
                    if not gap:continue
                    if STREAM.window_status(symbol,tf,limit-1,asof,now)['reason']=='LISTING_TOO_YOUNG':continue
                    local=ARCHIVE.cached_range(symbol,tf,gap[0],gap[1],now)
                    if local:
                        receipts={int(r[6]):at for r,at in local}
                        STREAM.seed(symbol,tf,[r for r,_ in local if valid_kline(r,step)],
                                    int(time.time()*1000),source='archive',source_receipts=receipts)
                    gap=STREAM.missing_span(symbol,tf,limit-1,asof)
                    if not gap:continue
                params={'symbol':symbol,'interval':tf,'limit':limit}
                if gap:
                    first,last,count=gap
                    params.update(startTime=first-step+1,endTime=last,limit=count)
                raw=paced_recovery_request(params)
                if raw is None:continue
                received=int(time.time()*1000)
                raw=[r for r in raw if valid_kline(r,step) and int(r[6])<received
                     and (not gap or first<=int(r[6])<=last)]
                if hasattr(STREAM,'seed'):STREAM.seed(symbol,tf,raw,received,source='rest')
                if ARCHIVE is not None:
                    ARCHIVE.put('kline_'+tf,symbol,[(r[6],r) for r in raw],received)
            except Exception as exc:
                print('Cache seed:',symbol,tf,str(exc)[:100],flush=True)
                if 'rate limit' in str(exc).lower():
                    if STREAM.stop.wait(30):return
                elif STREAM.stop.wait(1):return
        elif ARCHIVE is not None and tf!='1m':
            key=(symbol,tf);cut=int(cached[-1][6])
            if archived.get(key)!=cut:
                try:
                    ARCHIVE.put('kline_'+tf,symbol,[(r[6],r) for r in cached[-12:]],now)
                    archived[key]=cut
                except Exception as exc:print('Cache archive:',symbol,tf,str(exc)[:100],flush=True)
        if RUNTIME:RUNTIME.beat('r10-minute-seed',symbol=symbol,timeframe=tf)
    if hasattr(STREAM,'clear_recovery_if_ready'):STREAM.clear_recovery_if_ready(symbol,int(time.time()*1000)-15000)


def minute_seed_loop():
    """Independent symbol jobs share the same paced starts as 5m recovery."""
    wait_for_local_seed()
    archived={}
    last_attempt={};last_served={}
    with ThreadPoolExecutor(max_workers=3 if ARCHIVE is not None else 1,thread_name_prefix='repair-context') as pool:
        while not STREAM.stop.is_set():
            with STREAM.lock:symbols=sorted(STREAM.symbols)
            # Recover complete pairs rather than filling a single timeframe for the entire market.
            # Preserve 1m research, but get the first usable scalp rows earlier after an outage.
            majors=set(MAJOR_SYMBOLS)
            tracked=STORE.active_symbols()
            recovery=STREAM.recovery_priorities() if hasattr(STREAM,'recovery_priorities') else set()
            # Small, fair batches: a slow full-market pass must not postpone urgent repairs for hours.
            universe=set(symbols)
            for key in list(last_served):
                if key not in universe:last_served.pop(key,None)
            for key in list(last_attempt):
                if key[0] not in universe:last_attempt.pop(key,None)
            def pick(pool,excluded,n):
                return sorted((universe&pool)-set(excluded),key=lambda s:(last_served.get(s,-1e12),s))[:n]
            urgent=pick(tracked,[],2)
            urgent+=pick(majors,urgent,2)
            urgent+=pick(recovery,urgent,2)
            regular=pick(universe,urgent,12-len(urgent))
            selected=urgent+regular
            for symbol in selected:
                last_served[symbol]=time.monotonic()
            # A symbol occurs once per batch. Finish the batch before pruning its state.
            jobs=[pool.submit(seed_other_windows,s,archived,last_attempt) for s in selected]
            for job in as_completed(jobs):job.result()
            STREAM.stop.wait(.25 if symbols else 1)


def serve():
    global RUNTIME, CPU_POOL, PUBLISHER, ADAPTIVE_DEPTH, PUBLISH_PORT, RECOVERY_AUDIT, PAPER
    DRAIN_REQUEST.clear();APP_STOP.clear()
    host = os.getenv('HOST', '127.0.0.1')
    port = int(os.getenv('PORT', '8765'))
    server = ThreadingHTTPServer((host, port), Handler)
    # Bind successfully before starting workers or launching a browser.
    RUNTIME = Runtime(STORE.path) if R10 is not None else None
    if STREAM is not None and not COMPACT and SCAN_CPU_WORKERS>1:
        CPU_POOL=ProcessPoolExecutor(max_workers=SCAN_CPU_WORKERS,mp_context=multiprocessing.get_context('spawn'))
    print('CPU logical cores:',os.cpu_count(),'| scan math processes:',SCAN_CPU_WORKERS if CPU_POOL is not None else 0,flush=True)
    workers=[]
    def worker(name,fn):
        if RUNTIME:t=RUNTIME.supervise(name,fn)
        else:
            t=threading.Thread(target=fn,daemon=True,name=name);t.start()
        workers.append(t)
    def scan_status():
        # Read only primitive values without acquiring a potentially stalled lock.
        return {k:SCAN_STATE.get(k) for k in ('running','progressAt','processed','total','startedAt','cacheSkipped','cacheSkippedSymbols','computed','reused','failed','phase','phaseMetrics')}
    if RUNTIME:
        threading.Thread(target=RUNTIME.watch,args=(scan_status,),daemon=True,name='r10-watchdog').start()
    if COMPACT and os.getenv('SCANNER_PAPER') in ('office','home'):
        from scanner.forward import Paper
        PAPER=Paper(SCREEN_HISTORY,ARCHIVE,STREAM,os.getenv('SCANNER_PAPER')=='home')
        worker('spot-native',PAPER.spot.run)
    if STREAM is not None:
        LOCAL_CACHE_READY.clear()
        started_ms=int(RUNTIME.started*1000) if RUNTIME else int(time.time()*1000)
        RECOVERY_AUDIT=RecoveryAudit(Path(STORE.path).parent/'candle-recovery-session.json',source_identity(ROOT),started_ms)
        try:RECOVERY_AUDIT.start()
        except OSError as exc:print('Candle audit startup:',str(exc)[:160],flush=True)
        if not COMPACT and os.getenv('SCANNER_ADAPTIVE_DEPTH','0')=='1':
            ADAPTIVE_DEPTH=AdaptiveDepth(STREAM)
            if R12:R12.adaptive_depth=ADAPTIVE_DEPTH
            worker('adaptive-depth-shadow',ADAPTIVE_DEPTH.run)
        for lane in ('minute','five','higher','ticker','other'):
            worker('ws-'+lane,lambda lane=lane:STREAM.run_forever(lane))
        worker('ws-research',minute_research_loop)
        if HISTORY is not None:worker('scan-research-writer',scan_research_loop)
        if R11 is not None:
            worker('r11-radar',lambda:R11.run(lambda:RUNTIME.beat('r11-radar') if RUNTIME else None))
        if R111 is not None:
            worker('r111-radar',lambda:R111.run(lambda:RUNTIME.beat('r111-radar') if RUNTIME else None))
        if R12 is not None:
            worker('r12-radar',lambda:R12.run(lambda:RUNTIME.beat('r12-radar') if RUNTIME else None))
        if SPOT_FLOW is not None:
            SPOT_FLOW.heartbeat=lambda **kw:RUNTIME.beat('r12-spot-flow',**kw) if RUNTIME else None
            worker('r12-spot-flow',SPOT_FLOW.run)
        if not COMPACT and ROOT.name.lower()=='main' and (ROOT.parent/'trial/office-enabled.json').is_file():
            import office_watch
            worker('office-watch',lambda:office_watch.run(ROOT,APP_STOP,STREAM,SPOT_FLOW,R12,scan_status))
        if ARCHIVE is not None:worker('local-cache-seed',local_seed_loop)
        worker('five-minute-recovery',five_minute_recovery_loop)
        worker('r10-minute-seed',minute_seed_loop)
        print('R09 WebSocket enabled; status /api/websocket; research /api/research/1m',flush=True)
    # The explicit loopback launchers enable local SSE. A plain HTTP start
    # (including a VPS behind a proxy) must not open a second port by accident.
    local_sse = os.getenv('SCANNER_LOCAL_SSE', '1' if os.getenv('HOST') == '127.0.0.1' else '0')
    if local_sse == '1' and host == '127.0.0.1':
        try:
            PUBLISH_PORT=port+1
            if PUBLISH_PORT>65535:raise ValueError('SSE port')
            PUBLISHER=Publisher(PUBLISH_PORT,'http://127.0.0.1:'+str(port))
            def publish_loop():
                while not APP_STOP.is_set():
                    try:
                        now=int(time.time()*1000)
                        _,active=STORE.dashboard_snapshot(now,include_rows=False)
                        active=sorted(active,key=lambda e:(-e['lastScore'],e['startedAt'],e['id']))[:ACTIVE_LIMIT]
                        PUBLISHER.publish({'at':now,'signals':active,'r12':R12.status() if R12 else {'enabled':False}})
                    except Exception as exc:print('Local SSE:',str(exc)[:120],flush=True)
                    APP_STOP.wait(5)
            worker('ui-publish',publish_loop)
        except Exception as exc:print('SSE unavailable; HTTP polling retained:',str(exc)[:120],flush=True)
    if os.getenv('SCANNER_BACKGROUND', '1') == '1':
        worker('scan-scheduler',scheduler_loop)
        # Settle existing legacy events without admitting any new R8 event in compact.
        worker('fast-watch',fast_watch_loop)
    if ARCHIVE is not None:
        if STREAM is not None:ARCHIVE.stream=STREAM
        if RUNTIME:ARCHIVE.heartbeat=lambda **kw:RUNTIME.beat('all-pair-archive',**kw)
        if not COMPACT:worker('all-pair-archive',ARCHIVE.collect_forever)
        print('Compact native candle archive' if COMPACT else 'OVERNIGHT ALL USDT perpetual pairs enabled; status /api/overnight',flush=True)
    print('Scalp Radar v0.5 / Full Universe P13: host %s port %d' % (host,port),flush=True)
    print('DB:',STORE.path,'| background scanner:',os.getenv('SCANNER_BACKGROUND','1'),flush=True)
    def drain():
        with SCAN_LOCK:
            DRAIN_REQUEST.set()
            job=SCAN_THREAD
        if RUNTIME:
            RUNTIME.event('update_drain_requested');RUNTIME.stop.set()
        print('Graceful shutdown: waiting for active scan to finish...',flush=True)
        if job is not None and job.is_alive():job.join()
        APP_STOP.set()
        if STREAM is not None:STREAM.stop.set()
        if ARCHIVE is not None:ARCHIVE.stop.set()
        for t in workers:t.join()
        print('Graceful shutdown: workers stopped; closing server.',flush=True)
        if RUNTIME:RUNTIME.event('update_drain_complete')
        server.shutdown()
    def shutdown_monitor(path):
        while not APP_STOP.wait(.5):
            if path.is_file():
                drain();return
    # The service manager stops the parent first, leaving worker processes
    # alive until the active batch and its SQLite transactions have drained.
    previous_term = None
    if os.name == 'posix' and threading.current_thread() is threading.main_thread():
        def request_stop(signum, frame):
            if not DRAIN_REQUEST.is_set():
                threading.Thread(target=drain, name='service-stop', daemon=True).start()
        previous_term = signal.signal(signal.SIGTERM, request_stop)
    stop_file=os.getenv('SCANNER_SHUTDOWN_FILE')
    if stop_file:
        threading.Thread(target=shutdown_monitor,args=(Path(stop_file),),daemon=True,name='shutdown-monitor').start()
    try:
        if os.getenv('SCANNER_OPEN_BROWSER','0') == '1':
            import webbrowser
            url='http://127.0.0.1:%d' % server.server_address[1]
            def open_dashboard():
                try:
                    webbrowser.open(url)
                except Exception as exc:
                    print('Open browser manually:',url,str(exc),flush=True)
            threading.Thread(target=open_dashboard,daemon=True,name='open-dashboard').start()
        server.serve_forever()
    except KeyboardInterrupt:
        print('Server stopped')
    finally:
        if previous_term is not None:
            signal.signal(signal.SIGTERM, previous_term)
        APP_STOP.set();DRAIN_REQUEST.set()
        if RUNTIME:RUNTIME.stop.set()
        if STREAM is not None:STREAM.stop.set()
        if ARCHIVE is not None:
            ARCHIVE.stop.set()
        if PUBLISHER is not None:PUBLISHER.close()
        if CPU_POOL is not None:CPU_POOL.shutdown(wait=True,cancel_futures=True)
        server.server_close()

if __name__ == '__main__':
    serve()

