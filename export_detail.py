"""Additional read-only daily CSVs, streamed into the original analysis ZIP."""
import csv
import io
import json
import sqlite3
import tempfile
import zipfile
import zlib
from candle_recovery import valid_kline
from move_path import classify

LIMIT = 96_000_000  # decimal bytes, including central directory
RESERVE = 1_000_000   # deflate output, formula audit, manifest and central directory
HOUR = 3_600_000
TECH = ('price pct5m pct15m pct60m pct24h turnover24h longScore shortScore '
        'potentialUp potentialDown atr5mPct trend1h trend4h rsi15m relVolume5m '
        'ema15mDistancePct vwapBias vwapDistanceATR oi15mPct volumePhase '
        'candleSource liveFilter promotionReasons contractType underlyingType '
        'oiAvailable trigger15mPct trigger60mPct researchCandidates').split()
FEATURES = 'ema21_5 ema21_15 ema9_5 rsi5 macd5 vwap'.split()
MULTI = 'flow5 flow15 flow60 volumeZ tradeZ avgTradeSizeZ atrRatio rangeATR bodyATR'.split()
MICRO = ('tradeQuote cvdQuote flow imbalance weightedObiQuote ofiQuote '
         'bidDepthQuote5 askDepthQuote5 spreadPct liqBuy liqSell vpin').split()
BARS = ('symbol closeMs receivedMs openMs open high low close volume '
        'quoteVolume trades takerBuyVolume takerBuyQuote').split()
TECH_HEADER = ['symbol','recordedMs','closeMs',*TECH,*FEATURES,*MULTI]
AUDIT_HEADER = ('symbol recordedMs closeMs contractType underlyingType promotionReasons researchCandidates '
                'pct5m atr5mPct relVolume5m flow5 flow15 flow60 volumeZ atrRatio rangeATR bodyATR').split()


def staged_technical(db, now, budget, stage):
    """Measure deflated CSV before choosing a schema. Read SQLite only once."""
    info = {'invalid':0}
    size = 0
    compressor = zlib.compressobj(6,zlib.DEFLATED,-15)
    buf = io.StringIO(newline='')
    writer = csv.writer(buf,lineterminator='\n')
    writer.writerow(TECH_HEADER)
    def flush():
        data = buf.getvalue().encode('utf-8')
        stage.write(data)
        buf.seek(0)
        buf.truncate()
        return len(compressor.compress(data))
    for row in technical(db,now-24*HOUR,now,info):
        writer.writerow(row)
        if buf.tell() >= 32768:
            size += flush()
    size += flush()+len(compressor.flush())
    stage.seek(0)
    compact = size+4096 > budget
    def reader(db,start,now,output):
        output.update(invalid=info['invalid'],profile='audit_core' if compact else 'full')
        with io.TextIOWrapper(stage,encoding='utf-8',newline='') as src:
            data=csv.DictReader(src)
            for row in data:
                row['recordedMs']=int(row['recordedMs'])
                if compact and row['researchCandidates']:
                    try:
                        tags=json.loads(row['researchCandidates'])
                        if isinstance(tags,list):
                            row['researchCandidates']=json.dumps([
                                {k:t[k] for k in ('id','direction','version') if k in t}
                                for t in tags if isinstance(t,dict) and t.get('id') in (row['liveFilter'],'R08_MULTI_CORE')
                            ],separators=(',',':'),ensure_ascii=False)
                    except ValueError:
                        pass
                yield [row[k] for k in (AUDIT_HEADER if compact else TECH_HEADER)]
    return (AUDIT_HEADER if compact else TECH_HEADER),reader


def fields(obj, keys):
    for key in keys:
        value = obj.get(key)
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
        yield value


def decoded(raw, expected, info):
    try:
        data = json.loads(raw)
        if isinstance(data, expected):
            return data
    except (ValueError, TypeError):
        pass
    info['invalid'] += 1


def candles(db, start, now, info, interval):
    step = {'1m': 60000, '5m': 300000, '15m': 900000, '1h': HOUR, '4h': 4*HOUR}[interval]
    for sym, ts, received, raw in db.execute(
            'SELECT symbol,source_ts,received_at,payload FROM market_observations '
            'WHERE kind=? AND source_ts>? AND source_ts<=? AND received_at<=? '
            'ORDER BY source_ts DESC', ('kline_'+interval, start, now, now)):
        bar = decoded(raw, list, info)
        if bar is None:
            continue
        if (not valid_kline(bar, step) or bar[6] != ts or bar[0] != ts+1-step or
                received <= ts):
            info['invalid'] += 1
            continue
        yield [sym, ts, received, *bar[:6], *bar[7:11]]


