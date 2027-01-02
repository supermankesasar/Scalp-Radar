"""Paper lifecycle. Decisions immutable, terminal states determined from closed native bars only."""
import copy
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import datetime as dt
from decimal import Decimal
import json
import math
import os
import time
import zlib
from pathlib import Path
from statistics import median

from scanner import momentum as m
from scanner.momentum import M
from stream_engine import TF, close_at
from candle_recovery import valid_kline
from scan_math import quote_volume_change
from spot_flow import SwingFeed

WIB=dt.timezone(dt.timedelta(hours=7))
SIGNALS={'LONG','SHORT','BELI'}
LIVE={'OPEN','WAIT_ENTRY'}
OPEN_ENDED='first-touch-v1'
RECOVERY_BARS=360

def open_ended(e):
    return e.get('outcomePolicy')==OPEN_ENDED and e['market']=='futures'

def waiting_continuation(e):
    return open_ended(e) and e.get('tp1') and not e.get('follow')

def retire_fixed_checkpoint(e,formula,now):
    if (waiting_continuation(e) and e['code']=='V2' and e['version']!=formula['id']
            and formula.get('roi',{}).get('targetMode')=='minimum'
            and e['plan'].get('targetROI')==30 and 'minTargetROI' not in e['plan']):
        e.update(state='TP_FIRST',endedAt=now)
        e['updates'].append(dict(at=now,label='TP1_RECORDED_RETIRED_REVISION',
                                 reason='Versi entry lama diarsipkan; tidak membuat target lanjutan dari formula baru'))
        return True
    return False


def mark_gap(e,at,reason):
    e['gapAt']=at
    e['gapReason']=reason

def clear_gap(e):
    e.pop('gapAt',None)
    e.pop('gapReason',None)

def radar_trend(feed,row,now):
    """Display only. Require the last close to confirm the shift between two 3-bar medians."""
    if feed is None or getattr(feed,'market','futures')!='futures':return None
    symbol=row['symbol']
    step=TF['15m']
    end=close_at(now,step)
    validate=valid_kline
    with feed.lock:
        if symbol not in feed.symbols or row.get('market','futures')!='futures':return None
        price,stamp=feed.quotes.get(symbol,(None,0))
        if not price or not math.isfinite(price) or price<=0 or not 0<=now-stamp<10000:return None
        if hasattr(feed,'native'):
            ticker=feed.tickers.get(symbol,{})
            if (not feed.metadata_current() or ticker.get('barConflict') or not 0<ticker.get('quoteReceived',0)<=now
                    or row.get('venue')!=feed.venue
                    or not row.get('native') or row['native']!=feed.native.get(symbol)):return None
            if feed.venue!='Binance':
                from scanner.venues import valid_native as validate
        elif row.get('venue','Binance')!='Binance' or row.get('native',symbol)!=symbol:return None
        bars=feed.candles(symbol,'15m',6,now,observed_at=now)
        if not bars:return None
        origins=feed.candle_origins[symbol,'15m']
        for i,bar in enumerate(reversed(bars)):
            if not validate(bar,step) or bar[6]!=end-i*step:return None
            _,known,receipt=origins[bar[6]]
            # Held WS finals can arrive early, but must only become available after close.
            if not (0<receipt<=known<=now and bar[6]<known):return None
    closes=[float(b[4]) for b in bars]
    prior,recent=median(closes[:3]),median(closes[3:])
    if recent>prior and closes[-1]>prior:return 'BULLISH'
    if recent<prior and closes[-1]<prior:return 'BEARISH'
    return 'MIXED'


def high_moves(feed,now):
    """15 elapsed minutes between native closes, independent of formula readiness."""
    if feed is None or getattr(feed,'market','futures')!='futures':return None
    venue=getattr(feed,'venue','Binance')
    validate=valid_kline
    if venue!='Binance':
        from scanner.venues import valid_native
        validate=valid_native
    end=close_at(now,M)
    until=end+1+M
    with feed.lock:
        symbols=feed.symbols-m.GOLD
    ranked=[]
    covered=0
    for s in symbols:
        with feed.lock:
            price,stamp=feed.quotes.get(s,(None,0))
            if not price or not math.isfinite(price) or price<=0 or not 0<=now-stamp<10000:continue
            if hasattr(feed,'native'):
                if not feed.fresh(s,now):continue
            rows=feed.candles(s,'1m',16,now,observed_at=now)
            if not rows:continue
            origins=feed.candle_origins[s,'1m']
            if any(not validate(b,M) or b[6]!=end-i*M or not 0<origins[b[6]][2]<=origins[b[6]][1]<=now
                   for i,b in enumerate(reversed(rows))):continue
        covered+=1
        before=Decimal(str(rows[0][4]))
        change=100*(Decimal(str(rows[-1][4]))-before)/before
        if abs(change)>=2:
            ranked.append(dict(symbol=s,pct15m=float(change),quoteAt=stamp))
    ranked.sort(key=lambda r:(-abs(r['pct15m']),r['symbol']))
    top=ranked[:6]
    for r in top:until=min(until,r['quoteAt']+10000)
    return dict(venue=venue,asOf=now,closedAt=end,validUntil=min(until,now+10000),
                covered=covered,total=len(symbols),rows=top)


def encode(obj):
    return json.dumps(obj,separators=(',',':'),sort_keys=True,allow_nan=False)

def pack(obj):
    return zlib.compress(encode(obj).encode(),1)

