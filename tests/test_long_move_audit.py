import csv
import io
import json
import unittest
import zipfile

from long_move_audit import audit, btc_regime, path_stats, regime_candidate, new_candidates, robustness, MINUTE
from missed_moves import audit_packet


class LongMoveAuditTests(unittest.TestCase):
    def test_robustness_and_multitarget_path(self):
        trades=[('A',0,8,10),('A',MINUTE,9,10),('B',0,-1,2),('C',0,.1,1)]
        r=robustness(trades,5)
        self.assertEqual(r['all']['n'],4)
        self.assertEqual(r['nonOverlapping']['n'],3)
        self.assertEqual(r['nonOverlappingExTop1']['excluded'],['A'])
        self.assertAlmostEqual(r['nonOverlappingExTop1']['meanNetPct'],-.65)
        self.assertIsNone(r['nonOverlappingExTop3']['meanNetPct'])
        p=[(i*MINUTE,100,100,100,100,(i+1)*MINUTE) for i in range(5)]
        p[0]=(0,100,104,98.9,103.5,MINUTE)
        p[1]=(MINUTE,103.5,108,103.5,106,2*MINUTE)
        a=path_stats(p,'UP',atr=.3)[5]
        self.assertEqual(a['states'],{3:'FADED',5:'BRIEF',8:'WICK_ONLY'})
        self.assertEqual(a['first'],[3,5,8])
        self.assertEqual(a['firstBefore3ATR'],[])

    def test_forward_relative_strength_and_trail(self):
        row=dict(closeMs='59',atr5mPct=1,pct5m=.5,flow5=.2,flow15=.09,
                 flow60=.04,relVolume5m=1.2,atrRatio=.9,rangeATR=.9,volumeZ=1.1)
        self.assertTrue(new_candidates(row,{'closeMs':'59','pct5m':.1},'UP')['RELATIVE_FLOW'])
        self.assertIsNone(new_candidates(row,{'closeMs':'58','pct5m':.1},'UP')['RELATIVE_FLOW'])
        self.assertTrue(new_candidates(row,None,'UP')['COIL_FLOW'])
        p=[(i*MINUTE,100,100,100,100,(i+1)*MINUTE) for i in range(5)]
        p[1]=(MINUTE,100,102,99.5,101.5,2*MINUTE)
        p[2]=(2*MINUTE,101.5,102,100.5,101,3*MINUTE)
        ans=path_stats(p,'UP',True,atr=1)[5]['exits']
        self.assertEqual(ans['ATR_2R'],(2,'TARGET',2))
        self.assertAlmostEqual(ans['ATR_TRAIL'][0],1)
        self.assertEqual(ans['ATR_TRAIL'][1:],('STOP',3))
        self.assertNotIn('ATR_TRAIL',path_stats(p,'UP',True)[5]['exits'])

    def test_packet_long_report_cutoff(self):
        tmp=io.BytesIO()
        report={'schema':'scalp-radar-long-moves-v1','snapshotMs':42,'status':'ok'}
        with zipfile.ZipFile(tmp,'w') as z:
            z.writestr('detail/long_moves.json',json.dumps(report))
        detail={'snapshotMs':42,'longMoves':{'file':'detail/long_moves.json'}}
        with zipfile.ZipFile(tmp) as z:
            self.assertEqual(audit_packet(z,detail,{})['longMoveAudit'],report)
            self.assertIsNone(audit_packet(z,{'snapshotMs':42},{})['longMoveAudit'])
            detail['snapshotMs']=43
            with self.assertRaises(ValueError):
                audit_packet(z,detail,{})

    def test_peak_later_than_60min_and_both_sides(self):
        path=[(i*MINUTE,100,101,99,100,(i+1)*MINUTE) for i in range(360)]
        path[130]=(130*MINUTE,100,114,100,110,131*MINUTE)
        path[220]=(220*MINUTE,100,100,80,85,221*MINUTE)
        up=path_stats(path,'UP');down=path_stats(path,'DOWN')
        self.assertNotIn(10,up[60]['hits'])
        self.assertEqual(up[240]['hits'][10],131)
        self.assertEqual(up[360]['peakAt'],131)
        self.assertEqual(down[360]['hits'][20],221)
        self.assertEqual(down[360]['peakAt'],221)

    def test_same_bar_tie_adverse_gap_and_tp_gap(self):
        p=[(i*MINUTE,100,100,100,100,(i+1)*MINUTE) for i in range(5)]
        p[1]=(MINUTE,100,102,98,100,2*MINUTE)
        self.assertEqual(path_stats(p,'UP',True)[5]['exits']['SCALP_12_08'],(-.8,'TIE_STOP',2))
        p[1]=(MINUTE,98,99,97,98,2*MINUTE)
        gross,state,minute=path_stats(p,'UP',True)[5]['exits']['SCALP_12_08']
        self.assertAlmostEqual(gross,-2);self.assertEqual((state,minute),('STOP',2))
        p[1]=(MINUTE,102,103,98,100,2*MINUTE)
        self.assertEqual(path_stats(p,'UP',True)[5]['exits']['SCALP_12_08'],(1.2,'TARGET',2))
        p[1]=(MINUTE,100,102,98,100,2*MINUTE)
        self.assertEqual(path_stats(p,'DOWN',True)[5]['exits']['SCALP_12_08'],(-.8,'TIE_STOP',2))

    def test_btc_regime_requires_prior_receipts(self):
        bars=[(i*MINUTE,100,100.2,99.9,100,(i+1)*MINUTE) for i in range(65)]
        stamps=[r[0] for r in bars];anchor=65*MINUTE
        self.assertEqual(btc_regime(bars,stamps,anchor),'RANGE')
        bars[20]=(*bars[20][:5],anchor)
        self.assertEqual(btc_regime(bars,stamps,anchor),'UNKNOWN')
        self.assertIsNone(regime_candidate({},'UP','UNKNOWN'))
        self.assertFalse(regime_candidate({},'DOWN','VOLATILE'))
        row={'atr5mPct':1,'pct5m':.3,'flow5':.2,'flow60':.1,'relVolume5m':1.2}
        self.assertTrue(regime_candidate(row,'UP','BULL'))
        self.assertFalse(regime_candidate(row,'UP','BEAR'))

    def test_audit_asof_gap_and_pending(self):
        now=121*MINUTE;sections={}
        tmp=io.BytesIO()
        with zipfile.ZipFile(tmp,'w') as z:
            z.writestr('manifest.json',json.dumps({'runtimeSnapshot':{'matchingProcessStart':True,
                'sessionStartMs':0,'lastScanMs':now,'sessionId':'fixture'}}))
            z.writestr('candle-recovery-session.json',json.dumps({
                'schema':'candle-recovery-session-v1','startedMs':0,'sessionId':'fixture',
                'source':{'runtimeSha256':'a'*64},'lastScan':{'observedMs':now}}))
            def put(key,fields,records):
                f=io.StringIO();w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(records)
                name=key+'.csv';z.writestr(name,f.getvalue());sections[key]={'file':name,'status':'ok','invalid':0}
            candles=[]
            for i in range(121):
                if i==80:continue
                t=i*MINUTE;candles.append(dict(symbol='ABC',openMs=t,closeMs=t+MINUTE-1,receivedMs=t+MINUTE,
                    open=100,high=110 if i==50 else 101,low=99,close=100))
            put('candles_1m',list(candles[0]),candles)
            tech=[dict(symbol='ABC',recordedMs=14*MINUTE,closeMs=13*MINUTE-1,
                contractType='PERPETUAL',underlyingType='COIN',researchCandidates='[]')]
            put('technical',list(tech[0]),tech)
            ev=[dict(symbol='ABC',started_at=15*MINUTE-1,filter_id='R08_MULTI_CORE',direction='UP',assetGroup='CRYPTO')]
            put('events',list(ev[0]),ev)
            put('r12',['symbol','decision','direction'],[])
        with zipfile.ZipFile(tmp) as z:
            result=audit(z,sections,now)
            self.assertEqual(result['status'],'ok')
            self.assertEqual(result['sessionIdentity'],'runtime_sha256')
            market=[r for r in result['market'] if r['scope']=='steady' and r['regime']=='ALL' and r['side']=='UP']
            sixty=next(r for r in market if r['minutes']==60)
            self.assertGreater(sixty['touches']['10'],0)
            self.assertGreater(sixty['incomplete'],0)
            fifteen=next(r for r in market if r['minutes']==15)
            self.assertGreater(fifteen['observed'],fifteen['freshTechnical'])
            self.assertGreater(result['excludedAnchorCounts']['noPriorMetadata'],0)
            sections['candles_1m']['status']='size_limit'
            self.assertEqual(audit(z,sections,now)['status'],'partial_sources')
