import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from scan_math import research_frame
from scanner.experimental import load_formula
from pathlib import Path

from scanner import episodes as ep
from scanner.screening_history import ScreeningHistory
from tests.test_compact_storage import T, MINUTE, snapshot, bar
from market_archive import MarketArchive


def setup():
    return dict(side="UP",regime="UP",strength=18.,aligned=True,volume=2.,atr=1.,
                momentum=2.,cutoff=T-1,quoteAt=T)


def profile():
    return ep.fit([dict(setup(),cutoff=T-(i+2)*3600000,known=T-1000,mfe=4.,mae=-1.,wick=.1)
                   for i in range(3)], T-500)


def candles():
    return {T+i*MINUTE:bar(T+i*MINUTE,100,101,99) for i in range(60)}


class ScoreResearch(unittest.TestCase):
    def test_scale_support_and_di_do_not_create_direction(self):
        slots = load_formula(selection="experimental")["slots"]
        def value(vol=.1, rvol=1, adx=25, di=(20,10), gap=.5, move=0):
            rows = [dict(close=100-vol*move),dict(close=100)]
            raw = dict(EMA=vol*gap,ROC=0,ATR=vol,ADX=adx,RVOL=rvol)
            with patch("scan_math.experimental_values",return_value=(dict(EMA=0,ROC=0,RSI=0),{},raw)):
                return research_frame(rows,slots,{("DMI",14):(adx,*di)})
        self.assertAlmostEqual(value(),value(vol=1))
        self.assertGreater(value(rvol=5),value())
        self.assertGreater(value(adx=50),value())
        self.assertLess(value(di=(10,20)),value())
        self.assertLess(value(move=3),value())
        self.assertEqual(value(gap=0,rvol=5,adx=90),50)
        self.assertLess(value(gap=-1),50)


class Episodes(unittest.TestCase):
    def test_reject_missing_stale_and_lookahead(self):
        x, ref = setup(), profile()
        self.assertTrue(ep.validate_profile(ref))
        self.assertEqual(ep.select(x,ref,T)["reasons"],[])
        for field, value, reason in [("quoteAt",T-10001,"STALE_QUOTE"),("aligned",False,"MIXED_TF"),
                                     ("strength",1,"STRENGTH"),("momentum",-1,"COUNTER_MOVE")]:
            self.assertIn(reason,ep.select(dict(x,**{field:value}),ref,T)["reasons"])
        self.assertIn("NO_PROFILE",ep.select(x,None,T)["reasons"])
        self.assertIn("NO_PROFILE",ep.select(x,dict(ref,known=T),T)["reasons"])
        with self.assertRaises(ValueError):
            ep.fit([dict(x,known=T+1)],T)

    def test_zone_is_not_a_forecast(self):
        g = dict(reasons=[],estimate=4,risk90=2,wick90=.4,n=50)
        sr = dict(support=[dict(distancePct=-8)],resistance=[dict(distancePct=1)])
        self.assertEqual(ep.dynamic(g,dict(setup(),side="DOWN"),sr)["target"],4)
        sr["resistance"][0]["distancePct"] = 19
        self.assertIsNone(ep.dynamic(dict(g,estimate=2),setup(),sr)["target"])
        self.assertIn("WIDE_STOP",ep.dynamic(g,setup(),sr)["reasons"])
        self.assertIn("NO_RISK_SAMPLE",ep.dynamic(dict(g,risk90=None),setup(),sr)["reasons"])

    def test_touch_after_expiry_recovery_and_gap(self):
        b = candles()
        b[T+24*MINUTE][2] = 103
        outcome = ep.path_result(b,T,"UP",3,1.5,30)
        self.assertEqual((outcome["state"],outcome["hitMinute"]),("TARGET",25))
        self.assertEqual(outcome["checkpoints"]["15"]["state"],"PENDING")
        b[T][3] = 98
        out = ep.path_result(b,T,"UP",3,1.5,30)
        self.assertEqual((out["state"],out["recoveryMinute"]),("STOP",25))
        b[T][2] = 104
        self.assertEqual(ep.path_result(b,T,"UP",3,1.5,30)["state"],"AMBIGUOUS")
        del b[T+MINUTE]
        self.assertIsNone(ep.path_result(b,T,"UP",3,1.5,30))

    def test_short_timeout_independent_intraday(self):
        b = candles()
        b[T+29*MINUTE][4] = 99
        b[T+40*MINUTE][3] = 96
        out = ep.path_result(b,T,"DOWN",3,1.5,60)
        self.assertEqual(out["checkpoints"]["30"]["state"],"TIMEOUT")
        self.assertAlmostEqual(out["checkpoints"]["30"]["closePct"],1)
        self.assertEqual(out["checkpoints"]["60"]["tpMinute"],41)

    def test_persistent_latch_expiry_and_separate_continuation(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/"signals.sqlite3"
            sqlite3.connect(path).close()
            lock = threading.RLock()
            archive = MarketArchive(Path(root)/"market.sqlite3",lock)
            for i in range(2):
                h = ScreeningHistory(path,lock)
                at = T+MINUTE*i
                snap = snapshot(at-1)
                ref = snap["profile"] = profile()
                x = dict(setup(),cutoff=at-1,quoteAt=at)
                snap["rows"][0].update(features=x,gate=ep.select(x,ref,at),pct60m=1)
                snap["rows"][0]["mtfScore"]["average"] = 68
                h.record(snap,at)
            self.assertEqual(len(snap["episodes"]),1)
            event = snap["episodes"][0]
            self.assertEqual(event["entryAt"], T+MINUTE)
            self.assertEqual(ep.freshness(event,T+MINUTE,None),"STALE")
            self.assertEqual(ep.freshness(event,T+15*MINUTE,T+15*MINUTE),"EXPIRED")
            for i in range(1,61):
                candle = bar(T+i*MINUTE,100,104 if i==25 else 101,99)
                archive.put("kline_1m","BTCUSDT",[(candle[6],candle)],candle[6]+1)
            h.resolve(archive,T+31*MINUTE)
            h.resolve(archive,T+61*MINUTE)
            with h.db() as db:
                r = db.execute("SELECT * FROM entry_episodes").fetchone()
                self.assertEqual(r["state"],"TARGET")
                self.assertIsNotNone(r["continuation"])
                self.assertIsNone(r["next_check"])
            data = ep.panel(h,r["revision"],T+61*MINUTE,ref)
            self.assertEqual(data["states"],{"TARGET":1})
            self.assertEqual(data["regimes"]["UP"]["large"],1)
            self.assertEqual(data["grid"]["detected"],1)
            self.assertEqual(data["episodes"][0]["result"]["hitMinute"],25)
