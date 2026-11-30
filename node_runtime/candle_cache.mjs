// Closed-candle cache for interactive native preview, bounded public REST use.
import {ema,rsi,atr,macdHist,priceReturn} from './scan_math.mjs';
const PERIODS={'1m':[60000,'Min1'],'5m':[300000,'Min5'],'15m':[900000,'Min15'],'1h':[3600000,'Min60'],'4h':[14400000,'Hour4']};
const n=x=>x!==null&&x!==undefined&&x!==''&&Number.isFinite(Number(x))?Number(x):null;
export function normalizeCandles(instrument,body,tf,now){
 const [step]=PERIODS[tf]??[];if(!step)throw Error('invalid interval');
 let raw;
 if(instrument.exchange==='BINANCE'){
  if(!Array.isArray(body))throw Error('invalid Binance candles');
  raw=body.map(x=>({time:n(x[0]),closeTime:n(x[6]),open:n(x[1]),high:n(x[2]),low:n(x[3]),close:n(x[4]),volume:n(x[5]),quoteVolume:n(x[7]),tradeCount:n(x[8]),takerBuyQuote:n(x[10])}));
 }else{
  const d=body?.data;
  if(!d||!Array.isArray(d.time)||!['open','high','low','close','vol'].every(k=>Array.isArray(d[k])&&d[k].length===d.time.length))throw Error('invalid MEXC candles');
  raw=d.time.map((t,i)=>({time:Number(t)*1000,closeTime:Number(t)*1000+step-1,open:n(d.open[i]),high:n(d.high[i]),low:n(d.low[i]),close:n(d.close[i]),volume:null,volumeRawContracts:n(d.vol[i]),quoteVolume:null,tradeCount:null,takerBuyQuote:null}));
 }
 const out=new Map();
 for(const x of raw){
  if(!Number.isSafeInteger(x.time)||x.time%step!==0||x.closeTime!==x.time+step-1||x.closeTime>=now||![x.open,x.high,x.low,x.close].every(v=>v>0)||x.high<Math.max(x.open,x.low,x.close)||x.low>Math.min(x.open,x.high,x.close))continue;
  out.set(x.time,x);
 }
 return [...out.values()].sort((a,b)=>a.time-b.time);
}
export class CandleCache{
 constructor(rest){this.rest=rest;this.entries=new Map();this.pending=new Map();this.lastRequest=0;this.busy=false;}
 async get(instrument,tf='5m',now=Date.now()){
  const [step,mexcTf]=PERIODS[tf]??[];if(!step)throw Error('invalid interval');
  const key=instrument.key+':'+tf,cut=Math.floor(now/step)*step-1,old=this.entries.get(key)||[];
  const contiguous=old.every((row,i)=>!i||row.time-old[i-1].time===step);
  if(contiguous&&old.at(-1)?.closeTime===cut&&old.length>=220)return old;
  if(this.pending.has(key))return this.pending.get(key);
  if(this.busy||Date.now()-this.lastRequest<1000)throw Error('Candle request busy; retry in a second');
  this.busy=true;this.lastRequest=Date.now();
  const p=(async()=>{
   const last=old.at(-1)?.time,missing=last==null?240:Math.ceil((cut-last)/step)+1;
   const count=old.length<220||!contiguous?240:Math.max(5,Math.min(240,missing+2));
   const path=instrument.exchange==='BINANCE'?'/fapi/v1/klines?'+new URLSearchParams({symbol:instrument.symbol,interval:tf,limit:String(count),endTime:String(cut)}):
    '/api/v1/contract/kline/'+encodeURIComponent(instrument.symbol)+'?'+new URLSearchParams({interval:mexcTf,start:String(Math.floor((cut-count*step+1)/1000)),end:String(Math.floor(cut/1000))});
   const rows=normalizeCandles(instrument,await this.rest.get(instrument.exchange,path),tf,now);
   const by=new Map((contiguous?old:[]).map(x=>[x.time,x]));for(const x of rows)by.set(x.time,x);
   const merged=[...by.values()].sort((a,b)=>a.time-b.time).slice(-310);
   this.entries.delete(key);this.entries.set(key,merged);if(this.entries.size>100)this.entries.delete(this.entries.keys().next().value);
   return merged;
  })();this.pending.set(key,p);
  try{return await p;}finally{this.pending.delete(key);this.busy=false;}
 }
}
export function summarizeCandles(rows,tf,now){
 const [step]=PERIODS[tf],cut=Math.floor(now/step)*step-1,close=rows.map(x=>x.close);
 const ready=rows.length>=220&&rows.at(-1)?.closeTime===cut&&rows.every((r,i)=>!i||r.time-rows[i-1].time===step);
 if(!ready)return {ready:false,reason:'STALE_OR_GAP_OR_WARMUP',count:rows.length,cutoff:rows.at(-1)?.closeTime??null};
 return {ready:true,count:rows.length,cutoff:rows.at(-1).closeTime,close:close.at(-1),ema21:ema(close,21).at(-1),ema200:ema(close,200).at(-1),rsi14:rsi(close),atrPct:100*atr(rows)/close.at(-1),macd:macdHist(close),ret1:priceReturn(rows,1),flowAvailable:rows.slice(-61).every(r=>r.takerBuyQuote!==null&&r.quoteVolume!==null),signalStatus:'PREVIEW_NO_SIGNALS'};
}
