// CPU-only, one immutable batch at a time; no network or database access.
import {parentPort} from 'node:worker_threads';
import {scoreSnapshot} from './native_shadow.mjs';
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
if(parentPort)parentPort.on('message',({id,cutoff,jobs})=>{
 const start=performance.now();
 try{parentPort.postMessage({id,...computeBatch(cutoff,jobs),computeMs:performance.now()-start});}
 catch(e){parentPort.postMessage({id,error:String(e.message).slice(0,160)});}
});
