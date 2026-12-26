import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from export_lite import export, freeze_runtime
from export_source import select_latest, inspect
from missed_moves import write_audit_packet


class ExportSourceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.now=2_000_000

    def make_db(self, name, last, commit='abc', archive=True, heartbeat=True):
        folder=self.root/name
        folder.mkdir()
        path=folder/'signals.sqlite3'
        start=last-120_000
        with closing(sqlite3.connect(path)) as db:
            db.executescript('CREATE TABLE research_snapshots(recorded_at); CREATE TABLE market_observations(kind,source_ts,received_at);')
            if archive:
                db.execute('INSERT INTO research_snapshots VALUES(?)',(last-1000,))
                db.execute("INSERT INTO market_observations VALUES('kline_1m',?,?)",(last-60_000,last-30_000))
            db.commit()
        (folder/'candle-recovery-session.json').write_text(json.dumps(dict(schema='candle-recovery-session-v1',
            sessionId=name,startedMs=start,lastScan={'observedMs':last},source={'commit':commit})))
        (folder/'r10-heartbeat.json').write_text(json.dumps(dict(time=last/1000,started=(start if heartbeat else start-1000)/1000)))
        return path

    def test_select_newest_verified_read_only(self):
        first=self.make_db('old',800_000)
        latest=self.make_db('new',1_800_000)
        before=latest.read_bytes()
        with patch('export_source.candidates',return_value=[first,latest]):
            self.assertEqual(select_latest(self.root,self.now,freeze_runtime,lambda _:None),(latest,('new','abc')))
        self.assertEqual(before,latest.read_bytes())
        self.assertFalse((latest.parent/'signals.sqlite3-wal').exists())

    def test_no_silent_fallback_to_older_db(self):
        first=self.make_db('old',800_000)
        for name,kwargs in [('unknown',{'commit':None}),('empty',{'archive':False}),('heartbeat',{'heartbeat':False})]:
            newer=self.make_db(name,1_800_000,**kwargs)
            self.assertFalse(inspect(newer,self.now,freeze_runtime)['valid'])
            with patch('export_source.candidates',return_value=[first,newer]):
                with self.assertRaisesRegex(RuntimeError,'Newest session ambiguous or unverified'):
                    select_latest(self.root,self.now,freeze_runtime,lambda _:None)

    def test_duplicate_session_is_ambiguous(self):
        first=self.make_db('first',1_800_000)
        second=self.make_db('second',1_800_000)
        with patch('export_source.candidates',return_value=[first,second]):
            with self.assertRaisesRegex(RuntimeError,'ambiguous'):
                select_latest(self.root,self.now,freeze_runtime,lambda _:None)

    def test_session_change_aborts_before_export(self):
        db=self.make_db('new',1_800_000)
        dest=self.root/'refused.zip'
        before=db.read_bytes()
        with self.assertRaisesRegex(RuntimeError,'session changed'):
            export(db,dest,now=self.now,expected_session=('different','abc'))
        self.assertFalse(dest.exists())
        self.assertEqual(before,db.read_bytes())

    def test_packet_reuses_saved_replay_and_flags_unverified(self):
        archive=self.root/'report.zip'
        output=self.root/'report-AUDIT.json'
        with zipfile.ZipFile(archive,'w') as z:
            z.writestr('manifest.json',json.dumps({'runtimeSnapshot':{'lastScanMs':self.now-600_000}}))
            z.writestr('detail/manifest.json',json.dumps(dict(snapshotMs=self.now,sections={'r12':{'rows':0}},
                missedMoves={'file':'detail/missed_moves.json'})))
            z.writestr('detail/missed_moves.json',json.dumps(dict(schema='scalp-radar-missed-moves-v1',snapshotMs=self.now,
                status='ok',groups=[],steadySession={'status':'unavailable'})))
        with patch('missed_moves.census',side_effect=AssertionError('must reuse stored replay')):
            evidence=write_audit_packet(archive,output)
            self.assertEqual(evidence['status'],'unverified_session')
            self.assertEqual(evidence['lastScanAgeMinutes'],10)
            self.assertEqual(evidence['r12Rows'],0)
            with self.assertRaises(FileExistsError):
                write_audit_packet(archive,output)
            self.assertEqual(json.loads(output.read_text())['evidence'],evidence)
