"""Synthetic logic tests only; no market profitability claims."""
import unittest
from filters import multifactor_1m as candidate, multifactor as legacy

def fixture(start=0, n=62):
    rows = []
    for i in range(n):
        ts = start + (i+1)*candidate.STEP-1
        price = 100 + i*.1
        rows.append(dict(time=ts-candidate.STEP+1, closeTime=ts,
            open=price-.04, high=price+.05, low=price-.06, close=price,
            volume=1, quoteVolume=100, takerBuyQuote=60, tradeCount=10+i%3))
    return rows

def run(rows, cutoff=None, receipts=None, decision=None):
    cutoff = rows[-1]['closeTime'] if cutoff is None else cutoff
    receipts = {r['closeTime']:r['closeTime']+100 for r in rows} if receipts is None else receipts
    return candidate.evaluate_at(rows, cutoff=cutoff, decision_ms=cutoff+2000 if decision is None else decision,
                receipts=receipts, trend1h='BULLISH')

class NativeMinuteTests(unittest.TestCase):
    def test_windows_and_version(self):
        rows=fixture()
        result=run(rows)
        self.assertEqual(result['status'],'OK')
        f=result['features']
        for name,n in [('ret1',1),('ret15',15),('ret60',60)]:
            self.assertAlmostEqual(f[name],100*(rows[-1]['close']/rows[-1-n]['close']-1))
            self.assertAlmostEqual(f['flow'+str(n)],.2)
        self.assertAlmostEqual(f['rvol'],1.)
        self.assertAlmostEqual(f['priceEfficiency'],1.)
        self.assertEqual(result['version'],'r08-multi-1m-v1')
        self.assertEqual(legacy.VERSION,'r08-multi-v1')
        for direction in ('UP','DOWN'):
            self.assertEqual(result['directions'][direction]['cutoff'],rows[-1]['closeTime'])
            self.assertTrue(all(tag.startswith('R08_1M_') for tag in result['directions'][direction]['tags']))
    def test_future_candle_does_not_change_result(self):
        rows=fixture(n=63)
        cut=rows[-2]['closeTime']
        self.assertEqual(run(rows,cutoff=cut),run(rows[:-1],cutoff=cut))
    def test_gap_and_missing_final(self):
        rows=fixture()
        self.assertEqual(run(rows[:25]+rows[26:])['status'],'WAIT')
        self.assertEqual(run(rows[:-1],cutoff=rows[-1]['closeTime'])['reason'],'MISSING_FINAL')
    def test_receipt_gate(self):
        rows=fixture()
        receipts={r['closeTime']:r['closeTime']+100 for r in rows}
        receipts[rows[-5]['closeTime']]=rows[-1]['closeTime']+3000
        self.assertEqual(run(rows,receipts=receipts)['status'],'WAIT')
    def test_stale_and_invalid(self):
        rows=fixture()
        cut=rows[-1]['closeTime']
        self.assertEqual(run(rows,decision=cut+16000)['status'],'WAIT')
        self.assertEqual(run(rows,cutoff=cut-1)['status'],'WAIT')
        self.assertEqual(run(rows[:-1]+[dict(rows[-1],close=float('nan'))])['status'],'WAIT')
    def test_vwap_not_invented(self):
        self.assertIsNotNone(run(fixture())['features']['utcVwap'])
        self.assertIsNone(run(fixture(start=3600000))['features']['utcVwap'])
