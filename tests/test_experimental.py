"""Offline contracts for the Experimental tab and its isolation from production."""
import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from scanner import experimental as exp
from stream_engine import StreamEngine, TF, close_at

NOW = 1_800_000_067_000


def bars(tf, slope=1, count=None):
    step = TF[tf]
    count = count or max(exp.WINDOW, exp.frame_windows(exp.load_formula()).get(tf,exp.WINDOW))
    start = close_at(NOW, step) + 1 - count * step
    result = []
    for i in range(count):
        price = 100 + slope * i * .05
        t = start + i * step
        result.append([t, price, price+.1, price-.1, price, 10, t+step-1, price*10, 8, 5, 5*price, '0'])
    return result


class ExperimentalTests(unittest.TestCase):
    def setUp(self):
        self.formula = exp.load_formula()
        self.raw = {tf: bars(tf) for tf in exp.FRAMES}

    def test_payload_cutoffs_mean_and_six_contributions(self):
        row = exp.score('A', self.raw, NOW, self.formula)
        self.assertEqual(row['direction'], 'UP')
        model = row['mtfScore']
        self.assertEqual(model['cutoff'], close_at(NOW, TF['1m']))
        for tf, frame in model['frames'].items():
            self.assertEqual(frame['closeTime'], close_at(NOW, TF[tf]))
            items = frame['factors']
            self.assertEqual([i['group'] for i in items], ['PRIMARY']*3+['SECONDARY']*3)
            self.assertEqual(sum(i['max'] for i in items), 100)
            self.assertAlmostEqual(sum(i['points'] for i in items), frame['score'])
            self.assertTrue(all(0 <= i['points'] <= i['max'] for i in items))
        self.assertEqual(row['final'], sum(f['score'] for f in model['frames'].values()) / 3)
        self.raw['1m'] = bars('1m', -1)
        self.assertEqual(exp.score('A', self.raw, NOW, self.formula)['status'], 'MIXED')

    def test_three_hour_windows_weights_and_periods(self):
        windows = exp.frame_windows(self.formula)
        self.assertEqual(windows, {'1m':180,'5m':36,'15m':12})
        prepared = exp.prepare_frames(self.raw,NOW,windows=windows)
        self.assertEqual({tf:len(rows) for tf,rows in prepared.items()},windows)
        for selection in ('active','experimental'):
            formula = exp.load_formula(selection=selection)
            scored = exp.score('A',self.raw,NOW,formula)['mtfScore']
            for tf,frame in scored['frames'].items():
                self.assertEqual([f['max'] for f in frame['factors']],[23,22,23,11,10,11])
                self.assertEqual([f['periods'] for f in frame['factors']],
                    [s.get('periods15m',s['periods']) if tf=='15m' else s['periods'] for s in formula['slots']])
        for tf,n in windows.items():
            short = dict(self.raw,**{tf:self.raw[tf][-(n-1):]})
            self.assertEqual(exp.score('A',short,NOW,self.formula),dict(symbol='A',status='WARMUP'))
        cfg = json.loads(exp.CONFIG.read_text()); cfg['active']='scalp-01'
        old = exp.load_formula(data=cfg)
        self.assertEqual(old['version'],'scalp-01-ac25c4f923')
        self.assertEqual(exp.frame_windows(old),dict.fromkeys(exp.FRAMES,99))

    def test_directional_experimental_matches_research_math_without_changing_primary(self):
        from scan_math import research_frame
        formula=exp.load_formula(selection='experimental')
        self.assertEqual(formula['scoring'],'directional-v2')
        self.assertEqual(self.formula['scoring'],'score-v1')
        prepared=exp.prepare_frames(self.raw,NOW,windows=exp.frame_windows(formula))
        result=exp.score_prepared('A',prepared,NOW,formula)
        for tf,rows in prepared.items():
            slots=[dict(s,periods=s.get('periods15m',s['periods'])) if tf=='15m' else s for s in formula['slots']]
            self.assertAlmostEqual(result['mtfScore']['frames'][tf]['score'],research_frame(rows,slots,{}))
        self.assertEqual(exp.score('A',{tf:bars(tf,0) for tf in exp.FRAMES},NOW,formula)['final'],50)

    def test_support_has_no_direction_and_no_lookahead(self):
        raw = {tf: bars(tf, 0) for tf in exp.FRAMES}
        for rows in raw.values():
            rows[-1][7] *= 20
        neutral = exp.score('A', raw, NOW, self.formula)
        self.assertEqual(neutral['final'], 50)
        self.assertEqual(neutral['direction'], 'NEUTRAL')
        raw['1m'].append([NOW, 1, 2, 1, 2, 2, NOW+59999])
        self.assertEqual(exp.score('A', raw, NOW, self.formula), neutral)
        down = {tf: bars(tf, -1) for tf in exp.FRAMES}
        self.assertLess(exp.score('A', down, NOW, self.formula)['final'], 50)

    def test_no_fake_score_on_gap_stale_bad_volume_or_zero_denominator(self):
        for mode in ('gap','stale','nan','zero'):
            raw = {tf: bars(tf) for tf in exp.FRAMES}
            if mode == 'gap':
                raw['5m'][-5] = raw['5m'][-6]
            elif mode == 'stale':
                raw['1m'].pop()
            elif mode == 'nan':
                raw['15m'][-1][7] = math.nan
            else:
                for r in raw['15m']:r[5] = r[7] = 0
            self.assertEqual(exp.score('A', raw, NOW, self.formula), dict(symbol='A',status='WARMUP'))

    def test_swap_indicators_change_weights_or_add_formula_by_config_only(self):
        cfg = json.loads(exp.CONFIG.read_text())
        preset = cfg['formulas'][cfg['active']]
        cfg['formulas']['second'] = preset
        cfg['active'] = 'second'
        preset['primary'][0] = dict(id='EMA', periods=[9, 21], periods15m=[3,8], weight=27)
        preset['secondary'][1] = dict(id='ROC', periods=[4], weight=6)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'formulas.json'
            path.write_text(json.dumps(cfg))
            alt = exp.load_formula(path)
            mark = exp.score('A', self.raw, NOW, alt)['mtfScore']
            self.assertNotEqual(mark['version'], self.formula['version'])
            self.assertEqual(mark['frames']['1m']['factors'][0]['max'], 27)
            for invalid in [dict(weight=0),dict(id='ROC'),dict(id='CUSTOM'),
                            dict(periods=[22,9]),dict(periods=[False,21]),dict(weight=30)]:
                preset['primary'][0] = dict(dict(id='EMA', periods=[9,21], periods15m=[3,8], weight=27), **invalid)
                path.write_text(json.dumps(cfg))
                with self.assertRaises(ValueError):exp.load_formula(path)
            preset['secondary'].pop()
            path.write_text(json.dumps(cfg))
            with self.assertRaises(ValueError):exp.load_formula(path)

    def test_stream_all_symbols_no_sql_or_rest_and_late_receipt(self):
        stream = StreamEngine()
        stream.set_symbols({'A','B'})
        for tf, rows in self.raw.items():
            stream.seed('A',tf,rows,NOW)
            stream.seed('B',tf,rows,NOW+100)
        with patch.object(app,'STREAM',stream),patch.object(app,'EXPERIMENTAL',{}), \
             patch.object(app,'request_market',side_effect=AssertionError), \
             patch('sqlite3.connect',side_effect=AssertionError):
            app.refresh_experimental(NOW)
            first, second = app.EXPERIMENTAL['rows']
            self.assertGreater(first['final'],50)
            self.assertEqual(second,dict(symbol='B',status='WARMUP'))
            with patch.object(exp,'load_formula',side_effect=ValueError('invalid preset')):
                app.refresh_experimental(NOW+100)
            self.assertEqual(app.EXPERIMENTAL,dict(status='CONFIG_ERROR',rows=[]))

    def test_pair_uses_same_candle_windows_and_separate_versions(self):
        stream = StreamEngine()
        stream.set_symbols({'A'})
        for tf, rows in self.raw.items():
            stream.seed('A', tf, rows, NOW)
        with patch.object(stream, 'candles', wraps=stream.candles) as read, patch.object(exp,'parse_klines',wraps=exp.parse_klines) as parse, patch.dict(os.environ, {'SCANNER_COMPACT':'1'}):
            with patch.object(exp,'price_zones',side_effect=AssertionError('zones before eligibility')):
                views = exp.snapshot_pair(stream, NOW)
        self.assertEqual(read.call_count, len(exp.FRAMES)+2) # display-only native 1h/4h context
        self.assertEqual(parse.call_count, len(exp.FRAMES))
        primary, alternate = views['futures'], views['experimental']
        self.assertNotEqual(primary['version'], alternate['version'])
        self.assertEqual(primary['observedAt'], alternate['observedAt'])
        self.assertEqual(primary['rows'][0]['mtfScore']['cutoff'], alternate['rows'][0]['mtfScore']['cutoff'])
        self.assertNotEqual(primary['formula']['slots'], alternate['formula']['slots'])
        with patch.object(app, 'COMPACT', True), patch.object(app, 'STREAM', stream), patch.object(app, 'SCREEN_HISTORY') as ledger, patch.object(app,'FUTURES_SCORE',{}), patch.object(app,'EXPERIMENTAL',{}), patch.dict(os.environ, {'SCANNER_COMPACT':'1'}):
            app.refresh_experimental(NOW)
            self.assertEqual(ledger.record.call_count, 2)
            self.assertNotEqual(app.FUTURES_SCORE['version'], app.EXPERIMENTAL['version'])

    def test_identical_indicators_computed_once_and_scores_unchanged(self):
        import scan_math
        stream = StreamEngine()
        stream.set_symbols({'A'})
        for tf, rows in self.raw.items():
            stream.seed('A', tf, rows, NOW)
        expected = [exp.score('A', self.raw, NOW, exp.load_formula(selection=key))
                    for key in ('active', 'experimental')]
        with patch('scan_math.rsi', wraps=scan_math.rsi) as rsi, \
             patch('scan_math.atr', wraps=scan_math.atr) as atr, \
             patch('scan_math.relative_volume', wraps=scan_math.relative_volume) as volume, \
             patch('scan_math.directional_movement', wraps=scan_math.directional_movement) as adx:
            pair = exp.snapshot_pair(stream, NOW)
        self.assertEqual([f.call_count for f in (rsi, atr, volume, adx)], [3]*4)
        for result, ref in zip(pair.values(), expected):
            self.assertEqual(result['rows'][0]['mtfScore'], ref['mtfScore'])

    def test_dashboard_isolates_experimental_and_filters_before_ranking(self):
        stream = StreamEngine()
        state = dict(app.SCAN_STATE, rows=[{'symbol':'A'}], universe=12, errors=[])
        alternate = exp.score('A', self.raw, NOW, exp.load_formula(selection='experimental'))
        hidden = [dict(alternate, symbol=str(i), final=100) for i in range(11)]
        with patch.object(app, 'COMPACT', True), patch.object(app, 'STREAM', stream), \
             patch.object(app, 'EXPERIMENTAL', dict(observedAt=NOW, rows=hidden+[alternate])), \
             patch.object(app, 'schedule_scan', return_value=(state, False, 'all', NOW)):
            result = app.read_scanner(preset='experimental')
            self.assertEqual(result['signals'], [])  # A score alone is never an entry.
            self.assertEqual(result['rows'][0]['mtfScore'], alternate['mtfScore'])
            self.assertEqual(result['successful'], 1)

    def test_zones_need_two_confirmations_and_ignore_future_candles(self):
        from scan_math import price_zones
        for frames in (exp.FRAMES, exp.SWING_FRAMES):
            raw = {tf: bars(tf, 0) for tf in frames}
            for i, tf in enumerate(frames):
                raw[tf][-3][2] = 101 + i * .1
                raw[tf][-5][3] = 99 - i * .1
                raw[tf][-1][2] = 100.9
                raw[tf].append([NOW, 100, 200, 30, 100, 5, NOW+TF[tf]])
            prepared = exp.prepare_frames(raw, NOW, frames, exp.frame_windows(self.formula, frames))
            result = exp.score_prepared('A', prepared, NOW, self.formula)
            self.assertEqual(set(result['mtfScore']['frames']), set(frames))
            self.assertEqual(result['final'], 50)
            levels = price_zones(prepared, 100, 1)
            self.assertEqual(levels['support'][0]['strength'], 3)
            self.assertEqual(levels['resistance'][0]['frames'], list(frames))
            self.assertAlmostEqual(levels['resistance'][0]['distancePct'], 1.1)
            self.assertAlmostEqual(levels['support'][0]['price'], 98.9)
            self.assertEqual(price_zones({frames[0]:prepared[frames[0]]},100,1)['support'], [])
            self.assertEqual(price_zones(prepared,100,0)['resistance'], [])

    def test_only_current_eligible_episode_can_fill_top(self):
        snap = dict(observedAt=NOW, rows=[], episodes=[])
        market = []
        for idx in range(5):
            symbol = "TEST"+str(idx)
            row = exp.score(symbol,self.raw,NOW,self.formula)
            row["gate"] = dict(reasons=[])
            snap["rows"].append(row)
            snap["episodes"].append(dict(symbol=symbol,decision=NOW-120000,entryAt=NOW-60000,
                state="PENDING",active=True,expiresAt=NOW+780000,plan=dict(mtfScore=row["mtfScore"],target=4,stop=2),
                result=dict(entry=100,tp=104,sl=98),freshness="FRESH"))
            market.append(dict(symbol=symbol,quoteAt=NOW,livePrice=100))
        self.assertEqual(len(exp.dashboard_rows(market,snap,NOW)[1]),3)
        snap["episodes"][1]["expiresAt"] = NOW
        market[2]["quoteAt"] = NOW-10001
        market[3]["livePrice"] = 104
        snap["rows"][4]["gate"]["reasons"] = ["WIDE_STOP"]
        rows,top = exp.dashboard_rows(market,snap,NOW)
        self.assertEqual([e["symbol"] for e in top],["TEST0"])
        self.assertEqual([r["episode"]["freshness"] for r in rows],["FRESH","EXPIRED","STALE","WAIT","WAIT"])

    def test_coin_filter_and_last_good_list(self):
        from market_archive import signal_symbols
        base = dict(contractType="PERPETUAL",underlyingType="COIN",underlyingSubType=["Crypto"],
                    quoteAsset="USDT",marginAsset="USDT",status="TRADING")
        info = dict(symbols=[dict(base,symbol="GOOD"),dict(base,symbol="INDEX",underlyingType="INDEX"),
                             dict(base,symbol="ETF",contractType="TRADIFI_PERPETUAL"),
                             dict(base,symbol="FX",underlyingSubType=["TradFi"]),
                             dict(base,symbol="UNKNOWN",underlyingType=None),
                             dict(base,symbol="XAUUSDT",contractType="TRADIFI_PERPETUAL",underlyingType="COMMODITY",underlyingSubType=["TradFi"]),
                             dict(base,symbol="XAGUSDT",contractType="TRADIFI_PERPETUAL",underlyingType="COMMODITY",underlyingSubType=["TradFi"]),
                             dict(base,symbol="TSLAUSDT",contractType="TRADIFI_PERPETUAL",underlyingType="EQUITY",underlyingSubType=["TradFi"])])
        self.assertEqual(signal_symbols(info),{"GOOD","XAUUSDT"})
        self.assertEqual(signal_symbols(info,include_gold=False),{"GOOD"})
        gold = info["symbols"][-3]
        for invalid in (dict(status="BREAK"),dict(marginAsset="USDC"),dict(quoteAsset="USDC"),dict(contractType="CURRENT_QUARTER")):
            self.assertEqual(signal_symbols(dict(symbols=[dict(gold,**invalid)])),set())
        with patch.object(app,"COMPACT",True), patch.object(app,"LAST_COIN_EXCHANGE",None), \
             patch.object(app,"request_market",side_effect=[info,{},TimeoutError()]):
            good = app.scanner_exchange()
            self.assertEqual([s["symbol"] for s in good["symbols"]],["GOOD","XAUUSDT"])
            self.assertEqual(app.scanner_exchange(),good)
            self.assertEqual(app.scanner_exchange(),good)

        # Test the actual scanner path, including the shared WebSocket universe.
        stream = StreamEngine()
        ticker = [dict(symbol=s["symbol"],quoteVolume="100000000",lastPrice="100",priceChangePercent="0")
                  for s in info["symbols"]]
        with patch.object(app,"COMPACT",True), patch.object(app,"STREAM",stream),              patch.object(app,"LAST_COIN_EXCHANGE",None), patch.object(app,"request_market",side_effect=[info,ticker,info]):
            rows, coverage = app.active_tickers("all",30000000,tracked={"TSLAUSDT"})
            self.assertEqual({r["symbol"] for r in rows},{"GOOD","XAUUSDT"})
            self.assertEqual(stream.symbols,{"GOOD","XAUUSDT"})
            self.assertEqual(coverage["universe"],2)
            self.assertEqual(app.active_symbols(),{"GOOD","XAUUSDT"})

    def test_shared_indicator_export_round_trip(self):
        import csv, io, sqlite3, threading, zipfile
        from scanner.screening_history import ScreeningHistory, export_zip, share_readings
        stream = StreamEngine()
        stream.set_symbols({"A"})
        for tf, rows in self.raw.items():
            stream.seed("A",tf,rows,NOW)
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{"SCANNER_COMPACT":"1"}):
            path = Path(root)/"signals.sqlite3"
            sqlite3.connect(path).close()
            h = ScreeningHistory(path,threading.RLock())
            pair = exp.snapshot_pair(stream,NOW)
            share_readings(pair)
            expected = {}
            for snap in pair.values():
                h.record(snap,NOW+100)
                frames = snap["rows"][0]["mtfScore"]["frames"]
                for tf, frame in frames.items():
                    expected[snap["version"],tf] = [f["value"] for f in frame["factors"]]
            with h.db() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM entry_inputs").fetchone()[0],1)
                raw = db.execute("SELECT readings FROM shared_readings WHERE timeframe='1m'").fetchone()[0]
                self.assertEqual(len(json.loads(raw)),8)
            part, = export_zip(path,Path(root)/"result.zip")
            with zipfile.ZipFile(part) as z:
                self.assertIn("entry_episodes.csv",z.namelist())
                rows = csv.DictReader(io.StringIO(z.read("screening_results.csv").decode()))
                actual = {(r["formula"],r["timeframe"]):json.loads(r["indicator_values"])
                          for r in rows if r["timeframe"]!="AVG"}
                self.assertEqual(actual,expected)

    def test_invalid_alternate_does_not_break_primary(self):
        stream = StreamEngine()
        stream.set_symbols({'A'})
        for tf, rows in self.raw.items():
            stream.seed('A', tf, rows, NOW)
        config = json.loads(exp.CONFIG.read_text())
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'formulas.json'
            for alternate, expected in ((None,'NO_PRESET'),('missing','CONFIG_ERROR'),(config['active'],'CONFIG_ERROR')):
                config['experimental'] = alternate
                path.write_text(json.dumps(config))
                with patch.dict(os.environ, {'SCANNER_FORMULAS':str(path)}):
                    views=exp.snapshot_pair(stream,NOW)
                self.assertIn('mtfScore',views['futures']['rows'][0])
                self.assertEqual(views['experimental']['status'],expected)

    def test_compact_scan_metadata_does_not_use_r8_promotion(self):
        stream=StreamEngine()
        stream.set_symbols({'A'})
        ticker={'symbol':'A','turnover24h':100,'change24h':2}
        state=dict(app.SCAN_STATE,generation=123,startedAt=NOW,rows=[],errors=[])
        with patch.object(app,'COMPACT',True), patch.object(app,'STREAM',stream), patch.object(app,'SCAN_STATE',state), patch.object(app,'active_tickers',return_value=([ticker],{'universe':1,'eligible':1})), patch.object(app,'scan_cached_universe',side_effect=AssertionError('R8 called')), patch.object(app,'HISTORY',None), patch.object(app,'RECOVERY_AUDIT',None):
            app.scan_job(123,'all',0)
        self.assertEqual(state['rows'],[ticker])
        self.assertEqual(state['processed'],1)
        self.assertFalse(state['errors'])
        with patch.object(app,'COMPACT',True),patch.object(app,'STREAM',stream),patch.object(app,'FUTURES_SCORE',{'observedAt':NOW,'rows':[exp.score('A',self.raw,NOW,self.formula)]}),patch.object(app,'schedule_scan',return_value=(state,False,'all',NOW)),patch.object(app.STORE,'dashboard_snapshot',side_effect=AssertionError('legacy events queried')):
            output=app.read_scanner()
        self.assertEqual(output['engine'],'3+3')
        self.assertEqual(output['successful'],1)
        self.assertEqual(output['signals'], [])
        self.assertNotIn('baselinePrice', output['rows'][0])
