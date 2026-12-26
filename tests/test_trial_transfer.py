import unittest,tempfile
from unittest.mock import patch
from research import trial_transfer as t
from research.trial_transfer import *
class Transfer(unittest.TestCase):
    def test_export(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);(r/'database').mkdir();p=r/'database/signals.sqlite3'
            with closing(sqlite3.connect(p)) as db:
                db.executescript("create table r12_feature_samples(symbol,cutoff,payload);create table r12_events(symbol,cutoff,payload);create table market_observations(kind,symbol,source_ts,received_at,payload);create table research_snapshots(symbol,recorded_at,candle_time,payload);create table ws_minute_snapshots(symbol,candle_time,observed_at,payload)")
                now=int(time.time()*1000)-500
                db.execute("insert into r12_feature_samples values('X',?,?)",(now,zlib.compress(b'{"features":{"spotCvdZ":0}}')))
                db.execute("insert into r12_events values('X',?,?)",(now,'{"spotMoneyFlow":1}'))
                db.execute("insert into ws_minute_snapshots values('X',?,?,?)",(now,now,'{"micro":{"spreadPct":0.1}}'))
                db.execute("insert into research_snapshots values('X',?,?,?)",(now,now,'{"researchCandidates":[]}'))
                for k,x in [('oi',{'sumOpenInterest':'0'}),('mark_funding',{'lastFundingRate':'0.01'}),('kline_1m',list(range(12)))]:
                    db.execute("insert into market_observations values(?,'BTCUSDT',?,?,?)",(k,now,now,js(x)))
                db.commit()
            before=p.read_bytes()
            with patch('builtins.print'):out=office(r)
            self.assertEqual(before,p.read_bytes())
            m=json.loads((out/'manifest.json').read_text())
            for k,f in [('oi','open_interest'),('mark_funding','funding_rate'),('r12_feature_samples','spotCvdZ'),('r12_events','spotMoneyFlow'),('ws_minute_snapshots','spread_bps')]:
                self.assertEqual(m['coverage'][k]['pct'][f],100)
            self.assertEqual(m['files']['candles_1m.csv']['rows'],1)
            self.assertLess(sum(x.stat().st_size for x in out.iterdir()),200000000)
            sink=Sink(out/'cap',.00001,[]);sink.put({'x':'y'*100});sink.f.close();self.assertTrue(sink.full)
    def test_resume(self):
        with tempfile.TemporaryDirectory() as d:
            b=io.BytesIO()
            with zipfile.ZipFile(b,'w') as z:z.writestr('x.csv','0,1,1,1,1,1,59999,1,1,1,1,0')
            raw=b.getvalue();job=Path(d),'BTCUSDT',date(1970,1,1),'klines'
            with patch.object(t,'get',side_effect=[hashlib.sha256(raw).hexdigest().encode(),raw]):
                self.assertEqual(daily(job)[1:],('ok',1439))
                self.assertEqual(daily(job)[1],'cached')
    def test_metrics_archive_url(self):
        with tempfile.TemporaryDirectory() as d:
            b=io.BytesIO()
            with zipfile.ZipFile(b,'w') as z:z.writestr('x.csv','create_time,symbol,sum_open_interest\n2026-12-20 00:00:00,BTCUSDT,123\n')
            raw=b.getvalue()
            job=Path(d),'BTCUSDT',date(2026,12,20),'metrics'
            url='https://data.binance.vision/data/futures/um/daily/metrics/BTCUSDT/BTCUSDT-metrics-2026-12-20.zip'
            with patch.object(t,'get',side_effect=[hashlib.sha256(raw).hexdigest().encode(),raw]) as get:
                self.assertEqual(daily(job)[1:],('ok',None))
                self.assertEqual([c.args[0] for c in get.call_args_list],[url+'.CHECKSUM',url])
                self.assertEqual(daily(job)[1],'cached')
    def test_backfill_by_kind(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'trial'/'backfill';(p/'funding').mkdir(parents=True)
            save(p/'active-usdt.json',{'symbols':['BTCUSDT']})
            save(p/'funding'/'BTCUSDT-1.json',[{'fundingRate':'0.001'}])
            def mock_daily(job):
                f,sym,day,kind=job
                return sym+('-1m-' if kind=='klines' else '-metrics-')+str(day)+'.zip','cached' if kind=='klines' else 'ERROR HTTP Error 404',0 if kind=='klines' else None
            with patch.object(t,'daily',side_effect=mock_daily),patch('builtins.print'):
                backfill(root,1)
            status=json.loads((p/'status-1.json').read_text())
            self.assertEqual(status['byKind'],{'klines':{'cached':1},'metrics':{'ERROR':1},'funding':{'cached':1}})
            self.assertEqual(status['recordedJobs'],3)
    def test_policy(self):
        c=dict(n=100,blocks=180,represented=24,pf20=1.1,net20=.1,ci_low=.01,q=.05)
        self.assertEqual(decision(dict(c,n=99)),'PARKIR_RARE')
        self.assertEqual(decision(dict(c,net10=.1,net20=-.1)),'STOP')
        self.assertEqual(len(shortlist([dict(c,name=x) for x in 'ABC'])),2)
