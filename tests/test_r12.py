import unittest, tempfile, threading, json
from pathlib import Path
from filters import r12
from stream_engine import StreamEngine
from radar_r12 import RadarR12, STEP
from spot_flow import SpotFlow
CUT=1_800_000_059_999
def bars(cut=CUT,n=61,step=60000,scale=1):
    out=[]
    for i in range(n):
        t=cut-(n-i-1)*step
        p=100*scale*(1+i*.0008+(.001 if i%3==0 else 0))
        q=10000+i*100
        out.append([t-step+1,p,p*1.003,p*.997,p*1.001,100,t,q,100+i,50,q*(.4+.02*(i%7)),0])
    return out
class R12Tests(unittest.TestCase):
    def test_all_numbered_fields_and_no_future(self):
        m=bars();f=r12.features(m,CUT,bars((CUT+1)//300000*300000-1,31,300000),bars((CUT+1)//3600000*3600000-1,31,3600000),bars(scale=2))
        self.assertTrue(f)
        self.assertEqual(len(r12.FORMULAS),25)
        self.assertTrue(all(k in f for k in r12.FORMULAS.values()))
        self.assertTrue(0<=f['ker']<=1)
        self.assertIsNone(f['weightedObi']);self.assertIsNone(f['spotPerpCvdZ']);self.assertIsNone(f['liqShortRatio'])
        self.assertEqual(f,r12.features(m+bars(CUT+STEP,1),CUT,bars((CUT+1)//300000*300000-1,31,300000),bars((CUT+1)//3600000*3600000-1,31,3600000),bars(scale=2)))
        self.assertIsNone(r12.features(m[:10]+m[11:],CUT))
        json.dumps(f,allow_nan=False)
    def test_missing_book_never_ready_and_real_quote_gate(self):
        f=r12.features(bars(),CUT)
        f.update(breakUp=True,tfiZ=3.,tfi=.4,longChaseAtr=None,spreadPct=None)
        self.assertIn(('R12_1_IGNITION','WAIT','UP'),r12.candidates(f))
        f.update(longChaseAtr=.2,spreadPct=.05)
        self.assertIn(('R12_1_IGNITION','READY','UP'),r12.candidates(f))
        f['longChaseAtr']=.41
        self.assertIn(('R12_1_IGNITION','WAIT','UP'),r12.candidates(f))
    def test_spot_exact_and_late_receipt(self):
        e=StreamEngine();e.set_symbols({'BTCUSDT'});s=SpotFlow(e);s.mapped={'BTCUSDT'}
        for i,bar in enumerate(bars(n=21)):
            t=int(bar[6]);s.ingest({'k':{'x':True,'i':'1m','s':'BTCUSDT','T':t,'q':10000,'Q':4000+i*100}},t+100)
        self.assertIsNotNone(s.divergence('BTCUSDT',CUT,CUT+1000,bars(n=21)))
        self.assertIsNone(s.divergence('BTCUSDT',CUT,CUT+50,bars(n=21)))
        self.assertIsNone(s.divergence('1000PEPEUSDT',CUT,CUT+1000,bars(n=21)))
    def test_outcome_next_minute_and_gap(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'db.sqlite';e=StreamEngine();e.set_symbols({'BTCUSDT'})
            radar=RadarR12(path,threading.RLock(),e)
            entry=CUT+STEP+1
            now=entry+5*STEP
            raw=bars(now-1,5)
            e.seed('BTCUSDT','1m',raw,now)
            with radar.db() as db:
                db.execute("INSERT INTO r12_entries(symbol,cutoff,decision,rule,direction,entry_at,quote,atr) VALUES(?,?,?,?,?,?,?,?)",('BTCUSDT',CUT,CUT+2000,'TEST','UP',entry,100,1))
            radar.settle(now-1)
            with radar.db(read=True) as db:
                row=db.execute("SELECT * FROM r12_outcomes").fetchone()
                self.assertEqual(row['horizon'],5);self.assertEqual(row['state'],'OBSERVED')
                self.assertAlmostEqual(row['gross'],100*(raw[-1][4]/raw[0][1]-1))
    def test_liquidation_scenarios_not_actual_clusters(self):
        self.assertIsNone(r12.liquidation_scenario(100,0))
        self.assertEqual(len(r12.liquidation_scenario(100,1)),4)
if __name__=='__main__':unittest.main()
