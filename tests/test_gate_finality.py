"""Gate finality: a new candle cannot authenticate missing old trades."""
import unittest
from scanner.venue_feed import Feed
from scanner.venues import candle

T=1800000000000
S='BTCUSDT'
NAME='BTC_USDT'


def native(market,start,close='100',**extras):
    return dict(t=start//1000,o='99',h='107',l='97',c=close,
                v=999 if market=='spot' else 10,
                a=10 if market=='spot' else 999,**extras)


class GateFinality(unittest.TestCase):
    def test_rollover_cannot_finalize_partial_snapshot(self):
        for market in ('futures','spot'):
            for age in (1,9000):
                with self.subTest(market=market,age=age):
                    f=Feed('Gate',market,{S:(NAME,1)},None)
                    raw=native(market,T-60000)
                    for flag in ({},{'w':False},{'w':'true'}):
                        f.gate_update(NAME,'1m',dict(raw,**flag),T-age,T-age+1)
                    new=native(market,T,'106',w=False)
                    f.gate_update(NAME,'1m',new,T+1000,T+1001)
                    f.accept(NAME,None,(106,0,10),T+1000,T+1001)
                    self.assertFalse(f.bars)
                    self.assertFalse(f.live)
                    self.assertFalse(f.pending)
                    self.assertIsNotNone(f.admission_reason(S,T+2000))
                    self.assertIsNone(candle('Gate',market,'1m',raw,T+1001,1,True))
                    # Actual explicit final arriving late must retain true price/time,
                    # not the earlier partial that had close 100.
                    final=native(market,T-60000,'106',w=True)
                    f.gate_update(NAME,'1m',final,T+2000,T+2001)
                    f.gate_update(NAME,'1m',final,T+2000,T+2001)
                    self.assertEqual(f.bars[S,'1m'][T-1][4],'106')
                    self.assertEqual(f.candle_origins[S,'1m'][T-1],('WS',T+2001,T+2001))
                    self.assertIsNone(f.minute_reason(S,T+3000))
                    self.assertEqual(f.closed,1)
                    self.assertEqual(f.route_counts,{'1m:WS':1})

    def test_closed_rest_recovery_is_not_ws_admission(self):
        for market in ('futures','spot'):
            with self.subTest(market=market):
                f=Feed('Gate',market,{S:(NAME,1)},None)
                raw=native(market,T-60000)
                f.gate_update(NAME,'1m',raw,T-1,T)
                f.gate_update(NAME,'1m',native(market,T,w=False),T+500,T+501)
                rest=(dict(raw,sum=999) if market=='futures' else
                      [str((T-60000)//1000),'999','106','107','97','99','10','true'])
                # Recover genuine closed native data as REST, never as inferred WS.
                if market=='futures':rest['c']='106'
                f.accept(NAME,'1m',rest,None,T+20000,False)
                f.accept(NAME,None,(106,0,10),T+20000,T+20001)
                self.assertEqual(f.bars[S,'1m'][T-1][4],'106')
                self.assertEqual(f.candle_origins[S,'1m'][T-1],('REST',T+20000,T+20000))
                self.assertEqual(f.route_counts,{'1m:REST':1})
                self.assertFalse(f.live)
                self.assertIsNotNone(f.admission_reason(S,T+21000))

    def test_explicit_ws_conflicting_with_closed_rest_is_quarantined(self):
        f=Feed('Gate','futures',{S:(NAME,1)},None)
        f.gate_update(NAME,'1m',native('futures',T-60000,w=True),T+1000,T+1001)
        rest=dict(native('futures',T-60000,'106'),sum=999)
        with self.assertLogs('scanner.venue_feed'):
            f.accept(NAME,'1m',rest,None,T+2000,False)
        self.assertIn((S,'1m',T-1),f.blocked)
        self.assertNotIn(T-1,f.bars[S,'1m'])
        self.assertEqual(f.minute_reason(S,T+3000),'Konflik candle')
