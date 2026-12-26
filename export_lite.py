"""Compact cumulative analysis export, read-only, no full SQLite copy."""
import argparse,csv,io,json,os,sqlite3,sys,tempfile,time,traceback,zipfile
from datetime import datetime
from contextlib import contextmanager
from pathlib import Path
from database_location import existing_database,configured
from candle_recovery import AUDIT_SCHEMA, AUDIT_LIMIT
from r08_session import portable_r08
ROOT=Path(__file__).resolve().parent
MAX_ZIP=9*1024*1024
QUERY_SECONDS=8
SUMMARY_SECONDS=75
DETAIL_SECONDS=25

def progress(message):print(message,flush=True)

@contextmanager
def query_budget(db,deadline,seconds=QUERY_SECONDS):
    # Each query and phase is bounded in routine mode; complete mode passes None.
    if deadline is None:
        yield;return
    end=min(deadline,time.monotonic()+seconds)
    if time.monotonic()>=end:raise sqlite3.OperationalError('export time budget reached')
    db.set_progress_handler(lambda:int(time.monotonic()>=end),10000)
    try:yield
    finally:db.set_progress_handler(None,0)

STEPS={'kline_1m':60000,'kline_5m':300000,'kline_15m':900000,'kline_1h':3600000,'kline_4h':14400000}
def rows(db,sql,args=()):
    return [dict(r) for r in db.execute(sql,args)]
