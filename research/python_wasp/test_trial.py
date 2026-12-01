import json
from pathlib import Path
import tempfile
import unittest
import ccxt
from .data import fixture
from .trial import sample, cooldown_seconds, TrialState, make_handler
from http.server import ThreadingHTTPServer

class Fake:
    def fetch(self,symbol,timeframe):
        rows,cutoff=fixture(timeframe)
        return rows,cutoff,{"source":"SYNTHETIC_FIXTURE","exchange":"fixture","symbol":symbol}

class TrialTest(unittest.TestCase):
    def test_record(self):
        event,delay=sample(Fake(),"fixture","BTC",1)
        self.assertEqual(event["status"],"OK")
        self.assertEqual(delay,0)
        self.assertFalse(event["snapshot"]["signalAvailable"])
        with tempfile.TemporaryDirectory() as folder:
            state=TrialState(Path(folder))
            state.record(event)
            self.assertEqual(state.status()["counts"],{"OK":1})
            self.assertEqual(json.loads((Path(folder)/"trial.jsonl").read_text()),event)
            server=ThreadingHTTPServer(("127.0.0.1",0),make_handler(state))
            server.server_close()
    def test_cooldown(self):
        self.assertEqual(cooldown_seconds(ccxt.RateLimitExceeded("429")),300)
        self.assertEqual(cooldown_seconds(ccxt.PermissionDenied("403")),3600)
        self.assertEqual(cooldown_seconds(ccxt.NetworkError("timeout")),60)
        class Broken:
            def fetch(self,*args):raise ccxt.RateLimitExceeded("test")
        event,delay=sample(Broken(),"mexc","BTC",1)
        self.assertEqual((event["status"],delay),("ERROR",300))
