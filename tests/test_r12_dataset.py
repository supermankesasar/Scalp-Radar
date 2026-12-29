from contextlib import closing
import json, tempfile, sqlite3, unittest, zlib
from pathlib import Path
from r12_dataset import labels,records,schema,STEP,export
from scanner.adaptive_depth import AdaptiveDepth,MAX_SYMBOLS

class DatasetTests(unittest.TestCase):
    def test_immutable_rows_and_missing(self):
        rows={'A':({'decisionAt':60_005,'price':1.,'rotationRatio':2.,'rotationDiagnosticOnly':True},[],1.)}
        with sqlite3.connect(':memory:') as db:
            schema(db)
            data=list(records(['A','B'],rows,{'B':'SEED_OR_GAP'},59_999,'test'))
            db.executemany('INSERT OR IGNORE INTO r12_feature_samples VALUES(?,?,?,?,?,?,?)',data)
            db.executemany('INSERT OR IGNORE INTO r12_feature_samples VALUES(?,?,?,?,?,?,?)',data)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM r12_feature_samples').fetchone()[0],2)
            p=json.loads(zlib.decompress(data[0][-1]))
            self.assertNotIn('rotationRatio',p['features'])
            self.assertEqual(p['postDecisionDiagnostics']['rotationRatio'],2.)
            self.assertIsNone(data[1][-1])
    def test_target_order_and_gap(self):
        entry=120000
        rows={entry+i*STEP-1:[0,100,106 if i==1 else 101,96 if i==1 else 99,100] for i in range(1,61)}
        result=labels(rows,entry,entry+61*STEP)
        target=result['15']['directions']['UP']['targets']['5']
        self.assertTrue(target['touch']);self.assertTrue(target['ambiguous']);self.assertFalse(target['first'])
        self.assertEqual(result['60']['state'],'OBSERVED')
        del rows[entry+STEP-1]
        self.assertEqual(labels(rows,entry,entry+61*STEP)['15']['state'],'UNOBSERVED')
        self.assertEqual(labels(rows,entry,entry+STEP)['60']['state'],'PENDING')
    def test_export_missing_archive(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'db.sqlite';out=Path(td)/'export.jsonl.gz'
            with closing(sqlite3.connect(path)) as db, db:
                schema(db);db.executemany('INSERT INTO r12_feature_samples VALUES(?,?,?,?,?,?,?)',
                    records(['A'],{'A':({'decisionAt':60005},[],0)}, {},59999,'test'))
            self.assertEqual(export(path,out,0,120000,4_000_000),1)
            import gzip
            with gzip.open(out,'rt') as f:row=json.loads(f.readline())
            self.assertEqual(row['labels']['15']['state'],'UNOBSERVED')
    def test_adaptive_isolated_dedup(self):
        class Engine:
            def movement_status(self):
                return {'moves':[{'symbol':'S'+str(i)} for i in range(20)]}
        a=AdaptiveDepth(Engine())
        self.assertEqual(len(a.choose()),MAX_SYMBOLS)
        e={'e':'depthUpdate','s':'S0','u':1,'E':120001,'T':120001,
           'b':[[str(100-i),'2'] for i in range(5)],'a':[[str(101+i),'1'] for i in range(5)]}
        a.ingest(e,120002,('S0',));a.ingest(e,120003,('S0',))
        self.assertEqual(a.minute('S0',179999)['sampleCount'],1)
        self.assertIsNone(a.minute('S1',179999))
if __name__=='__main__':unittest.main()
