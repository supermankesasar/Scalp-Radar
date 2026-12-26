"""Verify release isolation and failure retention with simulated GitHub."""
import json
import tempfile
import unittest
from pathlib import Path
from live_trial_update import active, refresh, digest, compat_hash, TRIAL_FILES, COMPAT, REPO, CHANNEL

class TrialUpdate(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.main=root/"main";self.trial=root/"trial"
        self.main.mkdir();self.trial.mkdir()
        for name in COMPAT:
            p=self.main/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b"# stable main\n")
    def release(self,sha,content=b"# candidate\n"):
        m=dict(schema="scalpradar-trial-v1",sourceCommit=sha,
               files={n:digest(content) for n in TRIAL_FILES},
               mainCompatibility={n:compat_hash(self.main/n) for n in COMPAT})
        return m, {REPO+"/"+sha+"/"+n:content for n in TRIAL_FILES}
    def update(self,m,files,verify=lambda *a:None):
        return refresh(self.main,self.trial,lambda url:json.dumps(m).encode() if url==CHANNEL else files[url],verify)
    def test_pin_and_switch(self):
        a,files=self.release("a"*40);old=self.update(a,files)
        self.assertEqual(active(self.trial,self.main),old)
        self.assertIsNone(self.update(a,files))
        b,files=self.release("b"*40,b"# candidate 2\n")
        new=self.update(b,files)
        self.assertEqual(active(self.trial,self.main),new)
        self.assertNotEqual(new,old)
        self.assertEqual((old/TRIAL_FILES[0]).read_bytes(),b"# candidate\n")
        self.assertEqual((self.main/COMPAT[0]).read_bytes(),b"# stable main\n")
    def test_reject_bad_release(self):
        a,files=self.release("a"*40);old=self.update(a,files)
        b,files=self.release("b"*40);files[REPO+"/"+"b"*40+"/"+TRIAL_FILES[0]]=b"# bad hash\n"
        with self.assertRaises(RuntimeError):self.update(b,files)
        self.assertEqual(active(self.trial,self.main),old)
        b,files=self.release("b"*40);b["mainCompatibility"][COMPAT[0]]="0"*64
        with self.assertRaises(RuntimeError):self.update(b,files)
        self.assertEqual(active(self.trial,self.main),old)
        b,files=self.release("b"*40);b["files"]["../main/app.py"]="0"*64
        with self.assertRaises(ValueError):self.update(b,files)
        self.assertEqual(active(self.trial,self.main),old)
    def test_failed_smoke_never_switches(self):
        a,files=self.release("a"*40);old=self.update(a,files)
        b,files=self.release("b"*40)
        def fail(*args):raise RuntimeError("smoke failed")
        with self.assertRaises(RuntimeError):self.update(b,files,fail)
        self.assertEqual(active(self.trial,self.main),old)
    def test_runtime_tamper_disables_stage(self):
        a,files=self.release("a"*40);old=self.update(a,files)
        (old/TRIAL_FILES[0]).write_bytes(b"# changed")
        self.assertIsNone(active(self.trial,self.main))

if __name__=="__main__":unittest.main()
