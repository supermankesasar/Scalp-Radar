from contextlib import closing
import json, sqlite3, tempfile, unittest, zipfile
from pathlib import Path
from hashlib import sha256
import numpy as np
from research.lab_grid import (mtf_aggregate,mtf_indicators,mtf_context,mtf_zone,
                              mtf_thresholds,mtf_native,mtf_micro,mtf_office)
from research.shadow_replay import Bar,Series,M
from research.office_batch import mtf_metrics,write_mtf_scorecard,precompute,broad_market

def bars(n,step=M,offset=0):
    rows=[]
    for i in range(n):
        o=100+4*np.sin(i/8);c=100+4*np.sin((i+1)/8);t=(i+1)*step-1+offset
        rows.append(Bar(t,t+1100,o,max(o,c)+.15,min(o,c)-.15,c,100000.,65000.))
    return rows

class TestOfficeMTF(unittest.TestCase):
    def test_indicator_prefix_future_gap_and_receipts(self):
        v=bars(150);a=mtf_indicators(Series(v,M))
        other=mtf_indicators(Series(v[:80]+[b._replace(c=b.c*.5) for b in v[80:]],M))
        np.testing.assert_array_equal(a.rsi[:80],other.rsi[:80])
        np.testing.assert_array_equal(a.hist[:80],other.hist[:80])
        late=v[:38]+[v[38]._replace(receipt=v[42].receipt+1)]+v[39:]
        x=mtf_indicators(Series(late,M))
        self.assertFalse(x.live[42]);self.assertEqual(mtf_context(x,v[42].receipt,1),37 if v[42].receipt-v[37].close<=3*M else None)
        gap=mtf_indicators(Series(v[:70]+v[71:],M))
        self.assertFalse(gap.warm[70]);self.assertTrue(gap.warm[104])
    def test_aggregate_complete_and_receipt(self):
        v=bars(60);a=mtf_aggregate(Series(v, M),15)
        self.assertEqual(len(a.b),4)
        self.assertEqual(a.b[0].receipt,v[14].receipt)
        self.assertEqual(a.b[0].buy,15*65000)
        self.assertEqual(len(mtf_aggregate(Series(v[:9]+v[10:],M),15).b),3)
    def test_threshold_and_zones(self):
        self.assertEqual(mtf_zone(20,1),"5_20");self.assertEqual(mtf_zone(25,1),"20_30")
        self.assertEqual(mtf_zone(80,-1),"70_80");self.assertEqual(mtf_zone(82,-1),"82_99")
        self.assertEqual(mtf_thresholds(1e7,False)["RAW_DYNAMIC"],(5000,20000))
        self.assertEqual(mtf_thresholds(1e9,True)["BOUNDED"],(100000,500000))
    def test_readonly_supplement_and_shared_cache(self):
        v=bars(360);a=Series(v,M);cut=361*M
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"db.sqlite"
            with closing(sqlite3.connect(p)) as db, db:
                db.executescript("""CREATE TABLE market_observations(kind TEXT,symbol TEXT,source_ts INT,received_at INT,payload TEXT,PRIMARY KEY(kind,symbol,source_ts));
                CREATE TABLE research_snapshots(symbol TEXT,candle_time INT,recorded_at INT,payload TEXT,PRIMARY KEY(symbol,candle_time));
                CREATE TABLE ws_minute_snapshots(symbol TEXT,candle_time INT,observed_at INT,payload TEXT,PRIMARY KEY(symbol,candle_time));""")
                for m,tag in ((5,"5m"),(15,"15m"),(60,"1h")):
                    for b in bars(100,m*M,offset=-60*m*M):
                        q=[b.close-m*M+1,b.o,b.h,b.l,b.c,100,b.close,b.q,3,65,b.buy]
                        db.execute("INSERT INTO market_observations VALUES(?,?,?,?,?)",("kline_"+tag,"TESTUSDT",b.close,b.receipt,json.dumps(q)))
                for b in v:
                    db.execute("INSERT INTO research_snapshots VALUES(?,?,?,?)",("TESTUSDT",b.close,b.receipt,json.dumps({"turnover24h":1e7})))
                    db.execute("INSERT INTO ws_minute_snapshots VALUES(?,?,?,?)",("TESTUSDT",b.close,b.receipt,json.dumps({"micro":{"tradeQuote":b.q,"cvdQuote":-30000,"bigBuy":2000,"bigSell":24000}})))
            before=sha256(p.read_bytes()).hexdigest()
            archive=Path(tmp)/"test.zip"
            with zipfile.ZipFile(archive,"w") as z:
                z.writestr("detail/technical.csv","symbol,contractType,underlyingType\nTESTUSDT,PERPETUAL,COIN\n")
            with zipfile.ZipFile(archive) as z:
                g,r=mtf_office(z,{"TESTUSDT":a},p,-1,cut)
            self.assertEqual(before,sha256(p.read_bytes()).hexdigest())
            self.assertTrue(r["coverage"]["native_db_60m"]>=35)
            self.assertGreater(r["coverage"]["micro_with_prior_turnover"],0)
            self.assertEqual(r["readErrors"],{})
            self.assertTrue(any("MACD" in k[2] for k in g))
            self.assertTrue(any("BIG_" in k[2] for k in g))
            self.assertTrue(all(t<cut for items in g.values() for _,t,_,_ in items))
            anchors=np.asarray(sorted({(t//M+1)*M for items in g.values() for _,t,_,_ in items}))
            arr,me,ma,state=precompute(a,anchors,cut,True)
            market,_=broad_market({"TESTUSDT":a},int(anchors[0]),int(anchors[-1]),cut)
            n=write_mtf_scorecard(Path(tmp)/"score.csv",g,arr,me,ma,state,{"TESTUSDT":anchors},{"TESTUSDT":0},{"TESTUSDT":0},market,int(anchors[0]))
            self.assertGreater(n,0)
            self.assertIn("INVERSE",(Path(tmp)/"score.csv").read_text())
    def test_net_units_and_nonoverlap(self):
        x=mtf_metrics(np.array([1.,2.,-1.]),np.array([0,0,0]),np.array([5,6,11])*M,5,np.zeros(3))
        self.assertEqual(x["n"],2)
        self.assertAlmostEqual(x["net_roe10_020"],-2.)
        self.assertEqual(x["market_n"],2)
        self.assertAlmostEqual(x["pf_020"],.8/1.2)
