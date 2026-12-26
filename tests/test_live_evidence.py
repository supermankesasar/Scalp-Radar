import json,tempfile,unittest,zipfile,time
from pathlib import Path
import office_watch as w
from stream_engine import StreamEngine

class EvidenceTests(unittest.TestCase):
    def poll(self,t=1,session=1,cut=1,gaps=1):
        return dict(schema='office-evidence-1',session=session,timeMs=t,
            minute=dict(cutoff=cut,universe=10,fresh=7,missing=2,late=1,heldWithinMissing=1),
            ws=dict(tradeIdGaps=gaps,disconnects={'lag':gaps},lag1m=dict(n=7,
                eventMinusCloseMedianMs=17,receiptMinusEventMedianMs=5)),
            spot=dict(mapped=8,freshFinals90s=4),spotCutoff=cut,
            spotDecision=dict(READY=5,OTHER=5),reaction=dict(closed=[]))
    def test_missing_no_zero_success(self):
        a=w.report(StreamEngine(),None,None,lambda:{},w.ResponseAudit())
        e=a['evidence']
        self.assertIsNone(e['ws']['freshPct'])
        self.assertIsNone(e['ws']['tradeGapIncrements'])
        self.assertIsNone(e['spot']['decisionReadyPct'])
        self.assertFalse(e['groups'])
    def test_same_cutoff_and_restart(self):
        a=w.Evidence()
        for p in (self.poll(),self.poll(60001,gaps=3),self.poll(120001,2,120001,20)):a.add(p)
        z=a.summary();ws=z['ws']
        self.assertEqual(ws['sampledMinutes'],2)
        self.assertEqual(ws['unobservedMinutes'],1)
        self.assertEqual(ws['tradeGapIncrements'],2)
        self.assertEqual(ws['disconnectIncrements'],{'lag':2})
        self.assertEqual(ws['heldWithinMissing'],2)
        self.assertEqual(ws['freshPct'],70)
        self.assertEqual(z['spot']['distinctDecisions'],2)
        self.assertEqual(z['spot']['decisionReadyPct'],50)
    def test_ex_self_and_late(self):
        audit=w.ResponseAudit()
        for i in range(4):
            t=1+i*14400000
            p={str(k):100 for k in range(31)}
            audit.sample(t,p,[dict(side='BUY',symbol='0',kind='AGG_TRADE',tier='WHALE',receivedMs=t)])
            p['0']=101
            r=self.poll(t+60000)
            r['reaction']=audit.sample(t+60000,p,[])
            audit.evidence.add(r)
        result=audit.evidence.summary()['groups'][0]
        self.assertEqual(result['n'],4)
        self.assertEqual(result['matchedBlocks4h'],4)
        self.assertAlmostEqual(result['meanExcessPct'],1)
        self.assertAlmostEqual(result['netEst10x']['0.20']['meanROEPct'],8)
        self.assertEqual(result['state'],'INSUFFICIENT')
        self.assertLess(result['wilson95Pct'][0],100)
        row=audit.sample(t+320000,p,[])['closed'][0]
        self.assertIsNone(row['grossSidePct'])
        self.assertIsNone(w.stats(('WHALE','BUY',5),[row])['sideWinPct'])
    def test_boot_recovery_and_zip(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);mon=root/'office-monitor';mon.mkdir()
            b=root/'20261224-test';b.mkdir()
            p=self.poll(int(time.time()*1000)-60000)
            p['reaction'].update(accepted=['X'],sampleMs=p['timeMs'])
            (mon/'20261224.jsonl').write_text(json.dumps(p)+'\n{bad')
            r=w.ResponseAudit(mon)
            self.assertIn('X',r.until)
            e=r.evidence.summary()
            self.assertEqual(e['badLogRows'],1)
            (mon/'latest.json').write_text(json.dumps({'evidence':e}))
            (b/'batch-status.json').write_text('{}')
            (b/'foo-mtf-validation.json').write_text('{}')
            w.pack(root,b)
            with zipfile.ZipFile(mon/(b.name+'.zip')) as z:
                self.assertIn('foo-mtf-validation.json',z.namelist())
                self.assertEqual(json.loads(z.read('evidence.json'))['ws']['freshPct'],70)
