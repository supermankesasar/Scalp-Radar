import unittest
from large_trade_alert import LargeTradeTape
from stream_engine import StreamEngine

S='XUSDT'
T=1800000000000
META={S:dict(contractType='PERPETUAL',underlyingType='COIN')}
class TapeBehaviour(unittest.TestCase):
    def setUp(self):
        self.x=LargeTradeTape()
        self.x.set_market(META)
        self.x.ticker(S,1e7,T,T)
        self.id=0
    def trade(self,at,price=100,q=2500,side='SELL'):
        self.id+=1
        self.x.trade(S,self.id,T+at,T+at,price,q,side)
    def depth(self,at,wall=1,price=99):
        self.x.depth(S,T+at,T+at,[(100,40),(price,wall),(98,2),(97,1),(96,1)],
                     [(101,40),(102,1),(103,1),(104,1),(105,1)])
    def events(self,at):return self.x.snapshot(T+at)['behaviour']['recent']
    def test_delayed_trade_uses_previous_ticker(self):
        self.trade(100,q=6000)
        self.x.ticker(S,1e9,T+200,T+200)
        self.x.trade(S,2,T+150,T+205,100,6000,'BUY')
        snap=self.x.snapshot(T+206)
        self.assertEqual(snap['summary'][S]['coverageSinceMs'],T+100)
        self.assertEqual(snap['totals']['SHARK']['BUY']['count'],1)
        self.assertEqual(snap['totals']['SHARK']['SELL']['quoteUSDT'],6000)
    def test_no_use_of_future_ticker(self):
        self.x.trade(S,1,T-50,T+50,100,6000,'BUY')
        self.assertFalse(self.x.snapshot(T+100)['events'])
    def test_periodic_after_15_minutes_only(self):
        for i in range(91):
            t=i*10000
            self.x.ticker(S,1e7,T+t,T+t)
            self.trade(t)
            if i<90:self.assertFalse(self.events(t))
        a=self.events(t)[0]
        self.assertEqual((a['kind'],a['samples'],a['durationMs']),('TWAP_LIKE',91,900000))
        self.assertFalse(self.x.snapshot(T+t)['events'])
    def test_interruption_resets_periodicity(self):
        for i in range(100):
            t=i*10000
            self.x.ticker(S,1e7,T+t,T+t)
            if i==20:self.id+=1
            self.trade(t)
        self.assertFalse(self.events(t))
    def test_replenish_waits_for_time_alignment(self):
        self.depth(0);self.trade(0)
        for i in range(1,4):
            self.depth(i*500)
            self.trade(i*500-100)
        self.assertFalse(self.events(1500))
        self.trade(1501)
        a=self.events(1501)[0]
        self.assertEqual((a['kind'],a['side'],a['quoteUSDT']),('REPLENISHMENT','BUY',7500))
    def wall(self,hit=False,price=99,interrupt=False):
        self.depth(0);self.trade(0,q=5)
        self.depth(500,200);self.depth(1000,200)
        self.trade(1100,99 if hit else 100,q=5)
        if interrupt:self.x.depth_interrupt(S)
        self.depth(1500,price=price)
        self.trade(1600,q=5)
        return self.events(1600)
    def test_visible_shrink(self):
        self.assertEqual(self.wall()[0]['kind'],'WALL_FADE')
    def test_no_fade_after_trade(self):
        self.assertFalse(self.wall(hit=True))
    def test_no_fade_after_disconnect(self):
        self.assertFalse(self.wall(interrupt=True))
    def test_no_fade_if_level_not_visible(self):
        self.assertFalse(self.wall(price=99.1))
    def test_stream_hook(self):
        engine=StreamEngine();engine.set_symbols({S});engine.set_alert_market(META)
        engine.ingest(dict(s=S,T=T,e='depthUpdate',u=1,b=[[100-i,1] for i in range(5)],
                           a=[[101+i,1] for i in range(5)]),T)
        self.assertEqual(engine.large_trade_status(T)['behaviour']['depthFresh'],1)
        engine.connection('depth',[S],False,T+1)
        self.assertEqual(engine.large_trade_status(T+1)['behaviour']['depthFresh'],0)
