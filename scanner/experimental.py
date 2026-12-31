"""Read-only Futures scores from the existing scanner. No network; score persistence is optional in the fresh profile."""
import hashlib
import json
import math
import os
from pathlib import Path

from candle_recovery import valid_kline
from scan_math import PERIODS, experimental_values, directional_components, parse_klines, price_return, indicator_value, price_zones, ema, regime
from stream_engine import TF, LIMIT, close_at

CONFIG = Path(__file__).resolve().parents[1] / 'formulas.json'
FRAMES = ('1m', '5m', '15m')
SWING_FRAMES = ('15m', '1h', '4h')
WINDOW = 99  # Legacy and swing windows; active scalp presets can specify exact lookbacks.


def frame_windows(formula, frames=FRAMES):
    return formula.get("windows", {tf: WINDOW for tf in frames}) if frames == FRAMES else {tf: WINDOW for tf in frames}


def valid_periods(key, periods, window):
    return (isinstance(periods, list) and len(periods) == PERIODS[key]
            and all(type(n) is int and 1 <= n < window for n in periods)
            and not (len(periods) > 1 and periods[0] >= periods[1])
            and not (key == "MACD" and periods[1] + periods[2] - 1 > window)
            and not (key == "ADX" and periods[0] * 2 > window))


def load_formula(path=None, *, selection='active', data=None):
    """Validate only the selected preset. Never silently substitute a different formula."""
    if path is None:
        path = Path(os.environ.get('SCANNER_FORMULAS') or CONFIG)
    data = json.loads(path.read_text(encoding='utf-8-sig')) if data is None else data
    name = data[selection]
    preset = data['formulas'][name]
    if selection == 'experimental' and name == data.get('active'):
        raise ValueError('Experimental must use a distinct preset')
    if not isinstance(name, str) or not name.strip() or not {'primary','secondary'} <= set(preset) <= {'primary','secondary','windows','scoring'}:
        raise ValueError('Formula aktif tidak valid')
    scoring = preset.get('scoring','score-v1')
    if scoring not in ('score-v1','directional-v2'):
        raise ValueError('Unknown scoring method')
    windows = preset.get('windows')
    if windows is not None and (not isinstance(windows, dict) or set(windows) != set(FRAMES)
            or any(type(n) is not int or n < 2 or n >= LIMIT[tf] for tf,n in windows.items())):
        raise ValueError('Lookback timeframe tidak valid')
    slots, seen = [], set()
    for group in ('primary', 'secondary'):
        entries = preset[group]
        if not isinstance(entries, list) or len(entries) != 3:
            raise ValueError('Butuh 3 indikator per grup')
        for item in entries:
            if set(item) not in ({'id', 'periods', 'weight'}, {'id', 'periods', 'weight', 'periods15m'}):
                raise ValueError('Gunakan id, periods dan weight')
            key, periods, weight = item['id'], item['periods'], item['weight']
            if key not in PERIODS or key in seen:
                raise ValueError('Indikator tidak dikenal atau ganda')
            if not valid_periods(key, periods, min(windows['1m'], windows['5m'], WINDOW) if windows else WINDOW):
                raise ValueError('Periode tidak valid untuk ' + key)
            if not valid_periods(key, item.get('periods15m',periods), windows['15m'] if windows else WINDOW):
                raise ValueError('Periode 15m di luar jendela untuk ' + key)
            if 'periods15m' in item and windows is None:
                raise ValueError('Periode 15m memerlukan lookback eksplisit')
            if type(weight) not in (float, int) or not 0 < weight <= 100:
                raise ValueError('Bobot harus positif')
            seen.add(key)
            slots.append(dict(item, group=group.upper(), label=key if windows else key + ' (' + ','.join(map(str, periods)) + ')', **({'windows':windows} if windows else {})))
    if not math.isclose(sum(item['weight'] for item in slots), 100, abs_tol=1e-8):
        raise ValueError('Jumlah bobot harus 100')
    if scoring == 'directional-v2':
        if {s['id'] for s in slots if s['group']=='SECONDARY'} != {'RVOL','ATR','ADX'}:
            raise ValueError('V2 requires RVOL, ATR and ADX as secondary indicators')
        for slot in slots:
            slot['scoring'] = scoring
    revision = hashlib.sha256(json.dumps(preset, sort_keys=True).encode()).hexdigest()[:10]
    result = {'version': name + '-' + revision, 'slots': slots, 'scoring': scoring}
    if windows is not None:
        result['windows'] = windows
    if os.environ.get('SCANNER_COMPACT') == '1':
        from scanner.screening_history import policy
        result['evaluation'] = policy(data)
    return result


