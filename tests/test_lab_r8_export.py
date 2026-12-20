import hashlib
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from contextlib import closing
from export_r8 import export_into, NAME, DAY
from r8_shadow import schema, save_coverage, RULES

class ExportTest(unittest.TestCase):
    def test_exact_window_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            prod=root/"signals.sqlite3"
            prod.write_bytes(b"production must not be written")
            source=root/"research_r8.sqlite"
            now=DAY+120000
            with closing(sqlite3.connect(source)) as db:
                schema(db)
                for t in (60000, 180000, now+60000):
                    save_coverage(db,t,["A"],{("A","LONG",RULES[0]):(1,1)})
                    db.execute("INSERT INTO r8_raw_triggers VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               (str(t),"s","A",RULES[0],"LONG",t-1,t,"BOOK",1,0.1,0.1,1,1.1,.1,500,"{}"))
                    db.execute("INSERT INTO r8_quote_probes VALUES(?,?,?,?,?,?,?,?)",
                               (str(t),0,t,t,None,1,1.1,"R7_T0"))
                db.commit()
            before=source.read_bytes(),prod.read_bytes()
            with zipfile.ZipFile(root/"detail.zip","w") as z:
                info=export_into(z,prod,now,1_000_000)
            self.assertEqual(info["status"],"ok")
            self.assertEqual(info["rows"]["r8_raw_triggers"],1)
            self.assertEqual(info["rows"]["r8_coverage_compact"],1)
            self.assertEqual(info["rows"]["r8_coverage_manifests"],1)
            self.assertEqual(info["rows"]["r8_quote_probes"],1)
            self.assertEqual(before,(source.read_bytes(),prod.read_bytes()))
            with zipfile.ZipFile(root/"detail.zip") as z:
                self.assertIsNone(z.testzip())
                content=z.read(NAME)
                self.assertEqual(hashlib.sha256(content).hexdigest(),info["sha256"])
                target=root/"extracted.sqlite";target.write_bytes(content)
                with closing(sqlite3.connect(target)) as db:
                    self.assertEqual(db.execute("SELECT trigger_id FROM r8_raw_triggers").fetchall(),[("180000",)])
                    self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(),[])
            with zipfile.ZipFile(root/"tiny.zip","w") as z:
                self.assertEqual(export_into(z,prod,now,4096)["status"],"size_limit")
                self.assertNotIn(NAME,z.namelist())
    def test_absent_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with zipfile.ZipFile(root/"x.zip","w") as z:
                self.assertEqual(export_into(z,root/"signals.sqlite3",DAY,100000)["status"],"unavailable")
                self.assertEqual(z.namelist(),[])

class ProbeTest(unittest.TestCase):
    def test_invalid_probe_cannot_contribute(self):
        from eval_r8 import probe_entry
        t=100000
        p=dict(delay_s=15,due_ts=t+15000,sample_ts=t+15001,source_ts=t+15000,
               bid=100,ask=101,status="OK")
        self.assertEqual(probe_entry(p,t,"LONG"),(115001,101))
        self.assertEqual(probe_entry(p,t,"SHORT"),(115001,100))
        for fields in (dict(status="PROBE_MISSED"),dict(source_ts=115002),
                       dict(sample_ts=120001),dict(bid=102),dict(source_ts=None)):
            self.assertEqual(probe_entry(dict(p,**fields),t,"LONG"),(None,None))
