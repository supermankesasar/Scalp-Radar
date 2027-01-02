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

    def live_episode(self):
        return f.episode(self.row,self.form,T+8000,False)

    def test_live_outcome_has_no_deadline_and_waits_for_gap(self):
        t=self.enter
        e=self.live_episode()
        data={t+i*M:(t+(i+1)*M+1,bar(t+i*M,100,101,99)) for i in range(240)}
        f.settle(e,data,t+240*M+1)
        self.assertEqual((e['state'],e['next']),('OPEN',t+240*M))
        f.settle(e,{},t+247*M)
        self.assertEqual((e['state'],e['gapAt']),('OPEN',t+240*M))
        # A later TP cannot skip the missing minute.
        q=t+241*M
        f.settle(e,{q:(q+M+1,bar(q,104,104,100))},q+M+1)
        self.assertEqual(e['next'],t+240*M)
        f.settle(e,{t+240*M:(q+1,bar(t+240*M,100,101,99)),
                    q:(q+M+1,bar(q,104,104,100))},q+M+1)
        self.assertEqual(e['tp1']['price'],103)
        self.assertNotIn('gapAt',e)
        self.assertEqual(e['state'],'OPEN')

    def test_recovery_job_only_resolves_exact_gap(self):
        from concurrent.futures import Future
        t=self.enter;e=self.live_episode()
        f.settle(e,{t:(t+M+1,bar(t,100,101,99))},t+M+1)
        now=t+10*M
        f.settle(e,{},now)
        self.assertEqual(e['gapAt'],t+M)
        # A completed native request can supply the exact missing bar.
        p=object.__new__(f.Paper);p.events={(e['version'],e['symbol']):e}
        pending=Future();g=t+M
        pending.set_result({g:(now-1,bar(g,98,101,98))})
        p.gap_job=(e['id'],g,pending)
        p.recover_gap(e,now,None)
        self.assertEqual(e['state'],'SL_FIRST')
        self.assertIsNone(p.gap_job)
        self.assertEqual(e['lastRecovery']['bars'],1)

    def test_legacy_experiment_still_times_out(self):
        t=self.enter
        data={t+i*M:(t+(i+1)*M+1,bar(t+i*M,100,101,99)) for i in range(61)}
        f.settle(self.e,data,t+61*M+1)
        self.assertEqual(self.e['state'],'TIMEOUT')

    def test_tp1_continuation_is_one_episode_and_original_success_is_preserved(self):
        t=self.enter;e=self.live_episode();now=t+M+1
        f.settle(e,{t:(now,bar(t,104,104,99))},now)
        self.assertEqual(e['state'],'OPEN')
        self.assertTrue(f.waiting_continuation(e))
        original=copy.deepcopy(e['plan'])
        first=copy.deepcopy(e['tp1'])
        self.assertEqual(first['price'],103)
        f.resolve_continuation(e,dict(state='WAIT',incomplete=True),now)
        self.assertTrue(f.waiting_continuation(e))
        row=dict(state='LONG',quoteAt=now,observedAt=now,livePrice=104,score=90,
                 continuation=True,tp=3,sl=1.5)
        f.resolve_continuation(e,row,now)
        self.assertEqual(e['state'],'OPEN')
        self.assertAlmostEqual(e['follow']['target'],107.12)
        self.assertEqual(e['plan'],original)
        self.assertEqual(e['tp1'],first)
        t=e['next'];b=bar(t,108,108,103);b[1]=104
        f.settle(e,{t:(t+M+1,b)},t+M+1)
        self.assertEqual((e['state'],e['follow']['state']),('TP_FIRST','TP_LANJUTAN'))
        self.assertEqual(f.gross(e),3)
        self.assertEqual(e['tp1'],first)

    def test_tp1_continuation_confirmed_reverse_preserves_tp(self):
        t=self.enter;e=self.live_episode();now=t+M+1
        f.settle(e,{t:(now,bar(t,104,104,99))},now)
        row=dict(state='LONG',quoteAt=now,observedAt=now,livePrice=104,score=90,
                 continuation=True,tp=3,sl=1.5,reason='valid')
        f.resolve_continuation(e,row,now)
        f.resolve_continuation(e,dict(row,state='WAIT',incomplete=True),now)
        self.assertEqual(e['state'],'OPEN')
        f.resolve_continuation(e,dict(row,state='SHORT'),now)
        self.assertEqual((e['state'],e['follow']['state']),('TP_FIRST','INVALIDATED'))
        self.assertEqual(f.gross(e),3)

    def test_open_ended_episode_lock_survives_restart(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/'signals.sqlite3';db.touch()
            h=ScreeningHistory(db,threading.RLock())
            a=MarketArchive(Path(d)/'market.sqlite3',threading.RLock())
            config=copy.deepcopy(CONF);config['paper']['main']['futures']='B'
            p=f.Paper(h,a,StreamEngine(),home=True,config=config)
            e=self.live_episode();t=self.enter
            f.settle(e,{t:(t+M+1,bar(t,100,101,99))},t+M+1)
            with h.db() as conn:
                conn.execute('INSERT INTO paper_events VALUES(?,?,?,?,?,?)',
                             (e['id'],e['version'],e['symbol'],e['decision'],e['state'],f.encode(e)))
            restarted=f.Paper(h,a,StreamEngine(),home=True,config=config)
            self.assertEqual(restarted.events[e['version'],e['symbol']],e)
            self.assertEqual(restarted.dashboard('futures',t+100*M)['boards'][0]['tracking'][0]['id'],e['id'])

    def test_first_touch_both_is_ambiguous(self):
        e=self.live_episode();t=self.enter
        f.settle(e,{t:(t+M+1,bar(t,100,104,98))},t+M+1)
        self.assertEqual(e['state'],'AMBIGUOUS')
        self.assertNotIn('tp1',e)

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

    def test_v2_roi_minimum_keeps_engine_projection_and_old_revision(self):
        old=copy.deepcopy(CONF);old['paper'].pop('roi',None)
        prior=m.registry(old)
        self.assertNotEqual(REG['V2']['id'],prior['V2']['id'])
        fixed=copy.deepcopy(CONF);fixed['paper']['roi'].pop('targetMode')
        fixed=m.registry(fixed)
        self.assertEqual(fixed['V2']['id'],'V2-084414dd1358')
        self.assertNotEqual(REG['V2']['id'],fixed['V2']['id'])
        for k in ('V1','A','B','C','D','S1','S2'):
            self.assertEqual(REG[k]['id'],prior[k]['id'])
        self.assertEqual(m.archived_codes(CONF),{'A','D'})
        g=dict(v2=90,V2points=[10]*6,ema5=1,di15=1,di5=1,r60=0,prior=0,r1=.1,r3=.2,
               A=.6,p=100,wick=.1,rv=1,ta=1,va=1)
        with patch.object(m,'capacity',return_value=6),patch.object(m,'levels',return_value=(5,1.5,.2)):
            for sym,l in [('TESTUSDT',10),('BTCUSDT',150),('ETHUSDT',100)]:
                g['symbol']=sym
                original=m.decide(prior['V2'],g);new=m.decide(REG['V2'],g)
                self.assertEqual((new['state'],new['zone'],new['score']),(original['state'],original['zone'],original['score']))
                self.assertEqual(new['state'],'LONG')
                self.assertEqual((new['leverage'],new['targetROI'],new['minTargetROI'],new['stopROI']),(l,5*l,30,20))
                self.assertEqual(new['tp'],5)
                self.assertAlmostEqual(new['sl'],20/l)
                previous=m.decide(fixed['V2'],g)
                self.assertAlmostEqual(previous['tp'],30/l)
                self.assertEqual(previous['targetROI'],30)
                self.assertEqual(new['leverageBasis'],'SCENARIO')
        with patch.object(m,'capacity',return_value=2),patch.object(m,'levels',return_value=(0,1.5,.2)):
            self.assertNotIn(m.decide(REG['V2'],g)['state'],f.SIGNALS)
        low=copy.deepcopy(CONF);low['paper']['roi']['overrides']['TESTUSDT']=5
        g['symbol']='TESTUSDT'
        with patch.object(m,'capacity',return_value=6),patch.object(m,'levels',return_value=(5,1.5,.2)):
            rejected=m.decide(m.registry(low)['V2'],g)
            self.assertNotIn(rejected['state'],f.SIGNALS)
            self.assertEqual(rejected['targetROI'],25)
            self.assertNotIn('tp',rejected)
        self.assertNotIn('roi',prior['V2'])

    def test_retired_fixed_v2_preserves_tp1_without_new_policy_continuation(self):
        old=copy.deepcopy(CONF);old['paper']['roi'].pop('targetMode')
        formula=m.registry(old)['V2']
        row=dict(self.row,targetROI=30,leverage=10,stopROI=20,tp=3,sl=2)
        e=f.episode(row,formula,T+8000,False);t=self.enter
        f.settle(e,{t:(t+M+1,bar(t,100,101,99))},t+M+1)
        self.assertFalse(f.retire_fixed_checkpoint(e,REG['V2'],t+M+1))
        self.assertEqual(e['state'],'OPEN')
        f.settle(e,{t+M:(t+2*M+1,bar(t+M,103,104,100))},t+2*M+1)
        self.assertTrue(f.retire_fixed_checkpoint(e,REG['V2'],t+2*M+1))
        self.assertEqual(e['state'],'TP_FIRST')
        self.assertEqual(e['plan']['tp'],3)
        self.assertEqual(e['tp1']['pct'],3)

    def test_volume_change_uses_native_adjacent_quote_volume(self):
        from scan_math import quote_volume_change
        for step in (M,5*M,15*M):
            t=step*100
            a=dict(time=t,closeTime=t+step-1,quoteVolume=100)
            b=dict(time=t+step,closeTime=t+2*step-1,quoteVolume=135)
            self.assertAlmostEqual(quote_volume_change([a,b],step),35)
            self.assertAlmostEqual(quote_volume_change([a,dict(b,quoteVolume=70)],step),-30)
            self.assertEqual(quote_volume_change([a,dict(b,quoteVolume=100)],step),0)
            self.assertEqual(quote_volume_change([a,dict(b,quoteVolume=0)],step),-100)
            self.assertIsNone(quote_volume_change([dict(a,quoteVolume=0),b],step))
            self.assertIsNone(quote_volume_change([a,dict(b,time=t+2*step,closeTime=t+3*step-1)],step))
            self.assertIsNone(quote_volume_change([a,dict(b,quoteVolume=float('nan'))],step))
            self.assertIsNone(quote_volume_change([b],step))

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
            self.assertEqual(len(data['boards']),6)
            self.assertTrue(all(b['scored']==1 for b in data['boards']),data)
            main=paper.dashboard('futures',NOW)['boards'][0]
            self.assertEqual(main['formula']['code'],'V2')
            self.assertEqual(main['rows'][0]['trend15m'],'BULLISH')
            self.assertNotIn('trend15m',paper.views['V2']['rows'][0])
            self.assertNotIn('trend15m',paper.dashboard('spot',NOW)['boards'][0]['rows'][0])
            vc=main['rows'][0]['volumeChange5mPct']
            self.assertIsNotNone(vc)
            self.assertGreater(vc,0)
            self.assertTrue(all(b['closed'] for b in paper.dashboard('experimental',NOW+2000)['boards'][:4]))
            # The closed board can show scores, but cannot start another research run.
            at=NOW+M
            last=bars('1m',count=1)[0]
            last[0]+=M
            last[6]+=M
            st.seed('BTCUSDT','1m',[last],at)
            st.quotes['BTCUSDT']=(101,at)
            with patch('scanner.forward.time.time',return_value=at/1000):
                paper.tick('futures',at)
            closed=paper.dashboard('experimental',at)['boards'][:4]
            self.assertTrue(all(b['closed'] and not b['signals'] and not b['watch'] for b in closed))
            self.assertTrue(all(b['preview'][0]['state']=='WAIT' for b in closed))
            self.assertNotIn('preview',paper.dashboard('futures',at)['boards'][0])
            self.assertFalse(any(e['experiment'] and e['decision']>=paper.cut for e in paper.events.values()))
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
