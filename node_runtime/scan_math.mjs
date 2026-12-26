import {WASM_ENGINE, supported, supportsAtr, wasmEma, wasmRsi, wasmAtr} from './wasm_engine.mjs';
export {WASM_ENGINE};
const useWasm=process.env.SCANNER_COMPUTE_ENGINE!=='js';
export const COMPUTE_ENGINE=useWasm?WASM_ENGINE:'js-reference';
export function ema(values,period){return useWasm&&supported(values,period)?wasmEma(values,period):jsEma(values,period);}
export function rsi(values,period=14){return useWasm&&supported(values,period)?wasmRsi(values,period):jsRsi(values,period);}
export function atr(rows,period=14){return useWasm&&supportsAtr(rows,period)?wasmAtr(rows,period):jsAtr(rows,period);}
// Native Node port of scan_math.py primitives. Keep formula and missing-value semantics.
export const mean=a=>a.reduce((s,v)=>s+v,0)/a.length;
export const sd=a=>{const m=mean(a);return Math.sqrt(mean(a.map(x=>(x-m)**2)));};
export function jsEma(values,period){
 const vals=Array(values.length).fill(null);
 if(values.length<period)return vals;
 let avg=mean(values.slice(0,period));vals[period-1]=avg;
 const alpha=2/(period+1);
 for(let i=period;i<values.length;i++){avg=values[i]*alpha+avg*(1-alpha);vals[i]=avg;}
 return vals;
}
export function jsRsi(values,period=14){
 if(values.length<=period)return null;
 const changes=values.slice(1).map((v,i)=>v-values[i]);
 let gain=mean(changes.slice(0,period).map(x=>Math.max(x,0))),loss=mean(changes.slice(0,period).map(x=>Math.max(-x,0)));
 for(const d of changes.slice(period)){gain=(gain*(period-1)+Math.max(d,0))/period;loss=(loss*(period-1)+Math.max(-d,0))/period;}
 return loss===0?(gain>0?100:50):100-100/(1+gain/loss);
}
export function jsAtr(rows,period=14){
 if(rows.length<period+1)return null;
 const tr=rows.slice(1).map((r,i)=>Math.max(r.high-r.low,Math.abs(r.high-rows[i].close),Math.abs(r.low-rows[i].close)));
 let avg=mean(tr.slice(0,period));for(const x of tr.slice(period))avg=((period-1)*avg+x)/period;
 return avg;
}
export function macdHist(values){
 const ef=ema(values,12),es=ema(values,26),diffs=[];
 for(let i=0;i<values.length;i++)if(ef[i]!==null&&es[i]!==null)diffs.push(ef[i]-es[i]);
 if(diffs.length<9)return null;
 return diffs.at(-1)-ema(diffs,9).at(-1);
}
export function parseKlines(rows,now){
 return rows.filter(c=>Number(c[6])<now).map(c=>({
 time:Number(c[0]),closeTime:Number(c[6]),open:Number(c[1]),high:Number(c[2]),low:Number(c[3]),close:Number(c[4]),volume:Number(c[5]),quoteVolume:Number(c[7]),takerBuyQuote:Number(c[10]),tradeCount:Number(c[8])
 }));
}
export function indicators(rows){
 if(rows.length<220)throw Error('Data candle tidak cukup untuk EMA 200.');
 const close=rows.map(x=>x.close),e21=ema(close,21),e200=ema(close,200),cur=rows.at(-1),mid=mean(close.slice(-20)),s=sd(close.slice(-20)),volavg=mean(rows.slice(-21,-1).map(x=>x.quoteVolume));
 return {time:cur.closeTime,close:cur.close,changeBarPct:100*(cur.close/close.at(-2)-1),ema21:e21.at(-1),ema200:e200.at(-1),ema200Prev6:e200.at(-7),rsi14:rsi(close),macdHistogram:macdHist(close),
 bollinger:{lower:mid-2*s,middle:mid,upper:mid+2*s},atr14:atr(rows),volumeRatio:volavg?cur.quoteVolume/volavg:null,takerBuySharePct:cur.quoteVolume?100*cur.takerBuyQuote/cur.quoteVolume:null};
}
export function regime(ind){
 const slope=(ind.ema200-ind.ema200Prev6)/ind.ema200Prev6*100;
 return ind.close>ind.ema200&&slope>0?'BULLISH':ind.close<ind.ema200&&slope<0?'BEARISH':'MIXED';
}
export function utcVwap(rows){
 if(!rows.length)return [null,null];
 const day=t=>new Date(t).toISOString().slice(0,10);
 const date=day(rows.at(-1).time),seg=rows.filter(x=>day(x.time)===date),vol=seg.reduce((s,x)=>s+x.volume,0);
 return [vol?seg.reduce((s,x)=>s+(x.high+x.low+x.close)/3*x.volume,0)/vol:null,date];
}
export function priceReturn(rows,back){return 100*(rows.at(-1).close/rows.at(-1-back).close-1);}
export function rsiReversalWatch(prev,cur,bar,macd){
 return prev!==null&&cur!==null&&prev>=70&&prev<=80&&cur<prev&&bar.close<bar.open&&macd<0;
}
export function extraIndicators(rows){
 if(rows.length<35)return null;
 const b=rows.slice(-60),cl=b.map(x=>x.close),typ=b.map(x=>(x.high+x.low+x.close)/3),v=b.map(x=>x.volume);
 let pos=0,neg=0;
 for(let i=b.length-14;i<b.length;i++){const money=typ[i]*v[i];if(typ[i]>typ[i-1])pos+=money;else if(typ[i]<typ[i-1])neg+=money;}
 const mfi=pos+neg?100*pos/(pos+neg):null,m=mean(typ.slice(-20)),dev=mean(typ.slice(-20).map(x=>Math.abs(x-m))),total=v.slice(-20).reduce((s,x)=>s+x,0);
 let obv=0;for(let i=b.length-20;i<b.length;i++)obv+=v[i]*Math.sign(cl[i]-cl[i-1]);
 const trs=[],plus=[],minus=[];
 for(let i=1;i<b.length;i++){const old=b[i-1],n=b[i],up=n.high-old.high,down=old.low-n.low;trs.push(Math.max(n.high-n.low,Math.abs(n.high-old.close),Math.abs(n.low-old.close)));plus.push(up>down&&up>0?up:0);minus.push(down>up&&down>0?down:0);}
 const sum=a=>a.reduce((s,x)=>s+x,0);
 let tr=sum(trs.slice(0,14)),p=sum(plus.slice(0,14)),mi=sum(minus.slice(0,14)),dx=[];
 for(let i=13;i<trs.length;i++){if(i>13){tr=tr-tr/14+trs[i];p=p-p/14+plus[i];mi=mi-mi/14+minus[i];}dx.push(p+mi?100*Math.abs(p-mi)/(p+mi):0);}
 let adx=mean(dx.slice(0,14));for(const x of dx.slice(14))adx=(13*adx+x)/14;
 const rs=[];for(let i=cl.length-15;i<=cl.length;i++)rs.push(rsi(cl.slice(0,i)));
 const stoch=[];for(let i=13;i<rs.length;i++){const w=rs.slice(i-13,i+1),lo=Math.min(...w),hi=Math.max(...w);stoch.push(hi>lo?100*(w.at(-1)-lo)/(hi-lo):50);}
 const middle=mean(cl.slice(-20));
 return {version:'shadow-extra-v1',adx14:adx,plusDI14:tr?100*p/tr:null,minusDI14:tr?100*mi/tr:null,mfi14:mfi,cci20:dev?(typ.at(-1)-m)/(.015*dev):null,obvFlow20:total?obv/total:null,stochRsi14K3:mean(stoch.slice(-3)),roc5Pct:100*(cl.at(-1)/cl.at(-6)-1),bbWidth20Pct:middle?400*sd(cl.slice(-20))/middle:null};
}
