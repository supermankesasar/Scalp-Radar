import unittest
from research.lab_grid import outcome,robust,config,side,M
from research.shadow_replay import Bar

class LabGrid(unittest.TestCase):
    def test_same_bar_stop_and_inverse(self):
        p=[Bar(M-1,M,100,105,95,103,100,50)]
        e={"kind":"FIXED","tp":3,"sl":1}
        self.assertEqual(outcome(p,"LONG",e,None),(-1,5,-5))
        self.assertEqual(outcome(p,"SHORT",e,None),(-1,5,-5))
        self.assertIsNone(outcome(p,"LONG",{"kind":"ATR","tp":2,"sl":1},None))
    def test_nonoverlap_and_contributor_exclusion(self):
        rows=[("A",M,(4,5,-1),"RANGE"),("A",2*M,(4,5,-1),"RANGE"),
              ("B",M,(3,4,-1),"RANGE"),("C",M,(2,3,-1),"RANGE"),
              ("D",M,(-1,2,-2),"RANGE")]
        report=robust(rows,5,[.20])
        self.assertEqual(report["raw"]["n"],5)
        self.assertEqual(report["nonoverlap"]["n"],4)
        self.assertEqual(report["exTop3"]["n"],1)
        self.assertAlmostEqual(report["exTop3"]["costs"]["0.2"]["expectancy"],-1.2)
        self.assertIsNone(report["raw"]["probabilityCalibrated"])
        self.assertEqual(report["validation"],"SAMPLE_ONLY")
    def test_config_default(self):
        self.assertIn(480,config()["horizons"])
        self.assertIsNone(side("WATCH"))

    def test_full_ledgers_and_causal_event_version(self):
        import csv,io,zipfile
        from research.lab_grid import signals
        buf=io.BytesIO()
        def write(z,name,header,rows):
            f=io.StringIO();w=csv.writer(f);w.writerow(header);w.writerows(rows)
            z.writestr("detail/"+name+".csv",f.getvalue())
        with zipfile.ZipFile(buf,"w") as z:
            write(z,"technical",["symbol","recordedMs","closeMs","researchCandidates","atr5mPct"],
                  [["A",61000,59999,'[{"id":"R08_MULTI_CORE","version":"v1","direction":"UP"}]',".5"]])
            write(z,"events",["symbol","started_at","baseline_time","filter_id","direction"],
                  [["A",62000,59999,"R08_MULTI_CORE","UP"],["A",60000,59999,"R08_MULTI_CORE","UP"]])
            write(z,"lab_r10",["symbol","decision","cutoff","source","direction","atrPct","tags"],
                  [["A",61000,59999,"1m","UP",".5",'[{"id":"R10_X","version":"v1"}]']])
            for n in ("lab_r11","lab_r111","lab_r112"):
                write(z,n,["symbol","decision","cutoff","rule","version","direction","atrPct"],
                      [["A",61000,59999,n,"v1","UP",".5"]])
        with zipfile.ZipFile(buf) as z:groups,rejected=signals(z)
        self.assertEqual(len(groups),6)
        self.assertEqual(rejected["events:missing_causal_version"],1)
        self.assertEqual(len(groups[("events","v1","R08_MULTI_CORE")]),1)

    def test_end_to_end_replay_pending_and_observed(self):
        import csv,io,json,zipfile
        from research.lab_grid import run
        buf=io.BytesIO()
        def write(z,name,header,rows):
            f=io.StringIO();w=csv.writer(f);w.writerow(header);w.writerows(rows)
            z.writestr("detail/"+name+".csv",f.getvalue())
        with zipfile.ZipFile(buf,"w") as z:
            z.writestr("detail/manifest.json",json.dumps({"snapshotMs":500000}))
            write(z,"candles_1m",["symbol","closeMs","receivedMs","open","high","low","close","quoteVolume","takerBuyQuote"],
                  [["A",i*M+M-1,(i+1)*M,100,103,99,102,100,50] for i in range(2,7)])
            write(z,"technical",["symbol","recordedMs","closeMs","researchCandidates","atr5mPct"],
                  [["A",61000,59999,'[{"id":"R08_MULTI_CORE","version":"v1","direction":"UP"}]',".5"]])
        c={"horizons":[5,15],"entryDelaysMinutes":[0],"orientations":["ORIGINAL","INVERSE"],
           "exits":[{"name":"HOLD","kind":"HOLD"}],"costs":[.2]}
        with zipfile.ZipFile(buf) as z:report=run(z,c)
        rows=report["groups"]
        original=next(r for r in rows if r["orientation"]=="ORIGINAL" and r["direction"]=="LONG" and r["horizon"]==5)
        inverse=next(r for r in rows if r["orientation"]=="INVERSE" and r["direction"]=="SHORT" and r["horizon"]==5)
        self.assertAlmostEqual(original["raw"]["costs"]["0.2"]["expectancy"],1.8)
        self.assertAlmostEqual(inverse["raw"]["costs"]["0.2"]["expectancy"],-2.2)
        self.assertEqual(next(r for r in rows if r["orientation"]=="ORIGINAL" and r["direction"]=="LONG" and r["horizon"]==15)["counts"]["pending"],1)
