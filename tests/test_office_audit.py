import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from decimal import Decimal
from contextlib import closing
from export_detail import staged_technical, TECH_HEADER, AUDIT_HEADER
from precursor_study import Study, features, decisions
from missed_moves import audit_packet


class OfficeAudit(unittest.TestCase):
    def test_budget_changes_schema_preserves_inputs(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE research_snapshots(symbol,recorded_at,candle_time,payload)')
            data={'liveFilter':'R08_MULTI_CORE','promotionReasons':{'DOWN':'NO_SETUP'},
                  'researchCandidates':[{'id':'R08_MULTI_CORE','direction':'UP','score':88,'version':'v1'}],
                  'contractType':'PERPETUAL','underlyingType':'COIN','relVolume5m':2,'pct5m':0.1,
                  'atr5mPct':1,'researchFeatures':{'multi':{'flow5':.2,'flow15':.15,'bodyATR':.5}}}
            db.execute('INSERT INTO research_snapshots VALUES(?,?,?,?)',('A',60010,59999,json.dumps(data)))
            db.execute('INSERT INTO research_snapshots VALUES(?,?,?,?)',('B',120010,119999,json.dumps(data)))
            snapshots=[]
            for budget,expected in [(1,AUDIT_HEADER),(1000000,TECH_HEADER)]:
                with tempfile.TemporaryFile() as stage:
                    header,reader=staged_technical(db,61000,budget,stage)
                    self.assertEqual(header,expected)
                    info={}
                    rows=list(reader(db,0,61000,info))
                    self.assertEqual(len(rows),1)
                    row=dict(zip(header,rows[0]))
                    self.assertEqual(row['recordedMs'],60010)
                    self.assertEqual(json.loads(row['researchCandidates'])[0]['version'],'v1')
                    self.assertEqual(json.loads(row['promotionReasons'])['DOWN'],'NO_SETUP')
                    snapshots.append(features(row))
            self.assertEqual(snapshots[0],snapshots[1])
            self.assertTrue(decisions(snapshots[0],'UP')['FLOW_ACTIVITY'])
            self.assertFalse(decisions(snapshots[0],'DOWN')['FLOW_ACTIVITY'])
            self.assertIsNone(decisions(snapshots[0],'DOWN')['FLOW_REVERSAL'])

    def test_study_split_and_unknowns(self):
        minute=60000
        study=Study(0,105*minute)
        for start in (30,70,75):
            study.add(features({'researchCandidates':'[{"id":"R08_MULTI_CORE","direction":"DOWN"}]'}),
                      'DOWN',start*minute,15,True,True,Decimal('100'),Decimal('94'))
        rows={(r['scope'],r['rule']):r for r in study.report()['groups']}
        for scope in ('steady_early','steady_later'):
            self.assertEqual(rows[scope,'R08_TAG']['alerts'],1)
        self.assertEqual(rows['steady_all','R08_TAG']['hits'],3)
        self.assertEqual(rows['steady_all','R08_TAG']['meanNetPct'],5.8)
        self.assertEqual(rows['steady_all','FLOW_ACTIVITY']['missingFeatures'],3)
        self.assertIsNone(rows['steady_all','FLOW_ACTIVITY']['meanNetPct'])

    def test_packet_preserves_r12_coverage_without_raw_payload(self):
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            z.writestr('summary.json',json.dumps({'sections':{'daily_r12_coverage':[{'cycles':3}],
                'unrelated':'private'},'unavailable':{'daily_r12_events':'timeout'}}))
            z.writestr('candle-recovery-session.json','{"lastScan":null}')
        with zipfile.ZipFile(buf) as z:
            d=audit_packet(z,{},{} )['rollingDiagnostics']
            self.assertEqual(d['daily_r12_coverage'],[{'cycles':3}])
            self.assertNotIn('unrelated',d)
            self.assertIn('daily_r12_events',d['unavailable'])
