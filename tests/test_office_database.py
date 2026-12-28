from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from research.office_database import select, known_paths, backup_sidecar

class OfficeDBTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name).resolve()  # Match the canonical path returned by select on Windows.
        self.d=self.root/'D'; self.d.mkdir()
        self.c=self.root/'C'; self.c.mkdir()
        self.default=self.d/'ScalpRadar-Office-Data/Active/signals.sqlite3'
        self.on_d=lambda p: self.d in p.parents
    def tearDown(self):
        self.tmp.cleanup()
    def file(self,p):
        p.parent.mkdir(parents=True,exist_ok=True);p.touch();return p
    def test_config_wins(self):
        a=self.file(self.d/'old/signals.sqlite3');b=self.file(self.default)
        self.assertEqual(select(a,[a,b],self.default,self.on_d),('existing',a))
    def test_missing_config_stops(self):
        with self.assertRaises(RuntimeError):
            select(self.d/'missing.sqlite3',[],self.default,self.on_d)
    def test_discover(self):
        a=self.file(self.d/'ScalpRadar-Home-Data/signals.sqlite3')
        candidates=known_paths(self.d,self.d/'new',self.c/'signals.sqlite3',self.default)
        self.assertEqual(select(None,candidates,self.default,self.on_d),('existing',a))
    def test_legacy_c(self):
        a=self.file(self.c/'signals.sqlite3')
        self.assertEqual(select(None,[a],self.default,self.on_d),('migrate',a))
    def test_conflicting_histories(self):
        a=self.file(self.c/'signals.sqlite3');b=self.file(self.default)
        for configured in (None,a):
            with self.assertRaises(RuntimeError):
                select(configured,[a,b],self.default,self.on_d)
    def test_new(self):
        self.assertEqual(select(None,[],self.default,self.on_d),('new',self.default))
    def test_sidecar_backup_preserves_source(self):
        a=self.c/'research_r8.sqlite';b=self.d/'research_r8.sqlite'
        with closing(sqlite3.connect(a)) as db, db:
            db.execute('create table events(id)');db.execute('insert into events values (123)')
        backup_sidecar(a,b)
        for path in (a,b):
            with closing(sqlite3.connect(path)) as db, db:
                self.assertEqual(db.execute('select id from events').fetchone(),(123,))
        with self.assertRaises(RuntimeError):backup_sidecar(a,b)

if __name__=='__main__':unittest.main()