def frame_score(rows, slots, cache, scoring='score-v1'):
    """One axis, SHORT 0 / neutral 50 / LONG 100. Volume never picks a side."""
    if scoring == 'directional-v2':
        readings = directional_components(rows,slots,cache)
        if readings is None:
            return None
        values,raw = readings
    else:
        readings = experimental_values(rows, slots, cache)
        if readings is None:
            return None
        signed, support, raw = readings
        weights = {s['id']: s['weight'] for s in slots}
        bias = sum(weights[k] * v for k, v in signed.items()) / sum(weights[k] for k in signed)
        values = {**signed, **{k: bias * min(1, v) for k, v in support.items()}}
    factors = []
    for s in slots:
        w, key = s['weight'], s['id']
        points = w * (1 + max(-1, min(1, values[key]))) / 2
        factors.append(dict(id=key, label=s['label'], group=s['group'], max=w, points=points, value=raw[key], **({'periods':s['periods']} if 'windows' in s else {})))
    return {'factors': factors, 'score': sum(x['points'] for x in factors), 'closeTime': rows[-1]['closeTime']}


def prepare_frames(candles, asof, frames=FRAMES, windows=None):
    """Validate and parse each complete, causally aligned candle window once."""
    prepared = {}
    for tf in frames:
        step = TF[tf]
        raw = candles.get(tf)
        if not raw:
            return None
        end = close_at(asof, step)
        window = (windows or {}).get(tf, WINDOW)
        closed = [bar for bar in raw if int(bar[6]) <= end][-window:]
        if len(closed) != window or any(
                not valid_kline(bar, step) or int(bar[6]) != end - i * step
                for i, bar in enumerate(reversed(closed))):
            return None
        prepared[tf] = parse_klines(closed, asof)
    return prepared


def score(symbol, candles, asof, formula, *, frames=FRAMES):
    """Use only a complete, aligned window. Missing data isn't a neutral score."""
    if frames not in (FRAMES, SWING_FRAMES):
        raise ValueError('Unsupported timeframe combination')
    return score_prepared(symbol, prepare_frames(candles, asof, frames, frame_windows(formula, frames)), asof, formula)


def score_prepared(symbol, prepared, asof, formula, caches=None):
    missing = {'symbol': symbol, 'status': 'WARMUP'}
    if not prepared or tuple(prepared) not in (FRAMES, SWING_FRAMES):
        return missing
    if caches is None:
        caches = {tf: {} for tf in prepared}
    frames = {}
    swing = '1h' in prepared
    windows = frame_windows(formula, SWING_FRAMES if swing else FRAMES)
    for tf, rows in prepared.items():
        if len(rows) != windows[tf]:
            return missing
        slots = [dict(slot, periods=slot.get('periods15m',slot['periods'])) if tf=='15m' and not swing else slot for slot in formula['slots']]
        frame = frame_score(rows, slots, caches[tf], formula.get('scoring','score-v1'))
        if frame is None:
            return missing
        frames[tf] = frame
    average = sum(f['score'] for f in frames.values()) / len(frames)
    side = 'UP' if average > 50 else 'DOWN' if average < 50 else 'NEUTRAL'
    aligned = all((f['score'] - 50) * (average - 50) > 0 for f in frames.values())
    swing = '1h' in frames
    payload = dict(schema=1, version=formula['version'], mode='SWING' if swing else 'SCALPING', symbol=symbol,
                   direction=side, cutoff=frames['15m' if swing else '1m']['closeTime'], frames=frames, average=average)
    context = {}
    if not swing:
        m5 = prepared['5m']
        context = dict(pct15m=price_return(m5,3), pct60m=price_return(m5,12),
                       relVolume5m=indicator_value(m5, 'RVOL', [20], caches['5m']))
    return dict(symbol=symbol, direction=side, status='ALIGNED' if aligned else 'MIXED',
                final=average, lastSeen=asof, mtfScore=payload, **context)


