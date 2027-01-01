import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from scanner import forward as f, momentum as m
from scanner.screening_history import ScreeningHistory
from market_archive import MarketArchive
from stream_engine import StreamEngine
from spot_flow import swing_symbols
from tests.test_experimental import bars, NOW
from tests.test_compact_storage import bar
from tools import start_fresh

M=m.M
T=NOW//M*M
CONF=json.loads(m.old.CONFIG.read_text())
REG=m.registry(CONF)

class PaperTest(unittest.TestCase):
    def setUp(self):
        self.form=REG['B']
        self.row=dict(symbol='BTCUSDT',state='LONG',tp=3,sl=1.5,horizon=60,zone=[99,101],reason='OK')
        self.e=f.episode(self.row,self.form,T+8000,True)
        self.enter=T+M

    def test_badges_only_count_fresh_entry_signals_per_version(self):
        p=object.__new__(f.Paper)
        p.main={'futures':'B','spot':'S1'}
        p.streams={k:StreamEngine() for k in p.main}
        p.formulas=REG;p.codes=['B','S1'];p.cut=T+2*M;p.error=None
        now=T+9000
        for stream in p.streams.values():stream.quotes['BTCUSDT']=(101,now)
        row=dict(self.row,episode=self.e)
        p.views={'B':dict(decision=now,rows=[row,row]),
                 'S1':dict(decision=now,rows=[dict(self.row,state='BELI')])}
        counts=lambda t:[len(v) for v in p.nav_deadlines(t).values()]
        self.assertEqual(counts(now),[1,1,2])
        self.assertEqual(counts(now+10000),[0,0,0])
        for change in [dict(state='PANTAU'),dict(state='WAIT'),dict(incomplete=True),dict(episode=None)]:
            with patch.dict(row,change):self.assertEqual(counts(now),[0,1,1])
        for change in [dict(invalidAt=now),dict(expires=now),dict(next=now),dict(state='OPEN'),dict(version='old')]:
            with patch.dict(self.e,change):self.assertEqual(counts(now),[0,1,1])
        for q in [(102,now),(100,now+1),(float('nan'),now)]:
            with patch.dict(p.streams['futures'].quotes,BTCUSDT=q):self.assertEqual(counts(now),[0,1,1])
        with patch.dict(self.e,decision=now+1):self.assertEqual(counts(now),[0,1,1])
        p.cut=now
        self.assertEqual(counts(now),[1,1,1])
        p.views['S1']['decision']=now-90001
        self.assertEqual(counts(now),[1,0,0])

    def test_first_touch(self):
        t=self.enter
        for hi,lo,state in [(104,99,'TP_FIRST'),(102,98,'SL_FIRST'),(104,98,'AMBIGUOUS')]:
            e=copy.deepcopy(self.e)
            f.settle(e,{t:(t+M+1,bar(t,101,hi,lo))},t+M+2)
            self.assertEqual(e['state'],state)
            self.assertIsNone(e.get('netPct'))

    def test_causal_and_invalid(self):
        t=self.enter
        f.settle(self.e,{t:(t+M+100,bar(t))},t+M+99)
        self.assertEqual(self.e['state'],'WAIT_ENTRY')
        f.invalidate(self.e,dict(state='SHORT',reason='flip'),t-1)
        self.assertEqual(self.e['state'],'CANCELLED')
        e=f.episode(self.row,self.form,T+5,True)
        f.settle(e,{t:(t+M+1,bar(t,100,101,99))},t+M+2)
        f.invalidate(e,dict(state='SHORT',reason='flip'),t+M+3)
        self.assertEqual(e['state'],'OPEN')
        self.assertEqual(e['plan']['state'],'LONG')
        f.settle(e,{t+M:(t+2*M+1,bar(t+M,99,100,98))},t+2*M+2)
        self.assertEqual(e['state'],'SL_FIRST')
        self.assertEqual(f.gross(e),-1.5)

    def test_gap_and_unfilled(self):
        t=self.enter
        f.settle(self.e,{},t+7*M)
        self.assertEqual(self.e['state'],'MISSING')
        self.row['zone']=[101,102]
        e=f.episode(self.row,self.form,T+5,True)
        f.settle(e,{t:(t+M+1,bar(t))},t+M+2)
        self.assertEqual(e['state'],'UNFILLED')

    def test_watch(self):
        w=f.watch(dict(symbol='TEST',state='PANTAU'),self.form,T+100)
        t=w['start']
        f.track(w,{t:(t+M+1,bar(t))},t+M+2)
        self.assertEqual(w['side'],'UP')
        self.assertNotIn('entry',w)
        self.assertGreater(w['leadToTouchMs'],0)

    def test_registry(self):
        self.assertEqual(len({v['id'] for v in REG.values()}),8)
        self.assertEqual(len({v['name'] for v in REG.values()}),8)
        for v in REG.values():
            self.assertEqual(len(v['slots']),6)
            self.assertEqual(sum(i['weight'] for i in v['slots']),100)

    def test_cache(self):
        s=StreamEngine();s.set_symbols({'BTCUSDT'})
        seq=bars('5m',count=36);s.seed('BTCUSDT','5m',seq,NOW)
        w=m.Windows('x',limit=2)
        read=lambda:w.frame(s,'futures','BTCUSDT','5m',36,NOW)
        frame=read()
        self.assertIsNotNone(frame)
        self.assertIs(read(),frame)
        seq[-1][4]+=.01
        self.assertIsNot(read(),frame)
        self.assertIsNone(w.frame(s,'futures','BTCUSDT','5m',36,NOW-1))
        self.assertEqual(w.hits,1)

    def test_hour_cache_and_trend_invalidation(self):
        stream=StreamEngine()
        stream.set_symbols({'BTCUSDT'})
        seq=bars('1h',count=220)
        stream.seed('BTCUSDT','1h',seq,NOW)
        w=m.Windows('test')
        trend=lambda:w.trend(stream,'BTCUSDT','1h',NOW)
        self.assertEqual(trend(),'BULLISH')
        self.assertEqual(trend(),'BULLISH')
        self.assertEqual(w.hits,1)
        seq[-1][2]=seq[-1][3]-2
        self.assertIsNone(trend())

    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/'signals.sqlite3').touch()
            h=ScreeningHistory(Path(tmp)/'signals.sqlite3',threading.RLock())
            a=MarketArchive(Path(tmp)/'market.sqlite3',threading.RLock())
            st=StreamEngine()
            config=copy.deepcopy(CONF);config['paper']['until']='2027-01-16T00:00:00+07:00'
            paper=f.Paper(h,a,st,config=config)
            paper.cut=NOW+2000
            for market,feed in paper.streams.items():
                feed.set_symbols({'BTCUSDT'})
                feed.quotes['BTCUSDT']=(101,NOW-100)
                for tf,n in (m.SPOT if market=='spot' else REG['V1']['windows']).items():
                    feed.seed('BTCUSDT',tf,bars(tf,count=n),NOW)
                with patch('scanner.forward.time.time',return_value=NOW/1000):
                    paper.tick(market,NOW)
            data=paper.dashboard('experimental',NOW)
            self.assertEqual(len(data['boards']),8)
            self.assertTrue(all(b['scored']==1 for b in data['boards']),data)
            self.assertEqual(paper.dashboard('futures',NOW)['boards'][0]['formula']['code'],'B')
            self.assertTrue(all(b['closed'] for b in paper.dashboard('experimental',NOW+2000)['boards'][:6]))
            with h.db() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM paper_ticks').fetchone()[0],1)
                self.assertEqual(db.execute('SELECT count(*) FROM screening_formulas').fetchone()[0],8)

    def test_spot_crypto(self):
        syms=['XAU','ETH','XAUT','PAXG']
        self.assertEqual(swing_symbols(dict(symbols=[dict(symbol=k+'USDT',baseAsset=k,quoteAsset='USDT',
            status='TRADING',isSpotTradingAllowed=True) for k in syms])),{'ETHUSDT'})

    def test_home_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp).resolve()/'home';home.mkdir()
            (home/'signals.sqlite3').write_bytes(b'not ours')
            with patch.object(start_fresh,'HOME',home):
                with self.assertRaises((RuntimeError,OSError)):start_fresh.home_folder()
            self.assertEqual((home/'signals.sqlite3').read_bytes(),b'not ours')
