"""Independent fixtures for OFFICE HOLD validation. No network or scanner access."""
import json
import unittest
import numpy as np
from research.shadow_replay import Bar,Series,M
from research.office_batch import H, _known_at_split, _validate_hold, _block_sign, mtf_validation


class TestValidation(unittest.TestCase):
    def test_receipt_cutoff_all_bars(self):
        bars=[Bar((i+1)*M-1,(i+1)*M,10.,10.,10.,10.,1.,0.) for i in range(250)]
        bars[3]=bars[3]._replace(receipt=200*M)
        series={'S':Series(bars,M)}
        mask=_known_at_split(series,{'S':np.array([0,5*M])},{'S':0},2,200*M)
        self.assertFalse(mask[0].any())
        self.assertTrue(mask[1].all())

    def test_embargo_nonoverlap_and_prediction_is_frozen(self):
        split=600*M
        # 100 training paths in distinct symbols across two blocks.
        symbols=np.r_[np.arange(100),0,0,0,0,0]
        a=np.r_[np.arange(100)*5,599,720,721,722,726]*M
        val=np.r_[np.ones(75),-np.ones(25),9,9,1,9,-.5]
        def calc():
            return _validate_hold(val,symbols,a,a-M,5,np.zeros(len(a)),np.ones(len(a),bool),split,900*M)
        r=calc()
        self.assertEqual(r['train_n'],100)
        self.assertEqual(r['holdout_n'],2)
        self.assertAlmostEqual(r['forecast'],76/102)
        self.assertAlmostEqual(r['net_roe10_020'],.5)
        self.assertAlmostEqual(r['pf_020'],.8/.7)
        self.assertAlmostEqual(r['brier'],((1-76/102)**2+(76/102)**2)/2)
        self.assertFalse(r['sufficient'])
        val[102:]*=-1
        self.assertEqual(calc()['forecast'],r['forecast'])

    def test_block_median_ci_and_ties(self):
        self.assertEqual(_block_sign([]),(None,None))
        self.assertEqual(_block_sign([0.,0.,0.]),(1.,None))
        self.assertEqual(_block_sign([1.,2.,3.,4.,5.,6.]),(1/64,[1.,6.]))

    def test_short_batch_no_promotion(self):
        bars=[Bar((i+1)*M-1,(i+1)*M,10.,10.,10.,10.,1.,0.) for i in range(360)]
        a=np.array([2,321])*M
        data={'S':Series(bars,M)}
        paths=np.ones((2,2,len(H),1),np.float32)
        rows={('src','v','x'):[('S',int(t)-1,'LONG',None) for t in a]}
        r=mtf_validation(data,rows,paths,{'S':a},{'S':0},{'S':0},np.zeros((360,len(H))),0,-1,360*M)
        json.dumps(r,allow_nan=False)
        self.assertEqual(r['counts'],{'INSUFFICIENT':2*len(H)})
        self.assertTrue(all(v['forecast'] is None and v['q_by'] is None for v in r['rows']))
        self.assertEqual({v['direction'] for v in r['rows']},{'LONG','SHORT'})

class TestBlockHistory(unittest.TestCase):
    def test_complete_blocks_only(self):
        from research.office_batch import completed_blocks
        a=np.array([0,1,2,239,240,244,479,480])*M
        b=completed_blocks(np.ones(8),np.zeros(8),a,np.zeros(8),5,1,490*M)
        self.assertEqual([(r['utc'],r['n']) for r in b],[(240*M,1)])
    def test_repeated_snapshot_no_double_and_no_refit(self):
        from research.office_batch import fixed_review
        def doc(i,win=True):
            t=i*240*M
            x=dict(utc=t,n=20,matched=20,wins=15 if win else 0,gain=4 if win else 0,loss=1,excess=3 if win else -3)
            return dict(snapshotMs=t+241*M,beginMs=t,rows=[dict(rule='a',orientation='ORIGINAL',direction='LONG',horizon=15,completed=[x])])
        docs=[doc(i) for i in range(37)]
        self.assertEqual(fixed_review(docs[:-1]*2)['status'],'COLLECTING')
        v=fixed_review(docs+docs+[doc(37,False)])
        self.assertEqual(len(v['testBlocks']),24)
        self.assertEqual(v['rows'][0]['n'],480)
        self.assertEqual(v['rows'][0]['screen'],'REVIEW_ONLY')
        self.assertEqual(v['rows'][0]['trainN'],240)
        self.assertEqual(v['rows'][0]['trainFrequency'],181/242)
        self.assertEqual(v['testBlocks'][0],13*240*M)
