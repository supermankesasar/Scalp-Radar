import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest

from market_archive import MarketArchive
from scanner.screening_history import ScreeningHistory, DEFAULT_POLICY, MINUTE, GRACE, evaluate
from signals import SignalStore
from stream_engine import StreamEngine
from tools.start_fresh import initialize, validate_pair
from scanner import experimental

T = 1_800_000_000_000


def bar(t, price=102, high=104, low=100):
    return [t,100,high,low,price,10,t+MINUTE-1,1000,5,5,500,0]


def snapshot(time=T-1, version="test"):
    f = {"score": 80, "closeTime": time, "factors": [{"points": i} for i in range(6)]}
    return {"formula": {"version": version, "evaluation": DEFAULT_POLICY, "slots": []},
            "rows": [{"symbol": "BTCUSDT", "mtfScore": {
                "frames": {"1m": f, "5m": dict(f,score=20), "15m": dict(f,score=50)},
                "average": 50, "cutoff": time}},
                {"symbol": "MISSING", "status": "WARMUP"}]}


class CompactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = SignalStore(self.root/"signals.sqlite3")
        self.history = ScreeningHistory(self.store.path,self.store.lock)
        self.archive = MarketArchive(self.root/"market.sqlite3", threading.RLock(),max_bytes=2_000_000)

    def test_history_dedup_and_timeframe_direction_after_restart(self):
        stamp = T + 5000
        self.assertEqual(self.history.record(snapshot(),stamp),4)
        self.assertEqual(self.history.record(snapshot(),stamp+1000),0)
        entry = T + MINUTE
        # The candle already in progress at decision must never be the entry.
        self.archive.put("kline_1m","BTCUSDT",[(T+MINUTE-1,bar(T))],entry+5000)
        self.assertEqual(self.history.resolve(self.archive, entry+5000),0)
        for i in range(5):
            b=bar(entry+i*MINUTE)
            self.archive.put("kline_1m","BTCUSDT",[(b[6],b)],b[6]+5000)
        # Reopen existing DB: no in-memory pending data required.
        h=ScreeningHistory(self.store.path,self.store.lock)
        self.assertEqual(h.resolve(self.archive,entry+5*MINUTE+5000),2)
        with h.db() as db:
            rows={r["timeframe"]:r for r in db.execute("SELECT * FROM screening_results")}
            self.assertEqual(rows["1m"]["entry_at"],entry)
            self.assertEqual(rows["1m"]["state"],"TARGET")
            self.assertAlmostEqual(rows["1m"]["return_pct"],2)
            self.assertEqual(rows["5m"]["state"],"STOP")
            self.assertAlmostEqual(rows["5m"]["return_pct"],-2)
            self.assertEqual(rows["15m"]["state"],"NEUTRAL")
            self.assertEqual(rows["AVG"]["state"],"NEUTRAL")
            self.assertEqual(json.loads(rows["1m"]["points"]),list(range(6)))
        self.assertEqual(h.record(snapshot(version="new"),stamp+1000),4)
        self.assertEqual(h.resolve(self.archive,entry+5*MINUTE+5000),2)

    def test_gap_and_same_bar(self):
        self.history.record(snapshot(),T+5000)
        e=T+MINUTE
        b=bar(e,high=104,low=98)
        self.assertEqual(evaluate({e:b},e,"UP",1,3,1.5)[0],"AMBIGUOUS")
        self.assertIsNone(evaluate({e:b},e,"UP",2,3,1.5))
        self.assertEqual(self.history.resolve(self.archive,e+MINUTE+1),0)
        self.assertEqual(self.history.resolve(self.archive,e+5*MINUTE+GRACE),2)
        self.assertIn("UNOBSERVED",{g["state"] for g in self.history.summary()["groups"]})

    def test_market_rolling_budget(self):
        with self.archive.db() as db:
            cap = db.execute("PRAGMA max_page_count").fetchone()[0]
            self.assertLess(cap*4096,1_000_000)
        for i in range(160):
            self.archive.put("kline_1m","X",[(T+i*MINUTE,{"p":"x"*10000})],T+200*MINUTE)
        self.assertLess((self.root/"market.sqlite3").stat().st_size,1_000_000)
        with self.archive.db() as db:
            self.assertLess(db.execute("SELECT count(*) FROM market_observations").fetchone()[0],160)
        stream=StreamEngine()
        stream.set_symbols({"BTCUSDT"})
        stream.seed("BTCUSDT","1m",[bar(T)],T+MINUTE+5000)
        self.archive.capture(stream,T+10*3600000)
        with self.archive.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM market_observations").fetchone()[0],0)
        self.archive.capture(stream,T+MINUTE+5000)
        self.assertEqual(len(self.archive.cached_range("BTCUSDT","1m",T+MINUTE-1,T+MINUTE-1,T+MINUTE+5000)),1)
        with self.history.db() as db:
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='market_observations'").fetchone())

    def test_two_formula_export_and_matched_summary(self):
        import csv, io, zipfile
        from scanner.screening_history import export_zip
        self.history.record(snapshot(version="first"), T+5000)
        self.history.record(snapshot(version="second"), T+5000)
        file=self.root/"compare.zip"
        export_zip(self.store.path,file)
        with zipfile.ZipFile(file) as z:
            self.assertIsNone(z.testzip())
            rows=list(csv.DictReader(io.StringIO(z.read("screening_results.csv").decode())))
            self.assertEqual({r["formula"] for r in rows},{"first","second"})
            self.assertEqual(len(rows),8)
            pairs=list(csv.DictReader(io.StringIO(z.read("matched_summary.csv").decode())))
            self.assertEqual(sum(int(r["matched_count"]) for r in pairs),4)
        self.assertEqual(len(self.history.recent_events(snapshot(version="first")["formula"],T+6000,targets_only=True)),0)

    def test_verified_archive_boundary_keeps_all_source_rows(self):
        import csv, io, zipfile
        from scanner.screening_history import export_zip
        self.history.record(snapshot(version="old"),T-1)
        self.history.record(snapshot(version="recent"),T)
        part, = export_zip(self.store.path,self.root/"old.zip",before=T)
        with zipfile.ZipFile(part) as z:
            rows = list(csv.DictReader(io.StringIO(z.read("screening_results.csv").decode())))
            self.assertEqual([r["formula"] for r in rows], ["old"]*4)
        with self.history.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM screening_results").fetchone()[0],8)

    def test_match_requires_same_decision_and_horizon(self):
        import csv, io, zipfile
        from scanner.screening_history import export_zip
        a, b, c = (snapshot(version=v) for v in "abc")
        b["formula"]["evaluation"] = dict(DEFAULT_POLICY, horizons=dict(DEFAULT_POLICY["horizons"], AVG=10))
        for data, at in ((a, T+5000), (b, T+5000), (c, T+5100)):
            self.history.record(data, at)
        file = self.root/"matched.zip"
        export_zip(self.store.path, file)
        with zipfile.ZipFile(file) as z:
            rows = list(csv.DictReader(io.StringIO(z.read("matched_summary.csv").decode())))
            self.assertEqual(sum(int(r["matched_count"]) for r in rows), 3)
            self.assertFalse(any(r["timeframe"] == "AVG" for r in rows))

    def test_sr_first_touch_is_separate_from_horizon_and_fixed_barriers(self):
        data = snapshot()
        row = data["rows"][0]
        row["sr"] = dict(reference=100, atr=1, support=[dict(price=99)], resistance=[dict(price=101)])
        row["mtfScore"]["average"] = 60
        for i, f in enumerate(row["mtfScore"]["frames"]["1m"]["factors"]):
            f["value"] = i / 3
        self.history.record(data, T+5000)
        entry = T + MINUTE
        for i in range(15):
            b = bar(entry+i*MINUTE, price=100, high=101.2, low=99.5)
            self.archive.put("kline_1m","BTCUSDT",[(b[6], b)],b[6]+1)
        reopened = ScreeningHistory(self.store.path, self.store.lock)
        self.assertEqual(reopened.resolve(self.archive,entry+15*MINUTE), 3)
        with reopened.db() as db:
            saved = {r["timeframe"]:r for r in db.execute("SELECT * FROM screening_results")}
        self.assertEqual(saved["AVG"]["sr_version"], "sr-v1")
        self.assertEqual(saved["AVG"]["sr_state"], "TARGET")
        self.assertEqual(saved["AVG"]["return_pct"], 0)
        self.assertEqual(saved["5m"]["sr_state"], "STOP")
        self.assertEqual(saved["5m"]["sr_tp"], 99)
        self.assertEqual(saved["5m"]["sr_sl"], 101)
        self.assertEqual(saved["5m"]["state"], "TIMEOUT")
        self.assertEqual(json.loads(saved["1m"]["indicator_values"]), [i/3 for i in range(6)])
        self.assertEqual(reopened.avg_counts(data["formula"]), {"TIMEOUT":1})

    def test_sr_rejects_bad_distance_and_entry_gap(self):
        from scanner.screening_history import sr_levels
        sr = dict(reference=100, atr=1, support=[dict(price=99)], resistance=[dict(price=101)])
        for invalid in (dict(support=[]),dict(atr=4),dict(atr=.1),dict(reference=100.3)):
            self.assertEqual(sr_levels(dict(sr,**invalid),"UP"), (None,None))
        data = snapshot()
        data["rows"][0]["sr"] = sr
        self.history.record(data,T+5000)
        b = bar(T+MINUTE)
        b[1] = 102
        self.archive.put("kline_1m","BTCUSDT",[(b[6],b)],b[6]+1)
        self.history.resolve(self.archive,T+2*MINUTE)
        with self.history.db() as db:
            r = db.execute("SELECT * FROM screening_results WHERE timeframe='1m'").fetchone()
            self.assertEqual(r["sr_state"], "ENTRY_GAP")
            self.assertEqual(r["entry_price"], 102)

    def test_legacy_ledger_upgrade_keeps_rows_and_does_not_invent_sr(self):
        from scanner.screening_history import EXTRA_COLUMNS, export_zip
        self.history.record(snapshot(),T+5000)
        with self.history.db() as db:
            db.execute("DROP TABLE screening_coverage")
            for column in EXTRA_COLUMNS:
                db.execute(f"ALTER TABLE screening_results DROP COLUMN {column}")
            original = [tuple(r) for r in db.execute("SELECT * FROM screening_results ORDER BY timeframe")]
        export_zip(self.store.path, self.root/"legacy.zip")
        h = ScreeningHistory(self.store.path,self.store.lock)
        with h.db() as db:
            rows = list(db.execute("SELECT * FROM screening_results ORDER BY timeframe"))
        self.assertEqual([tuple(r)[:len(original[0])] for r in rows], original)
        self.assertTrue(all(r["sr_version"] is None for r in rows))
        self.assertEqual(h.resolve(self.archive,T+GRACE+20*MINUTE), 2)

    def test_split_export_preserves_rows_headers_and_coverage(self):
        import csv, io, zipfile
        from scanner.screening_history import export_zip
        self.history.record(snapshot(),T+5000)
        with self.history.db() as db:
            db.executemany("""INSERT INTO screening_results
                (revision,symbol,timeframe,candle_time,observed_at,score,direction,
                 entry_at,due_at,state,indicator_values)
                SELECT revision,?,timeframe,candle_time,observed_at,score,direction,
                 entry_at,due_at,state,? FROM screening_results WHERE symbol='BTCUSDT' AND timeframe='1m'""",
                [(str(i),os.urandom(128).hex()) for i in range(600)])
        parts = export_zip(self.store.path, self.root/"split.zip", max_bytes=170000)
        self.assertGreater(len(parts),1)
        seen = set()
        for part in parts:
            self.assertLessEqual(part.stat().st_size,170000)
            with zipfile.ZipFile(part) as z:
                self.assertIsNone(z.testzip())
                if 'coverage.csv' in z.namelist():
                    coverage = next(csv.DictReader(io.StringIO(z.read('coverage.csv').decode())))
                    self.assertEqual(coverage['unavailable'], '1')
                for row in csv.DictReader(io.StringIO(z.read('screening_results.csv').decode())):
                    key = row['symbol'], row['timeframe']
                    self.assertNotIn(key, seen)
                    seen.add(key)
        self.assertEqual(len(seen),604)

    def test_fresh_start_no_legacy_rewrite(self):
        before = (self.root/"signals.sqlite3").read_bytes()
        folder=self.root/"fresh"
        initialize(folder)
        with self.assertRaises(RuntimeError):
            initialize(folder)
        validate_pair(folder)
        env=dict(os.environ, SCANNER_COMPACT="1", SCANNER_DB=str(folder/"signals.sqlite3"),
                 SCANNER_R10="1",SCANNER_R11="1",SCANNER_R12="1",SCANNER_OVERNIGHT="1")
        subprocess.run([sys.executable,"-c",
            "import app; assert app.HISTORY is None and app.WS_HISTORY is None and app.R12 is None and app.R10 is None; assert app.SCREEN_HISTORY and app.ARCHIVE"],
            env=env,check=True)
        self.assertEqual({p.name for p in folder.glob("*.sqlite3")},{"market.sqlite3","signals.sqlite3"})
        self.assertEqual((self.root/"signals.sqlite3").read_bytes(),before)
        (folder/"market.sqlite3").unlink()
        with self.assertRaises(RuntimeError):
            validate_pair(folder)