def snapshot(stream, asof):
    """One immutable result per WebSocket minute, shared by every browser."""
    formula = load_formula(selection='experimental')
    with stream.lock:
        symbols = sorted(stream.symbols)
    results = []
    for symbol in symbols:
        try:
            bars = {tf: stream.candles(symbol, tf, frame_windows(formula)[tf], asof, observed_at=asof) for tf in FRAMES}
            results.append(score(symbol, bars, asof, formula))
        except (ValueError, TypeError, KeyError, IndexError, ArithmeticError):
            results.append({'symbol': symbol, 'status': 'INVALID_DATA'})
    return dict(version=formula['version'], observedAt=asof, rows=results, formula=formula)

def research_profiles():
    path = os.getenv("SCANNER_RESEARCH_PROFILE")
    if path:
        from scanner.episodes import validate_profile
        try:
            profiles = json.loads(Path(path).read_text(encoding="utf-8"))
            return {k:v for k,v in profiles.items() if validate_profile(v)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            return {}
    return {}


def snapshot_pair(stream, asof):
    """Read one configuration and one aligned candle window per symbol for both presets."""
    path = Path(os.environ.get('SCANNER_FORMULAS') or CONFIG)
    output = {}
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(data, dict):
            raise ValueError('Invalid formula configuration')
    except (OSError, ValueError, TypeError):
        return {key: {'rows': [], 'status': 'CONFIG_ERROR'}
                for key in ('futures', 'experimental')}
    formulas = {}
    for key, selection in (('futures', 'active'), ('experimental', 'experimental')):
        if key == 'experimental' and not data.get(selection):
            output[key] = {'rows': [], 'status': 'NO_PRESET'}
            continue
        try:
            formulas[key] = load_formula(path, selection=selection, data=data)
        except (ValueError, TypeError, KeyError, ArithmeticError):
            output[key] = {'rows': [], 'status': 'CONFIG_ERROR'}
    if not formulas:
        return output
    primary = next(iter(formulas.values()))
    windows = frame_windows(primary)
    for key in list(formulas):
        if frame_windows(formulas[key]) != windows:
            output[key] = {'rows': [], 'status': 'CONFIG_ERROR'}
            del formulas[key]
    with stream.lock:
        symbols = sorted(stream.symbols)
    for key, formula in formulas.items():
        output[key] = dict(version=formula['version'], observedAt=asof, rows=[], formula=formula)
    research = any('evaluation' in f for f in formulas.values())
    if research:
        from scanner import episodes
        profiles = research_profiles()
        with stream.lock:
            quotes = dict(stream.quotes)
        for key, formula in formulas.items():
            output[key]['profile'] = profiles.get(formula["version"])
    for symbol in symbols:
        try:
            candles = {tf: stream.candles(symbol, tf, windows[tf], asof, observed_at=asof) for tf in FRAMES}
            prepared = prepare_frames(candles, asof, windows=windows)
        except (ValueError, TypeError, KeyError, IndexError, ArithmeticError):
            candles = prepared = None
        caches = {tf: {} for tf in FRAMES}
        context = {}
        if prepared is not None:
            if research:
                volatility = indicator_value(prepared['5m'], 'ATR', [14], caches['5m'])
                reference = prepared['1m'][-1]['close']
                # Scoped to this Futures symbol and exact closed frame cutoffs.
                sr = None
            for tf in ('1h','4h'):
                try:
                    raw = stream.candles(symbol,tf,220,asof,observed_at=asof)
                    if raw and len(raw)==220 and all(valid_kline(b,TF[tf]) for b in raw):
                        close = [float(b[4]) for b in raw]
                        e = ema(close,200)
                        context['trend'+tf] = regime(dict(close=close[-1],ema200=e[-1],ema200Prev6=e[-7]))
                except (ValueError,TypeError,KeyError,IndexError,ArithmeticError):
                    pass
        for key, formula in formulas.items():
            try:
                row = score_prepared(symbol, prepared, asof, formula, caches) if candles is not None else None
            except (ValueError, TypeError, KeyError, IndexError, ArithmeticError):
                row = None
            if research and row and 'mtfScore' in row and volatility and row['relVolume5m'] is not None:
                quote_at = quotes.get(symbol, (None,None))[1]
                x = episodes.inputs(row, volatility/reference*100, quote_at)
                x["reference"] = reference
                gate = episodes.select(x, output[key]['profile'], asof)
                if not gate['reasons']:
                    if sr is None:
                        sr = dict(atr=volatility, reference=reference,
                                  **price_zones(prepared,reference,volatility))
                    row['sr'] = sr
                    gate = episodes.dynamic(gate,x,sr)
                row.update(features=x, gate=gate)
            output[key]['rows'].append(dict(row, **context) if row is not None else {'symbol': symbol, 'status': 'INVALID_DATA'})
    return output


def dashboard_rows(market, snapshot, now):
    """Use the original dashboard contract without inventing entry/price/outcome."""
    fresh = 0 <= now-snapshot.get("observedAt", 0) <= 90000
    scored = {r["symbol"]: r for r in snapshot.get("rows", []) if fresh and "mtfScore" in r}
    quotes = {r["symbol"]: r for r in market}
    events, top, latest = {}, [], {}
    if snapshot.get("episodes"):
        from scanner.episodes import freshness
        for e in snapshot["episodes"]:
            s, plan = e["symbol"], e["plan"]
            if s not in quotes or s in latest:
                continue
            status = freshness(e, now, quotes[s].get("quoteAt"))
            latest[s] = dict(e, freshness=status)
            gate = scored.get(s,{}).get("gate")
            if status != "FRESH" or not gate or gate["reasons"] or scored[s]["direction"] != plan["mtfScore"]["direction"]:
                if status == "FRESH":
                    latest[s]["freshness"] = "WAIT"
                continue
            mtf = plan["mtfScore"]
            out = e["result"]
            price = quotes[s].get("livePrice")
            if not price or not min(out["tp"],out["sl"]) < price < max(out["tp"],out["sl"]):
                latest[s]["freshness"] = "WAIT"
                continue
            top.append(dict(symbol=s, episode=latest[s], mtfScore=mtf, direction=mtf["direction"],
                            candidate=True, status="PENDING", setupActive=True, lastSeen=scored[s]["lastSeen"],
                            startedAt=e["decision"], lastScore=mtf["average"], final=mtf["average"],
                            filterId=mtf["version"], lastPrice=price, baselinePrice=out["entry"],
                            triggerPct=plan["target"],stopPct=plan["stop"],
                            currentMarketPct=100*(price/out["entry"]-1)))
        top.sort(key=lambda r: (-abs(r["final"]-50),r["symbol"]))
        for e in top:
            events.setdefault(e["symbol"], []).append(e)
        top = top[:3]
    for e in snapshot.get("targets", []):
        if 0 <= now-e["lastSeen"] <= 6*3600000:
            events.setdefault(e["symbol"], []).append(e)
    result = []
    for m in market:
        r = scored.get(m["symbol"])
        journeys = events.get(m["symbol"], [])
        categories = list(dict.fromkeys(("POTENSI_" if e["status"] == "PENDING" else "SUDAH_") +
                                        ("NAIK" if e["direction"]=="UP" else "TURUN") for e in journeys))
        result.append(dict(m, **(dict(score=r["final"], final=r["final"], mtfScore=r["mtfScore"],
                                     direction=r["direction"], lastSeen=r["lastSeen"],
                                     pct15m=r.get("pct15m"), pct60m=r.get("pct60m"), relVolume5m=r.get("relVolume5m"),
                                     trend1h=r.get("trend1h"), trend4h=r.get("trend4h"),
                                     lastClosed5m=r["mtfScore"]["frames"]["5m"]["closeTime"]) if r else {}),
                           episode=latest.get(m["symbol"]), gate=r.get("gate") if r else None,
                           journeys=journeys, categories=categories,
                           category=categories[0] if categories else "NETRAL"))
    return result, top