def technical(db, start, now, info):
    for sym, recorded, ts, raw in db.execute(
            'SELECT symbol,recorded_at,candle_time,payload FROM research_snapshots '
            'WHERE recorded_at>? AND recorded_at<=? AND candle_time<=? '
            'ORDER BY recorded_at DESC', (start, now, now)):
        obj = decoded(raw, dict, info)
        if obj is not None:
            features = obj.get('researchFeatures')
            features = features if isinstance(features, dict) else {}
            multi = features.get('multi')
            yield [sym, recorded, ts, *fields(obj, TECH), *fields(features, FEATURES),
                   *fields(multi if isinstance(multi, dict) else {}, MULTI)]


def micro(db, start, now, info, symbols):
    # Index is (symbol, candle_time). Avoid scanning the entire WS history.
    info['scope'] = 'symbols in exported 5m, alphabetical then newest first'
    for sym in sorted(symbols):
        for ts, observed, raw in db.execute(
                'SELECT candle_time,observed_at,payload FROM ws_minute_snapshots '
                'WHERE symbol=? AND candle_time>? AND candle_time<=? AND observed_at<=? '
                'ORDER BY candle_time DESC', (sym, start, now, now)):
            obj = decoded(raw, dict, info)
            if obj is None:
                continue
            if not isinstance(obj.get('micro'), dict):
                info['invalid'] += 1
                continue
            yield [sym, ts, observed, obj.get('close'), obj.get('lagMs'), *fields(obj['micro'], MICRO)]


def events(db, start, now, info, tables):
    for row in db.execute(
        'SELECT symbol,started_at,id,filter_id,direction,status,baseline_time,baseline_price,'
        'trigger_pct,initial_score,confirmed_at,last_seen,last_price,peak_close_pct,peak_wick_pct,'
        'last_score,setup_active,stop_pct,ended_at,end_reason FROM events '
        'WHERE started_at>? AND started_at<=? AND coalesce(last_seen,started_at)<=? '
        'AND coalesce(ended_at,started_at)<=? AND coalesce(confirmed_at,started_at)<=? '
        'ORDER BY started_at DESC,id DESC', (start, now, now, now, now)):
        group = 'UNKNOWN'
        if 'research_snapshots' in tables:
            snapshot = db.execute(
                'SELECT payload FROM research_snapshots WHERE symbol=? AND candle_time=? AND recorded_at<=?',
                (row[0], row[6], row[1])).fetchone()
            if snapshot:
                meta = decoded(snapshot[0], dict, info) or {}
                if meta.get('contractType') and meta.get('underlyingType'):
                    group = classify(row[0], meta['contractType'], meta['underlyingType'])
        yield [*row, group]


def shadow(db, start, now, info, tables):
    version = ('(SELECT v.version FROM r12_events v WHERE v.symbol=e.symbol AND v.cutoff=e.cutoff '
               'AND v.rule=e.rule AND v.direction=e.direction AND v.decision=e.decision)'
               if 'r12_events' in tables else 'NULL')
    yield from db.execute(
        'SELECT e.symbol,e.decision,e.id,e.cutoff,e.rule,e.direction,e.entry_at,e.quote,e.atr,'
        f'o.horizon,o.state,o.gross,o.mfe,o.mae,o.evaluated,{version} FROM r12_entries e '
        'LEFT JOIN r12_outcomes o ON o.entry_id=e.id AND o.evaluated<=? '
        'WHERE e.decision>? AND e.decision<=? AND e.cutoff<=? '
        'ORDER BY e.decision DESC,e.id DESC,o.horizon', (now, start, now, now))


def lab_r10(db,start,now,info):
    yield from db.execute(
        "SELECT symbol,decision,cutoff,source,direction,atr_pct,tags FROM r10_setups "
        "WHERE decision>? AND decision<=? AND cutoff<=decision ORDER BY decision DESC",
        (start,now))


def lab_ready(db,start,now,info,table):
    if table not in ('r11','r111'):
        raise ValueError('unknown ready ledger')
    rule="'R11_READY'" if table=='r11' else "'R111:'||coalesce(r.setup,'UNKNOWN')||':'||coalesce(r.variant,'UNKNOWN')"
    yield from db.execute(
        f"SELECT r.symbol,r.decision,r.cutoff,{rule},e.version,r.direction,r.atr "
        f"FROM {table}_ready r LEFT JOIN {table}_events e ON e.symbol=r.symbol AND e.cutoff=r.cutoff "
        "AND e.state='READY' AND e.decision=r.decision AND e.direction=r.direction "
        "WHERE r.decision>? AND r.decision<=? AND r.cutoff<=r.decision ORDER BY r.decision DESC",
        (start,now))


