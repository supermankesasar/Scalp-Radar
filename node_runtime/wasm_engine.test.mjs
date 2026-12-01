import assert from 'node:assert/strict';
import {wasmEma,wasmRsi,wasmAtr,WASM_ENGINE} from './wasm_engine.mjs';
import {ema,rsi,atr,jsEma,jsRsi,jsAtr,COMPUTE_ENGINE} from './scan_math.mjs';
let count=0;
for(let k=0;k<80;k++){
 const values=Array.from({length:220+k},(_,i)=>100+Math.sin(i*.17+k)*3+i*.002);
 const rows=values.map((close,i)=>({high:close+1+i%3*.1,low:close-1,close}));
 for(const p of [9,14,21,26,200]){assert.deepEqual(wasmEma(values,p),jsEma(values,p));assert.deepEqual(ema(values,p),jsEma(values,p));count++;}
 assert.equal(wasmRsi(values),jsRsi(values));assert.equal(rsi(values),jsRsi(values));count++;
 assert.equal(wasmAtr(rows),jsAtr(rows));assert.equal(atr(rows),jsAtr(rows));count++;
}
for(const a of [[],[1],Array(32).fill(4),Array.from({length:32},(_,i)=>i),Array.from({length:32},(_,i)=>32-i)]){
 assert.deepEqual(wasmEma(a,9),jsEma(a,9));assert.equal(wasmRsi(a),jsRsi(a));const rows=a.map(close=>({high:close,low:close,close}));assert.equal(wasmAtr(rows),jsAtr(rows));
}
assert.equal(COMPUTE_ENGINE,process.env.SCANNER_COMPUTE_ENGINE==='js'?'js-reference':WASM_ENGINE);
assert.deepEqual(ema([1,null,2,3],2),jsEma([1,null,2,3],2));
console.log('WASM exact parity:',count,'cases plus boundary fixtures');
