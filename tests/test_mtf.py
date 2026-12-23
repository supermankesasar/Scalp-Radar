"""Invariants for the offline 21–22 December diagnostic, without any exchange connection."""
import unittest
import importlib.util
if importlib.util.find_spec('pandas') is None:
    raise unittest.SkipTest('Offline MTF research requires optional pandas')
import numpy as np
import pandas as pd
from research.mtf_inputs import M,C
from research.mtf_study import indicators,zone,trigger,asof,aggregate,matrix,outcome,take,dd
from research.mtf_flow import thresholds,holder_pct,tier,clusters,prior_turnover,scheduled


def candles(n):
    t=(np.arange(n)+1)*M-1
    v=100+np.sin(np.arange(n)/6)
    return pd.DataFrame(dict(s='X',t=t,r=t+3000,o=v,h=v+1,l=v-1,c=v,q=80.,b=45.,n=2))[C]


class Study(unittest.TestCase):
    def test_suffix_does_not_change_earlier_decisions(self):
        d=candles(170)
        before=matrix(d,['X'],1)
        d.loc[100:,['c','h','l','o','q']]*=10
        after=matrix(d,['X'],1)
        for k in ['hist','line','rsi','flow','rv','live']:
            np.testing.assert_array_equal(getattr(before,k)[:,:100],getattr(after,k)[:,:100])
        for s in [1,-1]:
            for mode in ['CROSS','TURN']:
                np.testing.assert_array_equal(trigger(before,s,mode)[:,:100],trigger(after,s,mode)[:,:100])

    def test_asof_rejects_unseen_candle_and_stale_data(self):
        src=matrix(candles(49),['X'],1)
        r=src.r[0,-1]
        a=asof(src,np.array([[r-1,r,r+4*M]]),1)
        self.assertEqual(a.rsi[0,0],src.rsi[0,-2])
        self.assertEqual(a.rsi[0,1],src.rsi[0,-1])
        self.assertTrue(np.isnan(a.rsi[0,2]))

    def test_missing_or_delayed_candle(self):
        d=candles(100)
        d.loc[44,'r']+=M*8
        v=matrix(d.drop(60),['X'],1)
        self.assertFalse(v.live[0,45])
        self.assertFalse(v.live[0,91])
        self.assertTrue(v.live[0,98])

    def test_rsi_wilder_and_edges(self):
        v=np.array([np.arange(1,16).tolist()+[14]])
        r=indicators(v)[0]
        self.assertEqual(r[0,14],100)
        self.assertAlmostEqual(r[0,15],100*13/14)
        for sign,edge in [(1,[5,20,30]),(-1,[70,80,82,99])]:
            x=np.array(edge)
            self.assertFalse((zone(x,sign)&zone(x,sign,True)).any())
            self.assertTrue((zone(x,sign)|zone(x,sign,True)).all())
        self.assertFalse(zone(np.array([81]),-1)[0])

    def test_bucket(self):
        df=candles(14).drop(6)
        a=aggregate(df,5)
        self.assertEqual(len(a),1)
        self.assertEqual(a.iloc[0].r,df.iloc[4].r)
        self.assertEqual(a.iloc[0].q,400.)
        self.assertEqual(a.iloc[0].b,225.)

    def test_fill_skip_bar_tie_and_gaps(self):
        d=candles(10)
        d[['o','h','l','c']]=100.
        d.loc[1,'h']=120.
        d.loc[3,['h','l']]=[103.,98.5]
        d.loc[5,['o','l','h','c']]=97.
        x=matrix(d,['X'],1)
        p=outcome(x,H=2)[1]
        self.assertTrue(p.tie[0,0])
        self.assertEqual(p.gross[0,0],-1.5)
        self.assertAlmostEqual(p.gross[0,2],-3.)
        self.assertTrue(np.isnan(p.gross[0,-2]))
        self.assertEqual(outcome(x,H=2)[-1].gross[0,2],3.)

    def test_symbol_boundary(self):
        np.testing.assert_array_equal(take(np.array([0,10,60,80,100,159,160]),100,60),[0,60,100,160])

    def test_drawdown_closed_sleeves(self):
        mdd,worst=dd(np.array([10.,-20.,-10.]),[0,0,1],[1,3,2],2,4)
        self.assertAlmostEqual(worst,20.)
        self.assertAlmostEqual(mdd,100*.32/2.1)

    def test_flow_and_ownership_dimensions(self):
        self.assertEqual(holder_pct(1,40),2.5)
        self.assertRaises(ValueError,holder_pct,2,1)
        self.assertRaises(ValueError,thresholds,[np.nan],False)
        self.assertEqual(thresholds(1e7,False)['raw'],(5000.,20000.))
        self.assertEqual(thresholds(1e10,True)['bounded'],(100000.,500000.))
        self.assertEqual(tier(50000,False),'SHARK')
        self.assertEqual(tier(50001,False),'WHALE')
        self.assertEqual(tier(50001,True),'DOLPHIN')

    def test_turnover_strictly_before_trade(self):
        a=pd.DataFrame({'openMs':[200,201],'symbol':['X','X']})
        b=pd.DataFrame({'recordedMs':[100,200],'turnover24h':[10,99],'symbol':['X','X']})
        self.assertEqual(prior_turnover(a,b).turnover24h.tolist(),[10,99])

    def test_clusters(self):
        t=np.arange(6)*300
        p=100+np.arange(6)*.01
        v=np.ones(6)*900
        s=np.ones(6)
        sh=s*5000;wh=sh*4
        b=clusters(t,p,v,s,sh,wh)
        self.assertEqual(len(b),1)
        self.assertTrue(b[0][7])
        self.assertFalse(clusters(t*2,p,v,s,sh,wh))
        self.assertFalse(clusters(t,p,v,[1,1,1,-1,-1,-1],sh,wh))
        self.assertFalse(clusters(t,p+np.arange(6),v,s,sh,wh))

    def test_schedule(self):
        self.assertEqual(scheduled(np.arange(32)*30000,np.ones(32)*2500,np.ones(32)),1)
        self.assertEqual(scheduled(np.arange(32)*100,np.ones(32)*2500,np.ones(32)),0)

    def test_denominator_both_periods(self):
        from research.mtf_diagnostics import paired
        rows=[]
        for name,counts in [('OFFICE',[101,99,101]),('LATER',[99,101,100])]:
            for i,n in enumerate(counts):
                rows.append(dict(period=name,trigger_tf=1,side='LONG',trigger='TURN',direction='ALL',
                    bridge5=False,filter=i,n=n,gross_price_pct=.15,net10x_010=.5,net10x_020=-.5,
                    net10x_030=-1.5,after3_020=-.9))
        df=paired(pd.DataFrame(rows))
        self.assertEqual(df.eligible_100.tolist(),[False,False,True])
        self.assertFalse(df.positive_both_net10x_020.any())
        self.assertTrue(df.positive_both_net10x_010.all())
