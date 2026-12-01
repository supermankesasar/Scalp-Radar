// CPU-only, one immutable batch at a time; no network or database access.
import {parentPort} from 'node:worker_threads';
import {scoreSnapshot} from './native_shadow.mjs';
import {features,advance,nativeContext,enrich,advance111,assess112} from './r11.mjs';
import {candleFlow} from './r12_micro.mjs';
export function computeBatch(cutoff,jobs){
  const reasons={},candidates=[],observations=[];let evaluated=0;
  for(const {key,sets} of jobs){
   const decision=Date.now();let d;
   try{d=scoreSnapshot(key,sets,decision);}catch(e){d={key,cutoff,decisionAt:decision,reason:'CALC_ERROR',error:String(e.message).slice(0,120)};}
   // Never mix decisions from a subsequent interval into this cycle.
   const reason=d.cutoff===cutoff?d.reason:'DECISION_LATE';reasons[reason]=(reasons[reason]||0)+1;
   observations.push(d.cutoff===cutoff?d:{key,cutoff,decisionAt:decision,reason});
   if(reason==='EVALUATED'){evaluated++;for(const side of ['up','down'])if(d[side].potential)candidates.push({key,side:side==='up'?'UP':'DOWN',score:d[side].score,tags:d[side].tags,price:d.price,cutoff:d.cutoff,decisionAt:d.decisionAt});}
  }
  candidates.sort((a,b)=>b.score-a.score||a.key.localeCompare(b.key)||a.side.localeCompare(b.side));
  const cycle={cutoff,completedAt:Date.now(),universe:jobs.length,evaluated,reasons,candidateDirections:candidates.length,top10:candidates.slice(0,10)};
  return {cycle,observations};
}
const state=new Map();let generation=null;
export function computeMinute(cutoff,jobs,previous,clock=Date.now){
 const states={r11:{},r111:{},r112:{}},reasons={},active=[],observations=[];let evaluated=0,flowCount=0;
 const add=(obj,key)=>obj[key]=(obj[key]||0)+1;
 for(const {key,sets} of jobs){
  const decision=clock();if(decision<cutoff||decision-cutoff>15000){add(reasons,'DECISION_LATE');observations.push({key,cutoff,decisionAt:decision,reason:'DECISION_LATE'});continue;}
  const eligible=(rows,step,n)=>rows.filter(r=>Number.isFinite(r.receivedAt)&&r.receivedAt<=decision&&r.closeTime<=Math.floor((cutoff+1)/step)*step-1).slice(-n);
  const rows=eligible(sets['1m']||[],60000,61),f=features(rows,cutoff);
  if(!f){add(reasons,'MISSING_1m_OR_FLOW');observations.push({key,cutoff,decisionAt:decision,reason:'MISSING_1m_OR_FLOW'});continue;}
  evaluated++;const p=previous.get(key)||{};
  const ctx=nativeContext(eligible(sets['15m']||[],900000,4),eligible(sets['1h']||[],3600000,2),cutoff),f111=enrich(f,rows,ctx);
  // No fresh executable Binance book currently available. Do not invent a quote or spread.
  const r11=advance(p.r11,f,cutoff,decision),r111=advance111(p.r111,f111,cutoff,decision),r112=assess112(p.r112,f,rows,cutoff,decision);
  previous.set(key,{r11,r111,r112});
  for(const [name,r] of Object.entries({r11,r111,r112}))add(states[name],r?.state||'NONE');
  const flow=candleFlow(rows.slice(-5));if(flow)flowCount++;
  observations.push({key,cutoff,decisionAt:decision,reason:'EVALUATED',features:f,context:ctx,r11,r111,r112,flow5:flow});
  if(r11||r111||r112)active.push({key,decisionAt:decision,r11:r11?{state:r11.state,direction:r11.direction,reason:r11.reason}:null,r111:r111?{state:r111.state,direction:r111.direction,reason:r111.reason}:null,r112:r112?{state:r112.state,direction:r112.direction,reason:r112.reason}:null,flow5:flow});
 }
 return {cycle:{cutoff,completedAt:clock(),universe:jobs.length,evaluated,reasons,states,activeCount:active.length,active:active.slice(0,100),flowCount,bookStatus:'UNAVAILABLE',tapeStatus:'UNAVAILABLE',promotion:false},observations};
}
if(parentPort)parentPort.on('message',({id,cutoff,jobs,minute=false,r08=true,generation:gen})=>{
 const start=performance.now();
 try{if(gen!==generation){state.clear();generation=gen;}const result=r08?computeBatch(cutoff,jobs):{};const early=minute?computeMinute(cutoff,jobs,state):null;parentPort.postMessage({id,...result,early:early?.cycle??null,earlyObservations:early?.observations??[],computeMs:performance.now()-start});}
 catch(e){parentPort.postMessage({id,error:String(e.message).slice(0,160)});}
});
