import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from tools import vps_update as u

SHA='a'*40


class Updater(unittest.TestCase):
    def test_exact_ci(self):
        run=dict(head_sha=SHA,status='completed',conclusion='success',head_branch='main',
                 head_repository=dict(full_name=u.REPO),id=1,event='push')
        jobs=[dict(run,name=name) for name in u.JOBS]
        def verify():
            with patch.object(u,'get',side_effect=[dict(sha=SHA),dict(workflow_runs=[run]),dict(jobs=jobs)]):
                return u.candidate()
        self.assertEqual(verify(),SHA)
        for key,value in [('head_sha','b'*40),('conclusion','skipped'),('status','queued')]:
            with patch.dict(jobs[0],{key:value}),self.assertRaises(RuntimeError):verify()
        jobs.pop()
        with self.assertRaises(RuntimeError):verify()
        with patch.object(u,'get',side_effect=OSError),self.assertRaises(OSError):u.candidate()

    def test_progress(self):
        def health(n):
            return dict(ok=True,sha=SHA,markets={k:dict(venue='OKX',formula=f,started=1,readySymbols=1,
                        decision=n,closed=n,lastClosed=n,lastQuote=n,quotes=n) for k,f in [('futures','V1'),('spot','S1')]})
        first,second=health(1),health(2)
        self.assertTrue(u.advances(first,second,SHA))
        for key,v in [('readySymbols',0),('closed',1),('decision',1),('quotes',1),('venue','Gate')]:
            with patch.dict(second['markets']['spot'],{key:v}):self.assertFalse(u.advances(first,second,SHA))

    @unittest.skipUnless(os.name=='posix','Linux atomic symlink update')
    def test_rollback(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)
            old,new=base/('b'*40),base/SHA
            old.mkdir();new.mkdir()
            cfg=base/'formulas.json'
            cfg.write_text('keep me')
            with patch.object(u,'BASE',base),patch.object(u,'command') as cmd,patch.object(u,'healthy',side_effect=RuntimeError):
                u.switch(base/'current',old)
                with self.assertRaises(RuntimeError):u.activate(new,old)
                self.assertEqual((base/'current').resolve(),old)
                self.assertEqual(cfg.read_text(),'keep me')
                self.assertEqual((base/'failed').read_text().strip(),SHA)
                self.assertEqual(cmd.call_args.args,('systemctl','start',u.SERVICE))
