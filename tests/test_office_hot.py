import tempfile, unittest, json
from pathlib import Path
from unittest.mock import patch
import office_release as rel

class OfficeHot(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.root=Path(d.name)
        self.main=self.root/'main';self.main.mkdir()
        self.trial=self.root/'trial';self.trial.mkdir()
        self.base={n:b'pass\n' for n in rel.NAMES}
        self.base['index.html']=b'<script src="/ui.js"></script>'
        self.base['ui.js']=b'old()'
        for n,b in self.base.items():(self.main/n).write_bytes(b)
        self.active=self.trial/'office-enabled.json'
        self.active.write_text(json.dumps(self.meta(self.base,1,'a')))
    def meta(self,files,build,code):
        return dict(commit=code*40,base={},build=build,files={n:rel.sha(b) for n,b in files.items()})
    def release(self,extra=None):
        new={**self.base,'ui.js':b'new()',**(extra or {})}
        def get(path):
            if path.startswith('release/'):return json.dumps(dict(sourceCommit='b'*40)).encode()
            if path.endswith('.json'):return json.dumps(self.meta(new,2,'b')).encode()
            return new[path.split('/')[-1]]
        rel.stage(self.root,get=get)
    def test_hot_pair_and_no_core(self):
        page=rel.web_file(self.main,'index.html')
        old=rel.sha(b'old()')
        self.assertIn(old.encode(),page)
        self.release()
        self.assertEqual(rel.web_file(self.main,'ui.js',old),b'old()')
        self.assertEqual(rel.web_file(self.main,'ui.js'),b'new()')
        self.assertEqual(rel.dashboard(self.root)['build'],2)
        self.assertFalse((self.trial/'office-pending.json').exists())
        self.assertEqual((self.main/'app.py').read_bytes(),b'pass\n')
    def test_mixed_release_staged_not_hot(self):
        self.release({'app.py':b'pass # new\n'})
        self.assertEqual(rel.dashboard(self.root)['pending'],2)
        self.assertEqual(rel.web_file(self.main,'ui.js'),b'old()')
        self.assertEqual((self.main/'app.py').read_bytes(),b'pass\n')
    def test_local_change_and_pause(self):
        (self.main/'ui.js').write_bytes(b'custom')
        self.release()
        self.assertEqual(rel.dashboard(self.root)['build'],1)
        (self.trial/'pause-main-update.flag').touch()
        self.release()
        self.assertTrue(rel.dashboard(self.root)['paused'])
        self.assertEqual((self.main/'ui.js').read_bytes(),b'custom')
    def test_only_matching_control_file_and_idle_log(self):
        temp=self.main/'runtime/temp/scalp-radar-stop-abc'
        temp.mkdir(parents=True)
        request=temp/'shutdown.request'
        cmd=['python','-u',str(self.main/'app.py')]
        env=dict(PORT='8765',SCANNER_DB=str(self.root/'database/signals.sqlite3'),
                 SCANNER_LIVE_UPDATE='0',SCANNER_SHUTDOWN_FILE=str(request))
        process=(cmd,self.main,env)
        self.assertEqual(rel.shutdown_target(self.root,[process,process]),request)
        for key in env:
            self.assertIsNone(rel.shutdown_target(self.root,[(cmd,self.main,dict(env,**{key:'wrong'}))]))
        self.assertFalse(rel.idle_batch(self.root))
        log=self.main/'runtime/worker.log'
        log.write_text('Research batch complete: x\n')
        self.assertTrue(rel.idle_batch(self.root))
        log.write_text('Research batch complete: x\nExport started: y\n')
        self.assertFalse(rel.idle_batch(self.root))
        self.assertFalse(request.exists())
