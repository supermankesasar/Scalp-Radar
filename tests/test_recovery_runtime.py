"""Recovery regressions derived from the 17 Dec Windows session."""
import json
import sqlite3
import tempfile
import threading
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

import app
from candle_recovery import RecoveryAudit, RecoveryPacer, RepairQueue, repair_window
from export_lite import export
from market_archive import MarketArchive
from stream_engine import StreamEngine, TF, close_at, stream_groups


NOW = 1_800_000_016_000
END = close_at(NOW-15000, TF['5m'])


def row(t, tf='5m'):
    return [t-TF[tf]+1,'100','101','99','100','5',t,'500',4,'2','200','0']


class RuntimeRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.e = StreamEngine()
        self.e.set_symbols({'AAA','BBB'})

    def test_776_symbols_no_duplicate_candle_subscriptions(self):
        symbols = {'C%dUSDT'%i for i in range(776)}
        lanes = [g for g in stream_groups(symbols) if g[1]=='candles']
        actual = [x for g in lanes for x in g[3]]
        expected = {s.lower()+'@kline_'+tf for tf in TF for s in symbols}
        self.assertEqual(set(actual), expected)
        self.assertEqual(len(actual), len(expected))
        self.assertLessEqual(max(len(g[3]) for g in lanes), 180)

    def test_partial_startup_archive_restored_before_network_and_no_backdating(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = MarketArchive(Path(tmp)/'test.sqlite',threading.RLock())
            stamps = [END-300000*i for i in range(5,309)]
            a.put('kline_5m','AAA',[(t,row(t)) for t in stamps],NOW-100)
            with patch.object(app,'STREAM',self.e),patch.object(app,'ARCHIVE',a), \
                    patch.object(app.time,'time',return_value=NOW/1000), \
                    patch.object(app,'request_market',side_effect=AssertionError('unexpected network')):
                self.assertEqual(app.local_seed_pass(['AAA'],NOW), (0,[]))
            s = self.e.window_status('AAA','5m',309,NOW-15000,NOW)
            self.assertEqual((s['reason'],s['missingCount'],s['archiveLate']),('TAIL_GAP',5,304))
            self.assertEqual(self.e.candle_origins['AAA','5m'][stamps[0]],('archive',NOW,NOW-100))
            self.assertIsNone(self.e.receipt('AAA','5m',stamps[0]))
            self.assertEqual(self.e.window_status('AAA','5m',309,NOW-15000,NOW-1)['missingCount'],309)

    def test_non_5m_data_and_archive_arrival_are_causal(self):
        for tf in ('1m','15m','1h','4h'):
            cut = close_at(NOW-15000,TF[tf])
            self.e.seed('AAA',tf,[row(cut,tf)],NOW+20,source='rest')
            self.assertIsNone(self.e.candles('AAA',tf,1,NOW-15000,observed_at=NOW))
            self.assertEqual(self.e.window_status('AAA',tf,1,NOW-15000,NOW)['reason'],'NO_BARS')
            self.assertIsNotNone(self.e.candles('AAA',tf,1,NOW-15000,observed_at=NOW+20))
        self.e.seed('AAA','5m',[row(END-i*300000) for i in range(1,309)],NOW)
        a=Mock()
        a.cached_range.return_value=[(row(END),NOW-1)]
        fetch=Mock()
        result=repair_window(self.e,a,fetch,'AAA',NOW,lambda:NOW+30)
        fetch.assert_not_called()
        self.assertEqual(result['remaining'],0)
        self.assertIsNone(self.e.candles('AAA','5m',1,NOW-15000,observed_at=NOW))

    def test_rate_limits_and_delayed_recheck(self):
        p=RecoveryPacer()
        guard=Mock()
        state={'limit1m':2400,'weight1m':20,'observedAt':100.,'cooldownSeconds':0}
        guard.status.return_value=state
        t=[100.]
        stop=Mock()
        stop.is_set.return_value=False
        def advance(seconds):
            t[0]+=seconds
            return False
        stop.wait.side_effect=advance
        params={'interval':'5m','limit':1}
        with patch('candle_recovery.time.monotonic',side_effect=lambda:t[0]), \
                patch('candle_recovery.time.time',side_effect=lambda:t[0]):
            self.assertTrue(p.reserve(params,guard,stop,lambda:True))
            self.assertFalse(p.reserve(params,guard,stop,lambda:False))
            self.assertAlmostEqual(t[0]-100.,1/6)
            state['weight1m']=1799
            self.assertFalse(p.reserve(params,guard,stop,lambda:True))
            state['weight1m']=20
            state['cooldownSeconds']=45
            self.assertFalse(p.reserve(params,guard,stop,lambda:True))
            state['cooldownSeconds']=0
            state['observedAt']=50.
            self.assertTrue(p.reserve(params,guard,stop,lambda:True))
            self.assertAlmostEqual(p.next_start-t[0],.8)
            state['limit1m']=20
            params['limit']=309
            self.assertFalse(p.reserve(params,guard,stop,lambda:True))
            t[0]+=61
            self.assertTrue(p.reserve(params,guard,stop,lambda:True))
        self.assertEqual([p.weight(n) for n in (1,99,100,499,500,1000,1001,1500)], [1,1,2,2,5,5,10,10])
        self.assertEqual(p.snapshot()['weight'],4)
        self.assertEqual(p.snapshot()['minuteDeferred'],1)

    def test_busy_symbol_exclusion_and_late_ws_fill_cancel_request(self):
        q=RepairQueue()
        candidates={s:{'reason':'TAIL_GAP','missingCount':1} for s in self.e.symbols}
        self.assertEqual(q.choose(candidates,123,{'AAA'}),'BBB')
        self.assertIsNone(q.choose(candidates,123,self.e.symbols))
        p=RecoveryPacer()
        self.e.seed('AAA','5m',[row(END)],NOW,source='rest')
        with patch.object(app,'STREAM',self.e),patch.object(app,'RECOVERY_PACER',p), \
                patch.object(app,'request_market') as request:
            result=app.paced_recovery_request({'symbol':'AAA','interval':'5m','limit':1,
                                               'startTime':END-299999,'endTime':END})
            self.assertIsNone(result)
            request.assert_not_called()
            self.assertEqual(p.snapshot()['alreadyFilled'],1)

    def test_real_scheduler_overlaps_io_without_duplicate_work(self):
        self.e.set_symbols({'AAA','BBB','CCC'})
        for s in self.e.symbols:
            self.e.seed(s,'5m',[row(END-300000*i) for i in range(1,309)],NOW)
        guard=Mock()
        guard.status.return_value={'limit1m':2400,'weight1m':10,'observedAt':NOW/1000,'cooldownSeconds':0}
        pacer=RecoveryPacer()
        arrived=threading.Barrier(3,timeout=5)
        calls=[]
        def reply(endpoint,params,ttl):
            calls.append((params['symbol'],params['limit'],ttl))
            arrived.wait()
            return [row(END)]
        with tempfile.TemporaryDirectory() as tmp:
            audit=RecoveryAudit(Path(tmp)/'session.json',{'commit':'test'},NOW)
            complete=threading.Event()
            def record(symbol,result,at):
                audit.repair(symbol,result,at)
                if len(audit.repairs)==3:complete.set()
            with patch.object(app,'STREAM',self.e),patch.object(app,'ARCHIVE',None), \
                    patch.object(app,'RUNTIME',None),patch.object(app,'RECOVERY_PACER',pacer), \
                    patch.object(app,'RECOVERY_AUDIT',Mock(repair=record)),patch.object(app,'REST_GUARD',guard), \
                    patch.object(app.time,'time',return_value=NOW/1000), \
                    patch.object(app,'request_market',side_effect=reply),ThreadPoolExecutor(max_workers=1) as pool:
                worker=pool.submit(app.five_minute_recovery_loop)
                try:
                    finished=complete.wait(8)
                finally:
                    self.e.stop.set()
                worker.result(timeout=5)
                self.assertTrue(finished)
                self.assertEqual(sorted(calls),[(s,1,0) for s in ('AAA','BBB','CCC')])
                self.assertEqual(audit.data['repairTotals']['restUsed'],3)
                self.assertEqual(audit.data['repairTotals']['errors'],0)
                self.assertEqual(pacer.snapshot()['5m'],3)

    def test_early_and_invalid_finals_are_diagnostic_only(self):
        event={'e':'kline','s':'AAA','k':dict(i='5m',x=True,t=END-299999,T=END,
            o='100',h='101',l='99',c='100',v='5',q='500',n=4,V='2',Q='200')}
        self.e.ingest(event,END-10)
        event['k']['s']='BBB'
        self.e.ingest(event,END+2)
        self.assertIsNone(self.e.receipt('AAA','5m',END))
        self.assertIsNone(self.e.candles('AAA','5m',1,END+50))
        event['k']['s']='AAA'
        self.e.ingest(event,END+3)
        self.e.ingest(event,END+4)
        self.assertEqual(dict(self.e.final_counts['5m']),
                         {'beforeLocalClose':1,'invalid':1,'timely':1,'duplicate':1})

    def test_unfillable_context_does_not_spend_requests(self):
        self.e.set_listing_times({'AAA':END-60000})
        a=Mock()
        with patch.object(app,'STREAM',self.e),patch.object(app,'ARCHIVE',a), \
                patch.object(app.time,'time',return_value=NOW/1000), \
                patch.object(app,'request_market') as request:
            app.seed_other_windows('AAA',{}, {})
            request.assert_not_called()
            a.cached_range.assert_not_called()
            self.assertEqual(self.e.window_status('AAA','4h',229,NOW-15000,NOW)['reason'],'LISTING_TOO_YOUNG')

    def test_export_freezes_session_before_sql_and_rejects_future_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            db=root/'db.sqlite'
            with closing(sqlite3.connect(db)) as conn:
                conn.execute('CREATE TABLE marker(x INT)')
            path=root/'candle-recovery-session.json'
            before=RecoveryAudit(path,{'commit':'old'},NOW-1000)
            before.start()
            after=RecoveryAudit(path,{'commit':'new'},NOW+1000)
            def restart(message):
                after.start()
            export(db,root/'test.zip',now=NOW,notify=restart,complete=True,daily_only=True)
            with zipfile.ZipFile(root/'test.zip') as z:
                self.assertEqual(json.loads(z.read(path.name))['source']['commit'],'old')
                self.assertEqual(json.loads(z.read('manifest.json'))['runtimeSnapshot']['commit'],'old')
            self.assertEqual(json.loads(path.read_bytes())['source']['commit'],'new')
            export(db,root/'future.zip',now=NOW,complete=True,daily_only=True)
            with zipfile.ZipFile(root/'future.zip') as z:
                self.assertNotIn(path.name,z.namelist())
                self.assertIn(path.name,json.loads(z.read('manifest.json'))['omittedDetails'])