def lab_r112(db,start,now,info):
    yield from db.execute(
        "SELECT r.symbol,r.decision,r.cutoff,'R112:'||r.cohort,e.version,r.direction,r.atr "
        "FROM r112_entries r LEFT JOIN r112_events e ON e.symbol=r.symbol AND e.cutoff=r.cutoff "
        "AND e.decision=r.decision WHERE r.decision>? AND r.decision<=? "
        "AND r.cutoff<=r.decision ORDER BY r.decision DESC",(start,now))


def micro_anchor(runtime,now):
    start,end=runtime.get('sessionStartMs'),runtime.get('lastScanMs')
    if (runtime.get('matchingProcessStart') is True and runtime.get('sessionId')
            and type(start) is int and type(end) is int and 0<=start<=end<=now):
        return end
    return now


def append_detail(path, db, now, tables, notify, production=None):
    """Bound compressed output by checking bytes actually written every 32 KiB."""
    sections = {}
    symbols = set()
    with zipfile.ZipFile(path, 'a', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        def section(name, required, hours, header, reader, *args, anchor=None):
            end = now if anchor is None else anchor
            start = end-hours*HOUR
            info = sections[name] = dict(fromExclusiveMs=start, toInclusiveMs=end,
                                         rows=0, invalid=0, status='empty', clock=header[1])
            missing = sorted(set(required)-tables)
            if missing:
                info.update(status='unavailable', missing=missing)
                return
            if z.fp.tell() >= LIMIT-RESERVE:
                info.update(status='size_limit')
                return
            notify('Detail '+name+' ...')
            dest = 'detail/'+name+'.csv'
            buffer = io.StringIO(newline='')
            writer = csv.writer(buffer, lineterminator='\n')
            writer.writerow(header)
            info['file'] = dest
            with z.open(dest, 'w') as out:
                try:
                    for row in reader(db, start, end, info, *args):
                        if buffer.tell() >= 32768:
                            out.write(buffer.getvalue().encode('utf-8'))
                            buffer.seek(0)
                            buffer.truncate()
                            if z.fp.tell() >= LIMIT-RESERVE:
                                info.update(status='size_limit')
                                break
                        ts = row[1]
                        writer.writerow(row)
                        if name == 'candles_5m':
                            symbols.add(row[0])
                        info['rows'] += 1
                        info['earliestMs'] = min(info.get('earliestMs', ts), ts)
                        info['latestMs'] = max(info.get('latestMs', ts), ts)
                        info['status'] = 'ok'
                except sqlite3.OperationalError as exc:
                    info.update(status='query_error', error=str(exc)[:200])
                out.write(buffer.getvalue().encode('utf-8'))
            info['compressedBytes'] = z.getinfo(dest).compress_size

        def bars(interval):
            section('candles_'+interval, ['market_observations'], 36 if interval=='15m' else 24, BARS, candles, interval)

        bars('5m')
        section('events', ['events'], 24,
                'symbol started_at id filter_id direction status baseline_time baseline_price trigger_pct '
                'initial_score confirmed_at last_seen last_price peak_close_pct peak_wick_pct last_score '
                'setup_active stop_pct ended_at end_reason assetGroup'.split(), events, tables)
        section('r12', ['r12_entries', 'r12_outcomes'], 24,
                'symbol decision id cutoff rule direction entry_at quote atr horizon state gross mfe mae evaluated version'.split(),
                shadow, tables)
        # Guarantee price paths get priority over optional technical fields.
        bars('1m')
        budget=LIMIT-RESERVE-z.fp.tell()
        if 'research_snapshots' in tables and budget>0:
            notify('Measuring technical CSV for the remaining ZIP budget ...')
            try:
                with tempfile.TemporaryFile(dir=path.parent) as stage:
                    header,reader=staged_technical(db,now,budget,stage)
                    section('technical',['research_snapshots'],24,header,reader)
            except sqlite3.OperationalError as exc:
                sections['technical']=dict(status='query_error',invalid=0,rows=0,error=str(exc)[:200])
        else:
            section('technical',['research_snapshots'],24,TECH_HEADER,technical)
        # Versioned candidate ledger entries are exported separately from
        # outcomes, so future state cannot be mistaken for an entry feature.
        section('lab_r10', ['r10_setups'],24,
                'symbol decision cutoff source direction atrPct tags'.split(),
                lab_r10)
        section('lab_r11', ['r11_ready','r11_events'],24,
                'symbol decision cutoff rule version direction atrPct'.split(),
                lab_ready,'r11')
        section('lab_r111', ['r111_ready','r111_events'],24,
                'symbol decision cutoff rule version direction atrPct'.split(),
                lab_ready,'r111')
        section('lab_r112', ['r112_entries','r112_events'],24,
                'symbol decision cutoff rule version direction atrPct'.split(),
                lab_r112)
        for interval in ('15m', '1h', '4h'):
            bars(interval)
        # Keep the rolling audit freeze unchanged; anchor the short micro
        # sample to the matched collector session instead of an idle export.
        runtime=json.loads(z.read('manifest.json')).get('runtimeSnapshot',{})
        anchor=micro_anchor(runtime,now)
        section('micro_1m', ['ws_minute_snapshots'], 2,
                ['symbol', 'closeMs', 'observedMs', 'close', 'lagMs', *MICRO], micro, symbols,
                anchor=anchor)
        sections['micro_1m']['anchor']='matched_last_scan' if anchor!=now else 'export_snapshot'
    db.rollback()  # Audit only the exact rows delivered. Release the live WAL reader first.
    research_r8 = {'status':'unavailable','reason':'production location not supplied'}
    if production is not None:
        from export_r8 import export_into
        notify('Exporting rolling R8 capture snapshot ...')
        with zipfile.ZipFile(path, 'a', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            research_r8 = export_into(z, production, now, LIMIT-RESERVE-z.fp.tell())
        notify('R8 capture: '+research_r8['status'])
    from formula_audit import replay
    from missed_moves import census
    from long_move_audit import audit as long_move_audit
    notify('Replaying formula decisions against exported 1m candles ...')
    with zipfile.ZipFile(path) as source:
        report, audit = replay(source, sections, now)
        notify('Checking all-market 5% moves against recorded signals ...')
        moves = census(source, sections, now)
        notify('Replaying long market moves, market regimes and TP/SL through 6h ...')
        longer = long_move_audit(source,sections,now)
    with zipfile.ZipFile(path, 'a', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        if report:
            if len(report) <= LIMIT - path.stat().st_size - 100_000:
                audit['file'] = 'detail/formula_audit.csv'
                z.writestr(audit['file'], report)
            else:
                audit['status'] = 'size_limit'
        move_bytes = json.dumps(moves, ensure_ascii=False, indent=2).encode('utf-8')
        move_info = {'status':moves['status']}
        if len(move_bytes) < LIMIT-z.fp.tell()-100_000:
            move_info['file'] = 'detail/missed_moves.json'
            z.writestr(move_info['file'], move_bytes)
        else:
            move_info['status'] = 'size_limit'
        long_bytes=json.dumps(longer,ensure_ascii=False,separators=(',',':')).encode('utf-8')
        long_info={'status':longer['status']}
        if len(zlib.compress(long_bytes,6))+4096 < LIMIT-z.fp.tell()-100_000:
            long_info['file']='detail/long_moves.json'
            z.writestr(long_info['file'],long_bytes)
        else:
            long_info['status']='size_limit'
        index = dict(schema='scalp-radar-detail-v1', snapshotMs=now, maxZipBytes=LIMIT,
                     symbols5m=len(symbols), sections=sections, formulaAudit=audit, missedMoves=move_info,
                     longMoves=long_info, researchR8=research_r8,
                     notes=['UTF-8 CSV. Unix ms UTC. Join candles by symbol + closeMs. Check receivedMs, recordedMs and observedMs before replay.',
                            'Technical profile audit_core retains the audit inputs and live/R08 candidate identities only. Other technical columns and tag scores omitted to protect minute paths.',
                            'Taker net USDT = 2 * takerBuyQuote - quoteVolume. Missing or zero volume has no direction.',
                            'Latest stored observations only. Missing rows and size_limit do not mean zero activity. See coin_continuity.csv.',
                            'Events contain later state. R12 entry_at is scheduled. Missing outcomes are unknown. Never use outcomes as entry features.'])
        z.writestr('detail/manifest.json', json.dumps(index, ensure_ascii=False, indent=2))
        if audit['status'] != 'ok':
            notify('Formula audit: '+audit['status']+' (see detail/manifest.json)')
    if path.stat().st_size > LIMIT:
        raise RuntimeError('Detail exceeds the final ZIP limit. Use tools/EXPORT-LITE.bat.')
    return sections
