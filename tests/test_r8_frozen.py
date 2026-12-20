import hashlib
import json
import math
import sqlite3
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from contextlib import closing

import eval_r8 as ev
import r8_shadow as sh
import swing_backfill as sw
import swing_backtest as sb
from stream_engine import StreamEngine

M=60000
H=3600000

class FrozenCoverage(unittest.TestCase):
    def test_all_nibbles_and_manifest(self):
        data=[(p,b) for p in range(4) for b in range(4)]+[(0,3)]
        self.assertEqual(sh.unpack_coverage(sh.pack_coverage(data),len(data)),data)
        self.assertEqual(sh.manifest(["B","A"]),sh.manifest(["A","B","A"]))
        with closing(sqlite3.connect(":memory:")) as db:
            sh.schema(db)
            rule=sh.RULES[0]
            sh.save_coverage(db, M, ["A","B"],{("A","LONG",rule):(0,3),("B","SHORT",rule):(0,0)})
            n,b=db.execute("SELECT tuple_count,blob_zlib FROM r8_coverage_compact").fetchone()
            self.assertEqual(n,28)
            self.assertEqual(sh.controls(["A","B"],b,n,"LONG",rule,"PATH"),["A"])
            self.assertEqual(sh.controls(["A","B"],b,n,"LONG",rule,"BOOK"),[])
            self.assertEqual(sh.controls(["A","B"],b,n,"SHORT",rule,"BOOK"),["B"])

    def test_isolation_and_real_queue(self):
        with tempfile.TemporaryDirectory() as d:
            prod=Path(d)/"signals.sqlite3"
            with closing(sqlite3.connect(prod)) as db:
                db.execute("CREATE TABLE market_observations(x)")
                db.commit()
            before=prod.read_bytes()
            engine=StreamEngine()
            writer=sh.Collector(prod,engine)
            t=int(time.time()*1000)
            rule=sh.RULES[0]
            writer.offer(t//M*M-1,["A"],{("A","LONG",rule):(1,3)},[("A",rule,"LONG",t,1.,100.,None,None,None,False,None)])
            writer.close()
            self.assertIsNone(writer.error)
            self.assertEqual(prod.read_bytes(),before)
            with closing(sqlite3.connect(writer.path)) as db:
                self.assertEqual(db.execute("SELECT lane,atr15m FROM r8_raw_triggers").fetchall(),[("PATH",None)])
                self.assertEqual(db.execute("SELECT COUNT(*) FROM r8_coverage_compact").fetchone()[0],1)
            with self.assertRaises(ValueError):sh.separate_path(prod,prod,"research_r8.sqlite")

    def test_probe_staleness_and_future(self):
        self.assertIsNotNone(sh.quote_at((100,101,1000,1001),1002,999))
        self.assertIsNone(sh.quote_at((100,101,1000,1001),7000,999))
        self.assertIsNone(sh.quote_at((100,101,1000,1003),1002,999))

class FrozenEvaluation(unittest.TestCase):
    def test_horizon_and_rounding(self):
        self.assertEqual(ev.HORIZONS,(15,30,60,120,240,480))
        self.assertEqual(ev.time_stop(15),5)
        self.assertEqual(ev.time_stop(30),9)
        self.assertIsNone(ev.shrunk_beta([0.1]*119,[0.1]*119,15))
        self.assertIsNotNone(ev.shrunk_beta([0.1]*120,[0.1]*120,15))

    def test_partial_no_preentry_wick(self):
        bars=[ev.Bar(0,100,125,90,100)]+[ev.Bar(i*M,100,101,99,100) for i in range(1,18)]
        for delta in (15000,30000,60000):
            result=ev.quote_path(bars,delta,delta+15*M,100,"LONG",1,samples=[(delta,150),(delta+1,100.5)])
            self.assertEqual(result["mfe"],1)
            self.assertGreaterEqual(result["first_full_open"],delta)
            if delta<M:
                self.assertEqual(result["partial_min_ambiguous_count"],1)
                self.assertEqual(result["partial_sample_returns"],[.5])
            else:self.assertEqual(result["partial_status"],"NO_PARTIAL_BAR")
        self.assertEqual(ev.quote_path(bars,15000,15000+15*M,100,"LONG",1)["partial_status"],"PARTIAL_BAR_UNRESOLVED")

    def test_adverse_first_and_stats(self):
        seq=[ev.Bar(0,100,122,96,100)]
        result=ev.path_stats(seq,100,"LONG",2)
        self.assertEqual(result["fixed_3pct"]["20"]["first"],"ADVERSE_FIRST")
        self.assertTrue(result["fixed_3pct"]["20"]["ambiguous_same_bar"])
        self.assertEqual(result["outcome_behavior_ver"],ev.BEHAVIOR_R8)
        self.assertEqual(result["first_passage_schema_ver"],ev.FIRST_R8)
        self.assertEqual(ev.exit_policy(seq,100,"LONG",2,"E1_FIXED_TPSL",15),-3)
        self.assertEqual(ev.classify(.1012,.1462,23,8,None),dict(profitability="NET_POS",relative_edge="EXCESS_POS",validation="SAMPLE_ONLY"))
        self.assertIsNone(ev.classify(.1,None,100,30,.1)["relative_edge"])
        self.assertIsNone(ev.full_bars([ev.Bar(0,100,101,99,100),ev.Bar(2*M,100,101,99,100)],0,3*M))

    def test_exit_updates_next_bar(self):
        seq=[ev.Bar(0,100,103,99,102),ev.Bar(M,101,101,100,100)]
        # Half at +2 ATR, second half gap below newly activated BE buffer.
        self.assertAlmostEqual(ev.exit_policy(seq,100,"LONG",1,"E2_PARTIAL_TRAIL",15),1+.5*.22)
        self.assertEqual(ev.behavior_r8(4,-1,[0.1],1),"WICK_ONLY")

    def test_evaluator_readonly_report(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"prod.sqlite3";r=Path(d)/"research_r8.sqlite"
            with closing(sqlite3.connect(p)) as db:
                db.execute("CREATE TABLE market_observations(kind,symbol,source_ts,payload)")
                for i in range(1,482):
                    start=i*M
                    db.execute("INSERT INTO market_observations VALUES(?,?,?,?)",("kline_1m","A",start+M-1,json.dumps([start,100,105,96,101,0,start+M-1])))
                db.commit()
            with closing(sqlite3.connect(r)) as db:
                sh.schema(db)
                db.execute("INSERT INTO r8_raw_triggers VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",("t","s","A",sh.RULES[0],"LONG",M-1,100,"PATH",100,1,1,None,None,None,None,"{}"))
                db.commit()
            before=p.read_bytes(),r.read_bytes()
            report=ev.evaluate(p,r)
            self.assertEqual(before,(p.read_bytes(),r.read_bytes()))
            raw=[x for x in report["rows"] if x["cohort"]=="RAW"]
            self.assertEqual([x["horizon"] for x in raw],list(ev.HORIZONS))
            self.assertEqual(raw[0]["ladder"]["fixed_3pct"]["5"]["ambiguous_same_bar_pct"],100)
            self.assertEqual(raw[0]["observed"],1)

class SwingQuarantine(unittest.TestCase):
    def test_checksum_nonmonotonic_alignment(self):
        with tempfile.TemporaryDirectory() as d,closing(sqlite3.connect(":memory:")) as db:
            sw.schema(db)
            z=Path(d)/"m.zip";c=Path(d)/"m.CHECKSUM"
            def archive(times):
                with zipfile.ZipFile(z,"w") as f:
                    f.writestr("m.csv","create_time,symbol,sum_open_interest,sum_open_interest_value\n"+"".join(f"{t},A,100,1000\n" for t in times))
                c.write_text(hashlib.sha256(z.read_bytes()).hexdigest()+"  m.zip")
            archive(["2026-12-20 00:00:00"])
            c.write_text("bad")
            self.assertFalse(sw.verify_metrics_archive(db,"A",z,c))
            archive(["2026-12-20 04:00:00","2026-12-20 00:00:00"])
            self.assertFalse(sw.verify_metrics_archive(db,"A",z,c))
            archive(["2026-12-20 00:00:00"])
            self.assertFalse(sw.verify_metrics_archive(db,"A",z,c))
            self.assertEqual([x[0] for x in db.execute("SELECT reason_code FROM swing_quarantine ORDER BY id")],
                             ["CHECKSUM_FAIL","TIMESTAMP_NON_MONOTONIC","ALIGNMENT_UNVERIFIED"])
            self.assertEqual(sb.metrics(db,"A",0,10**15),[])

    def test_dq_and_funding_and_embargo(self):
        with closing(sqlite3.connect(":memory:")) as db:
            sw.schema(db)
            for i in range(42):
                db.execute("INSERT INTO swing_bars VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                           ("A","4h",i*4*H,100.,105.,99.,101.,100.,100.,50.,"QUARANTINED" if i==41 else "OK"))
            self.assertEqual(sb.SWING_HORIZONS_HOURS,(4,8,12,24,48,72,168))
            self.assertEqual(sb.evaluate_entry(db,"A","LONG",0,1,168)["status"],"INCOMPLETE")
            self.assertEqual(sb.evaluate_entry(db,"A","SHORT",0,1,4)["status"],"OBSERVED")
            for ts,rate,typ in [(0,.001,"Regular"),(8*H,.001,"Regular"),(16*H,.001,"Regular"),(8*H,9.,"Special")]:
                db.execute("INSERT INTO swing_funding VALUES(?,?,?,?,?,?)",("A",ts,rate,typ,8,"OK"))
            self.assertAlmostEqual(sb.funding_cost(db,"A","LONG",0,8*H),.1)
            self.assertAlmostEqual(sb.funding_cost(db,"A","SHORT",0,8*H),-.1)
            self.assertFalse(sb.split_eligible(167*H,4,0,"holdout"))
            self.assertTrue(sb.split_eligible(168*H,4,0,"holdout"))

if __name__=="__main__":
    unittest.main()
