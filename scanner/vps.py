"""Linux live-only entry point. No Windows worker or Binance-only route is started."""
import asyncio
import copy
from contextlib import closing
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import sys
import threading
import time
from urllib.parse import urlparse, parse_qs

from scanner import momentum as m
from scanner.forward import Paper, register, settle, open_ended, mark_gap, clear_gap, waiting_continuation, RECOVERY_BARS
from scanner.venue_feed import supervise, kind, WINDOWS
from scanner.venues import valid_native, order, candle
from stream_engine import StreamEngine, ms
from candle_recovery import valid_kline
from market_archive import MARKET_LIMIT

ROOT = Path(__file__).resolve().parents[1]
STARTED = time.monotonic()
MARKETS = ('futures','spot')


def preflight():
    order()
    config = m.old.configuration()
    if (not os.environ.get('SCANNER_FORMULAS') or not Path(os.environ['SCANNER_FORMULAS']).is_absolute()
            or Path(os.environ['SCANNER_FORMULAS']).resolve().is_relative_to(ROOT)):
        raise ValueError('External SCANNER_FORMULAS required')
    policy = config['paper']
    if (policy['main'] not in ({'futures':'V1','spot':'S1'},{'futures':'V2','spot':'S1'})
            or policy['experimental'] != []):
        raise ValueError('VPS requires approved Futures/S1 without persistent experiments')
    if policy['main']['futures']=='V2' and m.roi_policy(config) is None:
        raise ValueError('V2 requires reviewed ROI profile')
    reviewed=m.old.configuration(ROOT/'formulas.json')
    expected=m.registry(reviewed)
    if m.registry(config) != expected or m.archived_codes(config)!=m.archived_codes(reviewed):
        raise ValueError('Unexpected local formula revision')
    from tools.start_fresh import validate_pair
    path = Path(os.environ['SCANNER_DB'])
    if path.name != 'signals.sqlite3' or not path.is_absolute() or path.resolve() != path:
        raise ValueError('Unexpected data location')
    validate_pair(path.parent)
    for p,table,cols in [(path,'screening_formulas',4),(path.with_name('market.sqlite3'),'market_observations',5)]:
        if p.is_symlink():
            raise ValueError('Symlink database')
        with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as db:
            db.execute('PRAGMA query_only=ON')
            info = db.execute(f'PRAGMA table_info({table})').fetchall()
            if len(info)!=cols:
                raise ValueError('Unsupported schema')
            if cols == 5:
                page = db.execute('PRAGMA page_size').fetchone()[0]
                if ([c[1] for c in info] != ['kind','symbol','source_ts','received_at','payload']
                        or [c[5] for c in info] != [1,2,3,0,0]
                        or p.stat().st_size > ((MARKET_LIMIT-MARKET_LIMIT//100)//(2*page+32))*page):
                    raise ValueError('Incompatible market archive or journal budget')
            else:
                db.execute('SELECT id,formula,config,evaluation FROM screening_formulas LIMIT 0')
                for table,fields in [('paper_events','id version symbol decision state payload'),
                                     ('paper_ticks','market at decision payload')]:
                    actual = [x[1] for x in db.execute(f'PRAGMA table_info({table})')]
                    if actual and actual != fields.split():
                        raise ValueError('Incompatible state schema')
    return config


def distribution(values):
    values=sorted(values)
    n=len(values)
    return dict(n=n,p50=values[(n-1)//2] if n else None,p95=values[(95*n-1)//100] if n else None,
                byMs={str(t):sum(v<=t for v in values) for t in (2000,5000,6000,8000,10000)})


def timings(feed,rows,now):
    # One real cutoff, missing observations stay out of quantiles, never out of total.
    at=now//60000*60000
    current=[r for r in rows if at<=r.get('observedAt',0)<=now]
    with feed.lock:
        arrivals={s:t for s,t in feed.live_receipts.items() if feed.live.get(s)==at-1 and t<=now}
        ready={r['symbol'] for r in current if r.get('score') is not None and not r.get('incomplete')
               and feed.fresh(r['symbol'],now)}
        samples=list(feed.transport)
        routes=feed.route_counts.copy()
    scored={r['symbol'] for r in current if r.get('score') is not None and not r.get('incomplete')}
    admitted={r['symbol'] for r in current if r.get('admitted')}
    groups={}
    for label,subset in [('all',feed.symbols),('ready',ready),('scored',scored),('admitted',admitted)]:
        group=groups[label]=dict(total=len(subset),
            ws1m=distribution(t-at for s,t in arrivals.items() if s in subset))
        for field in ('featureAt','scoredAt','decisionAt','publishedAt','firstFeatureAt','firstScoredAt',
                      'firstPublishedAt','firstScoredPublishedAt','firstAdmittedAt','firstAdmittedPublishedAt'):
            group[field]=distribution(r[field]-at for r in current if r['symbol'] in subset and r.get(field))
    return dict(cutoff=at,groups=groups,accepted=routes,restore=feed.restore_stats,
                shards={k:v.copy() for k,v in feed.shards.copy().items()},
                transport=[dict(route=key,close=end,event=event,receipt=t,symbol=s)
                           for s,key,end,event,t in samples[-8:]],
                wsEventToReceipt=distribution(t-e for _,_,_,e,t in samples if e is not None))


class Live(Paper):
    ephemeral = True

    def __init__(self, history, archive, config):
        self.config = config
        self.guard = threading.RLock()
        self.writer=threading.Lock()
        self.publication=0
        self.errors = {}
        super().__init__(history,archive,StreamEngine(),home=True,config=config)
        self.streams.clear()
        self.idle_spot=self.spot
        # Never restore research or preview state into the live-only worker.
        self.watches.clear()
        # Prior live main episodes remain recoverable after a main switch; previews never enter DB.
        self.events={k:e for k,e in self.events.items() if not e.get('experiment')}
        self.persisted_ids={e['id'] for e in self.events.values()}
        self.recent=[e for e in self.recent if not e.get('experiment')]
        self.codes = [k for k in self.formulas if k not in m.archived_codes(config)]

    def attach(self,market,feed,error):
        with self.writer:
            if feed:
                venues={k:v.venue for k,v in self.streams.items()}
                formulas=m.registry(self.config,{**venues,market:feed.venue})
                with self.history.db() as db:
                    register(db,formulas)
                # Display-only 1h/4h on Futures already live in feed.derived.
                revision=tuple(f['id'] for f in formulas.values() if f['market']==market)
                feed.windows=m.Windows(revision,limit=min(1600,3*len(feed.symbols)))
            with self.guard:
                self.publication+=1
                self.metrics.pop(market,None)
                self.views={k:v for k,v in self.views.items() if self.formulas[k]['market']!=market}
                self.last.pop(market,None)
                self.errors[market]=error
                self.streams.pop(market,None)
                if market=='spot':self.spot=feed or self.idle_spot
                if feed:
                    self.streams[market]=feed
                    self.formulas=formulas

    def recover(self,e,now):
        feed = self.streams[e['market']]
        p = e['plan']
        name = feed.native.get(e['symbol'])
        if (not name or (p.get('venue'),p.get('native'),p.get('market')) != (feed.venue,name,e['market'])
                or ('multiplier' in p and p['multiplier']!=feed.mult[e['symbol']])
                or e['version'] != self.formulas.get(e['code'],{}).get('id')):
            if open_ended(e) and e['state']=='OPEN':
                mark_gap(e,e['next'],'Venue / instrumen / revisi belum tersedia')
                # A response already issued to this episode's original venue may settle it,
                # but never request bars using the replacement venue.
                self.recover_gap(e,now,None,valid_kline if p.get('venue')=='Binance' else valid_native)
            else:e.update(state='UNAVAILABLE',endedAt=now,gap='Venue / instrument / revision unavailable')
            return
        if waiting_continuation(e):
            if e.get('gapReason')=='Venue / instrumen / revisi belum tersedia':clear_gap(e)
            self.recover_gap(e,now,None,valid_kline if feed.venue=='Binance' else valid_native)
            return
        if e['next']+e['step'] > now:
            return
        key = kind(feed.venue,feed.market,'1m')
        unsafe=set()
        with self.archive.read_db() as db:
            bars={}
            for t,at,payload in db.execute(
                'SELECT source_ts,received_at,payload FROM market_observations WHERE kind=? AND symbol=? '
                'AND source_ts BETWEEN ? AND ? AND received_at<=?',(key,name,e['next'],min(now,e['next']+RECOVERY_BARS*e['step'])-1 if open_ended(e) else now-1,now)):
                record=json.loads(payload)
                if record.get('bar') is None or record.get('multiplier')!=feed.mult[e['symbol']]:
                    unsafe.add(t)
                if (record.get('multiplier')==feed.mult[e['symbol']] and 0<at<=now
                        and record.get('available')==max(t+1,at) and record.get('route') in ('REST','WS')):
                    bars[t+1-e['step']]=(at,record['bar'])
        validator=valid_kline if feed.venue=='Binance' else valid_native
        settle(e,bars,now,validator)
        if open_ended(e):
            venue,market,multiplier,public=feed.venue,feed.market,feed.mult[e['symbol']],feed.public
            def accept(row):
                key=(e['symbol'],'1m',row[6])
                with feed.lock:
                    return row[6] not in unsafe and key not in feed.blocked and key not in feed.incompatible
            def fetch(start,end):
                values=public.history_range(name,start,end)
                received=ms()
                result={}
                for raw in values:
                    row=candle(venue,market,'1m',raw,received,multiplier,False)
                    if row and start<=row[0]<end:
                        if not accept(row):continue
                        if row[0] in result and result[row[0]][1]!=row:
                            raise ValueError('Conflicting recovery bar')
                        result[row[0]]=(received,row)
                return result
            self.recover_gap(e,now,fetch,validator,accept)

    def run_ticks(self):
        # One writer for lifecycle state. Readers only synchronize at publication.
        for market in MARKETS:
            with self.writer:
                feed=self.streams.get(market)
                now=ms()
                at=now//60000*60000
                if not feed or not feed.metadata_current() or not 2000<=now-at<15000:continue
                frames=m.SPOT if market=='spot' else m.FUT
                first=self.last.get(market)!=at
                dirty={}
                with feed.lock:
                    for s in feed.symbols-m.GOLD:
                        prior=None if first else feed.processed.get(s)
                        if prior and prior[2]:continue
                        stamp=feed.stamp(s,frames,now)
                        ready=not feed.admission_reason(s,now)
                        if not prior or stamp!=prior[0] or (ready and not prior[1]):
                            dirty[s]=(stamp,ready)
                if not dirty and not first:continue
                try:
                    self.tick(market,now,dirty=dirty)
                    if first:feed.processed.clear()
                    by_symbol={s:[] for s in dirty}
                    for code,view in self.views.items():
                        if self.formulas[code]['market']==market:
                            for r in view['rows']:
                                if r['symbol'] in dirty:by_symbol[r['symbol']].append(r)
                    for s,(stamp,ready) in dirty.items():
                        rows=by_symbol[s]
                        complete=bool(rows) and all(r.get('admitted') for r in rows)
                        # A quote expiring during computation is eligible to retry on renewal.
                        if any(r.get('reason','').startswith('Quote') for r in rows):ready=False
                        feed.processed[s]=(stamp,ready,complete)
                    self.errors[market]=None
                    feed.evaluated=ms()
                except Exception as exc:
                    self.errors[market]=type(exc).__name__

    def reader(self):
        with self.guard:
            view=copy.copy(self)
            for key in ('views','streams','errors','metrics'):
                setattr(view,key,getattr(self,key).copy())
            return view

    def current(self,view,market):
        with self.guard:
            feed=self.streams.get(market)
            return bool(feed and feed is view.streams.get(market) and feed.metadata_current())

    def status(self,market,now):
        feed = self.streams.get(market)
        snap = self.views.get(self.main[market],{})
        count=features=admitted=0
        reasons={}
        if feed:
            if not feed.metadata_current():reasons['Metadata kedaluwarsa']=len(feed.symbols)
            elif self.errors.get(market) or not now//60000*60000<=snap.get('decision',0)<=now:
                reasons['Menunggu keputusan']=len(feed.symbols)
            else:
                with feed.lock:
                    for r in snap['rows']:
                        if not r.get('incomplete') and r.get('score') is not None:features+=1
                        reason=feed.wait_reason(r['symbol'],now)
                        if not reason and (r.get('incomplete') or r.get('score') is None):
                            reason=r.get('reason') or 'Candle belum lengkap'
                        if reason:reasons[reason]=reasons.get(reason,0)+1
                        else:
                            count+=1
                            admitted+=int(bool(r.get('admitted')))
        coverage=feed.list_status(now) if feed else {}
        waiting=feed or str(self.errors.get(market)).startswith('WAIT')
        return dict(venue=feed.venue if feed else None,market=market,formula=self.main[market],
                    status='READY' if count else 'WAIT' if waiting else 'OFFLINE',
                    binance=coverage,withoutReadyScore=coverage['canonical']-count if coverage else None,
                    featureSymbols=features,admittedSymbols=admitted,connectedShards=feed.online if feed else 0,
                    # Retries for one cutoff cannot count as two advancing decisions for the updater.
                    error=self.errors.get(market),readySymbols=count,waitReasons=reasons,
                    decision=self.metrics.get(market,{}).get('firstDecision',snap.get('decision')),
                    quotes=feed.updates if feed else 0,closed=feed.closed if feed else 0,
                    windows=dict(size=len(feed.windows.items),limit=feed.windows.limit,tf=feed.windows.stats)
                            if feed and hasattr(feed,'windows') else None,
                    metadataCheckedAt=feed.checked if feed else None,metadataCurrent=bool(feed and feed.metadata_current()),
                    lastQuote=feed.last_quote if feed else None,lastClosed=feed.last_bar if feed else None,
                    started=feed.started if feed else None,total=len(feed.symbols) if feed else 0)

    def health(self):
        view=self.reader()
        now=ms()
        markets={k:view.status(k,now) for k in MARKETS}
        ok=True
        for market,feed in view.streams.items():
            rows=view.views.get(view.main[market],{}).get('rows',[])
            timing=timings(feed,rows,now)
            metrics=view.metrics.get(market,{})
            if metrics.get('cutoff')==timing['cutoff']:
                timing['phaseMs']=metrics.get('phaseMs',{})
                timing['lastPassPhaseMs']=metrics.get('lastPassPhaseMs',{})
                timing['passes']=metrics.get('passes',0)
            markets[market]['timing']=timing
            # Updater still requires advancing quotes AND minute closes on both markets.
            ok=ok and bool(timing['groups']['ready']['ws1m']['n']) and self.current(view,market)
        return dict(ok=ok and all(v['readySymbols'] for v in markets.values()),markets=markets,
                    sha=ROOT.name if re.fullmatch('[a-f0-9]{40}',ROOT.name) else 'local',
                    uptime=int(time.monotonic()-STARTED),at=now)

    @staticmethod
    def read_only_row(r,feed,f,now,reason=None):
        """Keep the observed score, never an actionable plan, during quote/transport gaps."""
        s=r['symbol']
        native=feed.native.get(s) if feed else None
        if not native or (r.get('venue'),r.get('native'),r.get('market'),r.get('code'))!=(feed.venue,native,f['market'],f['code']):
            return dict(symbol=s,code=f['code'],state='WAIT',stale=True,reason='Identitas sumber tidak tersedia')
        with feed.lock:
            wait=feed.wait_reason(s,now)
        why=reason or wait or 'Menunggu data segar'
        if wait=='Konflik candle' or why=='Konflik candle' or r.get('incomplete') or r.get('score') is None:
            # Disputed or incomplete inputs must not be shown as verified scores.
            return dict(symbol=s,code=f['code'],market=f['market'],venue=feed.venue,native=native,
                        observedAt=r.get('observedAt'),state='WAIT',stale=True,incomplete=True,
                        reason=wait if wait=='Konflik candle' else (r.get('reason') if r.get('incomplete') else why))
        row=dict(r,state='WAIT',stale=True,reason=why,admitted=False,livePrice=None)
        for field in ('zone','zones','tp','sl','episode','candidate','validUntil','leverage',
                      'targetROI','minTargetROI','stopROI','leverageBasis','roiCost','continuation','structure'):
            row.pop(field,None)
        return row

    def inspect(self,code,s):
        view=self.reader()
        f=view.formulas[code]; market=f['market']; feed=view.streams.get(market)
        now=ms(); snap=view.views.get(code,{})
        row=next((r for r in snap.get('rows',[]) if r['symbol']==s),None)
        if not feed or not feed.metadata_current() or row is None or row.get('observedAt',0)>now:
            return {'status':'UNAVAILABLE'}
        if (row.get('venue'),row.get('native'),row.get('market'),row.get('code'))!=(feed.venue,feed.native.get(s),market,code):
            return {'status':'UNAVAILABLE'}
        missing=feed.missing_profiles(now).get(code)
        if missing:return dict(status='NO_PROFILE',reason=missing)
        if (view.errors.get(market) or not feed.fresh(s,now)
                or not now//60000*60000<=snap.get('decision',0)<=now or row.get('incomplete')):
            result=self.read_only_row(row,feed,f,now,view.errors.get(market))
        else:
            result=super(Live,view).inspect(code,s)
        with self.guard:
            if feed is not self.streams.get(market) or not feed.metadata_current() or self.formulas[code]['id']!=f['id']:
                return {'status':'UNAVAILABLE'}
        current=ms()
        if not feed.fresh(s,current) or not current//60000*60000<=snap.get('decision',0)<=current:
            return self.read_only_row(result,feed,f,current) if 'symbol' in result else result
        return result

    def dashboard(self,preset,now):
        view=self.reader()
        data=view._dashboard(preset,now)
        with self.guard:
            if view.streams!=self.streams:
                # Never return a stale generation under a different venue.
                return dict(error='Venue berubah',retry=True)
        data.update(publication=view.publication)
        return data

    def _dashboard(self,preset,now):
        board = super().dashboard(preset,now)
        if preset=='experimental':
            board['binance']={market:feed.list_status(now) for market,feed in self.streams.items()}
            futures=self.streams.get('futures')
            missing=futures.missing_profiles(now) if futures else {}
            for item in board['boards']:
                f=item['formula']
                market=f['market']
                feed=self.streams.get(market)
                venue=feed.venue if feed else 'OFFLINE'
                item['formula']=dict(f,venue=venue)
                item['history']=[]
                rows=self.views.get(f['code'],{}).get('rows',[])
                item['fresh']=bool(feed and feed.metadata_current() and not self.errors.get(market)
                                   and item['fresh'] and item['at']//60000==now//60000)
                if f['code'] in missing:
                    item.update(profile='NO_PROFILE',reason=missing[f['code']],fresh=False)
                elif feed and not feed.metadata_current():
                    item['reason']='Metadata kedaluwarsa'
                eligible={r['symbol'] for r in rows if item['fresh'] and not r.get('incomplete')
                          and r.get('score') is not None and r.get('venue')==venue
                          and feed.native.get(r['symbol'])==r.get('native') and feed.fresh(r['symbol'],now)}
                item['scored']=len(eligible)
                if market=='spot':
                    item['rows']=[r if r['symbol'] in eligible else
                        self.read_only_row(r,feed,f,now,item.get('reason') or self.errors.get(market)) for r in rows]
                for key in ('signals','watch','tracking'):
                    item[key]=[r for r in item[key] if (key=='tracking' and open_ended(r) and r['state']=='OPEN') or r['symbol'] in eligible]
            return board
        item = board['boards'][0]
        feed = self.streams.get(preset)
        status = self.status(preset,now)
        board.update(provider=status,errors=status['error'],total=status['total'],successful=status['readySymbols'])
        item['formula'] = dict(item['formula'],venue=status['venue'] or 'OFFLINE')
        item['history'] = [e for e in item['history'] if e['plan'].get('venue')==status['venue'] and e['plan'].get('native')]
        if not status['readySymbols']:
            item.update(fresh=False,signals=[],watch=[])
        if feed:
            with feed.lock:
                quotes = dict(feed.quotes)
                tickers = dict(feed.tickers)
            def live(r):
                price,stamp = quotes.get(r['symbol'],(None,0))
                reason=feed.wait_reason(r['symbol'],now)
                ticker=tickers.get(r['symbol'],{})
                fresh=status['metadataCurrent'] and 0<=now-stamp<10000 and 0<ticker.get('quoteReceived',0)<=now
                row = dict(r,livePrice=price if fresh else None,quoteAt=stamp,**ticker)
                if reason or not fresh or not item['fresh']:
                    row=self.read_only_row(row,feed,item['formula'],now,reason or (r.get('reason') if r['state']=='WAIT' else None))
                return row
            item['rows'] = [live(r) for r in item['rows']]
            item['tracking']=[e for e in item['tracking'] if (open_ended(e) and e['state']=='OPEN') or (item['fresh'] and feed.fresh(e['symbol'],now))]
            for key in ('signals','watch'):
                item[key] = [x for r in item[key] if (x:=live(r))['state']!='WAIT']
        else:
            board['spotStatus'] = dict(online=0,recovered=0,error=status['error'])
        return board
    def snapshot(self,app,symbol,venue):
        view=self.reader()
        feed=view.streams.get('futures')
        if not feed or not feed.metadata_current() or venue!=feed.venue or symbol not in feed.symbols:
            raise ValueError('Venue berganti atau tidak tersedia')
        now=ms()
        with feed.lock:
            price,stamp=feed.quotes.get(symbol,(None,0))
            raw={tf:feed.candles(symbol,tf,n,now,require=False,observed_at=now)
                 for tf,n in WINDOWS['futures'].items()}
        charts,ind={},{}
        for tf,bars in raw.items():
            data,charts[tf] = app.detail_bars(bars or [],tf,now,valid_native if venue!='Binance' else valid_kline)
            if data and data[-1]['closeTime'] != now//m.old.TF[tf]*m.old.TF[tf]-1:
                data = []
            ind[tf] = app.detail_indicators(data)
        if not self.current(view,'futures'):raise ValueError('Venue berubah')
        if not ind['5m']['time']:
            raise ValueError('Candle 5m belum siap')
        return dict(symbol=symbol,source=venue+' · '+feed.native[symbol],generatedAt=now,
                    indicators=ind,charts=charts,chart5m=charts.pop('5m'),lastPrice=price if 0<=now-stamp<=10000 else None,
                    issues=[],fundingRatePct=None,markPrice=None,openInterest=dict(available=False),
                    vwap=dict(value=None),analysis=dict(status='WAIT',marketRegime='Paper',riskIllustration=None,
                    trend1h='—',trend4h='—',reasons=['Lihat rincian formula paper.']))
def admin_allowed(headers):
    # Nginx must overwrite (never append) this header from the authenticated account.
    user = os.getenv('SCANNER_ADMIN_USER','')
    return bool(re.fullmatch('[A-Za-z0-9_.-]{1,40}',user) and user.lower() not in ('mama','test')
                and headers.get_all('X-Scalp-User') == [user])


def admin(live):
    import psutil
    root = Path(os.environ['SCANNER_DB']).parent
    mem = psutil.virtual_memory()
    swap = psutil.swap_memory()
    disk = shutil.disk_usage(root)
    sizes = {name:sum(p.stat().st_size for p in root.glob(name+'.sqlite3*') if p.is_file())
             for name in ('signals','market')}
    status = Path('/opt/scalp-releases/status')
    return dict(**live.health(),cpu=psutil.cpu_percent(.12),ram=[mem.total-mem.available,mem.total],
                swap=[swap.used,swap.total],disk=[disk.used,disk.total],db=sizes,
                updater=status.read_text()[:100] if status.is_file() else 'Tidak ada status',
                enabled=Path('/etc/scalp-radar/update.enabled').is_file())


def handler(app,live):
    class Handler(app.Handler):
        def reply(self,status,obj):
            self._reply(status,json.dumps(obj,allow_nan=False).encode(),'application/json')

        def do_GET(self):
            route = urlparse(self.path)
            path = route.path
            query = {k:v[0] for k,v in parse_qs(route.query,keep_blank_values=True).items()}
            if path in ('/','/index.html','/ui.js','/sw.js','/manifest.webmanifest','/icon.png','/api/live-config'):
                return super().do_GET()
            if path in ('/api/calibration','/api/calibration.csv','/api/data.csv'):
                return self.audit_view(route)
            if path=='/api/entry-data':
                return self.audit_view(route)
            if path == '/api/publication':return self.reply(200,dict(version=live.publication,serverTime=ms()))
            if path == '/api/health':
                data = live.health()
                return self.reply(200 if data['ok'] else 503,data)
            if path == '/api/admin' and admin_allowed(self.headers):
                return self.reply(200,admin(live))
            if path == '/api/scan' and query.get('preset','futures') in (*MARKETS,'experimental'):
                data=live.dashboard(query.get('preset','futures'),ms())
                return self.reply(503 if data.get('retry') else 200,data)
            if path == '/api/usdt':
                data = app.usdt_tracker()
                with live.guard:
                    feed = live.streams.get('spot')
                    if feed and 'BTCUSDT' in feed.quotes:
                        with feed.lock:
                            price,t = feed.quotes['BTCUSDT']
                            points = list(feed.btc)
                        data['markets']['BTC'] = dict(price=price,source=feed.venue+' Spot BTC/USDT',at=t,
                            changePct=100*(price/points[0][1]-1) if len(points)>1 else None,points=points,
                            status='FRESH' if 0<=ms()-t<=10000 else 'STALE')
                return self.reply(200,data)
            if path == '/api/paper/inspect' and query.get('code') in live.codes:
                data = live.inspect(query['code'],query.get('symbol'))
                return self.reply(200,data)
            if path == '/api/snapshot':
                try:
                    if 'market' in query:
                        view=live.reader()
                        data=app.cached_snapshot(view,query,ms())
                        if not live.current(view,query['market']):raise ValueError('Venue berubah')
                        return self.reply(200,data)
                    return self.reply(200,live.snapshot(app,query.get('symbol'),query.get('venue')))
                except ValueError as exc:
                    return self.reply(503,dict(error=str(exc)))
            return self.reply(404,dict(error='Tidak tersedia'))

        def do_POST(self):
            self.reply(405,dict(error='Read only'))

        def log_message(self,*args):
            pass
    return Handler


async def serve():
    config = preflight()
    os.environ.update(SCANNER_COMPACT='1',SCANNER_PAPER='home')
    import app
    app.USDT_MARKETS.pop('BTC',None)
    live = app.PAPER = Live(app.SCREEN_HISTORY,app.ARCHIVE,config)
    http = ThreadingHTTPServer(('127.0.0.1',8765),handler(app,live))
    thread = threading.Thread(target=http.serve_forever,daemon=True)
    thread.start()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT,signal.SIGTERM):
        loop.add_signal_handler(sig,stop.set)
    tasks = [asyncio.create_task(supervise(market,app.ARCHIVE,live.attach)) for market in MARKETS]
    try:
        while not stop.is_set():
            for task in tasks:
                if task.done():
                    task.result()
            await asyncio.to_thread(live.run_ticks)
            await asyncio.sleep(.5)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        http.shutdown()
        http.server_close()
        thread.join()


if __name__ == '__main__':
    if not sys.platform.startswith('linux') or os.getuid()==0:
        raise SystemExit('Linux VPS non-root only')
    if (os.environ.get('SCANNER_DB')!='/var/lib/scalp-radar/database/signals.sqlite3' or
            os.environ.get('SCANNER_FORMULAS')!='/etc/scalp-radar/formulas.json'):
        raise SystemExit('Unexpected local profile')
    if sys.argv[1:] == ['--preflight']:
        preflight()
    else:
        asyncio.run(serve())
