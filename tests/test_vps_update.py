import os
import sqlite3
import subprocess
import sys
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

    def test_missing_sidecars_and_lease_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            paths=[Path(d).resolve()/name for name in ('signals.sqlite3','market.sqlite3')]
            for path in paths:
                db=sqlite3.connect(path)
                self.assertEqual(db.execute('PRAGMA journal_mode=WAL').fetchone()[0],'wal')
                db.execute('CREATE TABLE keep(id PRIMARY KEY)')
                db.close()
                for suffix in ('-wal','-shm'):self.assertFalse(Path(str(path)+suffix).exists())
            original=subprocess.Popen
            children=[]
            def start(args,**kwargs):
                self.assertEqual(args[:4],['/usr/bin/python3','-I','-S','-c'])
                self.assertEqual((kwargs['user'],kwargs['group'],kwargs['extra_groups']),('scalpradar','scalpradar',[]))
                child=original([sys.executable,*args[1:5],*map(str,paths)],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
                children.append(child)
                return child
            def check(*args,reader):
                self.assertTrue(reader)
                for path in paths:
                    for suffix in ('-wal','-shm'):self.assertTrue(Path(str(path)+suffix).is_file())
                    db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
                    self.assertEqual(db.execute('SELECT count(*) FROM keep').fetchone()[0],0)
                    db.close()
                raise RuntimeError('test failure')
            with patch.object(subprocess,'Popen',start),patch.object(u,'sandbox',side_effect=check), \
                 self.assertRaisesRegex(RuntimeError,'test failure'):
                u.preflight(Path(d))
            self.assertEqual(children[0].returncode,0)
            self.assertTrue(children[0].stdout.closed and children[0].stdin.closed)

    @unittest.skipUnless(sys.platform.startswith('linux') and os.geteuid()!=0,'Linux non-root permissions')
    def test_linux_readonly_wal_before_and_during_lease(self):
        # Reproduce the candidate's read-only mount using non-root file permissions.
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve()
            paths=[root/name for name in ('signals.sqlite3','market.sqlite3')]
            for path in paths:
                db=sqlite3.connect(path)
                try:
                    self.assertEqual(db.execute('PRAGMA journal_mode=WAL').fetchone()[0],'wal')
                    db.execute('CREATE TABLE keep AS SELECT 123 AS value')
                    db.commit()
                finally:
                    db.close()
            def read(path):
                db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
                try:
                    db.execute('PRAGMA query_only=ON')
                    return db.execute('SELECT value FROM keep').fetchone()[0]
                finally:
                    db.close()
            def permissions(writable):
                root.chmod(0o700 if writable else 0o500)
                for path in root.iterdir():path.chmod(0o600 if writable else 0o400)
            self.assertEqual(set(root.iterdir()),set(paths))
            try:
                permissions(False)
                for path in paths:
                    with self.assertRaises(sqlite3.OperationalError):read(path)
            finally:
                permissions(True)
            with subprocess.Popen([sys.executable,'-I','-S','-c',u.LEASE,*map(str,paths)],
                                  cwd='/',env={},stdin=subprocess.PIPE,stdout=subprocess.PIPE) as child:
                try:
                    self.assertEqual(child.stdout.readline(16).strip(),b'ready')
                    permissions(False)
                    for path in paths:self.assertEqual(read(path),123)
                finally:
                    permissions(True)
                    child.stdin.close()
                    child.wait(timeout=10)
                self.assertEqual(child.returncode,0)
            for path in paths:self.assertEqual(read(path),123)

    def test_lease_failure_blocks_candidate(self):
        with patch.object(subprocess,'Popen') as start,patch.object(u,'sandbox') as sandbox:
            child=start.return_value.__enter__.return_value
            child.stdout.readline.return_value=b''
            with self.assertRaisesRegex(RuntimeError,'read lease'):u.preflight(Path('unused'))
            sandbox.assert_not_called()
            child.stdin.close.assert_called_once()
            child.wait.assert_called_once()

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
