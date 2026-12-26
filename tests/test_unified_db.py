from contextlib import closing
import sqlite3,tempfile,unittest,zipfile
from pathlib import Path
from research import unified_db as db

def fixture(p, rows=3):
    p.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(p)) as c, c:
        c.execute("create table events(id)")
        c.execute("create table market_observations(id)")
        c.executemany("insert into events values (?)",[(i,) for i in range(rows)])
    return p

class UnifiedDB(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.base=Path(self.tmp.name);self.root=self.base/"app";self.root.mkdir();self.legacy=self.base/"old/signals.sqlite3"
    def tearDown(self):self.tmp.cleanup()
    def test_migrate_keeps_original(self):
        fixture(self.legacy)
        target=db.resolve(self.root,self.legacy)
        self.assertEqual(target,self.root/"database/signals.sqlite3")
        self.assertTrue(self.legacy.is_file())
        with closing(sqlite3.connect(target)) as c, c:self.assertEqual(c.execute("select count(*) from events").fetchone()[0],3)
        self.assertEqual(db.resolve(self.root,self.legacy),target)
    def test_restore_zip(self):
        fixture(self.legacy);arc=self.base/"ScalpRadar-Backup.zip"
        with zipfile.ZipFile(arc,"w") as z:z.write(self.legacy,"signals.sqlite3")
        target=db.resolve(self.root,self.base/"missing.sqlite3",archives=[arc])
        db.check(target,full=True);self.assertTrue(arc.is_file())
    def test_stale_config_recovers_existing(self):
        fixture(self.legacy)
        self.assertTrue(db.resolve(self.root,self.legacy,configured=[self.base/"gone.sqlite3"]).is_file())
    def test_conflict_without_selection_stops(self):
        fixture(self.legacy);other=fixture(self.base/"other/signals.sqlite3")
        with self.assertRaises(RuntimeError):db.resolve(self.root,self.legacy,other=[other])
    def test_upgrade_prior_single_root_preferred(self):
        fixture(self.legacy,2)
        prior=fixture(self.root/"data/signals.sqlite3",7)
        target=db.resolve(self.root,self.legacy)
        with closing(sqlite3.connect(target)) as c, c:self.assertEqual(c.execute("select count(*) from events").fetchone()[0],7)
        self.assertTrue(prior.exists())
        self.assertTrue(self.legacy.exists())
    def test_no_db_no_automatic_empty(self):
        with self.assertRaises(RuntimeError):db.resolve(self.root,self.legacy)
        self.assertFalse((self.root/"database/signals.sqlite3").exists())
    def test_research_sidecar(self):
        fixture(self.legacy)
        side=self.legacy.parent/"research_r8.sqlite"
        with closing(sqlite3.connect(side)) as c, c:c.execute("create table test(id)");c.execute("insert into test values (42)")
        db.resolve(self.root,self.legacy)
        with closing(sqlite3.connect(self.root/"database/research_r8.sqlite")) as c, c:self.assertEqual(c.execute("select * from test").fetchone(),(42,))
    def test_wal_snapshot(self):
        fixture(self.legacy)
        c=sqlite3.connect(self.legacy)
        try:
            c.execute("pragma journal_mode=wal");c.execute("insert into events values (99)");c.commit()
            dest=db.resolve(self.root,self.legacy)
            with closing(sqlite3.connect(dest)) as d, d:self.assertEqual(d.execute("select count(*) from events").fetchone()[0],4)
        finally:c.close()
if __name__=="__main__":unittest.main()
