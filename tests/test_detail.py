"""Offline contract for a detailed daily ZIP and the multi-interval detail view."""
import csv
import io
import json
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

import app
from export_lite import export
from tests.test_app import fake_market, fake_candles
from decimal import Decimal
from formula_audit import results


class DailyDetail(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.db = self.root/'test.sqlite'
        self.now = 61*60000
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""
            CREATE TABLE market_observations(kind,symbol,source_ts,received_at,payload);
            CREATE TABLE research_snapshots(symbol,recorded_at,candle_time,payload);
            CREATE TABLE events(symbol,started_at,id,filter_id,direction,status,baseline_time,
              baseline_price,trigger_pct,initial_score,confirmed_at,last_seen,last_price,
              peak_close_pct,peak_wick_pct,last_score,setup_active,stop_pct,ended_at,end_reason);
            CREATE TABLE r12_entries(symbol,decision,id,cutoff,rule,direction,entry_at,quote,atr);
            CREATE TABLE r12_outcomes(entry_id,horizon,state,gross,mfe,mae,evaluated);
            CREATE TABLE r12_events(symbol,cutoff,rule,direction,decision,version);
            CREATE TABLE ws_minute_snapshots(symbol,candle_time,observed_at,payload);
            INSERT INTO research_snapshots VALUES('X',65000,59999,
             '{"contractType":"PERPETUAL","underlyingType":"COIN","researchFeatures":{"multi":{"flow5":0.25}},
               "researchCandidates":[{"id":"R08_MULTI_CORE","direction":"UP","version":"r08-test"}]}');
            INSERT INTO events VALUES('X',67000,1,'R08_MULTI_CORE','UP','PENDING',59999,98,1,77,
                NULL,70000,99,0,0,77,1,0.4,NULL,NULL);
            INSERT INTO r12_entries VALUES('X',68000,2,59999,'FLOW','DOWN',120000,70,1);
            INSERT INTO r12_events VALUES('X',59999,'FLOW','DOWN',68000,'v-test');
            INSERT INTO r12_outcomes VALUES(2,5,'OBSERVED',4,5,-5,500000);
            INSERT INTO r12_outcomes VALUES(2,15,'OBSERVED',1,5,-5,1100000);
            INSERT INTO r12_outcomes VALUES(2,30,'OBSERVED',5,5,-5,9999999);
            INSERT INTO market_observations VALUES('kline_1m','X',59999,60000,'[0,1]');
            INSERT INTO market_observations VALUES('kline_1m','Y',119999,120000,'invalid');
            """)
            for i in range(1,61):
                t = i*60000
                row = [t,100,105,95,96,1,t+59999,100,4,0.5,50,0]
                if i==1:
                    row[1:5] = [110,150,90,100]  # Entire decision minute must be excluded.
                db.execute("INSERT INTO market_observations VALUES('kline_1m','X',?,?,?)",
                           (t+59999,self.now+1 if i==27 else t+60000,json.dumps(row)))
            db.commit()

    def test_zip_replay_and_integrity(self):
        before = self.db.read_bytes()
        path = export(self.db,self.root/'daily.zip',daily_only=True,detail=True,now=self.now,complete=True)
        self.assertEqual(before,self.db.read_bytes())
        with zipfile.ZipFile(path) as archive:
            self.assertIsNone(archive.testzip())
            manifest = json.loads(archive.read('manifest.json'))
            detail = json.loads(archive.read(manifest['detailIndex']))
            self.assertEqual(detail['snapshotMs'],manifest['snapshotMs'])
            self.assertEqual(detail['sections']['candles_1m']['invalid'],2)
            self.assertEqual(detail['sections']['candles_1m']['rows'],59)
            self.assertEqual(detail['formulaAudit']['status'],'partial')
            def records(file):
                return list(csv.DictReader(io.StringIO(archive.read(file).decode())))
            self.assertEqual(records('detail/technical.csv')[0]['flow5'],'0.25')
            self.assertEqual(len(records('detail/r12.csv')),2)
            rows = {(r['source'],int(r['minutes'])):r for r in records(detail['formulaAudit']['file'])}
            self.assertEqual(len(rows),8)
            self.assertEqual(rows['events',5]['assetGroup'],'CRYPTO')
            self.assertEqual(rows['events',5]['version'],'r08-test')
            self.assertEqual(rows['events',5]['meanNetPct'],'-4.2')
            self.assertEqual(rows['events',5]['tie5'],'1')
            self.assertEqual(rows['events',5]['first5'],'0')
            self.assertEqual(rows['events',5]['adverseTouch5'],'1')
            self.assertEqual(rows['events',5]['bothTouch5'],'1')
            self.assertEqual(rows['events',5]['tie5vs5'],'1')
            self.assertEqual(rows['events',5]['firstFavorable5vs5'],'0')
            self.assertEqual(rows['events',5]['firstAdverse5vs5'],'0')
            self.assertEqual(rows['events',5]['positiveGross'],'0')
            self.assertEqual(rows['r12',5]['positiveGross'],'1')
            self.assertEqual(rows['r12',5]['tie5vs5'],'1')
            self.assertEqual(rows['r12',30]['adverseTouch5'],'0')
            self.assertEqual(rows['r12',60]['adverseTouch5'],'0')
            self.assertEqual(rows['r12',5]['decisions'],'1')
            self.assertEqual(rows['r12',5]['version'],'v-test')
            self.assertEqual(rows['r12',5]['meanNetPct'],'3.8')
            self.assertEqual(rows['r12',5]['compared'],'1')
            self.assertEqual(rows['r12',5]['mismatched'],'0')
            self.assertEqual(rows['r12',15]['mismatched'],'1')
            self.assertEqual(rows['r12',30]['incomplete'],'1')
            self.assertEqual(rows['r12',30]['meanGrossPct'],'')
            self.assertEqual(rows['r12',60]['pending'],'1')
        with self.assertRaises(RuntimeError):
            export(self.db,path,daily_only=True,detail=True)

    def test_symmetric_barrier_order_and_gap(self):
        # Exact 5% barriers, in different minutes. Reversing direction reverses
        # first-touch order, not the meaning of the legacy adverse-3% metric.
        ohlc = [(100,105,97,100),(100,100,95,100)] + [(100,100,100,100)]*3
        window = [(120000+i*60000, *(Decimal(v) for v in bar))
                  for i,bar in enumerate(ohlc)]
        up = results(window,120000,'UP')[5]
        down = results(window,120000,'DOWN')[5]
        self.assertEqual(up[3:], (1,1,2))
        self.assertEqual(down[3:], (2,1,1))
        self.assertEqual(results(window[:2]+window[3:],120000,'UP'), {})

    def test_small_budget_and_lite(self):
        with patch('export_detail.LIMIT',200000):
            path = export(self.db,self.root/'small.zip',daily_only=True,detail=True,now=self.now)
        self.assertLessEqual(path.stat().st_size,200000)
        with zipfile.ZipFile(path) as archive:
            detail = json.loads(archive.read('detail/manifest.json'))
            self.assertEqual(detail['sections']['events']['status'],'size_limit')
            self.assertEqual(detail['formulaAudit']['status'],'partial')
        with zipfile.ZipFile(export(self.db,self.root/'lite.zip',daily_only=True,now=self.now)) as archive:
            self.assertNotIn('detail/manifest.json',archive.namelist())
        with self.assertRaises(ValueError):
            export(self.db,self.root/'invalid.zip',coin='X',detail=True,daily_only=True)


class CoinDetail(unittest.TestCase):
    def test_indicative_risk_levels_long_and_short(self):
        for direction, sl, tp in [('LONG', 97, 104.5), ('SHORT', 103, 95.5)]:
            risk = app.detail_risk_levels(100, 2, direction)
            self.assertEqual(risk['direction'], direction)
            self.assertEqual(risk['referenceClose'], 100)
            self.assertEqual(risk['stopCandidate'], sl)
            self.assertEqual(risk['targetCandidate'], tp)
            self.assertEqual(risk['rr'], 1.5)
        for close, atr, side in [(100, None, 'LONG'), (100, -1, 'SHORT'),
                                 (1, 1, 'LONG'), (1, 1, 'SHORT'),
                                 (100, 2, None), (100, float('nan'), 'LONG'),
                                 (float('inf'), 2, 'SHORT'), (100, 0, 'LONG')]:
            self.assertIsNone(app.detail_risk_levels(close, atr, side))

    def test_stale_5m_prevents_watch_even_when_indicators_warm(self):
        with patch.object(app,'request_market',side_effect=fake_market):
            data = app.snapshot('AAAUSDT')
        self.assertEqual(data['analysis']['marketRegime'],'Data terbatas')

    def test_new_listing_partial_data_native_minutes_and_unclosed_bar(self):
        def market(path, args, ttl):
            if path.endswith('klines'):
                self.assertIn('endTime',args)
                if args['interval']=='4h':
                    raise RuntimeError('unavailable')
                return fake_candles(args['interval'],count=12)
            return fake_market(path,args,ttl)
        stream = Mock()
        minutes = fake_candles('1m',count=30)
        future = minutes[-1].copy()
        future[0] += 600000
        future[6] += 600000
        stream.candles.return_value = minutes+[future]
        with patch.object(app,'STREAM',stream), patch.object(app,'request_market',side_effect=market):
            data = app.snapshot('AAAUSDT')
        self.assertEqual(len(data['charts']['1m']),30)
        self.assertEqual(len(data['chart5m']),12)
        self.assertFalse(data['charts']['4h'])
        self.assertIsNone(data['indicators']['5m']['ema200'])
        self.assertEqual(data['analysis']['status'],'WAIT')
        self.assertIsNone(data['analysis']['riskIllustration'])
        self.assertTrue(any('4h' in issue for issue in data['issues']))
        json.dumps(data,allow_nan=False)

    def test_gap_resets_ema(self):
        bars = fake_candles('5m', count=45)
        bars[-3][3] = '-2'
        tail, chart = app.detail_bars(bars,'5m',bars[-1][6]+1)
        self.assertEqual((len(tail),len(chart)),(2,44))
        self.assertIsNone(chart[-1]['ema21'])

    @unittest.skipUnless(shutil.which('node'), 'Node optional for Python-only installs')
    def test_interactions(self):
        subprocess.run([shutil.which('node'),str(Path(__file__).with_name('detail_ui.mjs'))],
                       check=True,timeout=20)
