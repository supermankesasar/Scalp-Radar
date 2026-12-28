from contextlib import closing
import hashlib,io,os,sqlite3,tempfile,unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from research import unified_db as u

class StartupPreflight(unittest.TestCase):
    def make(self,p):
        with closing(sqlite3.connect(p)) as c, c:
            c.executescript("create table events(id);create table market_observations(id,payload);")
            c.executemany("insert into market_observations values (?,?)",[(i,"x"*4096) for i in range(20)])
    def test_readonly_and_explicit_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"signals.sqlite3";self.make(p)
            before=hashlib.sha256(p.read_bytes()).digest()
            with redirect_stdout(io.StringIO()) as o:
                u.check(p)
                self.assertIn("not a full integrity check",o.getvalue())
                u.check(p,quick=True);u.check(p,full=True)
            self.assertIn("quick_check OK",o.getvalue())
            self.assertIn("integrity_check OK",o.getvalue())
            self.assertEqual(before,hashlib.sha256(p.read_bytes()).digest())
    def test_reject_partial_and_wrong_file(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"signals.sqlite3";self.make(p)
            p.write_bytes(p.read_bytes()[:-4096])
            with self.assertRaises(RuntimeError):u.check(p)
            p.write_bytes(b"x"*4096)
            with self.assertRaises(RuntimeError):u.check(p)
    def test_wal_uncheckpointed_readable(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"signals.sqlite3";self.make(p)
            c=sqlite3.connect(p)
            try:
                c.execute("pragma journal_mode=wal");c.execute("insert into events values(1)");c.commit()
                u.check(p)
                with patch.dict(os.environ,{"SCANNER_STARTUP_FULL_CHECK":"1"}):
                    u.check(p)
            finally:c.close()
    def test_missing_schema(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"signals.sqlite3"
            with closing(sqlite3.connect(p)) as c, c:c.execute("create table wrong(x)")
            with self.assertRaises(RuntimeError):u.check(p)
