import json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from tools import home_deploy as h
class HomeDeployment(unittest.TestCase):
    def fixture(self,d):
        root=Path(d);(root/"main").mkdir();(root/"trial").mkdir();(root/"database").mkdir()
        db=root/"database/signals.sqlite3";db.write_bytes(b"DO NOT TOUCH")
        (root/"trial/site.json").write_text(json.dumps({"site":"HOME","database":str(db.resolve())}))
        (root/"trial/home-release.json").write_text(json.dumps({"sourceCommit":"a"*40,"profile":"HOME"}))
        (root/"main/app.py").write_bytes(b"old=1\n")
        files={"app.py":b"new=1\n","large_trade_alert.py":b"safe=1\n"}
        m={"approvedFor":"HOME","previousCommit":"a"*40,"candidateCommit":"b"*40,"upstreamCommit":"c"*40,"regressionPassed":True,
          "files":{k:{"beforeSha256":h.hashfile(root/h.FILE_MAP[k]),"sha256":h.digest(v)} for k,v in files.items()}}
        def fake(stage,*args,**kwargs):
            if args[0]=="remote":return SimpleNamespace(stdout=h.ORIGIN.encode(),returncode=0)
            if args[0]=="show":return SimpleNamespace(stdout=files[args[1].split(":",1)[1]],returncode=0)
            return SimpleNamespace(returncode=0,stdout=b"")
        return root,db,m,fake
    def test_transaction_keeps_db_and_rollback(self):
        with tempfile.TemporaryDirectory() as d:
            root,db,m,git=self.fixture(d)
            real=h.atomic
            def fail(p,data):
                if p.name=="large_trade_alert.py":raise OSError("simulated copy failure")
                return real(p,data)
            with patch.object(h,"git",side_effect=git),patch.object(h,"atomic",side_effect=fail):
                with self.assertRaises(OSError):h.deploy(root,m)
            self.assertEqual((root/"main/app.py").read_bytes(),b"old=1\n")
            self.assertEqual(h.read(root/"trial/home-release.json")["sourceCommit"],"a"*40)
            self.assertEqual(db.read_bytes(),b"DO NOT TOUCH")
            with patch.object(h,"git",side_effect=git):
                result=h.deploy(root,m)
                self.assertEqual(result["status"],"deployed")
                self.assertEqual(h.deploy(root,m)["status"],"unchanged")
            self.assertEqual(db.read_bytes(),b"DO NOT TOUCH")
    def test_unapproved_or_local_change_refused(self):
        with tempfile.TemporaryDirectory() as d:
            root,db,m,git=self.fixture(d)
            (root/"main/app.py").write_bytes(b"local=1\n")
            with patch.object(h,"git",side_effect=git),self.assertRaises(RuntimeError):h.deploy(root,m)
            m["files"]["database/signals.sqlite3"]={"sha256":"bad"}
            with patch.object(h,"git",side_effect=git),self.assertRaises(RuntimeError):h.deploy(root,m)
