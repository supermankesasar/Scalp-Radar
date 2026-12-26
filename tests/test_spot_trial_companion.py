from contextlib import closing
import json,sqlite3,tempfile,unittest,zlib,hashlib
from pathlib import Path
from research.office_batch import decode_r12_payload,spot_projection,spot_numeric,export_spot_companion,local_spot_db
class SpotTrialCompanion(unittest.TestCase):
    def test_codecs_and_nested_causality(self):
        sample={"features":{"spotCvdZ":0.0,"spotMoneyFlow":None,"ret5":1.2},"postDecisionDiagnostics":{"spotCvdZ":99}}
        obj,codec=decode_r12_payload(zlib.compress(json.dumps(sample).encode()))
        self.assertEqual(codec,"zlib_json")
        v,c,paths=spot_projection(obj,True)
        self.assertEqual(v["spotCvdZ"],0.0);self.assertTrue(spot_numeric(v["spotCvdZ"]))
        self.assertEqual(c["ret5"],1.2)
        self.assertIn(("$.postDecisionDiagnostics.spotCvdZ",True),paths)
        self.assertEqual(decode_r12_payload(json.dumps(json.dumps(sample)))[1],"json_text_double")
        self.assertEqual(decode_r12_payload(b"not json")[1],"decode_error")
        self.assertFalse(spot_numeric({"x":None,"y":True}))
    def test_readonly_bounded_snapshot_and_missing(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"ScalpRadar";dest=root/"trial/results/batch";dest.mkdir(parents=True)
            (root/"main").mkdir();(root/"main/app.py").touch();(root/"database").mkdir()
            dbpath=root/"database/signals.sqlite3"
            with closing(sqlite3.connect(dbpath)) as db, db:
                db.execute("CREATE TABLE r12_feature_samples(exchange,symbol,cutoff,version,decision,reason,payload)")
                rows=[("BINANCE","X",100,"r12",110,"OK",zlib.compress(b'{"features":{"spotCvdZ":1.2,"spotMoneyFlow":{"1":{"buyQuote":12}}}}')),
                      ("BINANCE","Y",120,"r12",125,"OK",zlib.compress(b'{"features":{"spotCvdZ":null}}')),
                      ("BINANCE","Z",130,"r12",None,"NO_TIMELY_WS_CLOSE",None),
                      ("BINANCE","FUTURE",140,"r12",999,"OK",zlib.compress(b'{"features":{"spotCvdZ":99}}'))]
                db.executemany("INSERT INTO r12_feature_samples VALUES(?,?,?,?,?,?,?)",rows)
            self.assertEqual(local_spot_db(dest),dbpath.resolve())
            before=hashlib.sha256(dbpath.read_bytes()).hexdigest()
            r=export_spot_companion(dbpath,dest,"x",{"snapshotMs":200,"sections":{"candles_1m":{"fromExclusiveMs":50}}},"hash")
            self.assertEqual(r["tables"]["r12_events"]["status"],"table_missing")
            t=r["tables"]["r12_feature_samples"];self.assertEqual(t["status"],"complete")
            self.assertEqual(t["counts"]["exported"],3)
            self.assertEqual(t["counts"]["nonnull_numeric"],1)
            self.assertEqual(t["counts"]["outside_detail_window"],1)
            self.assertEqual(before,hashlib.sha256(dbpath.read_bytes()).hexdigest())
            rows=[json.loads(x) for x in (dest/"x-r12_feature_samples-spot.jsonl").read_text().splitlines()]
            self.assertNotIn("FUTURE",[x["symbol"] for x in rows])
            r=export_spot_companion(dbpath,dest,"cap",{"snapshotMs":200,"sections":{}},"hash",byte_limit=1)
            self.assertEqual(r["tables"]["r12_feature_samples"]["status"],"byte_cap")
            self.assertIsNone(local_spot_db(Path(d)))
    def test_oversized_zlib(self):
        _,codec=decode_r12_payload(zlib.compress(b"x"*1_048_577))
        self.assertEqual(codec,"decode_error")
if __name__=="__main__":unittest.main()
