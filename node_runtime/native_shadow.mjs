// Native R08 shadow scanner: closed Binance candles only; no promotion, orders or production DB.
import {indicators,regime,utcVwap,ema} from './scan_math.mjs';
import {extract,evaluate,VERSION} from './multifactor.mjs';
import {Worker} from 'node:worker_threads';
import {normalizeCandles} from './candle_cache.mjs';

export const TF={'1m':[60000,99],'5m':[300000,309],'15m':[900000,229],'1h':[3600000,229],'4h':[14400000,229]};
const cut=(now,tf)=>Math.floor(now/TF[tf][0])*TF[tf][0]-1;
const finite=x=>typeof x==='number'&&Number.isFinite(x);
const chunks=(a,n)=>Array.from({length:Math.ceil(a.length/n)},(_,i)=>a.slice(i*n,(i+1)*n));
const validOHLC=x=>[x.open,x.high,x.low,x.close].every(v=>finite(v)&&v>0)&&x.high>=Math.max(x.open,x.close,x.low)&&x.low<=Math.min(x.open,x.close,x.high);
const validFlow=x=>[x.volume,x.quoteVolume,x.tradeCount,x.takerBuyQuote].every(v=>finite(v)&&v>=0)&&x.takerBuyQuote<=x.quoteVolume;

