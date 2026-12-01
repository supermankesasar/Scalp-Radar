import assert from 'node:assert/strict';
import {Worker} from 'node:worker_threads';
import {once} from 'node:events';
import {computeBatch} from './shadow_compute_worker.mjs';
const cutoff=Math.floor(Date.now()/300000)*300000-300001;
const jobs=[{key:'BINANCE:BTCUSDT',sets:{}},{key:'BINANCE:ETHUSDT',sets:{}}];
const result=computeBatch(cutoff,jobs);
assert.equal(result.cycle.universe,2);assert.equal(result.cycle.evaluated,0);
assert.deepEqual(result.cycle.reasons,{DECISION_LATE:2});
assert.equal(result.observations.length,2);
const w=new Worker(new URL('./shadow_compute_worker.mjs',import.meta.url));
try{
 const received=once(w,'message');
 w.postMessage({id:123,cutoff,jobs});
 const [m]=await received;assert.equal(m.id,123);assert.equal(m.cycle.cutoff,cutoff);assert.deepEqual(m.cycle.reasons,{DECISION_LATE:2});assert.ok(m.computeMs>=0);assert.equal(m.observations.length,2);
}finally{await w.terminate();}
console.log('PASS worker message and stale cutoff rejection');
