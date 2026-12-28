from contextlib import closing
import csv, hashlib, io, json, sqlite3, tempfile, unittest
from pathlib import Path
from research.office_r8 import supplement_candles

class R8Supplement(unittest.TestCase):
    def test_native_cutoff_readonly_and_empty(self):
        step=15*60000; now=100*step
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"signals.sqlite3"
            with closing(sqlite3.connect(p)) as db, db:
                db.execute("CREATE TABLE market_observations(kind TEXT,symbol TEXT,source_ts INT,received_at INT,payload TEXT,PRIMARY KEY(kind,symbol,source_ts))")
                def add(symbol,t,r):
                    db.execute("INSERT INTO market_observations VALUES(?,?,?,?,?)",
                        ("kline_15m",symbol,t,r,json.dumps([t-step+1,100,103,99,101,50,t,5000,20,30,3000])))
                add("ABCUSDT",now-step-1,now-step+2)
                add("ABCUSDT",now-1,now+1)
                add("ABCUSDT",now+step-1,now+step+1)
                add("OTHER",now-step-1,now-step+2)
            digest=hashlib.sha256(p.read_bytes()).hexdigest()
            text,meta=supplement_candles(p,{"ABCUSDT"},15,now-86400000,now)
            self.assertEqual(meta["rows"],1)
            rows=list(csv.DictReader(io.StringIO(text)))
            self.assertEqual(rows[0]["symbol"],"ABCUSDT")
            self.assertEqual(int(rows[0]["receivedMs"]),now-step+2)
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),digest)
            text,meta=supplement_candles(p.with_name("absent.sqlite"),{"ABCUSDT"},15,0,now)
            self.assertEqual(meta["status"],"unavailable")
            self.assertEqual(list(csv.DictReader(io.StringIO(text))),[])
            self.assertFalse(p.with_name("absent.sqlite").exists())

    def test_missing_member_end_to_end(self):
        import zipfile
        from research.office_r8 import run
        from r8_shadow import schema
        minute=60000;now=1000*minute
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);prod=root/"signals.sqlite3";cap=root/"research_r8.sqlite"
            with closing(sqlite3.connect(cap)) as db, db:schema(db)
            with closing(sqlite3.connect(prod)) as db, db:
                db.execute("CREATE TABLE market_observations(kind TEXT,symbol TEXT,source_ts INT,received_at INT,payload TEXT,PRIMARY KEY(kind,symbol,source_ts))")
                t=990*minute-1
                db.execute("INSERT INTO market_observations VALUES(?,?,?,?,?)",("kline_15m","ABCUSDT",t,t+20,json.dumps([t-15*minute+1,100,103,99,101,50,t,5000,20,30,3000])))
            detail=root/"detail.zip";header="symbol,closeMs,receivedMs,openMs,open,high,low,close,volume,quoteVolume,takerBuyQuote\n"
            t=now-minute-1
            with zipfile.ZipFile(detail,"w") as z:
                z.writestr("detail/manifest.json",json.dumps({"snapshotMs":now,"sections":{"candles_1m":{"fromExclusiveMs":now-86400000}}}))
                z.writestr("detail/candles_1m.csv",header+f"ABCUSDT,{t},{t+100},{t-minute+1},100,101,99,100,1,100,50\n")
                z.writestr("detail/candles_5m.csv",header)
            before=[hashlib.sha256(p.read_bytes()).hexdigest() for p in (prod,cap)]
            out=root/"result";run(detail,cap,out)
            panel=json.loads((out/"r8-panel.json").read_text())
            self.assertEqual(panel["trialSupplement"]["candles_15m"]["rows"],1)
            self.assertTrue((out/"r8-exit.json").is_file())
            self.assertEqual(before,[hashlib.sha256(p.read_bytes()).hexdigest() for p in (prod,cap)])
