import unittest

from research.r12_breakdown import asset_at, metadata, check_reconciliation


class R12BreakdownTests(unittest.TestCase):
    def test_prior_metadata_and_conflicts(self):
        def row(t,kind,underlying):
            return dict(symbol='A',recordedMs=str(t),closeMs=str(t-1),
                        contractType=kind,underlyingType=underlying)
        by,stamps=metadata([row(10,'PERPETUAL','COIN'),row(20,'TRADIFI_PERPETUAL','EQUITY'),
                            row(20,'PERPETUAL','COIN'),row(20,'TRADIFI_PERPETUAL','EQUITY')])
        self.assertEqual(asset_at(by,stamps,'A',10),'UNKNOWN')
        self.assertEqual(asset_at(by,stamps,'A',20),'FOCUS')
        self.assertEqual(asset_at(by,stamps,'A',21),'UNKNOWN')
        self.assertEqual(asset_at(by,stamps,'B',21),'UNKNOWN')

    def test_counts_and_weighted_mean_reconcile(self):
        r=dict(source='r12',formula='R',version='v',direction='UP',minutes='60',
               decisions='1',pending='0',incomplete='0',observed='1',touch5='0',
               first5='0',tie5='0',end5='0',positiveNet='0',ledgerObserved='1',
               compared='1',mismatched='0',meanGrossPct='0.1',meanNetPct='-0.1',
               meanMfePct='0.2',meanMaePct='-0.1')
        agg=dict(r,decisions='2',observed='2',ledgerObserved='2',compared='2')
        check_reconciliation([dict(r,assetGroup='FOCUS'),dict(r,assetGroup='OTHER')],[agg])
        with self.assertRaises(ValueError):
            check_reconciliation([r],[agg])