def episode(row,formula,now,experiment):
    spot=formula['market']=='spot'
    step=15*M if spot else M
    first=(now//step+1)*step
    identity=f"{row['venue']}/{formula['market']}/{row['native']}" if row.get('native') else row['symbol']
    return dict(id=f"{formula['id']}/{identity}/{now}",version=formula['id'],
                symbol=row['symbol'],market=formula['market'],code=formula['code'],decision=now,
                experiment=experiment,plan=copy.deepcopy(row),state='WAIT_ENTRY',next=first,
                expires=now+formula['expiry']*M if spot else first+M,
                step=step,updates=[],mfe=0.,mae=0.,
                **({'outcomePolicy':OPEN_ENDED} if not spot and not experiment else {}))

def invalidate(e,row,now):
    if e['state'] not in LIVE or e.get('invalidAt'):return
    if open_ended(e) and e['state']=='OPEN' and row['state'] not in SIGNALS:return
    if row['state']==e['plan']['state']:return
    if e['market']=='spot' and row.get('reason')=='Menunggu close 1h':return
    e.update(invalidAt=now,invalidReason=row['reason'],newState=row['state'])
    if e['state']=='WAIT_ENTRY' and now<=e['next']:
        e['state']='CANCELLED'

def settle(e,bars,now,validator=valid_kline):
    """Never skip a gap to find a later winner. bars keyed by open time."""
    plan=e['plan'];step=e['step'];u=-1 if plan['state']=='SHORT' else 1
    if waiting_continuation(e):return e
    while e['state'] in LIVE:
        t=e['next']
        if e['state']=='WAIT_ENTRY' and t+step>e['expires']:
            e['state']='UNFILLED';break
        if t+step>now:break
        rec=bars.get(t)
        if not rec or rec[0]>now or not validator(rec[1],step) or rec[1][0]!=t:
            if now>=t+step+5*M:
                if open_ended(e) and e['state']=='OPEN':
                    mark_gap(e,t,'Candle belum tersedia')
                else:e['state']='MISSING'
            break
        clear_gap(e)
        at,b=rec
        op,hi,lo,c=map(float,b[1:5])
        e['next']+=step
        if e['state']=='WAIT_ENTRY':
            if e.get('invalidAt',t+1)<=t:
                e['state']='CANCELLED';break
            low,high=plan['zone']
            # Only a verified full-bar open inside the zone can start this proxy.
            if not low<=op<=high:
                if e['market']=='spot' and hi>=low and lo<=high:
                    e['wickOnly']=True
                continue
            e.update(state='OPEN',entry=op,entryAt=t,confirmedAt=at,
                     tpPrice=op*(1+u*plan['tp']/100),slPrice=op*(1-u*plan['sl']/100),
                     due=t+plan['horizon']*M)
        fav=100*u*((hi if u>0 else lo)/e['entry']-1)
        adv=100*u*((lo if u>0 else hi)/e['entry']-1)
        e.update(mfe=max(e['mfe'],fav),mae=min(e['mae'],adv),lastClose=c,
                 signedClose=100*u*(c/e['entry']-1),lastBar=t,lastReceipt=at)
        hit=fav>=plan['tp']-1e-9
        loss=adv<=-plan['sl']+1e-9
        if open_ended(e) and e.get('follow'):
            follow=e['follow']
            hit=u*((hi if u>0 else lo)-follow['target'])>=-1e-12*e['entry']
            loss=u*((lo if u>0 else hi)-follow['invalidation'])<=1e-12*e['entry']
            if hit or loss:
                follow.update(state='AMBIGUOUS' if hit and loss else 'TP_LANJUTAN' if hit else 'INVALIDATED',
                              endedAt=at,hitBar=t)
                e['state']='TP_FIRST'
        elif hit or loss:
            e['state']='AMBIGUOUS' if hit and loss else 'TP_FIRST' if hit else 'SL_FIRST'
            if open_ended(e) and hit and not loss:
                e['tp1']=dict(at=at,bar=t,price=e['tpPrice'],pct=plan['tp'])
                # Never start a continuation retrospectively after a delayed recovery.
                if now-(t+step)<=2*M:
                    e['state']='OPEN'
                    break
        elif not open_ended(e) and t+step>=e['due']:
            e['state']='TIMEOUT'
    if e['state'] not in LIVE:e['endedAt']=now
    return e

def resolve_continuation(e,row,now):
    """TP1 is immutable. Only a fresh, valid plan may supply the next target."""
    if not open_ended(e) or e['state']!='OPEN' or not e.get('tp1'):return
    if e.get('gapAt') is not None or row.get('incomplete'):return
    if not 0<=now-row.get('observedAt',0)<15000:return
    if row.get('reason') in ('Quote kedaluwarsa','Keputusan terlambat','Metadata kedaluwarsa',
                             'Pasar tidak tersedia','Menunggu data segar','Batas waktu siklus'):return
    if 'quoteAt' not in row or not 0<=now-row['quoteAt']<10000 or row.get('score') is None:return
    u=-1 if e['plan']['state']=='SHORT' else 1
    if e.get('follow'):
        if row['state'] in SIGNALS and row['state']!=e['plan']['state']:
            e['follow'].update(state='INVALIDATED',endedAt=now,reason='Arah valid berbalik')
            e.update(state='TP_FIRST',endedAt=now)
        return
    if row['state']==e['plan']['state'] and row.get('continuation') and row.get('tp') and row.get('sl'):
        price=row.get('livePrice')
        if price and math.isfinite(price) and price>0:
            target=price*(1+u*row['tp']/100)
            stop=price*(1-u*row['sl']/100)
            if target>0 and stop>0 and u*(target-e['tp1']['price'])>0 and u*(price-stop)>0:
                e['follow']=dict(state='OPEN',at=now,reference=price,target=target,invalidation=stop)
                e['next']=(now//e['step']+1)*e['step']
                e['updates'].append(dict(at=now,label='TP1_CONTINUATION',target=target,invalidation=stop))
                return
    e.update(state='TP_FIRST',endedAt=now)


def register(db,formulas):
    for f in formulas.values():
        values=(f['id'],f['name'],encode(f['slots']),encode({k:v for k,v in f.items() if k!='slots'}))
        db.execute('INSERT OR IGNORE INTO screening_formulas VALUES (?,?,?,?)',values)
        stored=db.execute('SELECT * FROM screening_formulas WHERE id=?',(f['id'],)).fetchone()
        if tuple(stored)!=values:raise ValueError('Conflicting immutable formula '+f['id'])


def watch(row,f,now):
    start=(now//M+1)*M
    return dict(id=f"watch/{f['id']}/{row['symbol']}/{now}",version=f['id'],code=f['code'],
        symbol=row['symbol'],decision=now,market='futures',experiment=True,state='WATCH',
        plan=copy.deepcopy(row),start=start,due=start+f['horizon']*M,next=start,
        mfe=0.,mae=0.,transition=None)

def track(w,bars,now):
    # Fixed first full open anchor. Keep measuring after transition, never award TP/SL.
    while w['next']<w['due'] and w['next']+M<=now:
        t=w['next'];rec=bars.get(t)
        if not rec or rec[0]>now or rec[1][0]!=t or not valid_kline(rec[1],M):
            if now>=t+6*M:w.update(state='WATCH_MISSING',endedAt=now)
            return
        seen,b=rec
        p=w.setdefault('anchor',float(b[1]))
        hi=100*(float(b[2])/p-1);lo=100*(float(b[3])/p-1)
        w.update(mfe=max(w['mfe'],hi),mae=min(w['mae'],lo),next=t+M,lastReceipt=seen)
        for k,yes in [('up',hi>=3-1e-9),('down',lo<=-3+1e-9)]:
            if yes:w.setdefault(k,t)
        if 'touch' not in w and ('up' in w or 'down' in w):
            w.update(touch=t,side='BOTH' if 'up' in w and 'down' in w else 'UP' if 'up' in w else 'DOWN',
                     leadToTouchMs=t-w['decision'])
    if w['next']>=w['due']:
        w.update(state='WATCH_END',endedAt=now)

def prior_impulse(w,archive,now):
    # Retrospective label only. Extremum of <=30 opens before first causal touch.
    t=w['touch']
    with archive.read_db() as db:
        rows=db.execute("""SELECT source_ts,payload FROM market_observations
            WHERE kind='kline_1m' AND symbol=? AND source_ts BETWEEN ? AND ? AND received_at<=?
            ORDER BY source_ts""",(w['symbol'],t-29*M,t+M-1,now)).fetchall()
    if len(rows)!=30 or w['side']=='BOTH':return
    values=[float(json.loads(r[1])[1]) for r in rows]
    ext=(min if w['side']=='UP' else max)(values)
    onset=t-values[::-1].index(ext)*M
    w.update(onset=onset,beforeOnset=w['decision']<onset,leadMs=onset-w['decision'])

def gross(e):
    if e['state']=='TP_FIRST':return e['plan']['tp']
    if e['state']=='SL_FIRST':return -e['plan']['sl']
    if e['state']=='TIMEOUT':return e['signedClose']
    return None

class Paper:
    ephemeral=False  # VPS comparisons share main computation but never enter the research ledger.
    def __init__(self,history,archive,stream,home=False,config=None):
        root=m.old.configuration() if config is None else config
        policy=root['paper']
        self.home=home
        self.learning=None
        if not home and os.getenv('SCANNER_PAPER')=='office' and os.getenv('SCANNER_OFFICE_ARCHIVE'):
            folder=Path(os.environ['SCANNER_OFFICE_ARCHIVE']).resolve()
            if os.name!='nt' or folder.drive.upper()!='D:' or folder.is_relative_to(history.path.parent.resolve()):
                raise ValueError('Use a separate D: OFFICE archive')
            self.learning=folder
        self.history=history
        self.archive=archive
        self.streams={'futures':stream}
        self.spot=SwingFeed(stream.stop)
        self.streams['spot']=self.spot.stream
        self.formulas=m.registry(root)
        self.main=policy['main']
        codes=policy['experimental']
        if len(codes)>10 or len(set(codes))!=len(codes) or not set(codes)<=self.formulas.keys():
            raise ValueError('Experimental slots invalid')
        if any(self.formulas[self.main[k]]['market']!=k for k in self.streams):
            raise ValueError('Main market mismatch')
        self.codes=[] if home else [k for k in codes if k not in m.archived_codes(root)]
        self.cut=int(dt.datetime.fromisoformat(policy['until']).astimezone(WIB).timestamp()*1000)
        self.cache=m.Windows(tuple(f['id'] for f in self.formulas.values()))
        self.last={};self.views={};self.events={};self.watches={};self.recent=[]
        self.metrics={};self.error=None
        now=int(time.time()*1000)
        self.gap_job=None
        self.gap_worker=None
        if not home:
            with archive.db() as db:
                db.execute("""CREATE TABLE IF NOT EXISTS paper_receipts(
                    tf TEXT,symbol TEXT,source_ts INTEGER,received_at INTEGER,available_at INTEGER,route TEXT,
                    exchange_at INTEGER,PRIMARY KEY(tf,symbol,source_ts)) WITHOUT ROWID""")
        with history.db() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS paper_runs(cut INTEGER PRIMARY KEY, started INTEGER, config TEXT);
              CREATE TABLE IF NOT EXISTS paper_ticks(market TEXT, at INTEGER, decision INTEGER, payload BLOB,
                  PRIMARY KEY(market,at)) WITHOUT ROWID;
              CREATE TABLE IF NOT EXISTS paper_events(id TEXT PRIMARY KEY, version TEXT, symbol TEXT,
                  decision INTEGER, state TEXT, payload TEXT);
              CREATE UNIQUE INDEX IF NOT EXISTS paper_active ON paper_events(version,symbol)
                  WHERE state IN ('OPEN','WAIT_ENTRY');
            """)
            register(db,self.formulas)
            if not home:
                db.execute('INSERT OR IGNORE INTO paper_runs VALUES (?,?,?)',(self.cut,now,encode(policy)))
                start=db.execute('SELECT started FROM paper_runs WHERE cut=?',(self.cut,)).fetchone()[0]
                if start<self.cut:archive.paper_window=(start-200*M,self.cut+62*M)
            for row in db.execute("SELECT payload FROM paper_events WHERE state='WATCH'"):
                w=json.loads(row[0])
                self.watches[w['version'],w['symbol']]=w
            for row in db.execute("SELECT payload FROM paper_events WHERE state IN ('OPEN','WAIT_ENTRY')"):
                e=json.loads(row[0])
                self.events[e['version'],e['symbol']]=e
            for market,t in db.execute('SELECT market,max(at) FROM paper_ticks GROUP BY market'):
                self.last[market]=t
            self.recent=[json.loads(r[0]) for r in db.execute("SELECT payload FROM paper_events WHERE state NOT LIKE 'WATCH%' AND state NOT IN ('OPEN','WAIT_ENTRY') ORDER BY decision DESC LIMIT 80")]

    def frames(self,market,s,now,legacy=False,cache=None):
        sizes=m.SPOT if market=='spot' else m.FUT
        feed=self.streams[market]
        out={}
        cache=cache or getattr(feed,'windows',self.cache)
        for tf,n in sizes.items():
            frame=cache.frame(feed,market,s,tf,180 if legacy and tf=='1m' else n,now)
            if not frame and tf=='1m' and legacy:
                frame=cache.frame(feed,market,s,tf,n,now)
            if not frame:return None
            out[tf]=frame
        return out

    def analyze(self,market,s,now,codes,quote):
        spot=market=='spot'
        learning=bool(self.learning and not spot and now>=self.cut)
        rows={};g={};volume_change5m=None
        feed=self.streams[market]
        cached=None
        future_key=('features',s)
        legacy=learning or any(k.startswith('V') for k in codes)
        future_stamp=None
        future_saved=None
        if self.ephemeral and not spot:
            with feed.lock:
                future_stamp=(feed.stamp(s,m.FUT,now),tuple(self.formulas[k]['id'] for k in codes))
            saved=feed.derived.get(future_key)
            if saved and saved[0]==future_stamp and max(saved[1]['known'],saved[1]['receipt'])<=now:
                future_saved=saved
        if spot and self.ephemeral:
            stamp=feed.stamp(s,m.SPOT,now)
            saved=feed.derived.get(s)
            if saved and saved[0]==stamp and max(saved[1]['known'],saved[1]['receipt'])<=now:
                cached=saved[1]
                for tf in m.SPOT:feed.windows.hit(tf)
        frames=None if cached else self.frames(market,s,now,legacy)
        if future_saved:
            with feed.lock:
                if future_stamp[0]!=feed.stamp(s,m.FUT,now):
                    future_saved=None
        if frames or cached:
            try:
                if future_saved:
                    # Legacy factors contain nested lists shared with the frame cache.
                    g=copy.deepcopy(future_saved[1])
                elif cached:
                    g=cached.copy()
                else:
                    g=m.spot_features(frames) if spot else m.futures(frames)
                    g.update(known=max(x[2] for x in frames.values()),receipt=max(x[3] for x in frames.values()))
                    if spot and self.ephemeral:
                        feed.derived[s]=(stamp,g.copy())
                g.update(quote=quote[0],quoteAt=quote[1],symbol=s)
                if not spot and not future_saved:
                    g.update(r15=m.price_return(frames['5m'][0],3),rv5=m.relative_volume(frames['5m'][0]))
                    # Display-only, last two adjacent closed 5m quote volumes.
                    volume_change5m=quote_volume_change(frames['5m'][0],TF['5m'])
                elif future_saved:
                    volume_change5m=future_saved[2]
                if learning:
                    feed=self.streams[market]
                    with feed.lock:
                        g['frameTimes']={}
                        for tf,x in frames.items():
                            t=x[0][-1]['closeTime']
                            origin=feed.candle_origins.get((s,tf),{}).get(t)
                            if origin and origin[1]<=now:
                                g['frameTimes'][tf]=dict(close=t,known=origin[1],receipt=origin[2],route=origin[0],
                                    event=feed.exchange_closes.get((s,tf),{}).get(t))
                if self.ephemeral:g['featureAt']=int(time.time()*1000)
                for k in codes:
                    f=self.formulas[k]
                    if k.startswith('V') and not future_saved:m.legacy(frames,f,g)
                    # Only deterministic incomplete results are reused. Other decisions
                    # still re-evaluate and pass the current quote/WS/episode admission gates.
                    missing=future_saved[3].get(k) if future_saved else None
                    r=copy.deepcopy(missing) if missing is not None else (m.buy(f,g) if spot else m.decide(f,g))
                    if self.ephemeral:r.update(featureAt=g['featureAt'],scoredAt=int(time.time()*1000))
                    rows[k]=r
                if self.ephemeral and not spot and not future_saved:
                    with feed.lock:
                        unchanged=future_stamp[0]==feed.stamp(s,m.FUT,now)
                    if unchanged:
                        base={k:v for k,v in g.items() if k not in ('quote','quoteAt','symbol','featureAt')}
                        missing={k:copy.deepcopy({a:b for a,b in r.items() if a not in ('featureAt','scoredAt')})
                                 for k,r in rows.items() if r.get('incomplete')}
                        feed.derived[future_key]=(future_stamp,copy.deepcopy(base),volume_change5m,missing)
                if learning:
                    # Historical baseline scores only. Never issue experimental decisions here.
                    for k in ('V1','V2'):
                        if k.lower() not in g:m.legacy(frames,self.formulas[k],g)
            except (ValueError,TypeError,ArithmeticError,IndexError) as exc:
                g['error']=str(exc)[:100]
        for k in codes:
            r=rows.setdefault(k,dict(code=k,state='WAIT',reason=g.get('error','Candle belum lengkap')))
            if hasattr(self.streams[market],'native'):
                feed=self.streams[market]
                r.update(venue=feed.venue,native=feed.native[s],market=market,
                         sourceTs=close_at(now,TF['1h' if spot else '1m']),receivedAt=g.get('receipt'))
            if self.ephemeral and r.get('incomplete') and frames and not spot:
                recent=frames['1m'][0][-6:]
                if k=='D' and any(i['takerBuyQuote'] is None for i in recent):
                    r['reason']='Arus taker tidak tersedia'
                elif k in ('V1','V2','A','B') and any(i['tradeCount'] is None for i in recent):
                    r['reason']='Jumlah transaksi tidak tersedia'
            r.update(symbol=s,quoteAt=quote[1],livePrice=quote[0],observedAt=now)
            if not spot and g:
                r.update(pct60m=g.get('r60'),pct15m=g.get('r15'),relVolume5m=g.get('rv5'),
                         lastClosed5m=close_at(now,TF['5m']),volumeChange5mPct=volume_change5m)
        return rows,g

    def recover_gap(self,e,now,fetch,validator=valid_kline,accept=None):
        """One bounded background request; never substitute another venue or fill a gap by guessing."""
        job=getattr(self,'gap_job',None)
        if job:
            identity,start,pending=job
            if not pending.done():return
            if identity==e['id']:
                self.gap_job=None
                try:
                    bars=pending.result()
                    if accept:bars={t:item for t,item in bars.items() if accept(item[1])}
                    if e['state']=='OPEN' and e['next']==start:
                        settle(e,bars,now,validator)
                        if e['next']>start:
                            e['lastRecovery']=dict(source='REST',fromAt=start,toAt=e['next'],
                                bars=(e['next']-start)//e['step'],at=now)
                except Exception as exc:
                    if e.get('gapAt') is not None:
                        mark_gap(e,e['next'],'Recovery gagal: '+type(exc).__name__)
            elif any(x['id']==identity for x in self.events.values()):
                return
            else:self.gap_job=None
        if (not fetch or not open_ended(e) or e['state']!='OPEN' or waiting_continuation(e)
                or e.get('gapAt')!=e['next'] or now-e.get('gapAttemptAt',0)<M):return
        start=e['next']
        end=min(now//M*M,start+120*M)
        if end<=start:return
        e['gapAttemptAt']=now
        if getattr(self,'gap_worker',None) is None:
            self.gap_worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix='episode-gap')
        self.gap_job=(e['id'],start,self.gap_worker.submit(fetch,start,end))

    def recover(self,e,now):
        t=e['next'];step=e['step']
        if t+step>now or waiting_continuation(e):
            if open_ended(e):self.recover_gap(e,now,None)
            return
        key='spot_kline_15m' if e['market']=='spot' else 'kline_1m'
        end=min(now,t+RECOVERY_BARS*step) if open_ended(e) else min(now,e.get('due',e['expires']+e['plan']['horizon']*M))
        with self.archive.read_db() as db:
            raw=db.execute('SELECT source_ts,received_at,payload FROM market_observations WHERE kind=? AND symbol=? AND source_ts BETWEEN ? AND ? AND received_at<=?',
                        (key,e['symbol'],t,end-1,now)).fetchall()
        settle(e,{k+1-step:(at,json.loads(p)) for k,at,p in raw},now)
        if open_ended(e):
            def fetch(start,end):
                data,received=self.archive.fetch('/fapi/v1/klines',
                    {'symbol':e['symbol'],'interval':'1m','startTime':start,'endTime':end-1,'limit':(end-start)//M})
                return {b[0]:(received,b) for b in data
                        if valid_kline(b,M) and start<=b[0]<end and b[6]<received}
            self.recover_gap(e,now,fetch)

    def tick(self,market,asof,dirty=None):
        started=time.perf_counter()
        feed=self.streams[market]
        spot=market=='spot'
        cache=getattr(feed,'windows',self.cache)
        at=asof//M*M
        prior=self.last.get(market,0)
        retry=self.ephemeral and dirty is not None and at==prior
        if at<=prior and not retry:return
        with feed.lock:
            symbols=sorted((set(dirty) if retry else feed.symbols)-m.GOLD)
            quotes=dict(feed.quotes)
            if self.ephemeral:
                # Keep the receipt and price of the same quote, even as WS advances mid-cycle.
                gate={s:(feed.admission_reason(s,asof),feed.tickers.get(s,{}).get('quoteReceived')) for s in symbols}
        codes=[k for k in dict.fromkeys(self.codes+[self.main[market]])
               if self.formulas[k]['market']==market and (self.ephemeral or spot or asof<self.cut or k==self.main[market])]
        # Non-main alerts issued before cutoff still receive invalidation updates.
        active={} if spot else {k:(copy.deepcopy(e) if not retry or e['symbol'] in dirty else e)
                                 for k,e in self.events.items()}
        for e in active.values():
            if retry and e['symbol'] not in dirty:continue
            if e['market']==market:
                self.recover(e,asof)
                retire_fixed_checkpoint(e,self.formulas[e['code']],asof)
                if e['code'] not in codes and self.formulas[e['code']]['id']==e['version']:
                    codes.append(e['code'])
        recovered=time.perf_counter()
        selected={k:[] for k in codes}
        pending={};inputs={}
        if self.ephemeral and symbols:
            offset=(at//M*97)%len(symbols)
            symbols=symbols[offset:]+symbols[:offset]
        deferred=0
        for s in symbols:
            late=self.ephemeral and time.time()*1000>=at+15000
            if late:
                deferred+=int(late)
                price,t=quotes.get(s,(None,0))
                pending[s]={k:dict(code=k,symbol=s,state='WAIT',reason='Batas waktu siklus' if late else gate[s][0],
                            incomplete=True,venue=feed.venue,native=feed.native[s],market=market,
                            livePrice=price,quoteAt=t,observedAt=asof) for k in codes}
                inputs[s]={}
                continue
            pending[s],inputs[s]=self.analyze(market,s,asof,codes,quotes.get(s,(None,0)))
            if not spot:
                main=pending[s][self.main[market]]
                for tf in ('1h','4h'):
                    key=(s,tf)
                    saved=feed.derived.get(key) if self.ephemeral else None
                    stamp=feed.stamp(s,[tf],asof) if self.ephemeral else None
                    if saved and saved[0]==stamp and saved[1]<=asof:
                        main['trend'+tf]=saved[2]
                        cache.hit(tf)
                    else:
                        value=main['trend'+tf]=cache.trend(feed,s,tf,asof)
                        if self.ephemeral and value is not None:feed.derived[key]=(stamp,asof,value)
        analyzed=time.perf_counter()
        now=int(time.time()*1000)
        testing=not self.home and not spot and now<self.cut
        changes=[];ended=[]
        watches=copy.deepcopy(self.watches) if not spot else self.watches
        if not spot and watches:
            with self.archive.read_db() as db:
                grouped={}
                for w in watches.values():
                    s=w['symbol']
                    grouped[s]=min(grouped.get(s,w['next']),w['next'])
                data={}
                for s,t in grouped.items():
                    data[s]={k+1-M:(at0,json.loads(b)) for k,at0,b in db.execute(
                        "SELECT source_ts,received_at,payload FROM market_observations WHERE kind='kline_1m' AND symbol=? AND source_ts BETWEEN ? AND ? AND received_at<=?",
                        (s,t,now-1,now))}
            for key,w in list(watches.items()):
                track(w,data[w['symbol']],now)
                if w.get('touch') and not self.watches[key].get('touch'):
                    prior_impulse(w,self.archive,now)
                if w['state']!='WATCH':del watches[key]
                if w!=self.watches[key]:changes.append(w)
        for key,e in list(active.items()):
            if e['market']!=market or (retry and e['symbol'] not in dirty):continue
            if e['state'] not in LIVE:
                ended.append(e);del active[key]
            elif e['symbol'] not in pending:
                invalidate(e,{'state':'WAIT','reason':'Pasar tidak tersedia'},now)
            if e.get('state')=='CANCELLED':
                ended.append(e)
                active.pop(key,None)
            if e!=self.events.get(key):changes.append(e)
        if retry:
            previous={k:{r['symbol']:r for r in self.views.get(k,{}).get('rows',[])} for k in codes}
        for s,rows in pending.items():
            zones=None
            if self.ephemeral:now=int(time.time()*1000)
            g=inputs[s]
            for k,r in rows.items():
                f=self.formulas[k];key=(f['id'],s)
                e=active.get(key)
                if retry and previous[k].get(s,{}).get('admitted'):
                    # A delayed frame for a different profile cannot replace this decision.
                    saved=dict(previous[k][s])
                    saved.pop('episode',None)
                    if e:saved['episode']=e
                    selected[k].append(saved)
                    continue
                authorized=self.ephemeral or spot or k==self.main[market] or testing
                age=now-r['quoteAt']
                reason=None
                if not authorized and not e:reason='Eksperimen selesai'
                elif self.ephemeral:
                    reason=gate[s][0] or feed.admission_reason(s,now)
                    if dirty is not None and dirty[s][0]!=feed.stamp(s,m.SPOT if spot else m.FUT,asof):
                        reason='Candle berubah'
                    if not reason and not 0<=age<10000:reason='Quote kedaluwarsa'
                    if now-at>=15000:reason='Keputusan terlambat'
                    if r.get('incomplete') or r.get('score') is None:reason=r['reason']
                    r.update(quoteReceived=gate[s][1],multiplier=feed.mult[s],decisionAt=now,admitted=not reason)
                    if reason:
                        r.update(state='WAIT',reason=reason)
                        for field in ('zone','tp','sl','candidate'):r.pop(field,None)
                        if e:r['episode']=e
                        selected[k].append(r)
                        continue
                if not reason and not self.ephemeral and not 0<=age<=10000:reason='Quote kedaluwarsa'
                elif not reason and now-at>15000:reason='Keputusan terlambat'
                elif not reason and spot and at%TF['1h']!=0 and not e:reason='Menunggu close 1h'
                elif not reason and r['state'] in SIGNALS and not spot and not r['zone'][0]<=r['livePrice']<=r['zone'][1]:
                    reason='Jangan kejar · di luar zona'
                if reason:
                    r.update(state='PANTAU' if reason.startswith('Jangan') else 'WAIT',reason=reason)
                    for field in ('zone','tp','sl'):r.pop(field,None)
                if spot:
                    selected[k].append(r)
                    continue
                if not authorized and not e:
                    continue
                if r.get('candidate') and not e:
                    if zones is None and r['candidate']['tp']:
                        frames=self.frames(market,s,asof,False)
                        if frames:
                            zones=m.price_zones({tf:x[0] for tf,x in frames.items()},g['p'],g['atr'])
                    if zones:
                        r['zones']=zones
                        side='support' if r['candidate']['side']=='SHORT' else 'resistance'
                        front=zones[side]
                        r['structure']='Belum ada zona' if not front else ('Hambatan dekat' if abs(front[0]['distancePct'])<(r['candidate']['tp'] or 3) else 'Ruang cukup')
                        if (front and front[0]['strength']>=3 and
                            abs(front[0]['distancePct'])<g['wick']+.1*g['A'] and
                            (g.get('rng') or 0)<1.5 and r['state'] in SIGNALS):
                            r.update(state='PANTAU',reason='Hambatan kuat dalam rentang wick')
                            for field in ('zone','tp','sl'):r.pop(field,None)
                    c=r['candidate']
                    c.update(id=f"{f['id']}/{s}/{now}",decision=now,version=f['id'],expiry=at+2*M,
                             structure=r.get('structure','Belum ada zona'),reject=None if r['state'] in SIGNALS else r['reason'])
                elif r.get('candidate'):
                    r['candidate'].update(id=e['id'],reject='EPISODE_ACTIVE')
                if self.ephemeral and r['state'] in SIGNALS:
                    # S/R may have crossed a cutoff. Recheck just before committing an entry.
                    decision=int(time.time()*1000)
                    wait=feed.admission_reason(s,decision)
                    if not 0<=decision-r['quoteAt']<10000:wait='Quote kedaluwarsa'
                    if decision-at>=15000:wait='Keputusan terlambat'
                    if wait:
                        r.update(state='WAIT',admitted=False,reason=wait)
                        for field in ('zone','tp','sl','candidate'):r.pop(field,None)
                        if e:r['episode']=e
                        selected[k].append(r)
                        continue
                    now=r['decisionAt']=decision
                if r['state'] in SIGNALS and not e:
                    e=episode(r,f,now,testing and k in self.codes)
                    active[key]=e;changes.append(e)
                elif e:
                    before=encode(e) if open_ended(e) else len(e['updates'])
                    if authorized or e['experiment']:
                        invalidate(e,r,now)
                    if not open_ended(e) and r.get('continuation') and r['state']==e['plan']['state'] and not e.get('continued'):
                        e['continued']=now
                        e['updates'].append(dict(at=now,label='CONTINUATION',remaining=r['capacity']))
                    if open_ended(e):
                        resolve_continuation(e,r,now)
                        if encode(e)!=before:changes.append(e)
                    elif len(e['updates'])!=before or e.get('invalidAt')==now:changes.append(e)
                    if e['state'] not in LIVE:
                        ended.append(e);del active[key];e=None
                if e:
                    r['episode']=e
                    w=watches.get(key)
                    if w and not w['transition'] and e['decision']>=w['decision']:
                        w.update(transition=e['id'],transitionAt=e['decision'])
                        changes.append(w)
                elif testing and k in self.codes and r['state']=='PANTAU' and key not in watches:
                    watches[key]=watch(r,f,now)
                    changes.append(watches[key])
                selected[k].append(r)
        if self.ephemeral:
            # Keep non-main episode locks only in memory, including after invalidation.
            main=self.main[market]
            persisted=getattr(self,'persisted_ids',set())
            changes=[e for e in changes if e.get('code')==main or e['id'] in persisted]
            ended=[e for e in ended if e.get('code')==main or e['id'] in persisted]
            next_persisted=(persisted|{e['id'] for e in changes if e['state'] in LIVE})-{e['id'] for e in ended}
        for e in ended:
            e.update(grossPct=gross(e),netPct=None,cost='UNKNOWN')
        decided=time.perf_counter()
        record=testing
        payload=None
        if record:
            payload=pack(dict(asof=asof,versions={k:self.formulas[k]['id'] for k in codes},inputs=inputs,
                              rows={s:{k:{a:b for a,b in r.items() if a!='episode'} for k,r in rs.items()} for s,rs in pending.items()}))
        if retry:
            prior_rows={k:rows.copy() for k,rows in previous.items()}
            for k,rs in selected.items():
                previous[k].update((r['symbol'],r) for r in rs)
                selected[k]=list(previous[k].values())

        def publish():
            published=int(time.time()*1000)
            if self.ephemeral:
                for k,rs in selected.items():
                    for i,row in enumerate(rs):
                        if retry and row['symbol'] not in dirty:continue
                        row=rs[i]=dict(row)
                        old=prior_rows[k].get(row['symbol'],{}) if retry else {}
                        if 'publishedAt' not in row:row['publishedAt']=published
                        row['firstPublishedAt']=old.get('firstPublishedAt',row['publishedAt'])
                        for field in ('featureAt','scoredAt'):
                            first='first'+field[0].upper()+field[1:]
                            value=old.get(first,row.get(field))
                            if value is not None:row[first]=value
                        if old.get('firstScoredPublishedAt') is not None:
                            row['firstScoredPublishedAt']=old['firstScoredPublishedAt']
                        elif row.get('score') is not None and not row.get('incomplete'):
                            row['firstScoredPublishedAt']=published
                        if old.get('firstAdmittedAt') is not None:
                            row['firstAdmittedAt']=old['firstAdmittedAt']
                            row['firstAdmittedPublishedAt']=old['firstAdmittedPublishedAt']
                        elif row.get('admitted'):
                            row['firstAdmittedAt']=row['decisionAt']
                            row['firstAdmittedPublishedAt']=published
            self.views={**self.views,**{k:dict(rows=rs,decision=now) for k,rs in selected.items()}}
            self.last[market]=at
            elapsed=round((time.perf_counter()-started)*1000)
            previous_metrics=self.metrics.get(market,{}) if retry else {}
            self.metrics[market]=dict(ms=elapsed+previous_metrics.get('ms',0),hits=cache.hits,
                misses=cache.misses,windows=len(cache.items),bytes=len(payload or b''),deferred=deferred)
            if self.ephemeral:
                self.publication+=1
                phase=dict(snapshotRecovery=round((recovered-started)*1000),
                           features=round((analyzed-recovered)*1000),
                           decisions=round((decided-analyzed)*1000),
                           persistPublish=round((time.perf_counter()-decided)*1000))
                prior_phase=previous_metrics.get('phaseMs',{})
                self.metrics[market].update(cutoff=at,phaseMs={k:v+prior_phase.get(k,0) for k,v in phase.items()},
                    lastPassPhaseMs=phase,firstDecision=previous_metrics.get('firstDecision',now),
                    publishedAt=published,passMs=elapsed,passSymbols=len(symbols),
                    passes=previous_metrics.get('passes',0)+1,total=len(feed.symbols-m.GOLD),retry=retry)

        if spot:
            with self.guard if self.ephemeral else nullcontext():publish()
            return
        with self.history.db() as db:
            if record:
                db.execute('INSERT INTO paper_ticks VALUES (?,?,?,?)',(market,at,now,payload))
            db.executemany('''INSERT INTO paper_events VALUES(?,?,?,?,?,?) ON CONFLICT(id)
                            DO UPDATE SET state=excluded.state,payload=excluded.payload''',
                           [(e['id'],e['version'],e['symbol'],e['decision'],e['state'],encode(e)) for e in changes])
            if self.home:
                if hasattr(feed,'venue'):
                    db.executemany("DELETE FROM paper_events WHERE id=? AND state NOT IN ('OPEN','WAIT_ENTRY','UNAVAILABLE')",
                                   [(e['id'],) for e in ended])
                else:
                    db.execute("DELETE FROM paper_events WHERE state NOT IN ('OPEN','WAIT_ENTRY')")
        with self.guard if self.ephemeral else nullcontext():
            if self.ephemeral:self.persisted_ids=next_persisted
            self.watches=watches
            self.events=active;self.recent=(ended+self.recent)[:80]
            publish()

        if self.learning and asof>=self.cut:
            try:
                from tools.office_archive import save_tick
                save_tick(self.learning,at,now,dict(asof=asof,inputs=inputs,rows=pending,
                    versions={k:self.formulas[k]['id'] for k in set(codes)|{'V1','V2'}}))
            except Exception as exc:
                print('OFFICE archive gap',at,type(exc).__name__,flush=True)

        # On demand, after publication and persistence. No episode, watch or tick writes.
        if self.cut<=asof<getattr(self,'preview_until',0):
            self.preview_scores(inputs,pending,asof)

    def preview_scores(self,inputs,pending,asof):
        codes=[k for k in self.codes if self.formulas[k]['market']=='futures']
        previews={k:[] for k in codes}
        for symbol,data in inputs.items():
            if not data or data.get('error'):continue
            g=data.copy()
            frames=None
            for k in codes:
                try:
                    row=pending[symbol].get(k)
                    if row is None:
                        if k.startswith('V') and k.lower() not in g:
                            frames=frames or self.frames('futures',symbol,asof,True)
                            if frames:m.legacy(frames,self.formulas[k],g)
                        row=m.decide(self.formulas[k],g)
                    if row.get('score') is not None:
                        previews[k].append(dict(symbol=symbol,code=k,score=row['score'],points=row.get('points'),
                            state='WAIT',observedAt=asof,reason='Pratinjau skor · eksperimen ditutup'))
                except (ValueError,TypeError,ArithmeticError,IndexError,KeyError):
                    continue
        self.preview={k:dict(at=asof,rows=sorted(rs,key=lambda r:-r['score'])) for k,rs in previews.items()}

    def inspect(self,code,s):
        f=self.formulas[code];market=f['market']
        view=self.views.get(code,{})
        row=next((r for r in view.get('rows',[]) if r['symbol']==s),None)
        if row is None:return {'status':'UNAVAILABLE'}
        result=dict(row)
        frames=self.frames(market,s,row['observedAt'],cache=m.Windows(f['id'],limit=3)) if self.ephemeral else self.frames(market,s,row['observedAt'])
        if frames and not row.get('zones') and row.get('reference'):
            tf='1h' if market=='spot' else '5m'
            result['zones']=m.price_zones({k:v[0] for k,v in frames.items()},row['reference'],m.atr(frames[tf][0]))
        return result

    def entry_deadline(self,r,f,feed,decision,now):
        """Display eligibility only. Never rewrite the original episode."""
        if not feed or r['state'] not in SIGNALS or r.get('incomplete') or r.get('invalidAt'):return 0
        market=f['market']
        if self.ephemeral:decision=r.get('decisionAt',decision)
        if (market=='spot')!=(r['state']=='BELI') or not 0<=now-decision<75000:return 0
        s=r['symbol']
        with feed.lock:
            price,quote=feed.quotes.get(s,(None,0))
            if not price or not math.isfinite(price) or price<=0 or not 0<=now-quote<10000:return 0
            if self.ephemeral and feed.admission_reason(s,now):return 0
        until=min(decision+75000,quote+10000)
        plan=r
        if market=='futures':
            e=r.get('episode')
            if (not e or e['state']!='WAIT_ENTRY' or e.get('invalidAt') or e['version']!=f['id']
                    or e['symbol']!=s or e['decision']>now or e['plan']['state']!=r['state']):return 0
            plan=e['plan']
            zone=plan.get('zone')
            if not zone or not zone[0]<=price<=zone[1]:return 0
            until=min(until,e['next'],e['expires'])
        if self.ephemeral:
            if any((x.get('venue'),x.get('native'),x.get('market'))!=(feed.venue,feed.native.get(s),market)
                   for x in (r,plan)):return 0
            until=min(until,(decision//M+1)*M,now+int(1000*(feed.refresh_by-time.monotonic())))
        return until if until>now else 0

    def nav_deadlines(self,now):
        """One expiry per actionable symbol in each version, without another scan."""
        tabs={'futures':[],'spot':[],'experimental':[]}
        for code,snap in self.views.items():
            f=self.formulas[code]
            market=f['market']
            feed=self.streams.get(market)
            if not feed or self.error or getattr(self,'errors',{}).get(market):continue
            if not 0<=now-snap['decision']<75000:continue
            active={}
            for r in snap['rows']:
                until=self.entry_deadline(r,f,feed,snap['decision'],now)
                if until:active[r['symbol']]=until
            if code==self.main[market]:tabs[market].extend(active.values())
            if code in self.codes and (self.ephemeral or market=='spot' or now<self.cut):
                tabs['experimental'].extend(min(t,self.cut) if market=='futures' and not self.ephemeral else t for t in active.values())
        return tabs

    def dashboard(self,preset,now):
        codes=self.codes if preset=='experimental' else [self.main[preset]]
        items=[]
        for k in codes:
            f=self.formulas[k]
            snap=self.views.get(k,{})
            rows=snap.get('rows',[])
            closed=not self.ephemeral and preset=='experimental' and f['market']=='futures' and now>=self.cut
            fresh=0<=now-snap.get('decision',0)<=90000
            valid=[];watching=[];tracking=[]
            for r in rows:
                e=r.get('episode')
                if e and (not closed or e['experiment']):tracking.append(e)
                if closed or not fresh:continue
                feed=self.streams.get(f['market'])
                deadline=self.entry_deadline(r,f,feed,snap['decision'],now)
                if deadline:
                    signal=dict(e['plan'],episode=e) if e else r
                    if preset!='futures' or self.ephemeral:
                        price,stamp=feed.quotes.get(r['symbol'],(None,0))
                        signal=dict(signal,validUntil=deadline,livePrice=price,quoteAt=stamp)
                    valid.append(signal)
                elif r['state']=='PANTAU' and not e:watching.append(r)
            # Active episodes must be visible even when their quote or listing is unavailable.
            known={e['id'] for e in tracking}
            tracking.extend(e for e in self.events.values() if open_ended(e) and e['state']=='OPEN'
                            and e['code']==k and e['id'] not in known and (not closed or e['experiment']))
            valid.sort(key=lambda x:(-x['score'],x['symbol']))
            watching.sort(key=lambda x:-x['capacity'])
            item=dict(formula=f,at=snap.get('decision'),closed=closed,fresh=fresh,total=len(rows),
                      scored=sum(x.get('score')!=None for x in rows),signals=valid,watch=watching,
                      tracking=tracking,history=[e for e in self.recent if e['version']==f['id'] and (not closed or e['experiment'])][:10])
            if preset=='futures':
                feed=self.streams.get('futures')
                item['rows']=[dict(r,trend15m=radar_trend(feed,r,now)) for r in rows]
            elif f['market']=='spot':item['rows']=rows
            if closed:
                self.preview_until=now+90000
                preview=getattr(self,'preview',{}).get(k)
                if preview and 0<=now-preview['at']<90000:
                    rs=preview['rows']
                    item.update(preview=rs[:10],at=preview['at'],scored=len(rs),total=len(self.streams['futures'].symbols))
            items.append(item)
        return dict(preset=preset,engine='paper',market=preset,boards=items,home=self.home,
                    highMove=high_moves(self.streams.get('futures'),now) if preset=='futures' else None,
                    until=None if self.ephemeral else self.cut,serverTime=now,metrics=self.metrics,errors=self.error,navDeadlines=self.nav_deadlines(now),
                    spotStatus=dict(online=self.spot.online,recovered=self.spot.recovered,error=self.spot.error),
                    active=len(self.events),watching=len(self.watches))