export function missingRange(rows,tf,now){
 const [step,count]=TF[tf],end=cut(now,tf),start=end-(count-1)*step;
 const have=new Set(rows.filter(r=>validOHLC(r)&&validFlow(r)).map(r=>r.closeTime));
 let first=null,last=null;
 for(let t=start;t<=end;t+=step){
  if(!have.has(t)){if(first===null)first=t;last=t;}else if(first!==null)break;
 }
 return first===null?null:{startTime:first-step+1,endTime:last,limit:(last-first)/step+1};
}
export function closedWindow(rows,tf,decision,anchor=cut(decision,tf)){
 const [step,count]=TF[tf];
 const w=rows.filter(x=>x.closeTime<=anchor&&finite(x.receivedAt)&&x.receivedAt<=decision).slice(-count);
 if(w.length!==count||w.at(-1)?.closeTime!==anchor||w.some((x,i)=>!validOHLC(x)||!Number.isSafeInteger(x.time)||x.time%step!==0||x.closeTime!==x.time+step-1||(i&&x.time-w[i-1].time!==step)))return null;
 return w;
}
export function scoreSnapshot(key,sets,decision){
 const cutoff=cut(decision,'5m');
 const base={key,cutoff,decisionAt:decision,version:VERSION,mode:'SHADOW_FORMULA_ONLY'};
 if(!key.startsWith('BINANCE:'))return {...base,reason:'UNVERIFIED_VENUE_FLOW'};
 if(decision-cutoff>15000)return {...base,reason:'DECISION_LATE'};
 const w={};
 for(const tf of Object.keys(TF)){
  w[tf]=closedWindow(sets[tf]||[],tf,decision,tf==='1m'?cutoff:cut(decision,tf));
  if(!w[tf])return {...base,reason:'MISSING_'+tf};
 }
 // Guard against JS null coercion in arithmetic. A missing aggressive flow is not zero.
 if(!w['5m'].every(validFlow)||!w['1h'].every(validFlow))return {...base,reason:'MISSING_FLOW'};
 const b=w['5m'],i=indicators(b),m=extract(b),vwap=utcVwap(b)[0];
 const one=w['1m'].slice(-60).map(x=>x.close);
 const minute={cutoff,close:one.at(-1),series:{'9':{close:one.slice(-4),ema:ema(one,9).slice(-4)}}};
 if(!m||!finite(i.atr14)||i.atr14<=0)return {...base,reason:'INVALID_FEATURE'};
 const f={multi:m,trend1h:regime(indicators(w['1h'])),close5:i.close,ema21_5:i.ema21,rsi5:i.rsi14,atr_pct:100*i.atr14/i.close,vwap,minute,derivatives:{},breadth:{}};
 const up=evaluate(f,1),down=evaluate(f,-1);
 return {...base,reason:'EVALUATED',price:i.close,up:{score:up.core,potential:up.potential,tags:up.tags},down:{score:down.core,potential:down.potential,tags:down.tags},coverage:{derivatives:false,breadth:false},source:'BINANCE_CLOSED_CANDLES'};
}
export function wsClosedBar(event,receivedAt){
 const e=event?.data??event,k=e?.k;
 if(e?.e!=='kline'||!k||k.x!==true||!TF[k.i]||typeof e.s!=='string'||!/^[A-Z0-9_]{2,60}$/.test(e.s)||k.s!==e.s||!finite(e.E)||e.E>receivedAt+2000||receivedAt-e.E>15000)return null;
 const num=v=>v===null||v===undefined||v===''?null:Number(v);
 const row={time:num(k.t),closeTime:num(k.T),open:num(k.o),high:num(k.h),low:num(k.l),close:num(k.c),volume:num(k.v),quoteVolume:num(k.q),tradeCount:num(k.n),takerBuyQuote:num(k.Q),receivedAt,source:'WS'};
 const step=TF[k.i][0];
 if(!Number.isSafeInteger(row.time)||row.time%step!==0||row.closeTime!==row.time+step-1||row.closeTime>=receivedAt||!validOHLC(row)||!validFlow(row))return null;
 return {key:'BINANCE:'+e.s,tf:k.i,row};
}
export class NativeShadow{
 constructor(monitor,{enabled=false,journal=null,legacyPath=null,cachePath=null}={}){
  this.monitor=monitor;this.enabled=enabled;this.legacyPath=legacyPath;this.cachePath=cachePath;this.cacheWriter=null;this.cacheDirty=new Map();this.cacheLastSaved=new Map();this.cacheWriteJob=null;this.cacheWriteId=0;this.seedWorker=null;this.seedQueue=[];this.seedJob=null;this.seedId=0;this.journal=journal;this.persisted=false;this.journalError=null;this.symbols=[];this.symbolSet=new Set();this.cache=new Map();this.sockets=new Set();this.timers=new Set();this.stopped=false;this.signature=null;this.generation=0;this.cursor=0;this.inflight=false;this.lastRest=0;this.lastCut=null;this.cycle=null;this.earlyCycle=null;this.computeWorker=null;this.computeJob=null;this.computeId=0;this.stats={wsClosed:0,restCalls:0,restErrors:0,connections:0,reconnects:0,computeErrors:0,computeBusySkips:0,seedRows:0,seedWindows:0,seedDone:0,seedErrors:0,restBars:0,cacheSaved:0,cacheSaveErrors:0};
  if(this.enabled){this.startComputeWorker();if(this.cachePath)this.startCacheWriter();}
 }
 cacheKey(key,tf){return key+':'+tf;}
 rows(key,tf){return this.cache.get(this.cacheKey(key,tf))||[];}
 merge(key,tf,rows){
  if(!this.symbolSet.has(key)||!TF[tf])return;
  const id=this.cacheKey(key,tf),old=this.rows(key,tf),by=new Map(old.map(x=>[x.time,x]));
  for(const r of rows){const prev=by.get(r.time);if(!prev||(!validOHLC(prev)||!validFlow(prev))||(['LEGACY_ARCHIVE','NODE_CHECKPOINT'].includes(prev.source)&&r.source==='WS'))by.set(r.time,r);}
  this.cache.set(id,[...by.values()].sort((a,b)=>a.time-b.time).slice(-TF[tf][1]));
  if(this.cacheWriter&&rows.some(r=>r.source==='WS'||r.source==='REST'))this.cacheDirty.set(id,{key,tf});
 }
 resetSockets(){
  this.generation++;
  for(const t of this.timers)clearTimeout(t);this.timers.clear();
  for(const s of this.sockets){clearInterval(s.watch);try{s.ws.close();}catch{}}
  this.sockets.clear();this.stats.connections=0;
 }
 later(fn,ms,gen){
  if(this.stopped||gen!==this.generation)return;
  const t=setTimeout(()=>{this.timers.delete(t);if(!this.stopped&&gen===this.generation)fn();},ms);this.timers.add(t);
 }
 sync(){
  if(!this.enabled||this.stopped||!this.monitor.health.BINANCE?.universeOk)return;
  const symbols=[...this.monitor.universe.values()].filter(x=>x.exchange==='BINANCE').map(x=>x.key).sort();
  const signature=symbols.join(',');
  if(signature===this.signature)return;
  this.resetSockets();this.signature=signature;this.symbols=symbols;this.symbolSet=new Set(symbols);this.cursor=0;this.startSeed();
  for(const id of this.cache.keys()){const key=id.slice(0,id.lastIndexOf(':'));if(!this.symbolSet.has(key)){this.cache.delete(id);this.cacheDirty.delete(id);this.cacheLastSaved.delete(id);}}
  const raw=symbols.map(x=>x.slice(8).toLowerCase()),gen=this.generation;
  const g=[...chunks(raw,60).map(x=>x.map(s=>s+'@kline_1m')),...chunks(raw,45).map(x=>x.flatMap(s=>['5m','15m','1h','4h'].map(tf=>s+'@kline_'+tf)))];
  g.forEach((streams,i)=>this.later(()=>this.connect(streams,gen,0),i*400,gen));
 }
 connect(streams,gen,attempt){
  if(this.stopped||gen!==this.generation)return;
  let ws;try{ws=new WebSocket('wss://fstream.binance.com/market/stream');}catch{this.later(()=>this.connect(streams,gen,attempt+1),10000,gen);return;}
  const s={ws,watch:null};this.sockets.add(s);let ack=false,last=Date.now(),ended=false;
  const end=()=>{if(ended)return;ended=true;clearInterval(s.watch);this.sockets.delete(s);if(gen!==this.generation)return;if(ack)this.stats.connections=Math.max(0,this.stats.connections-1);if(!this.stopped){this.stats.reconnects++;this.later(()=>this.connect(streams,gen,ack?0:attempt+1),Math.min(120000,2000*2**Math.min(attempt,6)),gen);}};
  s.watch=setInterval(()=>{if(Date.now()-last>(ack?90000:20000))try{ws.close();}catch{end();}},1000);
  ws.addEventListener('open',()=>{if(gen===this.generation&&!this.stopped)try{ws.send(JSON.stringify({method:'SUBSCRIBE',params:streams,id:1}));}catch{ws.close();}});
  ws.addEventListener('message',msg=>{
   if(gen!==this.generation||this.stopped)return;last=Date.now();
   if(typeof msg.data!=='string'||Buffer.byteLength(msg.data)>4*1024*1024){ws.close();return;}
   let e;try{e=JSON.parse(msg.data);}catch{ws.close();return;}
   if(e.id===1){if(e.result===null&&!ack){ack=true;this.stats.connections++;}else if(e.result!==null)ws.close();return;}
   if(!ack)return;
   const item=wsClosedBar(e,last);if(item&&this.symbolSet.has(item.key)){this.merge(item.key,item.tf,[item.row]);this.stats.wsClosed++;}
  });
  ws.addEventListener('error',()=>{try{ws.close();}catch{end();}});
  ws.addEventListener('close',end);
 }
 startCacheWriter(){
  let w;try{w=new Worker(new URL('./candle_store.mjs',import.meta.url),{workerData:{path:this.cachePath,role:'writer'}});}catch(e){this.stats.cacheSaveErrors++;this.stats.lastCacheSaveError=String(e.message);return;}
  this.cacheWriter=w;
  const fail=e=>{if(this.cacheWriter!==w)return;this.cacheWriter=null;this.cacheWriteJob=null;this.cacheDirty.clear();this.stats.cacheSaveErrors++;this.stats.lastCacheSaveError=String(e?.message||e).slice(0,160);void w.terminate();};
  w.on('error',fail);w.on('exit',code=>fail('Cache writer exit '+code));
  w.on('message',m=>{if(this.cacheWriter!==w)return;if(m.error){fail(m.error);return;}if(m.id===this.cacheWriteJob?.id){for(const item of this.cacheWriteJob.entries)this.cacheLastSaved.set(this.cacheKey(item.key,item.tf),this.cacheWriteJob.now);this.cacheWriteJob=null;this.stats.cacheSaved+=m.count;}});
 }
 flushCache(now){
  if(!this.cacheWriter||this.cacheWriteJob||!this.cacheDirty.size||now-cut(now,'1m')<17000)return;
  const entries=[];for(const [id,{key,tf}] of this.cacheDirty){if(now-(this.cacheLastSaved.get(id)||0)<300000)continue;this.cacheDirty.delete(id);entries.push({key,tf,rows:this.rows(key,tf)});if(entries.length>=32)break;}
  if(!entries.length)return;
  const id=++this.cacheWriteId;this.cacheWriteJob={id,entries,now};
  try{this.cacheWriter.postMessage({id,entries});}catch(e){this.stats.cacheSaveErrors++;this.stats.lastCacheSaveError=String(e.message);this.cacheWriteJob=null;for(const item of entries)this.cacheDirty.set(this.cacheKey(item.key,item.tf),{key:item.key,tf:item.tf});}
 }
 startSeed(){
  const prior=this.seedWorker;this.seedWorker=null;this.seedJob=null;if(prior)void prior.terminate();
  this.seedQueue=this.legacyPath?this.symbols.map(x=>x.slice(8)):[];this.stats.seedDone=0;this.stats.seedRows=0;this.stats.seedWindows=0;this.stats.checkpointRows=0;this.stats.archiveRows=0;
  if(!this.seedQueue.length)return;
  let worker;try{worker=new Worker(new URL('./legacy_seed.mjs',import.meta.url),{workerData:{path:this.legacyPath,cachePath:this.cachePath}});}catch(e){this.seedQueue=[];this.stats.seedErrors++;this.stats.lastSeedError=String(e.message);return;}
  this.seedWorker=worker;
  const fail=e=>{if(this.seedWorker!==worker)return;this.seedWorker=null;this.seedJob=null;this.seedQueue=[];this.stats.seedErrors++;this.stats.lastSeedError=String(e?.message||e).slice(0,160);void worker.terminate();};
  worker.on('error',fail);worker.on('exit',code=>fail('Seed worker exit '+code));
  worker.on('message',m=>{
   if(this.stopped||this.seedWorker!==worker)return;
   if(m.error){fail(m.error);return;}
   if(m.id!==this.seedJob?.id)return;
   const job=this.seedJob;this.seedJob=null;
   for(const item of m.entries){this.merge(item.key,item.tf,item.rows.map(r=>({...r,receivedAt:Date.now()})));this.stats.seedRows+=item.rows.length;this.stats.seedWindows++;}
   this.stats.seedDone+=job.count;this.stats.checkpointRows=(this.stats.checkpointRows||0)+(m.checkpointRows||0);this.stats.archiveRows=(this.stats.archiveRows||0)+(m.archiveRows||0);if(m.checkpointError)this.stats.lastCheckpointReadError=m.checkpointError;
   if(!this.seedQueue.length){this.seedWorker=null;void worker.terminate();}
  });
 }
 seedTick(now){
  if(this.seedJob&&now-this.seedJob.startedAt>30000){const w=this.seedWorker;this.seedWorker=null;this.seedJob=null;this.seedQueue=[];this.stats.seedErrors++;this.stats.lastSeedError='Archive seed timeout; REST repair resumed';if(w)void w.terminate();}
  if(!this.seedWorker||this.seedJob||!this.seedQueue.length)return;
  // Avoid a large clone/merge at the decision deadline.
  if(now-cut(now,'1m')<16000)return;
  const symbols=this.seedQueue.splice(0,12),id=++this.seedId;this.seedJob={id,count:symbols.length,startedAt:now};
  try{this.seedWorker.postMessage({id,symbols,now});}catch(e){const w=this.seedWorker;this.seedWorker=null;this.seedJob=null;this.seedQueue=[];this.stats.seedErrors++;this.stats.lastSeedError=String(e.message);void w.terminate();}
 }
 async warmup(now){
  if(this.inflight||this.seedWorker||!this.symbols.length||now-this.lastRest<1500)return;
  const tfs=Object.keys(TF),total=this.symbols.length*tfs.length;
  let job=null;
  // Fair round-robin; do not block UI or launch one REST call per symbol simultaneously.
  for(let i=0;i<total;i++){
   const index=this.cursor++%total,key=this.symbols[Math.floor(index/tfs.length)],tf=tfs[index%tfs.length];
   // Let WS deliver freshly closed bars before scheduling a repair.
   if(now-cut(now,tf)<15000)continue;
   if(!closedWindow(this.rows(key,tf),tf,now)||this.rows(key,tf).some(r=>!validFlow(r))){job={key,tf};break;}
  }
  if(!job)return;
  this.inflight=true;this.lastRest=now;this.stats.restCalls++;
  const {key,tf}=job,gen=this.generation,instrument=this.monitor.universe.get(key);
  try{
   if(!instrument)return;
   const range=missingRange(this.rows(key,tf),tf,now);if(!range)return;
   const path='/fapi/v1/klines?'+new URLSearchParams({symbol:instrument.symbol,interval:tf,limit:String(range.limit),startTime:String(range.startTime),endTime:String(range.endTime)});
   const payload=await this.monitor.rest.get('BINANCE',path),receivedAt=Date.now();
   if(!this.stopped&&gen===this.generation){const rows=normalizeCandles(instrument,payload,tf,now).filter(r=>r.time>=range.startTime&&r.closeTime<=range.endTime&&validFlow(r)).map(x=>({...x,receivedAt,source:'REST'}));this.stats.restBars+=rows.length;this.merge(key,tf,rows);}
  }catch(e){this.stats.restErrors++;this.stats.lastRestError=String(e.message).slice(0,160);}
  finally{this.inflight=false;}
 }
 scan(now){
  const cutoff=cut(now,'1m'),lag=now-cutoff,r08=(cutoff+1)%TF['5m'][0]===0;
  if(lag<10000||lag>15000||this.lastCut===cutoff)return;
  this.lastCut=cutoff;
  if(this.computeJob){this.stats.computeBusySkips++;return;}
  if(!this.computeWorker)this.startComputeWorker();
  if(!this.computeWorker)return;
  const id=++this.computeId,start=performance.now();
  this.computeJob={id,cutoff,generation:this.generation,r08};
  // Cache arrays are replaced, not mutated; structured clone freezes this point-in-time batch.
  const jobs=this.symbols.map(key=>({key,sets:Object.fromEntries((r08?Object.keys(TF):['1m','15m','1h']).map(tf=>[tf,r08?this.rows(key,tf):this.rows(key,tf).slice(-(tf==='1m'?61:tf==='15m'?4:2))]))}));
  try{this.computeWorker.postMessage({id,cutoff,jobs,minute:true,r08,generation:this.generation});this.stats.dispatchMs=performance.now()-start;}
  catch(e){this.computeJob=null;this.stats.computeErrors++;this.stats.lastComputeError=String(e.message).slice(0,160);}
 }
 startComputeWorker(){
  if(this.stopped||this.computeWorker)return;
  let worker;
  try{worker=new Worker(new URL('./shadow_compute_worker.mjs',import.meta.url));}catch(e){this.stats.computeErrors++;this.stats.lastComputeError=String(e.message).slice(0,160);return;}
  this.computeWorker=worker;
  const fail=e=>{if(this.computeWorker!==worker)return;this.computeWorker=null;this.computeJob=null;if(!this.stopped){this.stats.computeErrors++;this.stats.lastComputeError=String(e?.message||e).slice(0,160);}void worker.terminate();};
  worker.on('error',fail);worker.on('exit',code=>fail('Worker exit '+code));
  worker.on('message',m=>{
   if(this.stopped||this.computeWorker!==worker||m.id!==this.computeJob?.id)return;
   const job=this.computeJob;this.computeJob=null;
   if(m.error){this.stats.computeErrors++;this.stats.lastComputeError=m.error;return;}
   if(job.generation!==this.generation||m.early?.cutoff!==job.cutoff||(job.r08&&m.cycle?.cutoff!==job.cutoff)){this.stats.computeErrors++;this.stats.lastComputeError='Stale worker snapshot';return;}
   this.stats.computeMs=m.computeMs;this.stats.lastComputeError=null;
   this.earlyCycle=m.early;this.earlyPersisted=false;this.earlyJournalError=null;
   if(this.journal){try{this.earlyPersisted=this.journal.appendEarly(m.early,m.earlyObservations);}catch(e){this.earlyJournalError=String(e.message).slice(0,160);}}
   if(!job.r08)return;
   this.cycle=m.cycle;this.persisted=false;this.journalError=null;
   if(this.journal){try{this.persisted=this.journal.append(this.cycle,m.observations);}catch(e){this.journalError=String(e.message).slice(0,160);}}
  });
 }
 tick(now=Date.now()){
  if(!this.enabled||this.stopped)return;
  this.sync();this.scan(now);this.seedTick(now);this.flushCache(now);void this.warmup(now);
 }
 snapshot(now=Date.now()){
  return {enabled:this.enabled,mode:'BINANCE_R08_FORMULA_SHADOW',at:now,universe:this.symbols.length,cacheWindows:this.cache.size,seedActive:!!this.seedWorker,seedTotal:this.legacyPath?this.symbols.length:0,cachePending:this.cacheDirty.size,...this.stats,cycle:this.cycle,earlyCycle:this.earlyCycle,earlyPersisted:!!this.earlyPersisted,earlyJournalError:this.earlyJournalError??null,mexcStatus:'PRICE_PREVIEW_ONLY_UNVERIFIED_FLOW',promotion:false,persisted:this.persisted,journalEnabled:!!this.journal,journalError:this.journalError};
 }
 history(){return this.journal?this.journal.history():[];}
 earlyHistory(){return this.journal?this.journal.earlyHistory():[];}
 stop(){if(this.stopped)return;this.stopped=true;this.resetSockets();const cw=this.cacheWriter;this.cacheWriter=null;this.cacheDirty.clear();if(cw)void cw.terminate();const sw=this.seedWorker;this.seedWorker=null;this.seedJob=null;this.seedQueue=[];if(sw)void sw.terminate();const w=this.computeWorker;this.computeWorker=null;this.computeJob=null;if(w)void w.terminate();this.journal?.close();}
}
