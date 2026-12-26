"""Portable session report must respect the frozen data and event boundaries."""
import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from candle_recovery import AUDIT_SCHEMA
from export_lite import export
from r08_session import GOLD, MINUTE, portable_r08
from research.python_wasp.universe_v3 import GOLD as V3_GOLD


class PortableTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.path=self.root/'local.sqlite3'
        self.freeze=33*MINUTE
        self.runtime={'sessionStartMs':1000,'lastScanMs':110000,'matchingProcessStart':True,'commit':'test'}
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE events(id INTEGER PRIMARY KEY,symbol,direction,started_at,baseline_time,filter_id);
                CREATE TABLE research_snapshots(symbol,candle_time,recorded_at,payload,PRIMARY KEY(symbol,candle_time));
                CREATE TABLE market_observations(kind,symbol,source_ts,received_at,payload,PRIMARY KEY(kind,symbol,source_ts));
                INSERT INTO events VALUES(1,'A','UP',90000,59999,'R08_MULTI_CORE');
                INSERT INTO events VALUES(2,'A','DOWN',120000,59999,'R08_MULTI_CORE');
                INSERT INTO events VALUES(3,'A','UP',90000,500,'R08_MULTI_CORE');
                INSERT INTO events VALUES(4,'A','UP',90000,59999,'OTHER');
                INSERT INTO research_snapshots VALUES('A',59999,89000,'{"contractType":"PERPETUAL","underlyingType":"COIN"}');
            """)
            for i in range(1,32):
                start=i*MINUTE
                close=start+MINUTE-1
                # Decision minute excluded. First eligible minute ties. Late data is invisible.
                row=[start,100,112 if i==1 else 105,97,99,1,close,100,1,1,100,0]
                received=self.freeze+1 if i==20 else close+100
                db.execute("INSERT INTO market_observations VALUES('kline_1m','A',?,?,?)",
                           (close,received,json.dumps(row)))
            db.commit()

    def test_archive_limits_and_tag_eligibility(self):
        self.assertEqual(GOLD,V3_GOLD)
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True)) as db:
            data=portable_r08(db,self.runtime,self.freeze)
            self.assertEqual(len(data['events']),1)
            event=data['events'][0]
            self.assertEqual(event['horizons']['15']['touchMinute'],[1,1,None,None])
            self.assertEqual(event['horizons']['30'],'gapped')
            self.assertEqual(event['horizons']['60'],'pending')
            self.assertEqual(data['summary'][0]['ambiguous'],[1,1,0,0])
            self.assertEqual(data['summary'][0]['touch5ThenNegative'],1)
            self.assertEqual(data['path5Version'],1)
            self.assertEqual(data['summary'][0]['states5']['WICK_ONLY'],1)
            self.assertEqual(event['horizons']['15']['path5']['state'],'WICK_ONLY')
            self.assertEqual(data['summary'][0]['delayedObserved'],0)
            self.assertIsNone(data['summary'][0]['meanDelayedNetPct'])
            self.assertEqual(data['summary'][0]['first'],[0]*4)
            with self.assertRaises(ValueError):
                portable_r08(db,dict(self.runtime,matchingProcessStart=False),self.freeze)

    def test_daily_zip_is_self_contained_and_read_only(self):
        before=self.path.read_bytes()
        audit=dict(schema=AUDIT_SCHEMA,sessionId='session',startedMs=1000,
                   source={'commit':'test'},lastScan={'observedMs':110000})
        (self.root/'candle-recovery-session.json').write_text(json.dumps(audit))
        (self.root/'r10-heartbeat.json').write_text(json.dumps({'time':120,'started':1}))
        tables={'events','research_snapshots','market_observations'}
        with patch('export_lite.collect',return_value=({'schema':'test','unavailable':{}},tables)), \
                patch('export_lite.daily_continuity',return_value=[]):
            dest=export(self.path,self.root/'report.zip',daily_only=True,now=self.freeze)
            with zipfile.ZipFile(dest) as z:
                self.assertEqual(json.loads(z.read('manifest.json'))['r08SessionReach']['eventsAnalyzed'],1)
                self.assertEqual(json.loads(z.read('r08-session-reach.json'))['events'][0]['side'],'UP')
            (self.root/'r10-heartbeat.json').write_text(json.dumps({'time':120,'started':2}))
            dest=export(self.path,self.root/'mismatch.zip',daily_only=True,now=self.freeze)
            with zipfile.ZipFile(dest) as z:
                self.assertNotIn('r08-session-reach.json',z.namelist())
                self.assertIn('unavailable',json.loads(z.read('manifest.json'))['r08SessionReach'])
        self.assertEqual(before,self.path.read_bytes())
