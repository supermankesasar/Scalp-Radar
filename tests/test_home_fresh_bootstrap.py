from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from research import home_runner as h
from research import unified_db

class TestHomeFreshBootstrap(unittest.TestCase):
    def test_real_schema_and_no_replacement(self):
        with tempfile.TemporaryDirectory() as temp:
            data=Path(temp)
            db=h.choose_database(data,new=True)
            self.assertFalse(db.exists())
            self.assertEqual(h.initialize_database(db),db)
            unified_db.check(db,full=True)
            self.assertEqual(h.choose_database(data),db)
            with closing(sqlite3.connect(db)) as conn, conn:
                tables={row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({'events','market_observations','research_candidates'} <= tables)
            before=db.read_bytes()
            with self.assertRaises(RuntimeError):
                h.initialize_database(db)
            self.assertEqual(db.read_bytes(),before)
    def test_orphan_and_sidecar_refused(self):
        for name in ('research_r8.sqlite','signals.sqlite3-wal','swing_history.sqlite-shm'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp:
                data=Path(temp)
                (data/name).write_bytes(b'preserve')
                with self.assertRaises(RuntimeError):
                    h.initialize_database(data/'signals.sqlite3')
                self.assertFalse((data/'signals.sqlite3').exists())
                self.assertEqual((data/name).read_bytes(),b'preserve')
