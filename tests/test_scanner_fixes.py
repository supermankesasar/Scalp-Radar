"""Boundaries liable to fail silently on a running scanner."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import app
import local_runner
from database_location import canonical, existing_database, scanner_database
from export_source import candidates
from signals import SignalStore


class ScannerFixes(unittest.TestCase):
    def test_cache_does_not_turn_an_unfinished_kline_into_a_final(self):
        params = dict(symbol='A', interval='1m', limit=10)
        with patch.object(app, 'STREAM', None), patch.object(app, 'REST_GUARD', MagicMock(history_delay=lambda endpoint: 0)), \
             patch.object(app, 'CACHE', {}), patch.object(app, 'urlopen') as request, \
             patch.object(app.time, 'time') as clock:
            response = request.return_value.__enter__.return_value
            response.read.side_effect = [b'[1]', b'[2]']
            clock.return_value = 119.9
            self.assertEqual(app.request_market('/fapi/v1/klines', params, 140), [1])
            self.assertEqual(app.request_market('/fapi/v1/klines', dict(reversed(list(params.items()))), 140), [1])
            clock.return_value = 120.1
            self.assertEqual(app.request_market('/fapi/v1/klines', params, 140), [2])
            self.assertEqual(request.call_count, 2)

    def test_cache_is_bounded_for_all_markets(self):
        with patch.object(app, 'REST_GUARD', MagicMock(history_delay=lambda endpoint: 0)), patch.object(app,'CACHE',{}), \
             patch.object(app,'CACHE_LIMIT',2), patch.object(app, 'urlopen') as request:
            request.return_value.__enter__.return_value.read.return_value = b'[]'
            for symbol in ('A','B','C','D'):
                app.request_market('/fapi/v1/ticker/price',dict(symbol=symbol))
            self.assertEqual(len(app.CACHE), 2)

    def test_changed_selection_starts_once_and_scheduler_keeps_latest_request(self):
        with patch.dict(app.SCAN_STATE, dict(running=False, mode='all', completedAt=None)), \
             patch.object(app, 'OVERNIGHT', False), patch.object(app, 'STREAM', None), \
             patch.object(app, 'DRAIN_REQUEST', MagicMock(is_set=lambda: False)), \
             patch.object(app, 'SCAN_THREAD', None), patch.object(app.threading, 'Thread') as worker:
            state, pending, *_ = app.schedule_scan('top80')
            self.assertEqual(state['mode'], 'top80')
            self.assertFalse(pending)
            self.assertTrue(app.schedule_scan('liquid', 10000000)[1])
            self.assertEqual(app.schedule_scan(background=True)[0]['requestedMode'], 'liquid')
            self.assertEqual(worker.call_count, 1)
            app.SCAN_STATE['running'] = False
            state = app.schedule_scan(background=True)[0]
            self.assertEqual((state['mode'], state['minTurnover']), ('liquid', 10000000))
            self.assertEqual(worker.call_count, 2)

    def test_three_folder_start_export_and_launcher_agree_and_refuse_lost_db(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
                'SCANNER_DB':'', 'LOCALAPPDATA':tmp, 'SCANNER_ALLOW_NEW_DB':'0'}):
            root = Path(tmp).resolve()
            for name in ('main', 'trial', 'database'):(root/name).mkdir()
            path = root/'database/signals.sqlite3'
            SignalStore(path)
            SignalStore(canonical())
            with patch.object(local_runner, 'ROOT', root/'main'):
                for get in (scanner_database, existing_database):
                    self.assertEqual(get(root/'main'), path)
                self.assertEqual(local_runner.stable_db(), path)
                self.assertIn(path, candidates(root/'main'))
                path.unlink()
                with self.assertRaises(RuntimeError):scanner_database(root/'main')
                with self.assertRaises(RuntimeError):local_runner.stable_db()
                self.assertFalse(path.exists())

    def test_missing_signal_store_is_not_recreated_during_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'db.sqlite'
            store = SignalStore(path)
            path.unlink()
            with self.assertRaises(sqlite3.OperationalError):store.active_symbols()
            self.assertFalse(path.exists())
