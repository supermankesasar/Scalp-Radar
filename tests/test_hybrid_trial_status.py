import json
import tempfile
import unittest
from pathlib import Path
from scanner.hybrid_trial_status import trial_status

class HybridDashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.run=self.root/"hybrid-trials"/"v3-20261215T030300_000000Z"
        self.run.mkdir(parents=True)
        self.data={"schema":"hybrid-v3-status","status":"FINISHED","error":None,
                   "signalAvailable":False,"discovery":{"planned":519},"cycles":15,
                   "counts":{"OK":7785},"source_commit":"a"*40,
                   "finished_wall_ms":1797304681690,"events":[{"private":"not exported"}]}
    def save(self):
        (self.run/"summary.json").write_text(json.dumps(self.data),encoding="utf-8")
    def test_finished_trial_is_historical_only(self):
        self.save()
        result=trial_status(self.root)
        self.assertTrue(result["available"])
        self.assertEqual(result["coveragePct"],100)
        self.assertEqual(result["observations"],7785)
        self.assertFalse(result["signalAvailable"])
        self.assertEqual(result["mode"],"HISTORICAL_DIAGNOSTIC")
        self.assertNotIn("events",result)
    def test_partial_and_invalid_counts_fail_closed(self):
        self.data["counts"]={"OK":6866,"WAIT":919};self.save()
        self.assertAlmostEqual(trial_status(self.root)["coveragePct"],88.19524727,places=5)
        self.data["counts"]={"OK":7786};self.save()
        self.assertFalse(trial_status(self.root)["available"])
    def test_new_incomplete_run_does_not_show_old_as_latest(self):
        self.save()
        (self.run.parent/"v3-20261216T030300_000000Z").mkdir()
        self.assertFalse(trial_status(self.root)["available"])
    def test_invalid_json_and_signal_flag(self):
        self.data["signalAvailable"]=True;self.save()
        self.assertFalse(trial_status(self.root)["available"])
        (self.run/"summary.json").write_text("{",encoding="utf-8")
        self.assertFalse(trial_status(self.root)["available"])
    def test_ui_contract(self):
        root=Path(__file__).resolve().parents[1]
        self.assertIn('id="hybridTrialStatus"',(root/"index.html").read_text(encoding="utf-8"))
        self.assertIn("/api/hybrid-v3-validation",(root/"ui.js").read_text(encoding="utf-8"))
        self.assertIn("/api/hybrid-v3-validation",(root/"app.py").read_text(encoding="utf-8"))
