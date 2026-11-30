import assert from 'node:assert/strict';
import {TF,closedWindow,scoreSnapshot,wsClosedBar,NativeShadow} from './native_shadow.mjs';
const now=Math.floor(1796083200000/300000)*300000+11000;
const key='BINANCE:BTCUSDT';
function fixtures(){
 return Object.fromEntries(Object.entries(TF).map(([tf,[step,count]])=>{
  const cutoff=Math.floor((tf==='1m'?Math.floor(now/300000)*300000:now)/step)*step-1;
  const rows=Array.from({length:count},(_,i)=>{
   const time=cutoff+1-(count-i)*step,open=100+i*.02,close=open+.01;
   return {time,closeTime:time+step-1,open,high:close+.05,low:open-.05,close,volume:10,quoteVolume:1000,tradeCount:30,takerBuyQuote:550,receivedAt:now-100,source:'REST'};
  });
  return [tf,rows];
 }));
}
let sets=fixtures(),s=scoreSnapshot(key,sets,now);
assert.equal(s.reason,'EVALUATED');
assert.ok(Number.isFinite(s.up.score)&&Number.isFinite(s.down.score));
assert.equal(s.cutoff,Math.floor(now/300000)*300000-1);
assert.equal(s.mode,'SHADOW_FORMULA_ONLY');
assert.equal(scoreSnapshot('MEXC:BTC_USDT',sets,now).reason,'UNVERIFIED_VENUE_FLOW');
assert.equal(scoreSnapshot(key,sets,now+10000).reason,'DECISION_LATE');
sets=fixtures();sets['5m'][12].takerBuyQuote=null;
assert.equal(scoreSnapshot(key,sets,now).reason,'MISSING_FLOW');
sets=fixtures();sets['1m'].splice(40,1);
assert.equal(scoreSnapshot(key,sets,now).reason,'MISSING_1m');
sets=fixtures();sets['1h'][0].receivedAt=now+1;
assert.equal(scoreSnapshot(key,sets,now).reason,'MISSING_1h');
sets=fixtures();sets['5m'][12].high=0;
assert.equal(scoreSnapshot(key,sets,now).reason,'MISSING_5m');
const bar=fixtures()['5m'].at(-1);
const e={data:{e:'kline',E:now-10,s:'BTCUSDT',k:{s:'BTCUSDT',i:'5m',x:true,t:bar.time,T:bar.closeTime,o:String(bar.open),h:String(bar.high),l:String(bar.low),c:String(bar.close),v:'10',q:'1000',n:30,Q:'550'}}};
assert.equal(wsClosedBar(e,now).row.close,bar.close);
assert.equal(wsClosedBar({...e,data:{...e.data,k:{...e.data.k,x:false}}},now),null);
assert.equal(wsClosedBar({...e,data:{...e.data,E:now-16000}},now),null);
assert.equal(wsClosedBar({...e,data:{...e.data,k:{...e.data.k,Q:null}}},now),null);
const sh=new NativeShadow({health:{BINANCE:{}},universe:new Map()},{enabled:true});
sh.symbolSet.add(key);sh.symbols=[key];sh.merge(key,'5m',fixtures()['5m']);sh.merge(key,'5m',[bar]);
assert.equal(sh.rows(key,'5m').length,309);
assert.equal(sh.snapshot(now).promotion,false);
assert.equal(sh.snapshot(now).persisted,false);
sh.stop();
console.log('PASS native R08 shadow: time alignment, receipt cutoff, missing flow, stale decisions, closed WS, bounded cache.');
