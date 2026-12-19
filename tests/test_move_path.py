"""Rolling market observations and paper R08 lifecycle stay separate."""
import json
import shutil
import subprocess
import threading
import unittest
from decimal import Decimal
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

import app
from move_path import MINUTE, MoveWatch, path5, prices
from stream_engine import StreamEngine


END=1_800_000_000_000-1
NOW=END+16000
META={'AAAUSDT':{'contractType':'PERPETUAL','underlyingType':'COIN'},
      'XAUUSDT':{'contractType':'TRADIFI_PERPETUAL','underlyingType':'COMMODITY'},
      'ETFTUSDT':{'contractType':'TRADIFI_PERPETUAL','underlyingType':'EQUITY'}}


def bars(changes):
    values=[100]*(15-len(changes))+changes
    return [[END-(15-i)*MINUTE+1,'100',str(max(p,100)),str(min(p,100)),str(p),'1',
             END-(14-i)*MINUTE,'100',3,'1','100','0'] for i,p in enumerate(values)]


class PathTests(unittest.TestCase):
    def test_wick_is_not_confirmation(self):
        rows=bars([100])
        rows[-2][2]='105'
        rows[-2][3]='95'
        for side in ('UP','DOWN'):
            p=path5(prices(rows,END,15),side)
            self.assertEqual(p['state'],'WICK_ONLY')
            self.assertEqual(p['touchMinute'],14)
            self.assertEqual(p['closes'],0)
            self.assertIsNone(p['confirmationMinute'])
            self.assertIsNone(p['delayedNetPct'])

    def test_exact_end_run_and_recovery_after_interruption(self):
        cases=[([105,104,105],'BRIEF',None,1),([105,105,104],'FADED',14,0),
               ([105,105,104,105],'FADED',13,1),([105,105,99,105,105],'HELD',12,2),
               ([105,105],'HELD',15,2)]
        for closes,state,confirm,streak in cases:
            for side in ('UP','DOWN'):
                path=prices(bars(closes if side=='UP' else [200-x for x in closes]),END,15)
                p=path5(path,side)
                self.assertEqual((p['state'],p['confirmationMinute'],p['currentRun']),(state,confirm,streak))
                if confirm is None or confirm>=14:
                    self.assertIsNone(p['delayedNetPct'])
        tiny=[(Decimal('.0000100'),Decimal('.0000105'),Decimal('.0000099'),Decimal('.0000105'))]*2
        self.assertEqual(path5(tiny,'UP')['state'],'HELD')
        self.assertIsNone(path5(tiny,'DOWN'))

    def test_delayed_cost_uses_open_after_a_full_minute(self):
        # Confirmation at close of minute 12. Ignore the open of minute 13.
        rows=bars([105,105,110,104,102])
        rows[-3][1]='109'
        rows[-2][1]='101'
        p=path5(prices(rows,END,15),'UP')
        self.assertEqual(p['confirmationMinute'],12)
        self.assertEqual(p['delayedNetPct'],round(100/101-.2,6))
        down=bars([95,95,90,98,99])
        self.assertEqual(path5(prices(down,END,15),'DOWN')['delayedNetPct'],.8)

    def test_incomplete_corrupt_and_out_of_order_are_not_flat_paths(self):
        rows=bars([107,105])
        self.assertIsNone(prices(rows[1:],END,15))
        self.assertIsNone(prices(rows[::-1],END,15))
        self.assertIsNone(prices([rows[1]]+rows[1:],END,15))
        rows[-1][4]='NaN'
        self.assertIsNone(prices(rows,END,15))


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.e=StreamEngine()
        self.e.set_symbols(META)
        self.w=MoveWatch()
        self.w.set_market(META)
        self.e.seed('AAAUSDT','1m',bars([105,106]),NOW,source='rest')
        self.e.seed('XAUUSDT','1m',bars([94,94]),NOW+1,source='rest')

    def test_coverage_observation_cutoff_and_expiry(self):
        d=self.w.snapshot(self.e,15,NOW)
        self.assertEqual((d['universe'],d['focus'],d['ready'],d['incomplete']),(3,2,1,1))
        self.assertEqual((d['moves'][0]['state'],d['moves'][0]['side']),('HELD','UP'))
        self.assertEqual(self.w.snapshot(self.e,15,NOW+10000)['ready'],2)
        self.assertEqual(self.w.snapshot(self.e,30,NOW)['ready'],0)
        self.assertEqual(self.w.snapshot(self.e,15,NOW+MINUTE)['moves'],[])
        self.assertEqual(self.w.snapshot(self.e,15,NOW-1)['ready'],0)
        self.w.set_market({'XAUUSDT':META['XAUUSDT']})
        self.assertEqual(self.w.snapshot(self.e,15,NOW+5)['moves'][0]['side'],'DOWN')
        self.assertIsNone(self.e.receipt('XAUUSDT','1m',END))

    def test_endpoint_validates_horizon_and_never_fetches(self):
        srv=ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
        thread=threading.Thread(target=srv.serve_forever,daemon=True)
        with patch.object(app,'STREAM',self.e),patch.object(app,'MOVE_WATCH',self.w), \
                patch.object(app,'request_market',side_effect=AssertionError('external request')):
            thread.start()
            try:
                url='http://127.0.0.1:%d/api/movement/held'%srv.server_port
                with urlopen(url,timeout=3) as response:
                    self.assertEqual(json.load(response)['minutes'],30)
                for value in ('','0','15&minutes=30','20'):
                    with self.assertRaises(HTTPError) as exc:
                        urlopen(url+'?minutes='+value,timeout=3)
                    self.assertEqual(exc.exception.code,400)
                with patch.object(app,'STREAM',None),urlopen(url,timeout=3) as response:
                    self.assertFalse(json.load(response)['enabled'])
            finally:
                srv.shutdown()
                srv.server_close()
                thread.join()

    @unittest.skipUnless(shutil.which('node'), 'Node is optional on a Python-only installation')
    def test_dashboard_contract(self):
        subprocess.run([shutil.which('node'),str(Path(__file__).with_name('move_watch_ui.mjs'))],
                       check=True,timeout=20)
