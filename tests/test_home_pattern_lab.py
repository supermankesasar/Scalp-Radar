from __future__ import annotations
import csv, io, json, tempfile, unittest, zipfile
from collections import defaultdict,Counter
from pathlib import Path
import numpy as np
from research.shadow_replay import Bar,Series,M
from research.home_pattern_lab import (Features,range_groups,barrier,partial,continuation,roe,breakeven,
                                      wilson,PricePanel,metrics,HORIZONS,TPS,REP)

def bars(n=280,wide=True):
    seq=[]
    for i in range(n):
        # two distinct edge visits per cycle; low slope, liquid.
        c=100+(2.5 if wide else .4)*np.sin(i*np.pi/8)
        seq.append(Bar((i+1)*M-1,(i+1)*M+100,c,c+.12,c-.12,c,50000.,25000.))
    return seq

class HomeTests(unittest.TestCase):
    def test_causal_box_and_future_mutation(self):
        b=bars();a=Features(Series(b,M));q,ra=a.window(60)
        altered=b[:150]+[x._replace(h=150,l=30,c=100) for x in b[150:]]
        z,rz=Features(Series(altered,M)).window(60)
        for k in q:np.testing.assert_allclose(q[k][:150],z[k][:150],equal_nan=True)
        np.testing.assert_array_equal(ra[:150],rz[:150])
        self.assertIn("SIDEWAYS_WIDE",set(ra))
    def test_wide_range_candidate(self):
        b=bars(140,True)
        b[100]=b[100]._replace(o=97.8,h=98.2,l=97.2,c=98.,q=60000,buy=35000)
        f=Features(Series(b,M));g=defaultdict(list);count=Counter()
        range_groups("X",f,150*M,g,count)
        self.assertTrue(any(rule.startswith("C6_") and any(row[1]==b[100].receipt and row[2]=="LONG" for row in rows)
                            for (_,_,rule),rows in g.items()))
    def test_narrow_no_c6(self):
        f=Features(Series(bars(wide=False),M));g=defaultdict(list);c=Counter()
        range_groups("X",f,300*M,g,c)
        self.assertFalse(any(g.values()))
        self.assertIn("SIDEWAYS_NARROW",set(f.window(60)[1]))
    def test_delayed_receipt_disallows_history(self):
        b=bars();b[29]=b[29]._replace(receipt=b[80].receipt)
        f=Features(Series(b,M));v,r=f.window(30)
        self.assertEqual(r[40],"UNKNOWN")
    def test_leverage_and_cost_scenario(self):
        self.assertAlmostEqual(float(roe(2.2,.20)),20)
        self.assertAlmostEqual(float(roe(2.04,.04)),20)
        self.assertAlmostEqual(breakeven(2.2,1.,.2),1.2/3.2)
        self.assertIsNone(wilson(5,10)[0])
        s=metrics(np.array([2.,-1.]),np.array([2,3]),np.array([2.,.2]),np.array([-.3,-9.]),np.array([0,60000]),1.,2.)
        self.assertEqual(s["liquidation_risk_flag_rate"],.5)
    def test_sl_first_and_gap(self):
        p=(np.array([[0.,-3.]]),np.array([[3.,0.]]),np.array([[-2.,-4.]]),np.array([[1.,-3.]]))
        x,s=barrier(p,2.2,1.,2)
        self.assertEqual(s[0],4);self.assertAlmostEqual(x[0],-1.)
    def test_partial_weight_fee_and_receipt_gate(self):
        op=np.array([[0.,2.4,2.0,3.]])
        hi=np.array([[2.6,2.8,3.2,5.1]])
        lo=np.array([[0.,1.9,1.8,2.9]])
        cl=np.array([[2.4,2.5,2.9,5.]])
        # TP1 recognized after second bar opened; no BE/trail yet. Later target fills.
        rec=np.array([[2*M,2*M+1,3*M,4*M]])
        x,s=partial((op,hi,lo,cl),rec,np.array([0]),2.2,5.,1.5,4,.5)
        self.assertEqual(s[0],2);self.assertAlmostEqual(x[0],3.6)
        self.assertAlmostEqual(float(roe(x[0],.2)),34.)
        # Same candle as TP1 hits SL: entire original stopped, not partially taken.
        lo[0,0]=-2
        x,s=partial((op,hi,lo,cl),rec,np.array([0]),2.2,5.,1.5,4,.5)
        self.assertEqual(s[0],4);self.assertAlmostEqual(x[0],-1.5)
    def test_continuation_after_receipt_and_future_features(self):
        op=np.zeros((1,5));hi=np.array([[0.,2.3,4.,3.1,5.1]])
        lo=np.array([[0.,.5,.5,.5,-.1]]);cl=hi.copy()
        raw=np.ones((1,5,2));raw[:,:,0]=10;raw[:,:,1]=6
        rec=np.array([[M,3*M,3*M,4*M,5*M]])
        a=np.array([0])
        d=continuation((op,hi,lo,cl),raw,rec,a,5,2.2,3.)
        self.assertEqual(d["t1"][0],1);self.assertEqual(d["t2"][0],3)
        self.assertTrue(d["win"][0]);self.assertAlmostEqual(d["flow"][0],.2)
        raw[:,3:,:]=999
        e=continuation((op,hi,lo,cl),raw,rec,a,5,2.2,3.)
        self.assertEqual(d["flow"][0],e["flow"][0])
    def test_bundle_causality_and_missing_bar(self):
        b=bars(40);p=PricePanel({"X":Series(b, M)},33*M)
        a,raw,rec,valid,base,anchors=p.bundle([("X",30*M+100,"LONG",None)],0,5)
        self.assertEqual(int(anchors[0]),31*M)
        self.assertTrue(valid[0,0]);self.assertFalse(valid[0,4])
    def test_profile(self):
        self.assertIn(2.2,TPS);self.assertEqual(HORIZONS,(5,15,30,60,120))
        self.assertEqual(len(REP),3)
    def test_end_to_end_fixture(self):
        from research.home_pattern_lab import evaluate
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);src=root/"fixture.zip";dest=root/"results";dest.mkdir()
            buf=io.StringIO();w=csv.writer(buf)
            w.writerow(("symbol","closeMs","receivedMs","open","high","low","close","quoteVolume","takerBuyQuote"))
            tech=io.StringIO();tw=csv.writer(tech)
            tw.writerow(("symbol","closeMs","recordedMs","researchCandidates","atr5mPct","turnover24h","ema15mDistancePct"))
            for j in range(32):
                symbol=f"X{j}USDT"
                for k,v in enumerate(bars(155,False)):
                    if k==93:v=v._replace(o=100.,h=100.3,l=98.5,c=100.2,q=100000.,buy=65000.)
                    w.writerow((symbol,v.close,v.receipt,v.o,v.h,v.l,v.c,v.q,v.buy))
                for minute in (35,90):
                    tw.writerow((symbol,minute*M-1,minute*M+100,json.dumps([{"version":"fixture","id":"R08_MULTI_CORE","direction":"LONG"}]),.5,1e7,0))
            with zipfile.ZipFile(src,"w") as z:
                z.writestr("detail/manifest.json",json.dumps({"snapshotMs":155*M+500,"sections":{}}))
                z.writestr("detail/candles_1m.csv",buf.getvalue());z.writestr("detail/technical.csv",tech.getvalue())
            r=evaluate(src,dest,delays=(0,))
            self.assertGreater(r["results"],0);self.assertEqual(r["profile"],"HOME");self.assertGreater(r["c7_events"],0)
            self.assertIn("C7_", (dest/"fixture-home-scorecard.csv").read_text())
            self.assertTrue((dest/"fixture-home-c7-incremental.csv").is_file())
            self.assertTrue((dest/"fixture-home-scorecard.csv").is_file())
            self.assertTrue((dest/"fixture-home-continuation.csv").is_file())
    def test_new_database_guard(self):
        from research.home_runner import choose_database
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);self.assertEqual(choose_database(p,True),p/"signals.sqlite3")
            self.assertFalse((p/"signals.sqlite3").exists())
            with self.assertRaises(RuntimeError):choose_database(p,False)
            (p/"signals.sqlite3").touch()
            with self.assertRaises(RuntimeError):choose_database(p,True)
    def test_full_partial_and_full_runner_same_sample(self):
        op=np.array([[0.,2.4,2.8,4.4]]);hi=np.array([[2.3,3.,4.8,5.1]])
        lo=np.array([[.1,2.1,2.7,4.2]]);cl=np.array([[2.2,2.8,4.4,5.]])
        p=(op,hi,lo,cl);rec=np.array([[M,2*M,3*M,4*M]]);a=np.array([0])
        fixed,_=barrier(p,2.2,1.5,4)
        part,_=partial(p,rec,a,2.2,5.,1.5,4,.5)
        full,_=partial(p,rec,a,2.2,5.,1.5,4,0.)
        np.testing.assert_allclose([fixed[0],part[0],full[0]],[2.2,3.6,5.])
        np.testing.assert_allclose(roe(np.array([fixed[0],part[0],full[0]]),.2),[20,34,48])
        # Reversal after milestone: remaining original position, BE only once.
        op[0,1]=.3;hi[0,1]=.5;lo[0,1]=.1;cl[0,1]=.2
        part,_=partial(p,rec,a,2.2,5.,1.5,4,.5,trail=10.)
        full,_=partial(p,rec,a,2.2,5.,1.5,4,0.,trail=10.)
        np.testing.assert_allclose([part[0],full[0]],[1.2,.2],atol=1e-6)
    def test_c7_pivot_confirmation_and_future_mutation(self):
        from research.home_candle_structure import confirmed_pivots,patterns
        b=[Bar((i+1)*M-1,(i+1)*M+100,100,100.6,99.4,100,50000,25000) for i in range(70)]
        b[30]=b[30]._replace(l=95.)
        b[38]=b[38]._replace(h=105.)
        b[45]=b[45]._replace(l=95.1)
        piv=confirmed_pivots(Series(b,M),3)
        self.assertIn((48,45,"LOW"),piv)
        self.assertFalse(any(p==45 and j<48 for j,p,k in piv))
        first=patterns("X",Series(b,M),100*M,"1m")
        event=[e for e in first if e["rule"]=="C7_EARLY_PIVOT2_K3_1m" and e["pivot2_close"]==b[45].close]
        self.assertEqual(len(event),1);self.assertEqual(event[0]["decision"],b[48].receipt)
        altered=b[:49]+[x._replace(h=150,l=40) for x in b[49:]]
        second=patterns("X",Series(altered,M),100*M,"1m")
        limit=b[48].receipt
        self.assertEqual([e for e in first if e["decision"]<=limit],[e for e in second if e["decision"]<=limit])
    def test_c7_aggregation_receipts(self):
        from research.home_candle_structure import aggregate
        b=bars(10);b[2]=b[2]._replace(receipt=6*M)
        f=aggregate(Series(b,M),5)
        self.assertEqual(f.b[0].receipt,6*M)
        self.assertEqual(f.b[0].close,5*M-1)
        self.assertEqual(len(aggregate(Series(b[:2]+b[3:],M),5).b),1)
    def test_site_marker_prevents_office_overwrite(self):
        from research.home_runner import ensure_site
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);t=p/"trial";d=p/"database";t.mkdir();d.mkdir()
            (d/"signals.sqlite3").touch()
            with self.assertRaises(RuntimeError):ensure_site(t,d,True)
            (d/"signals.sqlite3").unlink()
            (t/"site.json").write_text(json.dumps({"site":"OFFICE","database":str((d/"signals.sqlite3").resolve())}))
            with self.assertRaises(RuntimeError):ensure_site(t,d,True)
            (t/"site.json").unlink()
            self.assertEqual(ensure_site(t,d,True)["site"],"HOME")
            self.assertEqual(ensure_site(t,d,False)["site"],"HOME")
if __name__=="__main__":unittest.main()
