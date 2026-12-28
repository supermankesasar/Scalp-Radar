from contextlib import closing
import json,sqlite3,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from research.office_r8 import swing_status,run
from swing_backfill import HOUR,schema

STEP=4*HOUR
END=600*STEP
ENTRY=300*STEP

class OfficeSwing(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.path=self.root/'swing_history.sqlite'
        with closing(sqlite3.connect(self.path)) as db, db:
            schema(db)
            for tf,step in [('1d',6*STEP),('4h',STEP)]:
                db.executemany("INSERT INTO swing_bars VALUES('X',?,?,100,103,99,102,10,2000000,1300000,'OK')",
                    [(tf,t) for t in range(0,END,step)])
            db.executemany("INSERT INTO swing_metrics_4h VALUES('X',?,100,1000,NULL,NULL,'ARCHIVE_PARITY',1,'OK')",
                [(ENTRY-i*STEP,) for i in (7,1)])
            db.executemany("INSERT INTO swing_funding VALUES('X',?,0.0001,'Regular',4,'OK')",
                [(t,) for t in range(ENTRY-STEP,ENTRY+44*STEP,STEP)])
    def test_parity_and_cutoff(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE swing_metrics_4h SET checksum_ok=0")
        self.assertEqual(swing_status(self.path,END)['reason'],'NO_VERIFIED_OI')
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE swing_metrics_4h SET checksum_ok=1,close_ts=close_ts-1")
        self.assertEqual(swing_status(self.path,END)['reason'],'NO_VERIFIED_OI')
    def test_nontrigger_and_eligibility(self):
        report=swing_status(self.path,END)
        self.assertEqual(report['replay']['counts']['eligibleSymbolTimes'],1)
        self.assertEqual(report['replay']['groups'],[])
        self.assertEqual(report['replay']['counts']['s1BetaUnavailable'],1)
    @patch('research.swing_rules.select',return_value=['S2_TREND_PULLBACK'])
    def test_readonly_regular_carry_and_mirrored_paths(self,sel):
        before=self.path.read_bytes()
        report=swing_status(self.path,END)
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(report['status'],'SAMPLE_ONLY')
        groups=report['replay']['groups']
        self.assertEqual(len(groups),14)
        for row in groups:
            sign=1 if row['side']=='LONG' else -1
            self.assertEqual(row['n'],1)
            self.assertAlmostEqual(row['meanNet020Pct'],sign*(2-.01*row['hours']/4)-.2)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE swing_funding SET dq_status='QUARANTINED' WHERE funding_time=?",(ENTRY+STEP,))
        self.assertTrue(all(g['netN']==0 for g in swing_status(self.path,END)['replay']['groups']))
    def test_no_capture_does_not_block_swing(self):
        f=self.root/'detail.zip'
        with zipfile.ZipFile(f,'w') as z:z.writestr('detail/manifest.json',json.dumps(dict(snapshotMs=END)))
        run(f,self.root/'missing.sqlite',self.root/'out')
        self.assertTrue((self.root/'out/SWING-STATUS.json').exists())
    def test_embargo(self):
        # Move OI timestamps to an entry exactly at the split.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE swing_metrics_4h SET close_ts=close_ts+?",(END-168*STEP-ENTRY,))
        report=swing_status(self.path,END)
        self.assertEqual(report['reason'],'NO_ELIGIBLE_SYMBOL_TIMES')
        self.assertEqual(report['replay']['counts']['purged4h'],83)
    def test_real_s2_rule_with_synthetic_ascending_bars(self):
        # A mild ascending trend, shallow EMA pullback, and non-increasing OI.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""UPDATE swing_bars SET c=100+open_ts*0.01/?,o=100+open_ts*0.01/?,
                          h=102+open_ts*0.01/?,l=98+open_ts*0.01/?""",(STEP,)*4)
        report=swing_status(self.path,END)
        samples=report['replay']['groups']
        self.assertEqual(len(samples),7)
        self.assertTrue(all(x['side']=='LONG' and x['rule']=='S2_TREND_PULLBACK' for x in samples))
        self.assertTrue(all(x['n']==x['netN']==1 for x in samples))
