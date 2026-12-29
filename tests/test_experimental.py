"""Offline contracts for the Experimental tab and its isolation from production."""
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from scanner import experimental as exp
from stream_engine import StreamEngine, TF, close_at

NOW = 1_800_000_067_000


def bars(tf, slope=1):
    step = TF[tf]
    start = close_at(NOW, step) + 1 - exp.WINDOW * step
    result = []
    for i in range(exp.WINDOW):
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
                raw['5m'][55] = raw['5m'][54]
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
        preset['primary'][0] = dict(id='EMA', periods=[9, 21], weight=29)
        preset['secondary'][1] = dict(id='ROC', periods=[4], weight=6)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'formulas.json'
            path.write_text(json.dumps(cfg))
            alt = exp.load_formula(path)
            mark = exp.score('A', self.raw, NOW, alt)['mtfScore']
            self.assertNotEqual(mark['version'], self.formula['version'])
            self.assertEqual(mark['frames']['1m']['factors'][0]['max'], 29)
            for invalid in [dict(weight=0),dict(id='ROC'),dict(id='CUSTOM'),
                            dict(periods=[22,9]),dict(periods=[False,21]),dict(weight=30)]:
                preset['primary'][0] = dict(dict(id='EMA', periods=[9,21], weight=29), **invalid)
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
