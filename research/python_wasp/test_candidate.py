import tempfile
import unittest
from pathlib import Path
import json
from .data import fixture, normalize
from .run import snapshot, write_preview

class CandidateTest(unittest.TestCase):
    def test_closed_gap_duplicate_and_stale(self):
        rows, t = fixture()
        future=[t,100,101,99,100,1]
        self.assertEqual(len(normalize(rows+[future],"5m",t)),len(rows))
        for bad in (rows[:100]+rows[101:],rows[:100]+[rows[99]]+rows[100:],rows[:-1]):
            with self.assertRaises(ValueError):
                normalize(bad,"5m",t)
    def test_legacy_parity_and_flat_rsi_difference(self):
        rows, t = fixture()
        meta={"exchange":"SYNTHETIC","symbol":"FIXTURE","source":"SYNTHETIC_FIXTURE"}
        result=snapshot(rows,"5m",t,meta)
        for k in ("ema21","ema200","rsi14","atr14"):
            self.assertAlmostEqual(result["indicators"]["delta"][k],0,places=8)
        self.assertFalse(result["signalAvailable"])
        flat=[[r[0],100,100,100,100,1] for r in rows]
        out=snapshot(flat,"5m",t,meta)["indicators"]
        self.assertEqual(out["legacy"]["rsi14"],50)
        self.assertEqual(out["talib"]["rsi14"],0)
        self.assertEqual(out["delta"]["rsi14"],-50)
    def test_refuse_unrelated_file(self):
        rows,t=fixture()
        result=snapshot(rows,"5m",t,{"source":"SYNTHETIC_FIXTURE"})
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"python-wasp-preview.json"
            path.write_text('{"unrelated":true}')
            with self.assertRaises(ValueError):write_preview(path,result)
            self.assertEqual(json.loads(path.read_text()),{"unrelated":True})
            path.unlink()
            write_preview(path,result)
            write_preview(path,result)
            self.assertEqual(json.loads(path.read_text())["schema"],result["schema"])

if __name__=="__main__":unittest.main()
