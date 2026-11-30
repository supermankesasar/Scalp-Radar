import unittest, math
from filters import r12_adaptive as a

def bars(cut,n=61):
    result=[]
    for i in range(n):
        t=cut-(n-1-i)*60000
        p=100+i*.1+math.sin(i)*.1
        result.append([t-59999,p,p+.2,p-.2,p+.01,1,t,1000,10,.5,500])
    return result

class TestAdaptive(unittest.TestCase):
    def test_percentile_and_mad(self):
        self.assertIsNone(a.percentile(5,[1]*59))
        self.assertEqual(a.percentile(5,[5]*60),.5)
        self.assertEqual(a.percentile(10,[1]*60),1)
        self.assertIsNone(a.robust_z(1,[1]*60))
    def test_execution_and_funding(self):
        self.assertEqual(a.execution(.11,0),'WIDE')
        self.assertEqual(a.execution(.09,0),'CAP_008_FAIL')
        self.assertEqual(a.execution(.07,.99),'RELATIVE_WIDE')
        self.assertEqual(a.execution(None,.1),'UNKNOWN')
        self.assertIsNone(a.annual_funding(.01,None))
        self.assertAlmostEqual(a.annual_funding(.01,8),10.95)
    def test_spread_floor_and_dual_cap(self):
        self.assertEqual(a.execution(.0008,.99),'ELIGIBLE')
        self.assertEqual(a.execution(.0008,.99,floor=0),'RELATIVE_WIDE')
        self.assertIsNone(a.dual_spread_cap([.001]*59))
        self.assertEqual(a.dual_spread_cap([.001]*60),.02)
        self.assertEqual(a.dual_spread_cap([.1]*60),.08)
        self.assertEqual(a.dual_execution(.03,.02),'RELATIVE_WIDE')
        self.assertEqual(a.dual_execution(.09,.08),'CAP_008_FAIL')
    def test_prior_only_and_reset(self):
        state=a.Adaptive()
        for i in range(61):
            cut=(100+i)*60000-1
            f={'rvol':1 if i<60 else 10,'vpin':.3,'vpinEpoch':1,'vpinBucketBase':1,'vpinCompleted':100+i}
            result=state.observe('X',cut,f,bars(cut),bars(cut),'PERPETUAL')
        self.assertEqual(result['priorCounts']['rvol'],60)
        self.assertEqual(result['percentile']['rvol'],1)
        self.assertEqual(result['percentile']['vpin'],.5)
        self.assertIsNone(state.observe('X',cut,f,bars(cut),bars(cut)))
        cut+=60000
        f['vpinEpoch']=2
        result=state.observe('X',cut,f,bars(cut),bars(cut))
        self.assertIsNone(result['percentile']['vpin'])
        self.assertEqual(result['group'],'UNKNOWN')
    def test_basis_dedup(self):
        state=a.Adaptive()
        for i in range(65):
            cut=(100+i)*60000-1
            f={'basisPct':.1,'derivativeSource':{'fundingSourceTs':100*60000-1}}
            result=state.observe('X',cut,f,bars(cut),bars(cut))
        self.assertEqual(len(state.history['X']['basisPct']),1)
        self.assertIsNone(result['robustZ']['basisPct'])
    def test_candles_and_residual(self):
        cut=200*60000-1
        x=a.candle_features(bars(cut),bars(cut),cut)
        self.assertTrue(0<=x['ker12']<=1)
        self.assertTrue(0<=x['ker14']<=1)
        self.assertAlmostEqual(x['btcResidual']['15']['logResidual'],0)
        self.assertIsNone(a.candle_features(bars(cut),[],cut)['btcResidual']['15'])
        self.assertEqual(a.candle_features(bars(cut)[:-1],[],cut),{})
    def test_long_residual_comparator(self):
        cut=200*60000-1
        x=a.candle_features(bars(cut,91),bars(cut,91),cut)
        self.assertAlmostEqual(x['btcResidualFit60']['30']['logResidual'],0)
        self.assertIsNone(a.candle_features(bars(cut),bars(cut),cut)['btcResidualFit60']['30'])
        self.assertIsNone(a.candle_features(bars(cut,91),bars(cut,91)[:-1],cut)['btcResidualFit60']['30'])
    def test_groups(self):
        self.assertEqual(a.asset_group('TRADIFI_PERPETUAL'),'TRADIFI')
        self.assertEqual(a.asset_group('PERPETUAL'),'CRYPTO')

if __name__=='__main__':unittest.main()
