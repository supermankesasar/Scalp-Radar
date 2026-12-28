from contextlib import closing
import csv,json,tempfile,unittest,sqlite3
from pathlib import Path
from unittest.mock import patch
import office_release as rel,office_watch as monitor
from research.office_batch import screen_mtf
from research.office_r8 import evidence,swing_status
from large_trade_alert import LargeTradeTape
from swing_backfill import schema

class OfficeChecks(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.r=Path(d.name)
        self.m=self.r/'main';self.m.mkdir();self.t=self.r/'trial';self.t.mkdir()
        self.original=b'pass\n';self.new=b'print(1)\n'
        for name in rel.NAMES:(self.m/name).write_bytes(self.original)
        self.meta=dict(build=1,base={n:rel.sha(self.original) for n in rel.NAMES},files={n:rel.sha(self.new) for n in rel.NAMES})
    def stage(self):
        rel.stage(self.r,'a'*40,lambda path:json.dumps(self.meta).encode() if path.endswith('.json') else self.new)
    def test_never_live_write(self):
        self.stage()
        self.assertEqual((self.m/'signals.py').read_bytes(),self.original)
        (self.t/'pause-main-update.flag').touch()
        rel.apply_pending(self.r)
        self.assertFalse((self.t/'office-enabled.json').exists())
        rel.apply_pending(self.r,True)
        self.assertTrue(all((self.m/n).read_bytes()==self.new for n in rel.NAMES))
        self.assertEqual(next(self.t.glob('office-updates/backup-*/signals.py')).read_bytes(),self.original)
    def test_rollback(self):
        self.stage();orig=rel.os.replace
        def fail(src,dst):
            if src.name=='ui.js.new':raise OSError('locked')
            orig(src,dst)
        with patch.object(rel.os,'replace',fail),self.assertRaises(OSError):rel.apply_pending(self.r,True)
        self.assertTrue(all((self.m/n).read_bytes()==self.original for n in rel.NAMES))
    def test_refuses_local_change(self):
        self.stage();(self.m/'ui.js').write_bytes(b'x')
        with self.assertRaises(RuntimeError):rel.apply_pending(self.r,True)
        self.assertEqual((self.m/'signals.py').read_bytes(),self.original)
    def test_tamper(self):
        self.meta['files']['ui.js']='0'*64
        with self.assertRaises(RuntimeError):self.stage()
        self.assertFalse((self.t/'office-pending.json').exists())
    def test_counts_not_universe(self):
        x=LargeTradeTape()
        x.set_market({str(i)+'USDT':dict(contractType='PERPETUAL',underlyingType='COIN') for i in range(513)})
        x.ticker('1USDT',1e7,90000,90000)
        x.trade('1USDT',1,90001,90001,10,6000,'BUY')
        d=monitor.counts(x.snapshot(90001))
        self.assertEqual(d['symbols'],513);self.assertTrue(d['verified'])
        self.assertEqual(d['counts'],{'WHALE':{'BUY':0,'SELL':0},'SHARK':{'BUY':1,'SELL':0}})
    def test_screen(self):
        f=self.r/'a.csv'
        f.write_text('orientation,direction,horizon,exit,n,blocks4h,net_roe10_010,net_roe10_020,net_roe10_030\nINVERSE,LONG,30,HOLD,150,6,0.8,-0.2,-1.2\n')
        row=screen_mtf(f)['groups'][0]
        self.assertEqual(row['positive010'],1);self.assertNotIn('positiveWithPF',row)
    def test_swing_cutoff(self):
        path=self.r/'swing.db'
        self.assertFalse(path.exists());self.assertEqual(swing_status(path,0)['status'],'UNVERIFIED')
        with closing(sqlite3.connect(path)) as db, db:
            schema(db)
            db.execute("insert into swing_bars values('X','4h',0,1,1,1,1,1,1,1,'OK')")
        self.assertEqual(swing_status(path,1)['dq']['swing_bars'],{})
        self.assertEqual(swing_status(path,14400000)['dq']['swing_bars'],{'OK':1})
    def test_no_book_proxy_pair(self):
        r=dict(status='OBSERVED',family='x',direction='LONG',horizon=15,gross=1,trigger='t',benchmark='PATH')
        panel=dict(rows=[dict(r,lane='PATH'),dict(r,lane='BOOK')],snapshotMs=1,counts={},
                   lifecycleReconstruction=[dict(exits=[dict(trigger='t',horizon=15,e2=1,e3=2)],links=[dict(trigger='t',first=True)])])
        a=evidence(panel,dict(rows=[]))
        self.assertEqual({r['lane']:r['pairedN'] for r in a['observedGroups']},{'PATH':1,'BOOK':0})
    def test_reaction_unseen_no_fill_no_duplicate(self):
        a=monitor.ResponseAudit()
        p={str(i):100 for i in range(31)}
        e=dict(receivedMs=1,symbol='0',side='SELL',kind='CLUSTER')
        a.sample(1,p,[e,e])
        q=p.copy();q['0']=99
        result=a.sample(60001,q,[e])['closed']
        self.assertEqual(len(result),1)
        self.assertAlmostEqual(result[0]['sideExcessPct'],1.)
        self.assertAlmostEqual(result[0]['netEst10x']['0.20'],8.)
        self.assertIsNone(a.sample(320000,q,[])['closed'][0]['grossSidePct'])
    def test_release_and_monitor(self):
        from stream_engine import StreamEngine
        import zipfile
        report=monitor.report(StreamEngine(),None,None,lambda:{},monitor.ResponseAudit())
        folder=self.t/'results'/'20261224-142814'
        folder.mkdir(parents=True)
        dest=self.t/'office-monitor';dest.mkdir()
        (dest/'latest.json').write_text(json.dumps(report))
        (folder/'batch-status.json').write_text('{"status":"complete"}')
        (folder/'signals.sqlite3').write_bytes(b'not included')
        monitor.pack(self.t,folder)
        with zipfile.ZipFile(dest/(folder.name+'.zip')) as z:
            self.assertIn('latest.json',z.namelist())
            self.assertNotIn('signals.sqlite3',z.namelist())
        root=Path(__file__).resolve().parents[1]
        meta=json.loads((root/'office-release.json').read_text())
        rel.valid(meta)
        for n,h in meta['files'].items():
            self.assertEqual(rel.sha((root/rel.source_name(n)).read_bytes()),h,n)
