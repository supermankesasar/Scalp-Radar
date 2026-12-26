import unittest, tempfile,zipfile,json,csv
from pathlib import Path
import numpy as np
from research.office_batch import origin_label,pipeline_audit
from research.matched_trial_audit import by,block_test,BLOCK,M,PeerPanel
from research.shadow_replay import Bar,Series
class Audit(unittest.TestCase):
    def test_provenance(self):
        self.assertEqual(origin_label("websocket_held"),"LIVE_WS")
        self.assertEqual(origin_label("archive"),"RECOVERY_BACKFILL")
        self.assertIsNone(origin_label("rest"))
        self.assertEqual(origin_label("rest","REST_POLL"),"REST_POLL")
    def test_pipeline_proxy(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.zip"
            with zipfile.ZipFile(p,"w") as z:
                z.writestr("detail/candles_5m.csv","symbol,closeMs,receivedMs\nX,299999,305000\nY,299999,350000\n")
                z.writestr("detail/technical.csv","symbol,closeMs,recordedMs,candleSource\nX,299999,323000,websocket\nY,299999,323000,rest\n")
            with zipfile.ZipFile(p) as z:r=pipeline_audit(z,Path(d),"test")
            self.assertEqual(r["counts"]["receipt_join_valid"],1)
            self.assertEqual(r["counts"]["origin:UNKNOWN"],1)
            with (Path(d)/"test-pipeline-lag.csv").open() as f:a,b=list(csv.DictReader(f))
            self.assertEqual(a["ingest_lag_ms"],"5001");self.assertEqual(a["compute_lag_ms"],"18000")
            self.assertEqual(b["data_origin"],"");self.assertEqual(b["compute_lag_ms"],"")
    def test_by_family_denominator(self):
        q=by([("a",.001),("b",.002)],10)
        self.assertGreater(q["a"],.01);self.assertEqual(q["a"],q["b"])
    def test_block_test(self):
        a=np.concatenate([i*BLOCK+np.arange(10)*M for i in range(4)])
        n,mean,p=block_test(np.ones(40),a,5)
        self.assertEqual(n,4);self.assertAlmostEqual(mean,1);self.assertAlmostEqual(p,1/16)
        self.assertEqual(block_test(np.ones(10),a[:10],5)[2],1)
    def test_match_receipt_and_exclude_target(self):
        def series(late=False):
            return Series([Bar((i+1)*M-1,(i+1)*M+(2*M if late and i==31 else 0),100,101,99,100,10,5) for i in range(35)],M)
        p=PeerPanel({s:series(s=="LATE") for s in ("X","A","B","C","LATE")})
        self.assertEqual(p.match("X",32*M),("A","B","C"))
if __name__=="__main__":unittest.main()
