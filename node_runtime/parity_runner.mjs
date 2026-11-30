import {readFileSync} from 'node:fs';
import {parseKlines,indicators,extraIndicators,regime,utcVwap,ema,rsi,atr,macdHist} from './scan_math.mjs';
import {extract,evaluate} from './multifactor.mjs';
const data=JSON.parse(readFileSync(0,'utf8'));
console.log(JSON.stringify(data.map(({raw,now,context})=>{
 const b=parseKlines(raw,now),c=b.map(x=>x.close),i=indicators(b),m=extract(b);
 const f={...context,multi:m,close5:i.close,ema21_5:i.ema21,rsi5:i.rsi14,atr_pct:100*i.atr14/i.close,vwap:utcVwap(b)[0]};
 return {indicators:i,extra:extraIndicators(b),regime:regime(i),vwap:utcVwap(b),multi:m,up:evaluate(f,1),down:evaluate(f,-1),ema:ema(c,21),rsi:rsi(c),atr:atr(b),macd:macdHist(c)};
})));
