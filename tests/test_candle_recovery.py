"""Native 5m recovery, point-in-time bounds, fairness and export regressions."""
import json
import sqlite3
import tempfile
import threading
import unittest
import zipfile
from contextlib import closing
from pathlib import Path

from candle_recovery import (AUDIT_SCHEMA, GRACE_MS, SCAN_HISTORY_LIMIT, STEP, WINDOW, RecoveryAudit,
                             RepairQueue, gap_ranges, repair_window, select_gap, valid_kline)
from export_lite import export
from market_archive import MarketArchive
from stream_engine import StreamEngine, close_at

NOW = 1_800_000_000_000 + 16_000
END = close_at(NOW - GRACE_MS, STEP)


def bar(t):
    return [t-STEP+1, '100', '102', '99', '101', '5', t, '500', 10, '2', '200', '0']


def window():
    return [bar(END-i*STEP) for i in reversed(range(WINDOW))]


def engine():
    e = StreamEngine()
    e.set_symbols({'AAAUSDT'})
    return e


def status(e, observed=NOW):
    return e.window_status('AAAUSDT', '5m', WINDOW, NOW-GRACE_MS, observed, True)


class CandleRecoveryTests(unittest.TestCase):
    def test_gap_classification_and_listing(self):
        e = engine()
        self.assertEqual(status(e)['reason'], 'NO_BARS')
        e.seed('AAAUSDT', '5m', window()[:-1], NOW, source='rest')
        self.assertEqual(status(e)['reason'], 'TAIL_GAP')
        e.seed('AAAUSDT', '5m', [bar(END)], NOW, source='ws')
        self.assertEqual(status(e)['reason'], 'READY')
        del e.bars[('AAAUSDT', '5m')][END-3*STEP]
        self.assertEqual(status(e)['reason'], 'HISTORY_GAP')
        e.set_listing_times({'AAAUSDT': END-10*STEP+1})
        self.assertEqual(status(e)['reason'], 'LISTING_TOO_YOUNG')
        calls = []
        r = repair_window(e, None, lambda p: calls.append(p), 'AAAUSDT', NOW, lambda: NOW)
        self.assertEqual(calls, [])
        self.assertEqual(r['remaining'], 1)

    def test_no_future_availability_or_fake_ws_receipt(self):
        e = engine()
        e.seed('AAAUSDT', '5m', window(), NOW+10, source='archive')
        self.assertIsNone(e.candles('AAAUSDT', '5m', WINDOW, NOW-GRACE_MS, observed_at=NOW))
        self.assertEqual(status(e)['missingCount'], WINDOW)
        self.assertEqual(status(e, NOW+10)['reason'], 'READY')
        self.assertIsNone(e.receipt('AAAUSDT', '5m', END))
        self.assertEqual(status(e, NOW+10)['wsFinal'], 'MISSING')
        self.assertEqual(status(e, NOW+10)['sources'], {'archive': WINDOW})

    def test_late_ws_receipt_is_separate_from_stored_source(self):
        e = engine()
        e.seed('AAAUSDT', '5m', window(), NOW, source='rest')
        row = bar(END)
        event = {'e':'kline','s':'AAAUSDT','k':{'i':'5m','t':row[0],'T':END,'o':row[1],
            'h':row[2],'l':row[3],'c':row[4],'v':row[5],'q':row[7],'n':row[8],
            'V':row[9],'Q':row[10],'x':True}}
        e.ingest(event, END+20000)
        self.assertEqual(status(e, END+19000)['wsFinal'], 'MISSING')
        s = status(e, END+20000)
        self.assertEqual((s['wsFinal'], s['wsLagMs']), ('LATE', 20000))
        self.assertEqual(s['sources'], {'rest': WINDOW})
        self.assertEqual(e.receipt('AAAUSDT', '5m', END), END+20000)

    def test_targeted_archive_then_rest_and_no_lookahead(self):
        e = engine()
        missing = {END-10*STEP, END-9*STEP, END}
        e.seed('AAAUSDT', '5m', [r for r in window() if r[6] not in missing], NOW, source='ws')
        with tempfile.TemporaryDirectory() as tmp:
            archive = MarketArchive(Path(tmp)/'db.sqlite3', threading.RLock())
            archive.put('kline_5m', 'AAAUSDT', [(END-10*STEP, bar(END-10*STEP))], NOW-1)
            archive.put('kline_5m', 'AAAUSDT', [(END-9*STEP, bar(END-9*STEP))], NOW+100)
            calls = []
            def fetch(p):
                calls.append(p)
                return [bar(t) for t in range(p['startTime']+STEP-1, p['endTime']+1, STEP)]
            first = repair_window(e, archive, fetch, 'AAAUSDT', NOW, lambda: NOW)
            self.assertEqual(calls[0]['limit'], 1)
            self.assertEqual(calls[0]['endTime'], END)
            self.assertEqual(first['remaining'], 2)
            second = repair_window(e, archive, fetch, 'AAAUSDT', NOW, lambda: NOW)
            self.assertEqual(second['archiveUsed'], 1)
            self.assertEqual(second['restUsed'], 1)
            self.assertEqual(second['remaining'], 0)
            self.assertIsNone(e.receipt('AAAUSDT', '5m', END))
            self.assertEqual(status(e)['sources']['archive'], 1)
            self.assertEqual(len(calls), 2)

    def test_bad_or_open_rest_data_never_fills_gap(self):
        e = engine()
        e.seed('AAAUSDT', '5m', window()[:-1], NOW, source='rest')
        invalid = bar(END); invalid[2] = '98'
        self.assertFalse(valid_kline(invalid))
        r = repair_window(e, None, lambda p: [invalid, bar(END+STEP)], 'AAAUSDT', NOW, lambda: NOW)
        self.assertEqual((r['restUsed'], r['remaining']), (0, 1))
        self.assertEqual(status(e)['reason'], 'TAIL_GAP')
        self.assertIsNone(e.receipt('AAAUSDT', '5m', END))

    def test_archive_tail_then_history_avoids_rest(self):
        e = engine()
        missing = {END-10*STEP, END}
        e.seed('AAAUSDT', '5m', [r for r in window() if r[6] not in missing], NOW, source='rest')
        with tempfile.TemporaryDirectory() as tmp:
            archive = MarketArchive(Path(tmp)/'db.sqlite3', threading.RLock())
            archive.put('kline_5m', 'AAAUSDT', [(t, bar(t)) for t in missing], NOW-1)
            calls = []
            result = repair_window(e, archive, lambda p: calls.append(p), 'AAAUSDT', NOW, lambda: NOW)
            self.assertEqual((result['archiveUsed'], result['remaining']), (2, 0))
            self.assertFalse(result['restRequested'])
            self.assertEqual(calls, [])

    def test_ranges_and_fairness_backoff(self):
        self.assertEqual(gap_ranges([END, END-2*STEP, END-8*STEP]),
                         [(END-8*STEP, END-8*STEP, 1), (END-2*STEP, END, 2)])
        self.assertEqual(select_gap([END-8*STEP, END], END), (END, END))
        self.assertEqual(select_gap([END-8*STEP, END-3*STEP], END), (END-8*STEP, END-3*STEP))
        q = RepairQueue()
        candidates = {s:{'reason':'TAIL_GAP', 'missingCount':1} for s in 'ABC'}
        candidates['Z'] = {'reason':'NO_BARS', 'missingCount':WINDOW}
        chosen = [q.choose(candidates, 100) for _ in range(4)]
        self.assertEqual(chosen, ['A','B','C','Z'])
        q.finish('A', 100, False)
        self.assertGreater(q.due['A'], 100)
        self.assertNotEqual(q.choose({'A':candidates['A']}, 101), 'A')
        self.assertEqual(q.choose({'A':candidates['A']}, 115), 'A')

    def test_audit_export_has_session_denominators_without_db_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); db_path = root/'db.sqlite3'
            with closing(sqlite3.connect(db_path)) as db:
                db.execute('CREATE TABLE marker(value TEXT)')
                db.execute("INSERT INTO marker VALUES('keep')")
                db.commit()
            before = db_path.read_bytes()
            audit = RecoveryAudit(root/'candle-recovery-session.json', {'commit':'test'}, NOW)
            audit.repair('AAAUSDT', {'archiveRead':True,'archiveRows':1,'archiveLateRows':1,
                         'archiveUsed':1,'restRequested':False,'restRows':0,'restUsed':0,'errors':[]}, NOW)
            audit.scan(END, NOW, {'AAAUSDT':{'5m':{'reason':'READY'},'15m':{'reason':'READY'}},
                                 'BBBUSDT':{'5m':{'reason':'TAIL_GAP'},'15m':{'reason':'READY'}}}, 1)
            audit.scan(END, NOW+1, {'AAAUSDT':{'5m':{'reason':'READY'},'15m':{'reason':'READY'}}}, 1)
            dest = root/'export.zip'
            export(db_path, dest, now=NOW+1, complete=True, daily_only=True)
            with zipfile.ZipFile(dest) as z:
                data = json.loads(z.read('candle-recovery-session.json'))
                self.assertEqual(data['schema'], AUDIT_SCHEMA)
                self.assertEqual((data['scans'], data['opportunities'], data['readyAll']), (2,3,2))
                self.assertEqual(data['readyByTf'], {'5m':2,'15m':3})
                self.assertEqual(data['missingByTf'], {'5m':{'TAIL_GAP':1}})
                self.assertEqual(data['source']['commit'], 'test')
            self.assertEqual(len(data['scanHistory']), 2)
            self.assertEqual(data['scanHistory'][0]['denominator'], 2)
            self.assertEqual(data['scanHistory'][0]['missingByTf'], {'5m':{'TAIL_GAP':1}})
            self.assertEqual(db_path.read_bytes(), before)

    def test_scan_history_is_bounded_and_preserves_session_totals(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'audit.json'
            audit = RecoveryAudit(path, {'commit':'test'}, NOW)
            statuses = {'AAAUSDT':{'5m':{'reason':'READY', 'wsFinal':'TIMELY', 'archiveLate':2}}}
            for i in range(SCAN_HISTORY_LIMIT + 3):
                audit.scan(END+i*STEP, NOW+i*STEP, statuses, 1)
            data = json.loads(path.read_text())
            self.assertEqual(data['scans'], SCAN_HISTORY_LIMIT + 3)
            self.assertEqual(data['readyAll'], SCAN_HISTORY_LIMIT + 3)
            self.assertEqual(data['scanHistoryOmitted'], 3)
            self.assertEqual(len(data['scanHistory']), SCAN_HISTORY_LIMIT)
            self.assertEqual(data['scanHistory'][0]['observedMs'], NOW+3*STEP)
            self.assertEqual(data['scanHistory'][-1]['wsFinal5m'], {'TIMELY':1})
            self.assertEqual(data['scanHistory'][-1]['archiveLate5m'], 2)


if __name__ == '__main__':
    unittest.main()
