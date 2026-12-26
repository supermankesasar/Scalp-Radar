import json,tempfile,threading,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from research import unified_runner as u

class Runner(unittest.TestCase):
    def test_heartbeat_requires_current_session(self):
        with tempfile.TemporaryDirectory() as t:
            db=Path(t)/"signals.sqlite3";p=db.parent/"r10-heartbeat.json"
            p.write_text(json.dumps(dict(time=1000,started=900)))
            with patch.object(u.time,"time",return_value=1001),patch.object(u,"listening",return_value=True):
                self.assertFalse(u.heartbeat_fresh(db,999))
                self.assertTrue(u.heartbeat_fresh(db,900))
    def test_parallel_cycle_reports_missing_r8(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);db=root/"signals.sqlite3";results=root/"results";results.mkdir();rt=root/"runtime";rt.mkdir()
            def fake_export(db,dest,stop):
                p=dest/"ScalpRadar-DETAIL.zip"
                with zipfile.ZipFile(p,"w") as z:z.writestr("detail/manifest.json",json.dumps({"snapshotMs":123}))
                return p,{"snapshotMs":123}
            def fake_child(args,log,stop,release=None):
                log.write_text("ok")
                if "research.office_batch" in args:
                    (log.parent/"ScalpRadar-DETAIL-batch.json").write_text("{}")
                else:
                    d=log.parent/"R8";d.mkdir();(d/"R8-UNAVAILABLE.json").write_text("{}")
            with patch.object(u,"ROOT",root),patch.object(u,"RESULTS",results),patch.object(u,"RUNTIME",rt),patch.object(u,"export",fake_export),patch.object(u,"child",fake_child),patch.object(u,"benchmark",lambda *args:None):
                u.cycle(db,threading.Event(),u.DEFAULTS)
            d=next(results.iterdir());status=json.loads((d/"batch-status.json").read_text())
            self.assertEqual(status["status"],"partial");self.assertEqual(status["r8"],"capture_unavailable")
            with zipfile.ZipFile(d/"RESEARCH-BATCH.zip") as z:self.assertIn("batch-status.json",z.namelist())

if __name__=="__main__":unittest.main()
