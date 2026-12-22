import csv, hashlib, io, json, tempfile, unittest, zipfile
from datetime import date
from pathlib import Path
import numpy as np
from research import historical_replay as h
from research.home_candle_structure import patterns
from research.shadow_replay import Series,Bar,M

def zipday(root,s,d,prices):
    path=root/"klines"/s/f"{s}-1m-{d}.zip";path.parent.mkdir(parents=True,exist_ok=True)
    b=io.StringIO();w=csv.writer(b)
    w.writerow(["open_time","open","high","low","close","volume","close_time","quote_volume","count","taker_buy_volume","taker_buy_quote","ignore"])
    for i,(o,hi,lo,c,q,buy) in enumerate(prices):
        t=(h.day_min(d)+i)*M
        w.writerow([t,o,hi,lo,c,q/o,t+M-1,q,100,buy/o,buy,0])
    with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as z:z.writestr("a.csv",b.getvalue())
    path.with_suffix(".json").write_text(json.dumps({"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}))
    return path

def candles(n=240):
    rng=np.random.default_rng(3)
    o=100*np.exp(np.r_[0.,np.cumsum(rng.normal(0,.001,n-1))])
    c=o*(1+rng.normal(0,.002,n));hi=np.maximum(o,c)+.05;lo=np.minimum(o,c)-.05
    for i in (45,85,125,165,205):
        if i<n:lo[i]=min(lo[i-30:i])-.8;c[i]=o[i]*1.004;hi[i]=max(c[i],o[i])+.05
    return np.column_stack([o,hi,lo,c,np.full(n,10000.),np.full(n,7500.)])

class Historical(unittest.TestCase):
    def test_archive_sha_gap_and_timestamp(self):
        with tempfile.TemporaryDirectory() as d:
            p=zipday(Path(d),"X",date(2026,12,8),candles(100))
            x=h.read_day(p,date(2026,12,8))
            self.assertEqual(np.isfinite(x[:,0]).sum(),100)
            with self.assertRaises(ValueError):h.read_day(p,date(2026,12,9))
            p.with_suffix(".json").write_text('{"sha256":"bad"}')
            with self.assertRaises(ValueError):h.read_day(p,date(2026,12,8))
    def test_peer_causal_features(self):
        x=candles();y=x.copy();y[100:,4:]*=7
        self.assertTrue(np.allclose(h.rolling_features(x)[:100],h.rolling_features(y)[:100],equal_nan=True))
        f=np.stack([h.rolling_features(x)]*5,axis=1)
        self.assertEqual(h.nearest(f,0,50),(1,2,3))
        self.assertEqual(h.nearest(f,0,10),())
        f[50,1]=np.nan
        self.assertEqual(h.nearest(f,0,50),(2,3,4))
    def test_c7_future_invariance(self):
        x=candles();y=x.copy();y[151:,0:4]*=1.25
        def series(a):return Series([Bar((i+1)*M-1,(i+1)*M,*r) for i,r in enumerate(a)],M)
        a=[e for e in patterns("X",series(x),len(x)*M,"1m") if e["decision"]<=151*M]
        b=[e for e in patterns("X",series(y),len(x)*M,"1m") if e["decision"]<=151*M]
        self.assertTrue(a);self.assertEqual(a,b)
    def test_nonoverlap_and_paths(self):
        a=np.array([0,3,5,9,10,14])
        self.assertEqual(h.selected(a,np.array([0,1,1,1,1,1],bool),0,15,5).tolist(),[1,3])
        x=candles(100)[None];x[:,55]=np.nan
        p,v=h.paths(x,0,np.array([50,56,99]),6)
        self.assertEqual(v.tolist(),[False,True,False])
    def test_same_bar_and_runner(self):
        p=np.array([[[0,3.,-2.,1.0]]])
        v,st,act=h.result(p,1,np.array([1]),1,2.2,None)
        self.assertEqual((v[0],st[0]),(-1.5,4))
        p=np.array([[[0.,2.5,-.1,2.4],[2.4,4.,2.0,3.5],[3.5,4.,3.,3.7]]])
        a=np.array([1]);full,st,act=h.result(p,1,a,3,None,0.)
        half,_,_=h.result(p,1,a,3,None,.5)
        self.assertTrue(act[0]);self.assertAlmostEqual(half[0],.5*2.2+.5*full[0])
    def test_integration_miniature(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"trial"/"backfill";root.mkdir(parents=True)
            syms=["AAA","BBB","CCC","DDD"]
            (root/"active-usdt.json").write_text(json.dumps({"symbols":syms}))
            (root/"status-14.json").write_text(json.dumps({"start":"2026-12-08","end":"2026-12-21","symbols":4}))
            for s in syms:
                for day in (8,13,18):zipday(root,s,date(2026,12,day),candles())
            out=h.run(root,workers=2)
            summary=json.loads((out/"summary.json").read_text())
            self.assertEqual(summary["dataset"]["candles"],4*3*240)
            self.assertGreater(summary["evaluated_rows"],0)
            with (out/"scorecard.csv").open() as f:rows=list(csv.DictReader(f))
            self.assertTrue(any(r["formula"]=="C2_SWEEP_RECLAIM" for r in rows))
            self.assertTrue(any(r["formula"].startswith("C7_") for r in rows))
            self.assertTrue(any(int(r["matched_n"])>0 for r in rows))
            self.assertEqual({r["orientation"] for r in rows},{"ORIGINAL","INVERSE"})
            self.assertFalse((out/"bars.npy").exists())
            self.assertFalse((Path(d)/"database").exists())

if __name__=="__main__":unittest.main()
