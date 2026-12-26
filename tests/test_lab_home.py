import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from contextlib import closing
from research.home_audit import observe
from research.lab_grid import execute,config

def fixture(root):
    p=root/"signals.sqlite3"
    with closing(sqlite3.connect(p)) as db:
        db.executescript("""CREATE TABLE scan_research_queue(observed_at);
        CREATE TABLE research_snapshots(recorded_at);
        INSERT INTO scan_research_queue VALUES(1000),(2000);
        INSERT INTO research_snapshots VALUES(3000);""")
    (root/"r10-heartbeat.json").write_text('{"time":1}')
    z=root/"scalp-radar-DETAIL-fixture.zip"
    with zipfile.ZipFile(z,"w") as archive:
        archive.writestr("detail/manifest.json",'{"snapshotMs":500000}')
        archive.writestr("detail/candles_1m.csv","symbol,closeMs,receivedMs,open,high,low,close,quoteVolume,takerBuyQuote\n")
    return p,z

class ObserverTest(unittest.TestCase):
    def test_stale_does_not_block_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            p,z=fixture(root)
            before=p.read_bytes()
            r=observe(p,120000)
            self.assertEqual(r["heartbeat"],"STALE")
            self.assertEqual(r["queueDepth"],2)
            self.assertEqual(r["oldestMs"],119000)
            self.assertEqual(r["technicalLagMs"],117000)
            self.assertTrue(execute(z,root,config()).exists())
            self.assertEqual(before,p.read_bytes())
    def test_absent_is_not_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"signals.sqlite3"
            with self.assertRaises(sqlite3.OperationalError):observe(p,0)
            self.assertFalse(p.exists())
