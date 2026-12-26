import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from .clock_v3 import Clock,choose
from .integrity_v3 import Store,WS_FINAL,REST_HISTORICAL,REST_PROVISIONAL,REST_RECONCILED,CONFLICT
from .stream_v3 import Feed

CUT=1800000060000
def bar(cut=CUT,close="100",n=8):
    return [cut-60000,"100","101","99",close,"10",cut-1,"1000",n,"4","400"]
def event(cut=CUT,close="100",final=True):
    return {"e":"kline","s":"BTCUSDT","E":cut+1,"k":{"i":"1m","x":final,"s":"BTCUSDT","t":cut-60000,"T":cut-1,
        "o":"100","h":"101","l":"99","c":close,"v":"10","q":"1000","n":8,"V":"4","Q":"400"}}

class V3Test(unittest.TestCase):
    def test_bootstrap_continues_after_cooldown_and_retries_once(self):
        from .trial_v3 import bootstrap

        elapsed = 0
        calls = []
        rest = SimpleNamespace(blocked=0, next_at=0, counts={},
                               clock=SimpleNamespace(now=lambda: CUT + 20000 + elapsed * 1000))

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        def fetch(symbol, cut, limit, deadline):
            calls.append((symbol, elapsed))
            if symbol == "A" and len(calls) == 1:
                rest.blocked = elapsed + 60
                raise TimeoutError("transient")
            self.assertLessEqual(rest.clock.now(), deadline)
            return [bar(cut - i * 60000) for i in range(305)], rest.clock.now(), rest.clock.now()

        rest.fetch = fetch
        stores = {symbol: Store() for symbol in ("A", "B", "C")}
        with patch("research.python_wasp.trial_v3.time.monotonic", side_effect=lambda: elapsed), \
             patch("research.python_wasp.trial_v3.time.sleep", side_effect=sleep):
            self.assertEqual(bootstrap(stores, rest, CUT, 120, lambda _: None), {})
        self.assertEqual(calls, [("A", 0), ("B", 60), ("C", 60), ("A", 60)])
        self.assertTrue(all(store.signature(CUT, rest.clock.now()) for store in stores.values()))

    def test_bootstrap_respects_cooldown_beyond_setup_budget(self):
        from .trial_v3 import bootstrap
        from unittest.mock import Mock

        rest = SimpleNamespace(blocked=300, next_at=0, fetch=Mock())
        with patch("research.python_wasp.trial_v3.time.monotonic", return_value=0), \
             patch("research.python_wasp.trial_v3.time.sleep") as sleep:
            self.assertEqual(bootstrap({"A": Store()}, rest, CUT, 120, lambda _: None),
                             {"A": "SETUP_COOLDOWN_EXCEEDS_BUDGET"})
        sleep.assert_not_called()
        rest.fetch.assert_not_called()

    def test_recovery_prioritizes_repairable_windows_and_preserves_rotation(self):
        from .trial_v3 import recovery_targets

        feed = SimpleNamespace(changes=lambda *_: (0, []))
        stores = {symbol: Store() for symbol in ("empty", "two", "first", "second")}
        for symbol, gaps in {"two": {0, 2}, "first": {1}, "second": {2}}.items():
            for i in range(305):
                if i not in gaps:
                    stores[symbol].put(bar(CUT - i * 60000), REST_HISTORICAL, CUT)
        self.assertEqual(recovery_targets(stores, feed, list(stores), {"empty"}, CUT, CUT + 10000),
                         [("first", CUT - 60000), ("second", CUT - 120000), ("two", CUT - 120000)])

    def test_clock(self):
        a=time.monotonic_ns()
        c=choose([(a,a+10000000,CUT, CUT-965,CUT-955),
                  (a,a+100000000,CUT,CUT-1010,CUT-910)])
        self.assertEqual(c.rtt_ms,10)
        self.assertEqual(c.at(a+5000000),CUT)
        self.assertEqual(c.report()["offset_ms"],960)
        with self.assertRaises(ValueError):choose([(a,a+10000000,CUT,CUT,CUT+1000)])
    def test_clocked_feed_and_conflict(self):
        a=time.monotonic_ns();c=Clock(CUT,a,CUT-960,10,7,())
        f=Feed(["BTCUSDT"],c)
        f.accept(event(final=False),a+10000000,CUT-950)
        f.accept(event(),a+10000000,CUT-950)
        f.accept(event(),a+12000000,CUT-948)
        self.assertEqual(f.status()["counts"]["final"],1)
        self.assertEqual(f.status()["counts"]["duplicate_final"],1)
        f.accept(event(close="100.1"),a+13000000,CUT-947)
        self.assertTrue(f.records("BTCUSDT")[0][1])
        self.assertEqual(f.status()["counts"]["conflicting_final"],1)
    def test_rest_quarantine(self):
        s=Store()
        for i in range(305,0,-1):s.put(bar(CUT-i*60000),REST_HISTORICAL,CUT-1)
        self.assertEqual(s.put(bar(),"REST",CUT+4200,CUT+4000),"EARLY_REST_IGNORED")
        self.assertIsNone(s.window(CUT,CUT+5000))
        self.assertEqual(s.put(bar(),"REST",CUT+10100,CUT+10000),REST_PROVISIONAL)
        self.assertIsNone(s.window(CUT,CUT+10200))
        self.assertEqual(s.put(bar(),"REST",CUT+11200,CUT+11000),REST_RECONCILED)
        self.assertIsNone(s.window(CUT,CUT+11199))
        self.assertEqual(len(s.window(CUT,CUT+11200)),306)
        self.assertEqual(s.put(bar(close="100.1"),WS_FINAL,CUT+12000),WS_FINAL)
        self.assertEqual(s.revisions[-1][1],"WS_REVISION_REST_RECONCILED")
        self.assertEqual(s.put(bar(),WS_FINAL,CUT+13000),CONFLICT)
        self.assertIsNone(s.window(CUT,CUT+13000))
    def test_ws_over_rest(self):
        s=Store();s.put(bar(),WS_FINAL,CUT+10)
        self.assertEqual(s.put(bar(n=7),"REST",CUT+10100,CUT+10000),"REST_DIFF_WS")
        self.assertEqual(s.state(CUT),WS_FINAL)
    def test_different_rest_not_confirmed(self):
        s=Store();s.put(bar(),"REST",CUT+10100,CUT+10000)
        s.put(bar(n=9),"REST",CUT+11100,CUT+11000)
        self.assertEqual(s.state(CUT),REST_PROVISIONAL)
        self.assertEqual(s.put(bar(n=9),"REST",CUT+12100,CUT+12000),REST_RECONCILED)

    def test_dynamic_crypto_gold_universe(self):
        from .universe_v3 import discover,minute_limit
        def m(s,c="PERPETUAL",u="COIN",status="TRADING",q="USDT"):
            return {"symbol":s,"contractType":c,"underlyingType":u,"status":status,"quoteAsset":q,"marginAsset":q}
        info={"symbols":[m("BTCUSDT"),m("NEWUSDT"),m("XAUUSDT","TRADIFI_PERPETUAL","COMMODITY"),
                         m("AAPLUSDT","TRADIFI_PERPETUAL","STOCK"),m("IDXUSDT","PERPETUAL","INDEX"),
                         m("TONUSDT",status="SETTLING"),m("BTCUSDC",q="USDC"),
                         m("UNKNOWNUSDT",u="")],
              "rateLimits":[{"rateLimitType":"REQUEST_WEIGHT","interval":"MINUTE","intervalNum":1,"limit":2400}]}
        ids,excluded=discover(info)
        self.assertEqual(set(ids),{"BTCUSDT","NEWUSDT","XAUUSDT"})
        self.assertEqual(ids["XAUUSDT"]["cohort"],"GOLD")
        self.assertEqual(sum(excluded.values()),5)
        self.assertEqual(minute_limit(info),2400)

    def test_numeric_window_cache_and_revision(self):
        from unittest.mock import patch
        from . import integrity_v3 as module
        st=Store()
        for i in range(399,-1,-1):
            st.put(bar(CUT-i*60000),REST_HISTORICAL,CUT-1)
        with patch.object(module,"validate_raw",wraps=module.validate_raw) as validate:
            first,signature=st.window_and_signature(CUT,CUT)
            self.assertEqual(len(first),400)
            self.assertEqual(signature,st.signature(CUT,CUT))
            self.assertEqual(validate.call_count,400)
            first[0][4]=999
            second,again=st.window_and_signature(CUT,CUT)
            self.assertEqual(second[0][4],100)
            self.assertEqual(signature,again)
            self.assertEqual(validate.call_count,400)
            st.put(bar(CUT,close="100.1"),WS_FINAL,CUT+10)
            self.assertIsNone(st.window(CUT,CUT+9))
            revised,new_signature=st.window_and_signature(CUT,CUT+10)
            self.assertEqual(revised[-1][4],100.1)
            self.assertNotEqual(signature,new_signature)
            self.assertEqual(validate.call_count,402) # insertion + one changed conversion
            st.conflict(CUT)
            self.assertIsNone(st.window(CUT,CUT+10))

    def test_feed_version_and_direct_lookup(self):
        from .trial_v3 import sync
        a=time.monotonic_ns();clock=Clock(CUT,a,CUT,10,7,())
        f=Feed(["BTCUSDT"],clock);st=Store()
        sync(st,f,"BTCUSDT")
        version=st.feed_version
        self.assertEqual(f.changes("BTCUSDT",version),(version,[]))
        f.accept(event(),a+10000000,CUT+10)
        sync(st,f,"BTCUSDT")
        self.assertEqual(st.state(CUT),WS_FINAL)
        version=st.feed_version
        r,conflict=f.record("BTCUSDT",CUT)
        self.assertFalse(conflict)
        r["row"][4]="999"
        self.assertEqual(f.record("BTCUSDT",CUT)[0]["row"][4],"100")
        f.accept(event(),a+12000000,CUT+12)
        self.assertEqual(f.changes("BTCUSDT",version),(version,[]))
        f.accept(event(close="100.1"),a+13000000,CUT+13)
        sync(st,f,"BTCUSDT")
        self.assertEqual(st.state(CUT),CONFLICT)
        self.assertNotEqual(st.feed_version,version)

    def test_late_ws_processed_after_settlement_before_deadline(self):
        from .trial_v3 import collect_ready_until
        elapsed = CUT + 10000
        st = Store()
        for i in range(305,0,-1):
            st.put(bar(CUT-i*60000),REST_HISTORICAL,CUT-1)
        class DelayedFeed:
            def changes(self, symbol, version):
                if elapsed < CUT + 12500:
                    return 0,[]
                return (1,[]) if version==1 else (1,[({"row":bar(),"receipt_ms":CUT+12500,"cutoff_ms":CUT},False)])
        def pause(t):
            nonlocal elapsed
            elapsed=t
        def decide(symbol,cut):
            self.assertIsNotNone(st.window(cut,elapsed))
            return {"status":"OK","decision_ms":elapsed}
        results={}
        collect_ready_until(["BTCUSDT"],results,{},{"BTCUSDT":st},DelayedFeed(),CUT,
                            CUT+15000,lambda:elapsed,lambda:True,pause,decide)
        self.assertEqual(results["BTCUSDT"]["decision_ms"],CUT+12500)

    def test_late_ws_after_deadline_stays_unprocessed(self):
        from .trial_v3 import collect_ready_until,late_previous_census
        from unittest.mock import Mock
        elapsed=CUT+10000
        def pause(t):
            nonlocal elapsed
            elapsed=t
        st=Store();decide=Mock()
        feed=SimpleNamespace(changes=lambda *_:(0,[]),
                             record=lambda *_:({"receipt_ms":CUT+16000,"source_ms":CUT+15900},False))
        results={}
        collect_ready_until(["BTCUSDT"],results,{},{"BTCUSDT":st},feed,CUT,
                            CUT+15000,lambda:elapsed,lambda:True,pause,decide)
        self.assertEqual(elapsed,CUT+15000)
        self.assertEqual(results,{})
        decide.assert_not_called()
        self.assertEqual(late_previous_census(feed,["BTCUSDT"],CUT,{"BTCUSDT"})["BTCUSDT"]["age_ms"],16000)
        self.assertEqual(results,{})

    def test_late_census_excludes_conflicts_and_nonmissing(self):
        from .trial_v3 import late_previous_census
        feed=SimpleNamespace(record=lambda s,c: ({"receipt_ms":c+16000,"source_ms":c+15900},s=="B"))
        self.assertEqual(set(late_previous_census(feed,["A","B","C"],CUT,{"A","B"})),{"A"})
