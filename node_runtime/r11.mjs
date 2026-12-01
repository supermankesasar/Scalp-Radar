// Port of filters/r11.py, r111.py and r112.py. Closed-candle inputs only.
export const VERSION='r11-preview-v1', VERSION111='r11.1-v1', VERSION112='r112-impulse-v1';
const STEP=60000,WATCH=15*STEP,finite=Number.isFinite;
const sum=a=>a.reduce((s,x)=>s+x,0);
const med=a=>{const b=[...a].sort((x,y)=>x-y),m=b.length>>1;return b.length%2?b[m]:(b[m-1]+b[m])/2;};
export function features(rows,cutoff){
 if(rows.length<61)return null;
 const b=rows.slice(-61);
 if(b.some((r,i)=>r.closeTime!==cutoff-(60-i)*STEP||![r.open,r.high,r.low,r.close,r.quoteVolume,r.tradeCount,r.takerBuyQuote].every(finite)||Math.min(r.open,r.high,r.low,r.close)<=0||r.low>Math.min(r.open,r.close)||r.high<Math.max(r.open,r.close)||Math.min(r.quoteVolume,r.tradeCount,r.takerBuyQuote)<0||r.takerBuyQuote>r.quoteVolume))return null;
 const o=b.map(x=>x.open),h=b.map(x=>x.high),l=b.map(x=>x.low),c=b.map(x=>x.close),q=b.map(x=>x.quoteVolume),n=b.map(x=>x.tradeCount),buy=b.map(x=>x.takerBuyQuote);
 const ret=(k,end=-1)=>100*(c.at(end)/c.at(end-k)-1);
 const flow=(a,z)=>{const total=sum(q.slice(a,z));return total?(2*sum(buy.slice(a,z))-total)/total:null;};
 let tr=0;for(let i=40;i<60;i++)tr+=Math.max(h[i]-l[i],Math.abs(h[i]-c[i-1]),Math.abs(l[i]-c[i-1]));
 const atr=100*tr/20/c.at(-2),mq=med(q.slice(-21,-1)),mn=med(n.slice(-21,-1));if(atr<=0||mq<=0||mn<=0)return null;
 const rv=q.at(-1)/mq,trades=n.at(-1)/mn,width=Math.max(...h.slice(-16,-1))-Math.min(...l.slice(-16,-1)),pw=Math.max(...h.slice(-31,-16))-Math.min(...l.slice(-31,-16)),compression=pw>0&&width<=.7*pw;
 const f={price:c.at(-1),atr1mPct:atr,rvol1m:rv,tradeRatio1m:trades,ret1:ret(1),ret5:ret(5),ret15:ret(15),ret30:ret(30),ret60:ret(60),priorRet15:ret(15,-2),flow1:flow(-1),flow5:flow(-5),flow15:flow(-15),priorFlow5:flow(-6,-1),compression,watch:rv>=1.5||trades>=2||(compression&&(rv>=1.1||trades>=1.1))};
 const opts=[];
 for(const s of [1,-1]){
  const aligned=(x,k=0)=>x!=null&&s*x>=k;
  const break3=s===1?c.at(-1)>Math.max(...h.slice(-4,-1)):c.at(-1)<Math.min(...l.slice(-4,-1));
  const break15=s===1?c.at(-1)>Math.max(...h.slice(-16,-1)):c.at(-1)<Math.min(...l.slice(-16,-1));
  const level=s===1?Math.min(...l.slice(-6,-1)):Math.max(...h.slice(-6,-1)),sweep=s===1?l.at(-1)<level&&c.at(-1)>level:h.at(-1)>level&&c.at(-1)<level;
  const flip=aligned(f.flow1,.15)&&f.priorFlow5!=null&&s*f.priorFlow5<=-.10;
  const reversal=s*f.priorRet15<=-Math.max(.4,3*atr)&&(sweep||flip)&&aligned(f.ret1,.03),breakout=compression&&break15&&aligned(f.flow1,.10),continuation=aligned(f.ret15,Math.max(.10,atr))&&aligned(f.ret5)&&aligned(f.flow5,.10);
  if(reversal||breakout||continuation)opts.push({direction:s===1?'UP':'DOWN',setup:reversal?'REVERSAL':breakout?'BREAKOUT':'CONTINUATION',trigger:aligned(f.flow1,.10)&&aligned(f.ret1,.03)&&(break3||(reversal&&sweep))});
 }
 return {...f,...(opts.length===1?opts[0]:{direction:null,setup:null,trigger:false})};
}
export function advance(previous,f,cutoff,decision,quote=null,spread=null){
 if(!f||decision<cutoff||decision-cutoff>15000)return null;
 const p=previous?.cutoff===cutoff-STEP?previous:null;
 if(p&&['READY','MONITOR'].includes(p.state)&&decision-p.readyAt<=WATCH){
  const movePct=(p.direction==='UP'?1:-1)*100*(f.price/p.readyPrice-1),bad=movePct<=-Math.max(.4,p.readyAtr);
  return {...p,cutoff,decisionAt:decision,state:bad?'INVALIDATED':'MONITOR',features:f,reason:bad?'ADVERSE_MOVE':'TRACKING',movePct};
 }
 if(p?.state==='INVALIDATED'&&decision-p.readyAt<=WATCH)return {...p,cutoff,decisionAt:decision,features:f};
 const watching=p&&['PREPARE','LATE'].includes(p.state)&&decision-p.prepareAt<=WATCH;
 if(!f.watch&&!watching)return null;
 const start=watching?p.prepareAt:decision,anchor=watching?p.anchor:f.price;
 const r={state:'PREPARE',cutoff,decisionAt:decision,prepareAt:start,anchor,direction:f.direction,setup:f.setup,features:f,reason:'AWAIT_DIRECTION_OR_TRIGGER'};
 if(!f.direction||!f.trigger)return r;
 if(!finite(quote)||quote<=0||!finite(spread)||spread<0)return {...r,reason:'QUOTE_OR_SPREAD_UNKNOWN'};
 const s=f.direction==='UP'?1:-1,chase=s*100*(quote/f.price-1),since=s*100*(quote/anchor-1);
 if(chase>.30||since>Math.max(.30,1.5*f.atr1mPct))return {...r,state:'LATE',reason:'CHASE',chasePct:chase};
 if(chase<-.15)return {...r,reason:'TRIGGER_REJECTED'};
 if(spread>.10)return {...r,reason:'WIDE_SPREAD'};
 return {...r,state:'READY',reason:'ENTRY_CONDITIONS_MET',readyAt:decision,readyPrice:quote,readyAtr:f.atr1mPct,chasePct:chase,spreadPct:spread,prepareLeadMs:decision-start};
}
export function nativeContext(bars15,bars1h,cut){
 const closed=(rows,step,n)=>{const end=Math.floor((cut+1)/step)*step-1,b=rows.slice(-n);return b.length===n&&b.every((x,i)=>x.closeTime===end-(n-1-i)*step)?b:[];};
 const b=closed(bars15,900000,4),h=closed(bars1h,3600000,2);if(!b.length)return null;
 const [a,z]=b.slice(-2),pairs=[];for(let i=1;i<b.length;i++)if(b[i].closeTime%1800000===1799999)pairs.push([b[i-1],b[i]]);
 const last=pairs.at(-1);
 return {cut15:z.closeTime,structure15:z.high>a.high&&z.low>a.low?'UP':z.high<a.high&&z.low<a.low?'DOWN':'MIXED',ret15Closed:100*(z.close/a.close-1),high15:z.high,low15:z.low,range45High:Math.max(...b.slice(0,-1).map(x=>x.high)),range45Low:Math.min(...b.slice(0,-1).map(x=>x.low)),ret30Closed:last?100*(last[1].close/last[0].open-1):null,ret1hClosed:h.length?100*(h[1].close/h[0].close-1):null};
}
export function enrich(base,rows,ctx){
 const f={...base},quiet=Math.abs(f.ret5)<=Math.max(.20,2*f.atr1mPct),pressure=f.flow5!=null&&Math.abs(f.flow5)>=.15;
 f.watch=f.watch||(quiet&&pressure&&(f.rvol1m>=1.1||f.tradeRatio1m>=1.1));f.earlyPressure=quiet&&pressure;f.native=ctx;f.entryVariant='BASE_TRIGGER';
 if(!f.direction)return f;
 if(!ctx)return {...f,trigger:false,entryVariant:'NATIVE15_UNKNOWN'};
 const s=f.direction==='UP'?1:-1;
 if(f.setup==='CONTINUATION'){
  if(!(ctx.structure15===f.direction||(ctx.structure15==='MIXED'&&s*ctx.ret15Closed>0)))return {...f,trigger:false,entryVariant:'CONTEXT_CONFLICT'};
  const last=rows.at(-1),prev=rows.at(-2),level=s===1?Math.max(...rows.slice(-5,-2).map(x=>x.high)):Math.min(...rows.slice(-5,-2).map(x=>x.low)),touch=s===1?last.low:last.high,tol=level*f.atr1mPct/100*.5;
  if(s*(prev.close-level)>0&&Math.abs(touch-level)<=tol&&s*(last.close-level)>0&&f.flow1!=null&&s*f.flow1>=.10&&s*f.ret1>=0&&!f.trigger){f.trigger=true;f.entryVariant='PULLBACK_RETEST';}
 }
 return f;
}
export function advance111(p,f,cut,decision,quote=null,spread=null){
 if(p&&['PREPARE','LATE'].includes(p.state)&&p.direction&&f.direction&&p.direction!==f.direction)p=null;
 const r=advance(p,f,cut,decision,quote,spread);
 if(r?.state==='PREPARE'&&['NATIVE15_UNKNOWN','CONTEXT_CONFLICT'].includes(f.entryVariant))r.reason=f.entryVariant;
 return r;
}
export function impulse(f){
 if(f.rvol1m<1.5||Math.abs(f.ret5)<.30||f.flow5==null)return null;
 const s=f.ret5>0?1:-1;return s*f.flow5>=.10?(s===1?'DOWN':'UP'):null;
}
export function assess112(p,f,rows,cut,decision,quote=null,spread=null){
 if(decision<cut||decision-cut>15000)return null;
 if(p&&['READY','MONITOR','INVALIDATED'].includes(p.state)){
  if(decision-p.readyAt>WATCH)return null;
  const movePct=(p.direction==='UP'?1:-1)*100*(f.price/p.readyPrice-1),state=p.state==='INVALIDATED'||movePct<=-Math.max(.4,p.readyAtr)?'INVALIDATED':'MONITOR';
  return {...p,state,cutoff:cut,decisionAt:decision,movePct,reason:state==='INVALIDATED'?'ADVERSE_MOVE':'TRACKING'};
 }
 if(p&&['EXPIRED','LATE','CANCELLED'].includes(p.state))return null;
 if(p&&cut-p.impulseCutoff>5*STEP)return {...p,state:'EXPIRED',cutoff:cut,decisionAt:decision,reason:'RECOVERY_TIMEOUT'};
 if(!p){const direction=impulse(f);return direction?{state:'PREPARE',direction,cutoff:cut,decisionAt:decision,impulseCutoff:cut,prepareAt:decision,anchor:f.price,impulseFeatures:f,features:f,reason:'IMPULSE_DETECTED'}:null;}
 if(p.cutoff!==cut-STEP)return {...p,state:'CANCELLED',cutoff:cut,decisionAt:decision,reason:'LIVE_GAP'};
 if(impulse(f)&&impulse(f)!==p.direction)return {...p,state:'CANCELLED',cutoff:cut,decisionAt:decision,reason:'OPPOSITE_IMPULSE'};
 const s=p.direction==='UP'?1:-1,b=rows.at(-1),prev=rows.at(-2),rng=b.high-b.low,wick=rng>0?(s===1?Math.min(b.open,b.close)-b.low:b.high-Math.max(b.open,b.close))/rng:0,break1=s===1?b.close>prev.high:b.close<prev.low;
 const r={...p,state:'PREPARE',cutoff:cut,decisionAt:decision,features:f,wickFraction:wick,reclaimPrevious:break1,reason:'WAIT_RECOVERY'};
 if(!(s*f.ret1>=.03&&f.flow1!=null&&s*f.flow1>=.10&&(break1||wick>=.4)))return r;
 r.reason='BOOK_UNKNOWN';r.recoveryCutoff=cut;
 if(!finite(quote)||quote<=0||!finite(spread)||spread<0)return r;
 if(spread>.10)return {...r,reason:'WIDE_SPREAD'};
 const chase=s*100*(quote/f.price-1),distance=s*100*(quote/p.anchor-1);
 if(chase>.30||distance>Math.max(.30,1.5*f.atr1mPct))return {...r,state:'LATE',reason:'CHASE'};
 if(chase<-.15)return {...r,reason:'TRIGGER_REJECTED'};
 return {...r,state:'READY',reason:'RECOVERY_CONFIRMED',readyAt:decision,readyPrice:quote,readyAtr:f.atr1mPct,spreadPct:spread,chasePct:chase,prepareLeadMs:decision-p.prepareAt};
}
