import io
import json
import unittest
from unittest.mock import patch

import app


class UsdtTest(unittest.TestCase):
    @patch.dict(app.USDT_CACHE, clear=True)
    def test_independent_prices_trade_times_cache_and_outage(self):
        def feed(request, timeout):
            if 'indodax' in request.full_url:
                rows = [dict(date=999, tid=2, price="102"), dict(date=999, tid=1, price="100")]
            elif 'binance' in request.full_url:
                rows = [dict(time=999000,id=2,price="91000"),dict(time=998000,id=1,price="90000")]
            else:
                rows = [dict(time="1970-01-01T00:10:00Z", trade_id=1, price=".9972")]
            return io.BytesIO(json.dumps(rows).encode())
        with patch.object(app, 'urlopen', side_effect=feed) as remote, patch('time.time', return_value=1000):
            data = app.usdt_tracker()['markets']
            self.assertEqual(data['USD']['status'], 'STALE')
            self.assertEqual(data['USD']['price'], .9972)
            self.assertIsNone(data['USD']['changePct'])
            self.assertEqual(data['IDR']['status'], 'FRESH')
            self.assertAlmostEqual(data['IDR']['changePct'], 2)
            self.assertEqual((data['BTC']['price'],data['BTC']['status'],data['BTC']['at']),(91000,'FRESH',999000))
            self.assertAlmostEqual(data['BTC']['changePct'],100/90)
            app.usdt_tracker()
            self.assertEqual(remote.call_count, 3)
            app.USDT_CACHE['next'] = 0
            remote.side_effect = TimeoutError
            old = app.usdt_tracker()['markets']['IDR']
            self.assertEqual((old['status'], old['price'], old['at']), ('OFFLINE', 102, 999000))

    @patch.dict(app.USDT_CACHE, clear=True)
    def test_small_clock_skew_keeps_source_timestamp_but_rejects_future_data(self):
        def feed(request, timeout):
            if 'binance' in request.full_url:
                return io.BytesIO(json.dumps([dict(time=1000500,id=1,price='90000')]).encode())
            return io.BytesIO(b'[]')
        with patch.object(app,'urlopen',side_effect=feed), patch('time.time',return_value=1000):
            data=app.usdt_tracker()['markets']['BTC']
            self.assertEqual((data['status'],data['at']),('FRESH',1000500))
            app.USDT_CACHE.clear()
            with patch.object(app,'urlopen',return_value=io.BytesIO(b'[{"time":1003000,"id":2,"price":"90001"}]')):
                self.assertEqual(app.usdt_tracker()['markets']['BTC']['status'],'OFFLINE')

    @patch.dict(app.USDT_CACHE, clear=True)
    def test_no_price_when_source_invalid(self):
        with patch.object(app, 'urlopen', side_effect=lambda *a, **k: io.BytesIO(b'[]')):
            for data in app.usdt_tracker()['markets'].values():
                self.assertIsNone(data['price'])
                self.assertEqual(data['status'], 'OFFLINE')
