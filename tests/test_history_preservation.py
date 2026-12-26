"""Live-validation retention guard uses isolated synthetic databases."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from signals import MAX_ARCHIVE_MS, SignalStore


class HistoryPreservationTests(unittest.TestCase):
    def test_default_preserves_history(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ):
            os.environ.pop('SCANNER_PRESERVE_HISTORY', None)
            self.assertTrue(SignalStore(Path(tmp)/'default.sqlite3').preserve_history)

    def test_validation_mode_keeps_old_records_and_default_retains_existing_policy(self):
        now = 1_800_000_000_000
        with tempfile.TemporaryDirectory() as tmp:
            for preserve, expected in (('1', 1), ('0', 0)):
                with patch.dict(os.environ, {'SCANNER_PRESERVE_HISTORY': preserve}):
                    store = SignalStore(Path(tmp)/('history-'+preserve+'.sqlite3'))
                with store._conn() as db:
                    old = now-MAX_ARCHIVE_MS-1
                    db.execute('''INSERT INTO events(symbol,direction,status,started_at,
                        baseline_time,baseline_price,trigger_pct,initial_score,last_price,last_seen,last_score)
                        VALUES('AAAUSDT','UP','EXPIRED',?,?,100,1,50,100,?,50)''', (old,old,old))
                    db.execute("INSERT INTO last_rows VALUES('AAAUSDT',?,'{}')", (old,))
                    store._prune_expired_records(db, now)
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM events').fetchone()[0], expected)
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM last_rows').fetchone()[0], expected)