def continuity(db,now,deadline=None,unavailable=None):
    """Observed history span and recent gaps, not proof of listing dates."""
    result=[]
    day=now-86400000
    for kind,step in STEPS.items():
        last=now//step*step-1
        try:
            with query_budget(db,deadline):
                data=rows(db,"""SELECT symbol,COUNT(*) n,MIN(source_ts) first,MAX(source_ts) latest,
                  SUM(CASE WHEN source_ts>=? THEN 1 ELSE 0 END) recent,
                  SUM(CASE WHEN (source_ts+1)%?!=0 THEN 1 ELSE 0 END) offGrid
                  FROM market_observations WHERE kind=? AND source_ts<=? AND received_at<=? GROUP BY symbol""",
                  (day,step,kind,last,now))
        except sqlite3.OperationalError as exc:
            if unavailable is None:raise
            unavailable['continuity_'+kind]=str(exc);continue
        for r in data:
            first,latest=r['first'],r['latest']
            # Only observed-span denominator; never assume continuous listing before first observation.
            expected=(latest-first)//step+1 if not r['offGrid'] else None
            recent_start=max(first,((day+1+step-1)//step)*step-1)
            expected_recent=max(0,(last-recent_start)//step+1) if not r['offGrid'] else None
            r.update(kind=kind,intervalMs=step,expectedWithinSpan=expected,
                     missingWithinSpan=expected-r['n'] if expected is not None else None,
                     expectedRecent=expected_recent,
                     missingRecent=expected_recent-r['recent'] if expected_recent is not None else None,
                     lagMs=last-latest)
            result.append(r)
    return result

def daily_continuity(db,now,deadline=None,unavailable=None):
    """24h-only coverage; full-window expectation assumes coin active throughout."""
    day=now-86400000;result=[];universe=set()
    try:
        with query_budget(db,deadline):
            row=db.execute("SELECT reasons FROM r111_cycles WHERE cutoff<=? ORDER BY cutoff DESC LIMIT 1",(now,)).fetchone()
        if row:universe={s for group in json.loads(row[0]).values() for s in group}
    except (sqlite3.OperationalError,ValueError,TypeError) as exc:
        if unavailable is not None:unavailable['daily_current_universe']=str(exc)
    for kind,step in STEPS.items():
        last=now//step*step-1;start=((day+1+step-1)//step)*step-1
        try:
            with query_budget(db,deadline):
                data=rows(db,"SELECT symbol,COUNT(*) n,MIN(source_ts) first,MAX(source_ts) latest,SUM((source_ts+1)%?!=0) offGrid FROM market_observations WHERE kind=? AND source_ts BETWEEN ? AND ? AND received_at<=? GROUP BY symbol",(step,kind,start,last,now))
        except sqlite3.OperationalError as exc:
            if unavailable is None:raise
            unavailable['continuity_'+kind]=str(exc);continue
        seen={r['symbol']:r for r in data}
        for symbol in sorted(universe|set(seen)):
            r=seen.get(symbol,{'symbol':symbol,'n':0,'first':None,'latest':None,'offGrid':0})
            expected=(last-start)//step+1 if not r['offGrid'] else None
            r.update(kind=kind,intervalMs=step,recent=r['n'],expectedRecentAssumingActive=expected,
                     missingRecentAssumingActive=expected-r['n'] if expected is not None else None,
                     lagMs=last-r['latest'] if r['latest'] is not None else None)
            result.append(r)
    return result

def collect(db,now,deadline=None,notify=lambda message:None,daily_only=False):
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    out={'schema':'scalp-radar-lite-v1','exportedAtMs':now,'counts':{},'sections':{},'unavailable':{},
         'note':'Cumulative and last 24h summaries; overlapping events, assumed costs in percentage points, no real fills. Missing returns are not zero.'}
    pending=[]
    def q(name,required,sql,args=()):
        if daily_only and (name.endswith('_all') or name in ('archive_coverage','dashboard_status')):return
        if not set(required)<=tables:
            out['unavailable'][name]='missing tables: '+','.join(sorted(set(required)-tables));return
        pending.append((name,sql,args))
    day=now-86400000
    q('archive_coverage',['market_observations'],"SELECT kind,COUNT(*) n,COUNT(DISTINCT symbol) pairs,MIN(source_ts) first,MAX(source_ts) latest,MAX(received_at) received FROM market_observations GROUP BY kind")
    q('archive_runs',['market_collection_runs'],"SELECT * FROM market_collection_runs ORDER BY id DESC LIMIT 48")
    q('archive_errors',['market_collection_errors'],"SELECT symbol,kind,at,message FROM market_collection_errors ORDER BY id DESC LIMIT 100")
    q('dashboard_status',['events'],"SELECT status,end_reason,COUNT(*) n FROM events GROUP BY 1,2")
    q('r10_meta',['r10_meta'],"SELECT * FROM r10_meta")
    for label,where,args in [('all','',()),('24h',' WHERE cutoff>=?',(day,))]:
        q('r10_coverage_'+label,['r10_cycles'],"SELECT regime,COUNT(*) cycles,AVG(1.0*observed/NULLIF(universe,0)) observed,AVG(1.0*fresh/NULLIF(universe,0)) fresh,AVG(1.0*atr_ready/NULLIF(universe,0)) atrReady,AVG((decision-cutoff)/1000.0) lagSec FROM r10_cycles"+where+" GROUP BY 1",args)
        q('r111_moves_'+label,['r111_moves'],"SELECT direction,v1_class,v2_class,COUNT(*) n,AVG(v1_lead_ms) v1LeadMs,AVG(v2_lead_ms) v2LeadMs FROM r111_moves"+where+" GROUP BY 1,2,3",args)
        q('r111_drop_reasons_'+label,['r111_cycles'],"SELECT j.key reason,COUNT(*) cycles,SUM(json_array_length(j.value)) symbolCycles FROM r111_cycles c,json_each(c.reasons) j"+where+" GROUP BY 1",args)
        q('r111_regime_'+label,['r111_cycles'],"SELECT json_extract(regime,'$.regime') regime,json_extract(regime,'$.nativeContext.regime') nativeRegime,COUNT(*) cycles,AVG(json_extract(regime,'$.coverage')) coverage FROM r111_cycles"+where+" GROUP BY 1,2",args)
        for pre in ('r11','r111'):
            q(pre+'_coverage_'+label,[pre+'_cycles'],f"SELECT COUNT(*) cycles,AVG(1.0*eligible/NULLIF(universe,0)) eligibleShare,MIN(cutoff) first,MAX(cutoff) latest FROM {pre}_cycles"+where,args)
    for label,where,args in [('all','',()),('24h',' WHERE s.decision>=?',(day,))]:
        q('r10_outcomes_'+label,['r10_setups','r10_outcomes'],
          "SELECT s.source,s.direction,s.regime,o.horizon,o.policy,COUNT(*) n,COUNT(o.gross_pct) observed,SUM(o.state='UNOBSERVED') unobserved,SUM(o.state='TARGET') targets,SUM(o.state='STOP') stops,AVG(o.gross_pct) gross,AVG(o.gross_pct)-.10 net010,AVG(o.gross_pct)-.20 net020,AVG(o.gross_pct)-.35 net035 FROM r10_setups s JOIN r10_outcomes o ON o.setup_id=s.id"+where+" GROUP BY 1,2,3,4,5",args)
        q('r10_rules_'+label,['r10_setups','r10_outcomes','r10_meta'],
          "SELECT json_extract(t.value,'$.id') filter_id,json_extract(t.value,'$.version') version,s.source,s.direction,s.regime,CASE WHEN s.decision<(SELECT value FROM r10_meta WHERE key='holdout_start') THEN 'DEVELOPMENT' ELSE 'HOLDOUT' END period,o.horizon,o.policy,COUNT(*) n,COUNT(o.gross_pct) observed,COUNT(DISTINCT CASE WHEN o.gross_pct IS NOT NULL THEN s.symbol END) coins,SUM(o.state='UNOBSERVED') unobserved,AVG(o.gross_pct) gross,AVG(o.gross_pct)-.20 net020 FROM r10_setups s JOIN r10_outcomes o ON o.setup_id=s.id,json_each(s.tags) t"+where+" GROUP BY 1,2,3,4,5,6,7,8",args)
    for pre in ('research','ws'):
        confirm=',o.confirm' if pre=='research' else ''
        for label,where,args in [('all','',()),('24h',' WHERE c.candle_time>=?',(day,))]:
            q(pre+'_rules_'+label,[pre+'_candidates',pre+'_outcomes'],
              f"SELECT c.filter_id,c.version,c.direction,o.horizon{confirm},COUNT(*) n,SUM(o.state='TARGET') targets,SUM(o.state='STOP') stops,SUM(o.state='TIMEOUT') timeouts,SUM(o.state='UNOBSERVED') unobserved,AVG(CASE o.state WHEN 'TARGET' THEN c.target-.20 WHEN 'STOP' THEN -c.stop-.20 WHEN 'TIMEOUT' THEN o.endpoint_pct-.20 END) net020,AVG((c.observed_at-c.candle_time)/1000.0) lagSec FROM {pre}_candidates c JOIN {pre}_outcomes o ON c.id=o.candidate_id"+where+" GROUP BY 1,2,3,4"+(',5' if confirm else ''),args)
    for pre in ('r11','r111'):
        for label,where,args in [('all','',()),('24h',' WHERE r.decision>=?',(day,))]:
            q(pre+'_outcomes_'+label,[pre+'_ready',pre+'_outcomes',pre+'_events'],
              f"SELECT json_extract(e.payload,'$.setup') setup,json_extract(e.payload,'$.features.entryVariant') variant,r.direction,COUNT(*) ready,COUNT(o.state) settled,SUM(o.state='UNOBSERVED') unobserved,SUM(o.state='TARGET') targets,SUM(o.state='STOP') stops,AVG(o.gross_pct) gross,AVG(o.gross_pct)-.10 net010,AVG(o.gross_pct)-.20 net020,AVG(o.gross_pct)-.35 net035,AVG(o.mfe) mfe,AVG(o.mae) mae,AVG(json_extract(e.payload,'$.prepareLeadMs')) leadMs,AVG((r.decision-r.cutoff)/1000.0) lagSec FROM {pre}_ready r LEFT JOIN {pre}_outcomes o USING(symbol,cutoff) LEFT JOIN {pre}_events e ON e.symbol=r.symbol AND e.cutoff=r.cutoff AND e.state='READY'"+where+" GROUP BY 1,2,3",args)
            q(pre+'_reasons_'+label,[pre+'_events'],f"SELECT state,json_extract(payload,'$.reason') reason,COUNT(*) n FROM {pre}_events"+(' WHERE decision>=?' if label=='24h' else '')+" GROUP BY 1,2",args)
            q(pre+'_coin_'+label,[pre+'_ready',pre+'_outcomes'],f"SELECT r.symbol,r.direction,COUNT(*) ready,COUNT(o.gross_pct) observed,AVG(o.gross_pct) gross,AVG(o.gross_pct)-.20 net020 FROM {pre}_ready r LEFT JOIN {pre}_outcomes o USING(symbol,cutoff)"+where+" GROUP BY 1,2",args)
    for label,where,args in [('all','',()),('24h',' WHERE e.decision>=?',(day,))]:
        q('r112_outcomes_'+label,['r112_entries','r112_outcomes'],"SELECT e.cohort,e.direction,o.horizon,o.policy,COUNT(*) n,COUNT(o.gross_pct) observed,SUM(o.state='UNOBSERVED') unobserved,AVG(o.gross_pct) gross,AVG(o.gross_pct)-.10 net010,AVG(o.gross_pct)-.20 net020,AVG(o.gross_pct)-.35 net035,AVG(o.mfe) mfe,AVG(o.mae) mae FROM r112_entries e JOIN r112_outcomes o USING(symbol,cutoff,cohort)"+where+" GROUP BY 1,2,3,4",args)
    q('daily_r12_coverage',['r12_cycles'],"SELECT COUNT(*) cycles,SUM(universe) universeObservations,SUM(eligible) eligibleObservations,MIN(cutoff) first,MAX(cutoff) latest FROM r12_cycles WHERE cutoff>=? AND cutoff<=?",(day,now))
    q('daily_r12_formula_coverage',['r12_cycles'],"SELECT j.key formula,SUM(j.value) available FROM r12_cycles c,json_each(c.coverage) j WHERE c.cutoff>=? AND c.cutoff<=? GROUP BY 1",(day,now))
    q('daily_r12_chase_diagnostics',['r12_chase_diagnostics'],"SELECT j.key reason,SUM(j.value) n FROM r12_chase_diagnostics c,json_each(c.counts) j WHERE c.cutoff>=? AND c.cutoff<=? GROUP BY 1",(day,now))
    q('daily_r7_forward',['r7_cycles'],"SELECT j.key metric,SUM(j.value) n FROM r7_cycles c,json_each(c.counts) j WHERE c.cutoff>=? AND c.cutoff<=? GROUP BY 1",(day,now))
    q('daily_r12_reasons',['r12_cycles'],"SELECT j.key reason,SUM(j.value) n FROM r12_cycles c,json_each(c.reasons) j WHERE c.cutoff>=? AND c.cutoff<=? GROUP BY 1",(day,now))
    q('daily_r12_events',['r12_events'],"SELECT rule,state,direction,COUNT(*) n,AVG(decision-cutoff) lagMs FROM r12_events WHERE cutoff>=? AND cutoff<=? GROUP BY 1,2,3",(day,now))
    q('daily_r12_outcomes',['r12_entries','r12_outcomes'],"SELECT e.rule,e.direction,o.horizon,COUNT(*) n,COUNT(o.gross) observed,AVG(o.gross) gross,AVG(o.gross)-.10 net010,AVG(o.gross)-.20 net020,AVG(o.gross)-.35 net035,AVG(o.mfe) mfe,AVG(o.mae) mae FROM r12_entries e JOIN r12_outcomes o ON e.id=o.entry_id WHERE e.cutoff>=? AND e.cutoff<=? GROUP BY 1,2,3",(day,now))
    q('ws_coin_24h',['ws_minute_snapshots'],"SELECT symbol,COUNT(*) n,MIN(candle_time) first,MAX(candle_time) latest,AVG(observed_at-candle_time) lagMs,SUM(json_extract(payload,'$.micro.coverage.trades')=1) tradeCovered,SUM(json_extract(payload,'$.micro.coverage.depth')=1) depthCovered FROM ws_minute_snapshots WHERE candle_time>=? GROUP BY symbol",(day,))
    # Daily all-coin denominators, not capped event samples.
    q('daily_scan_cycles',['scan_live_cycles'],"SELECT COUNT(*) cycles,MIN(started_at) first,MAX(finished_at) latest,AVG(finished_at-started_at) meanDurationMs,MAX(finished_at-started_at) maxDurationMs,SUM(processed) processed,SUM(successful) successful,SUM(cache_skipped) cacheSkipped,SUM(failed) failed,MAX(json_extract(payload,'$.cpuWorkers')) cpuWorkers,AVG(json_extract(payload,'$.cpuCalcMs')) meanCpuCalcMs,AVG(json_extract(payload,'$.cpuElapsedMs')) meanCpuElapsedMs,SUM(json_extract(payload,'$.cpuFallbacks')) cpuFallbacks,SUM(json_extract(payload,'$.computed')) computed,AVG(json_extract(payload,'$.phaseMetrics.computeWallMs')) meanComputeWallMs,MAX(json_extract(payload,'$.phaseMetrics.computeWallMs')) maxComputeWallMs,AVG(json_extract(payload,'$.phaseMetrics.dbLockWaitMs')) meanDbLockWaitMs,MAX(json_extract(payload,'$.phaseMetrics.dbLockWaitMs')) maxDbLockWaitMs,AVG(json_extract(payload,'$.phaseMetrics.dbBatchMs')) meanDbBatchMs,AVG(json_extract(payload,'$.phaseMetrics.researchStageMs')) meanResearchStageMs,AVG(json_extract(payload,'$.phaseMetrics.cacheCheckMs')) meanCacheCheckMs,AVG(json_extract(payload,'$.phaseMetrics.contextSumMs')) meanContextSumMs FROM scan_live_cycles WHERE started_at>=? AND started_at<=?",(day,now))
    q('daily_research_queue',['scan_research_queue'],"SELECT COUNT(*) pending,MIN(observed_at) oldest,MAX(observed_at) newest FROM scan_research_queue")
    q('daily_coin_r111_reasons',['r111_cycles'],"SELECT s.value symbol,j.key reason,COUNT(*) n FROM r111_cycles c,json_each(c.reasons) j,json_each(j.value) s WHERE c.cutoff>=? AND c.cutoff<=? GROUP BY 1,2",(day,now))
    q('daily_coin_r111_eligible',['r111_cycles'],"SELECT s.value symbol,COUNT(*) n FROM r111_cycles c,json_each(c.eligible_symbols) s WHERE c.cutoff>=? AND c.cutoff<=? GROUP BY 1",(day,now))
    q('daily_coin_movement',['r111_moves'],"SELECT symbol,direction,v1_class,v2_class,COUNT(*) n,MAX(ABS(ret15)) maxAbsRet15,AVG(v2_lead_ms) leadMs FROM r111_moves WHERE cutoff>=? AND cutoff<=? GROUP BY 1,2,3,4",(day,now))
    q('daily_coin_r08',['research_snapshots'],"SELECT symbol,COUNT(*) n,MAX(recorded_at-candle_time) maxLagMs,AVG(recorded_at-candle_time) avgLagMs,SUM(json_extract(payload,'$.potentialUp')=1) up,SUM(json_extract(payload,'$.potentialDown')=1) down,MAX(json_extract(payload,'$.longScore')) maxLong,MAX(json_extract(payload,'$.shortScore')) maxShort,COUNT(json_extract(payload,'$.researchFeatures.extraIndicators.5m.adx14')) extraCovered FROM research_snapshots WHERE candle_time>=? AND candle_time<=? GROUP BY 1",(day,now))
    q('daily_promotion_reasons',['scan_live_cycles'],"SELECT p.key reason,SUM(p.value) n,COUNT(*) cycles FROM scan_live_cycles c,json_each(c.payload,'$.phaseMetrics.promotion') p WHERE c.started_at>=? AND c.started_at<=? GROUP BY 1",(day,now))
    q('daily_coin_promotion',['scan_live_cycles'],"SELECT s.key symbol,d.key direction,d.value reason,COUNT(*) n FROM scan_live_cycles c,json_each(c.payload,'$.promotionCoinReasons') s,json_each(s.value) d WHERE c.started_at>=? AND c.started_at<=? GROUP BY 1,2,3",(day,now))
    q('daily_market_cohort',['research_snapshots'],"SELECT COALESCE(json_extract(payload,'$.universeVersion'),'LEGACY_OR_UNKNOWN') universeVersion,COALESCE(json_extract(payload,'$.contractType'),'UNKNOWN') contractType,COALESCE(json_extract(payload,'$.underlyingType'),'UNKNOWN') underlyingType,COUNT(*) n,COUNT(DISTINCT symbol) symbols FROM research_snapshots WHERE recorded_at>=? AND recorded_at<=? GROUP BY 1,2,3",(day,now))
    q('daily_cache_first_missing',['scan_live_cycles'],"SELECT m.key timeframe,SUM(m.value) n FROM scan_live_cycles c,json_each(c.payload,'$.phaseMetrics.cacheFirstMissingTf') m WHERE c.started_at>=? AND c.started_at<=? GROUP BY 1",(day,now))
    q('daily_coin_dashboard',['events'],"SELECT symbol,direction,status,end_reason,COUNT(*) n FROM events WHERE started_at>=? AND started_at<=? GROUP BY 1,2,3,4",(day,now))
    q('daily_coin_r112',['r112_entries','r112_outcomes'],"SELECT e.symbol,e.cohort,e.direction,COUNT(*) n,COUNT(o.gross_pct) observed,AVG(o.gross_pct) gross,AVG(o.gross_pct)-.20 net020 FROM r112_entries e JOIN r112_outcomes o USING(symbol,cutoff,cohort) WHERE e.decision>=? AND e.decision<=? AND o.horizon=15 AND o.policy='FIXED' GROUP BY 1,2,3",(day,now))
    # Outcome labels are FUTURE observations relative to the actual frozen feature time.
    # No historical backfill of features, no simulated live receipt, no ranking changes.
    study="""WITH anchors AS (
      SELECT symbol,candle_time,recorded_at,json_extract(payload,'$.researchFeatures.extraIndicators') features,
        ((recorded_at+59999)/60000)*60000 AS entry
      FROM research_snapshots WHERE recorded_at>=? AND recorded_at<=?
    ), measured AS (
      SELECT a.*,CAST(json_extract(b.payload,'$[1]') AS REAL) open_px,
        CAST(json_extract(z.payload,'$[4]') AS REAL) close_px
      FROM anchors a
      LEFT JOIN market_observations b ON b.kind='kline_1m' AND b.symbol=a.symbol AND b.source_ts=a.entry+59999 AND b.received_at<=?
      LEFT JOIN market_observations z ON z.kind='kline_1m' AND z.symbol=a.symbol AND z.source_ts=a.entry+899999 AND z.received_at<=?
    ), labelled AS (
      SELECT *,CASE WHEN features IS NULL THEN 'NO_FEATURE'
        WHEN recorded_at<candle_time OR recorded_at-candle_time>60000 THEN 'LATE_FEATURE'
        WHEN entry+899999>=? THEN 'PENDING'
        WHEN open_px IS NULL OR close_px IS NULL OR open_px<=0 OR close_px<=0 THEN 'MISSING_FUTURE'
        WHEN 100*(close_px/open_px-1)>=1 THEN 'UP'
        WHEN 100*(close_px/open_px-1)<=-1 THEN 'DOWN'
        WHEN ABS(100*(close_px/open_px-1))<=.3 THEN 'FLAT'
        ELSE 'OTHER' END label FROM measured
    ) """
    q('daily_indicator_cohort',['research_snapshots','market_observations'],study+
      "SELECT symbol,label,COUNT(*) n FROM labelled GROUP BY 1,2",(day,now,now,now,now))
    # Expand indicators only after the two future-price lookups and label
    # calculation. Otherwise SQLite can repeat JSON work for every indicator.
    profile_study = (study.replace('labelled AS (','labelled AS MATERIALIZED (')
                     if sqlite3.sqlite_version_info >= (3,35,0) else study)
    q('daily_indicator_profile',['research_snapshots','market_observations'],profile_study+
      """SELECT label,tf.key timeframe,v.key indicator,COUNT(*) n,COUNT(DISTINCT symbol) coins,
      AVG(v.value) mean,AVG(v.value*v.value) meanSquare,MIN(v.value) min,MAX(v.value) max
      FROM labelled,json_each(features) tf,json_each(tf.value) v
      WHERE label IN ('UP','DOWN','FLAT','OTHER') AND v.type IN ('real','integer')
      GROUP BY 1,2,3""",(day,now,now,now,now))
    # Recent R11.1/R11 sections first, then operational coverage and other recent
    # results; expensive historical rule expansion is lower priority.
    def priority(item):
        name=item[0]
        if name.startswith('daily_indicator_'):return 3
        if name.startswith('daily_') or name=='ws_coin_24h':return -1
        if name.startswith(('r112_','r111_')) and name.endswith('_24h'):return 0
        if name.startswith('r11_') and name.endswith('_24h'):return 1
        if name.startswith(('archive_runs','archive_errors','r10_meta','dashboard_status')):return 2
        if name.endswith('_24h'):return 3
        if name.startswith(('r112_','r111_','r11_')):return 4
        if name=='archive_coverage':return 5
        return 6
    for i,(name,sql,args) in enumerate(sorted(pending,key=priority),1):
        notify('Summary %d/%d: %s'%(i,len(pending),name))
        try:
            with query_budget(db,deadline):out['sections'][name]=rows(db,sql,args)
        except sqlite3.OperationalError as e:out['unavailable'][name]=str(e)
    for t in sorted(tables) if not daily_only else ():
        if t.startswith(('r10_','r11_','r111_','r112_','ws_','research_','market_')) or t in ('events','last_rows','scan_research_queue','scan_live_cycles'):
            try:
                with query_budget(db,deadline):
                    out['counts'][t]=db.execute('SELECT COUNT(*) FROM "'+t.replace('"','""')+'"').fetchone()[0]
            except sqlite3.OperationalError as e:out['unavailable']['count:'+t]=str(e)
    out['indicatorStudy']={'version':'future15-endpoint-v1','entry':'next 1m open at or after recorded_at','horizonMinutes':15,'maxFeatureLagMs':60000,'upPct':1,'downPct':-1,'flatAbsPct':.3,'note':'Exploratory endpoint cohorts, not independent trades or matched controls; missing endpoints and late features excluded, no intra-window path claim.'}
    out['dailyWindow']={'fromMs':day,'toMs':now,'kind':'rolling_24h','completeSections':[k for k in out['sections'] if k.startswith('daily_')],'missingSections':{k:v for k,v in out['unavailable'].items() if k.startswith('daily_')}}
    return out,tables

def json_write(z,name,value):
    z.writestr(name,json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False))
def csv_query(db,sql,args=()):
    cur=db.execute(sql,args);buf=io.StringIO(newline='');w=csv.writer(buf)
    w.writerow([x[0] for x in cur.description]);w.writerows(cur)
    return buf.getvalue().encode('utf-8')
def csv_dict(data):
    if not data:return b''
    buf=io.StringIO(newline='');w=csv.DictWriter(buf,fieldnames=list(data[0]));w.writeheader();w.writerows(data)
    return buf.getvalue().encode('utf-8')

def freeze_runtime(folder, now, errors):
    """Capture bounded runtime files once before long SQL queries and ZIP retries."""
    files={}
    info={}
    for name in ('candle-recovery-session.json','r10-heartbeat.json','r10-runtime.jsonl'):
        path=folder/name
        if not path.is_file():continue
        try:
            limit=AUDIT_LIMIT if name=='candle-recovery-session.json' else 128*1024
            with path.open('rb') as handle:
                if name.endswith('.jsonl'):
                    handle.seek(max(0,os.fstat(handle.fileno()).st_size-limit))
                    if handle.tell():handle.readline(limit)
                raw=handle.read(limit+1)
            if len(raw)>limit:raise ValueError('runtime file exceeds limit')
            if name.endswith('.jsonl'):
                files[name]=b''.join(line for line in raw.splitlines(keepends=True)
                                    if line.strip() and float(json.loads(line)['time'])*1000<=now)
                continue
            data=json.loads(raw)
            if name=='candle-recovery-session.json':
                if data.get('schema')!=AUDIT_SCHEMA:raise ValueError('unknown recovery audit schema')
                start=int(data['startedMs'])
                last=(data.get('lastScan') or {}).get('observedMs')
                if start>now or (last is not None and not start<=int(last)<=now):
                    raise ValueError('session or scan outside export cutoff')
                info.update(sessionStartMs=start,sessionId=data['sessionId'],lastScanMs=last,
                            commit=data['source'].get('commit'))
            else:
                if float(data['time'])*1000>now:raise ValueError('heartbeat after export cutoff')
                info['heartbeatStartMs']=int(data['started']*1000)
            files[name]=data
        except (OSError,ValueError,KeyError,OverflowError,TypeError,AttributeError) as exc:
            errors[name]=str(exc)
    if 'heartbeatStartMs' in info and 'sessionStartMs' in info:
        same=info['sessionStartMs']==info['heartbeatStartMs']
        info['matchingProcessStart']=same
        if not same:
            files.pop('r10-heartbeat.json',None)
            errors['r10-heartbeat.json']='heartbeat belongs to a different process start'
    return files,info

def export(source,dest,coin=None,hours=24,now=None,complete=False,notify=lambda message:None,daily_only=False,detail=False,expected_session=None):
    if detail and (coin or not daily_only):
        raise ValueError('Detail requires a daily report without --coin')
    source=Path(source).resolve();dest=Path(dest).resolve()
    if source==dest or dest.exists():raise RuntimeError('Destination exists or equals database')
    now=int(time.time()*1000) if now is None else now
    if not 1<=hours<=168:raise ValueError('hours must be 1–168')
    dest.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(source.as_uri()+'?mode=ro',uri=True,timeout=10);db.row_factory=sqlite3.Row
    tmp=None
    try:
        fd,name=tempfile.mkstemp(prefix='lite-',suffix='.tmp',dir=dest.parent)
        os.close(fd);tmp=Path(name)
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        optional_errors={}
        runtime_files,runtime_info=freeze_runtime(source.parent,now,optional_errors)
        if expected_session is not None and (runtime_info.get('matchingProcessStart') is not True or
                (runtime_info.get('sessionId'),runtime_info.get('commit'))!=expected_session):
            raise RuntimeError('Scanner session changed since source selection; run the export again.')
        # Reserve a separate continuity budget so heavy rule history cannot starve it.
        summary,tables=collect(db,now,None if complete else time.monotonic()+SUMMARY_SECONDS,notify,daily_only=daily_only)
        summary['databaseBytes']=source.stat().st_size
        summary['mode']='daily' if daily_only else 'complete' if complete else 'routine'
        summary['queryBudgetsEnabled']=not complete
        notify('Checking coin continuity...')
        coverage_fn=daily_continuity if daily_only else continuity
        cont=coverage_fn(db,now,None if complete else time.monotonic()+25,summary['unavailable']) if 'market_observations' in tables else []
        if 'market_observations' not in tables:summary['unavailable']['continuity']='missing market_observations'
        detail_deadline=None if complete else time.monotonic()+DETAIL_SECONDS
        def optional(name,fn):
            try:
                with query_budget(db,detail_deadline):return fn()
            except (sqlite3.OperationalError,OSError,ValueError) as exc:
                optional_errors[name]=str(exc);return None
        specs=[('scan_live_cycles',288),('r111_cycles',360),('r11_cycles',360),('r10_cycles',720),('r111_moves',2000),
               ('r111_events',1500),('r11_events',1000),('r111_ready',1500),('r111_outcomes',1500),('r11_ready',1000),('r11_outcomes',1000)]
        reach=None
        if (daily_only and not coin and runtime_info.get('matchingProcessStart')
                and runtime_info.get('lastScanMs') and runtime_info.get('commit')
                and {'events','research_snapshots','market_observations'}<=tables):
            # Compute once from the frozen read transaction, even across size retries.
            reach=optional('r08-session-reach.json',lambda:portable_r08(db,runtime_info,now))
        def write(scale):
            manifest={'schema':summary['schema'],'snapshotMs':now,'detailLimits':{},'coin':coin,'hours':hours if coin else None,
                'note':'Not a restorable backup. Per-coin continuity is computed from all stored aligned candle timestamps, not the raw sample. Recent window ends at the last expected closed candle. Unknown listing dates/delisting can affect missing counts. Raw optional details are not representative.'}
            manifest['omittedDetails']={}
            if detail:manifest['detailIndex']='detail/manifest.json'
            if daily_only:manifest['note']='Rolling 24h exact aggregate queries over recorded data, not full raw replay. Candle expectation assumes each coin active throughout; listing changes may alter denominator. Older cumulative queries intentionally omitted. Optional raw samples remain capped.'
            with zipfile.ZipFile(tmp,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
                json_write(z,'summary.json',summary);z.writestr('coin_continuity.csv',csv_dict(cont))
                # Explicit coin diagnostics: don't let global newest-event sampling hide the requested symbol.
                if coin:
                    start=now-hours*3600000
                    targets=[('research_snapshots','candle_time'),('research_candidates','candle_time'),
                             ('events','started_at'),('ws_minute_snapshots','candle_time'),
                             ('r11_events','cutoff'),('r111_events','cutoff'),('r112_events','cutoff')]
                    for table,clock in targets:
                        name='coin_'+table
                        if table not in tables:
                            optional_errors[name]='table unavailable'
                            continue
                        # Keep targeted records across ZIP scales; explicit omission on query error.
                        sql=f'SELECT * FROM {table} WHERE symbol=? AND {clock} BETWEEN ? AND ? ORDER BY {clock}'
                        try:
                            with query_budget(db,None if complete else time.monotonic()+8):
                                data=csv_query(db,sql,(coin,start,now))
                        except (sqlite3.OperationalError,OSError,ValueError) as exc:
                            optional_errors[name]=str(exc);data=None
                        if data is not None:z.writestr(name+'.csv',data)
                    manifest['coinDiagnostics']={'symbol':coin,'fromMs':start,'toMs':now,'note':'Targeted recorded rows only, not proof of all promotion rejections; missing tables/errors in omittedDetails.'}
                for table,n in specs:
                    if table not in tables or int(n*scale)<=0:continue
                    limit=int(n*scale)
                    order='started_at DESC' if table=='scan_live_cycles' else 'cutoff DESC' if table.endswith('_cycles') else 'cutoff DESC,symbol'
                    data=optional(table,lambda:csv_query(db,f'SELECT * FROM {table} ORDER BY {order} LIMIT ?',(limit,)))
                    if data is not None:
                        z.writestr(table+'.csv',data);manifest['detailLimits'][table]=limit
                # Joined settled feature/outcome records, not independently capped newest events.
                for pre in ('r11','r111'):
                    if scale and {pre+'_ready',pre+'_events',pre+'_outcomes'}<=tables:
                        sql=f"SELECT r.symbol,r.cutoff,r.decision,r.direction,e.payload,o.state,o.gross_pct,o.mfe,o.mae FROM {pre}_ready r JOIN {pre}_outcomes o USING(symbol,cutoff) JOIN {pre}_events e ON e.symbol=r.symbol AND e.cutoff=r.cutoff AND e.state='READY' ORDER BY r.cutoff DESC,r.symbol LIMIT ?"
                        data=optional(pre+'_joined',lambda:csv_query(db,sql,(int(600*scale),)))
                        if data is not None:z.writestr(pre+'_joined.csv',data)
                if scale and {'r112_entries','r112_outcomes'}<=tables:
                    data=optional('r112_joined',lambda:csv_query(db,"SELECT e.symbol,e.cutoff,e.cohort,e.direction,e.decision,e.payload,o.horizon,o.policy,o.state,o.gross_pct,o.mfe,o.mae FROM r112_entries e JOIN r112_outcomes o USING(symbol,cutoff,cohort) WHERE o.horizon=15 ORDER BY e.cutoff DESC,e.symbol,e.cohort,o.policy LIMIT ?",(int(1000*scale),)))
                    if data is not None:z.writestr('r112_joined.csv',data)
                if 'market_observations' in tables:
                    symbols=[coin] if coin else ['BTCUSDT']
                    if not coin and scale:
                        for table in ('r111_moves','r111_ready','r11_ready'):
                            if table in tables:
                                extra=optional(table+'_symbols',lambda:list(db.execute(f'SELECT symbol FROM {table} ORDER BY cutoff DESC LIMIT 100')))
                                if extra:symbols.extend(r[0] for r in extra)
                        symbols=list(dict.fromkeys(symbols))[:max(1,int(20*scale))]
                    if coin or scale:
                        start=now-(hours*3600000 if coin else 7200000)
                        mark=','.join('?' for _ in symbols)
                        kinds=tuple(STEPS);km=','.join('?' for _ in kinds)
                        query=f"SELECT kind,symbol,source_ts,received_at,payload FROM market_observations WHERE kind IN ({km}) AND symbol IN ({mark}) AND source_ts BETWEEN ? AND ? AND received_at<=? ORDER BY symbol,kind,source_ts"
                        args=(*kinds,*symbols,start,now,now)
                        # Explicitly requested coin data is required, not silently dropped.
                        data=csv_query(db,query,args) if coin else optional('sample_candles',lambda:csv_query(db,query,args))
                        if data is not None:
                            z.writestr('sample_candles.csv',data)
                            manifest['rawSample']={'symbols':symbols,'fromMs':start,'toMs':now}
                manifest['runtimeSnapshot']=runtime_info
                if reach is not None:
                    block=reach if scale>=.5 else dict(reach,events=[],eventsOmittedForSize=True)
                    json_write(z,'r08-session-reach.json',block)
                    manifest['r08SessionReach']={'eventsIncluded':len(block['events']),
                        'eventsAnalyzed':len(reach['events']),'truncated':reach['truncated']}
                elif daily_only and not coin:
                    manifest['r08SessionReach']={'unavailable':optional_errors.get(
                        'r08-session-reach.json','requires matching runtime, completed scan, commit and R08 archive tables')}
                for name,data in runtime_files.items():
                    if name=='candle-recovery-session.json':
                        if scale<.5 and data.get('lastScan'):
                            data=dict(data,lastScan=dict(data['lastScan'],symbols={},symbolsTruncated=True))
                        json_write(z,name,data)
                    elif name.endswith('.jsonl'):
                        limit=int(128*1024*scale)
                        if limit and data:
                            tail=data if len(data)<=limit else data[-limit:].partition(b'\n')[2]
                            if tail:z.writestr(name,tail)
                    elif scale:json_write(z,name,data)
                manifest['omittedDetails']=dict(optional_errors)
                manifest['sampleScale']=scale
                json_write(z,'manifest.json',manifest)
        for scale in (1,.5,.25,0):
            notify('Writing ZIP (sample scale %s)...'%scale)
            write(scale)
            if tmp.stat().st_size<=MAX_ZIP:break
        else:raise RuntimeError('Required summary or requested coin data exceeds 9 MiB; reduce --hours for coin export.')
        if detail:
            from export_detail import append_detail
            sections=append_detail(tmp,db,now,tables,notify,production=source)
            incomplete=[key for key,v in sections.items() if v['status'] not in ('ok','empty') or v['invalid']]
            if incomplete:notify('Check detail/manifest.json for partial or unavailable sections: '+', '.join(incomplete))
        db.rollback()  # release the read snapshot before CRC verification
        with zipfile.ZipFile(tmp) as z:
            if z.testzip() is not None:raise RuntimeError('ZIP integrity check failed')
        # No overwrite: a concurrent exporter may have selected the same destination.
        if os.name=='nt':tmp.rename(dest)
        else:os.link(tmp,dest)
    finally:
        db.close()
        if tmp is not None and tmp.exists():tmp.unlink()
    return dest

def main():
    p=argparse.ArgumentParser();p.add_argument('--database');p.add_argument('--output');p.add_argument('--coin');p.add_argument('--hours',type=int,default=24);p.add_argument('--complete',action='store_true',help='No SQL time budget; may take longer');p.add_argument('--daily',action='store_true',help='Rolling 24h report; skip cumulative queries');p.add_argument('--open-folder',action='store_true')
    p.add_argument('--detail',action='store_true',help='Include detailed daily CSVs, up to 96 MB in one ZIP')
    p.add_argument('--latest-session',action='store_true',help='Read the newest verified session among known local project database paths; never changes scanner configuration')
    a=p.parse_args()
    detailed=a.detail and not a.coin
    label='DETAIL' if detailed else 'LITE'
    expected_session=None
    if a.latest_session:
        if a.database or a.coin or not detailed:
            p.error('--latest-session requires DETAIL without --database or --coin')
        from export_source import select_latest
        source,expected_session=select_latest(ROOT,int(time.time()*1000),freeze_runtime,progress)
    else:
        source=Path(a.database).resolve() if a.database else existing_database(ROOT)
    out=source.parent.parent/'exports' if a.latest_session or a.database or configured() is not None else ROOT/'exports'
    out.mkdir(parents=True,exist_ok=True)
    dest=(Path(a.output) if a.output else out/('scalp-radar-'+label+'-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.zip')).resolve()
    progress('Database: '+str(source))
    progress('Output: '+str(dest))
    progress('Creating '+label+' analysis report...')
    export(source,dest,a.coin.upper() if a.coin else None,a.hours,complete=a.complete,notify=progress,daily_only=a.daily or detailed,detail=detailed,expected_session=expected_session)
    with zipfile.ZipFile(dest) as z:
        summary=json.loads(z.read('summary.json'))
        manifest=json.loads(z.read('manifest.json'))
    progress(label+' EXPORT OK: '+str(dest))
    progress('Size: %.2f MiB'%(dest.stat().st_size/1024/1024))
    if summary['unavailable'] or manifest['omittedDetails']:
        progress('Some sections unavailable or timed out; see summary.json and manifest.json. Use --complete for unbounded SQL queries.')
    if detailed:
        from missed_moves import write_audit_packet
        packet=dest.with_name(dest.stem+'-AUDIT.json')
        try:
            evidence=write_audit_packet(dest,packet)
            progress('AUDIT JSON: '+str(packet))
            progress('Audit evidence: '+evidence['status'])
            if evidence['lastScanAgeMinutes'] is not None:
                progress('Last recorded scan age at export: %.1f minutes'%evidence['lastScanAgeMinutes'])
            progress('Upload AUDIT JSON for review; retain the full ZIP locally.')
        except (OSError,ValueError,KeyError,zipfile.BadZipFile) as exc:
            progress('ZIP is intact; compact JSON could not be written: '+str(exc))
            progress('Use missed_moves.py on this ZIP to create the audit packet.')
    else:progress('Upload this ZIP; full database stays local.')
    if a.open_folder and os.name=='nt':
        try:os.startfile(str(dest.parent))
        except OSError as exc:progress('Cannot open Explorer: '+str(exc))
if __name__=='__main__':
    try:main()
    except Exception:
        detail=traceback.format_exc()
        print('EXPORT FAILED:\n'+detail,file=sys.stderr,flush=True)
        try:
            log=Path(tempfile.gettempdir())/'ScalpRadar-lite-error.log'
            log.write_text(detail,encoding='utf-8')
            progress('Error log: '+str(log))
        except OSError:pass
        sys.exit(1)
