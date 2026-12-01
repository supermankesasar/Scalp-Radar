// Port of filters/multifactor.py r08-multi-v1, no I/O or policy changes.
import {mean,sd,rsi,atr} from './scan_math.mjs';
export const VERSION='r08-multi-v1';
const sum=a=>a.reduce((s,x)=>s+x,0),ratio=(a,b)=>b?a/b:null,change=(a,b)=>b?100*(a/b-1):null;
const signed=(x,s,l=0)=>x!=null&&s*x>l;
const z=(x,h)=>{const s=h.length>1?sd(h):0;return s?(x-mean(h))/s:null;};
export function extract(rows){
 if(rows.length<61)return null;
 const b=rows.slice(-61);if(b.some((x,i)=>i&&x.closeTime-b[i-1].closeTime!==300000))return null;
 const c=b.at(-1),p=b.at(-2),a=atr(b),prevatr=atr(b.slice(0,-12));if(!a||!c.close)return null;
 const q=b.map(x=>x.quoteVolume),n=b.map(x=>x.tradeCount),delta=b.map(x=>2*x.takerBuyQuote-x.quoteVolume);
 const flow=(start,end)=>ratio(sum(delta.slice(start,end)),sum(q.slice(start,end)));
 const h=Math.max(...b.slice(-13,-1).map(x=>x.high)),l=Math.min(...b.slice(-13,-1).map(x=>x.low));
 const h6=Math.max(...b.slice(-7,-1).map(x=>x.high)),l6=Math.min(...b.slice(-7,-1).map(x=>x.low));
 const highs=[],lows=[];
 for(let i=2;i<b.length-2;i++){const w=b.slice(i-2,i+3);
 if(w.every((x,j)=>j===2||b[i].high>x.high))highs.push(i);
 if(w.every((x,j)=>j===2||b[i].low<x.low))lows.push(i);}
 const neckline=(ids,k,fn)=>{if(ids.length<2)return null;const seq=b.slice(ids.at(-2)+1,ids.at(-1)).map(x=>x[k]);return seq.length?fn(...seq):null;};
 const near=(ids,k)=>ids.length>=2&&ids.at(-1)-ids.at(-2)>=4&&Math.abs(b[ids.at(-1)][k]-b[ids.at(-2)][k])<=.6*a;
 const hs=(ids,k,s)=>{if(ids.length<3)return false;const [x,y,zz]=ids.slice(-3).map(i=>b[i][k]);return Math.abs(x-zz)<=a&&s*(y-(s===1?Math.max(x,zz):Math.min(x,zz)))>.7*a;};
 const nt=neckline(highs,'low',Math.min),nb=neckline(lows,'high',Math.max);
 const divergence=(ids,k,s)=>{if(ids.length<2)return false;const [i,j]=ids.slice(-2),ri=rsi(b.slice(0,i+1).map(v=>v.close)),rj=rsi(b.slice(0,j+1).map(v=>v.close));return ri!=null&&rj!=null&&s*(b[j][k]-b[i][k])>0&&s*(ri-rj)>=3;};
 const slopes=(ids,k)=>ids.length>=2?(b[ids.at(-1)][k]-b[ids.at(-2)][k])/(ids.at(-1)-ids.at(-2)):null;
 const sh=slopes(highs,'high'),sl=slopes(lows,'low'),width=Math.max(c.high-c.low,1e-12),rvol=ratio(q.at(-1),mean(q.slice(-21,-1)));
 const validcounts=n.slice(-21).every(v=>v!=null&&v>0),sizes=validcounts?q.slice(-21).map((v,i)=>v/n.slice(-21)[i]):[];
 let travel=0;for(let i=b.length-3;i<b.length;i++)travel+=Math.abs(b[i].close-b[i-1].close);
 return {cutoff:c.closeTime,rvol,volumeZ:z(q.at(-1),q.slice(-21,-1)),tradeZ:validcounts?z(n.at(-1),n.slice(-21,-1)):null,avgTradeSizeZ:sizes.length?z(sizes.at(-1),sizes.slice(0,-1)):null,
 atrRatio:ratio(a,prevatr),rangeATR:width/a,bodyATR:(c.close-c.open)/a,flow5:flow(-1),flow15:flow(-3),flow60:flow(-12),priorFlow15:flow(-6,-3),
 ret5:change(c.close,p.close),ret15:change(c.close,b.at(-4).close),ret60:change(c.close,b.at(-13).close),priorRet15:change(p.close,b.at(-5).close),priceEfficiency:ratio(Math.abs(c.close-b.at(-4).close),travel),
 upperWick:(c.high-Math.max(c.open,c.close))/width,lowerWick:(Math.min(c.open,c.close)-c.low)/width,
 breakUp:c.close>h,breakDown:c.close<l,breakUp6:c.close>h6,breakDown6:c.close<l6,sweepUp:c.low<l6&&c.close>l6,sweepDown:c.high>h6&&c.close<h6,
 doubleTop:near(highs,'high')&&nt!=null&&c.close<nt&&nt<=p.close,doubleBottom:near(lows,'low')&&nb!=null&&c.close>nb&&nb>=p.close,
 headShoulders:hs(highs,'high',1)&&nt!=null&&c.close<nt&&nt<=p.close,inverseHS:hs(lows,'low',-1)&&nb!=null&&c.close>nb&&nb>=p.close,
 bearDiv:divergence(highs,'high',1),bullDiv:divergence(lows,'low',-1),compression:sh!=null&&sl!=null&&sh<0&&sl>0,hhhl:sh!=null&&sl!=null&&sh>0&&sl>0,lhll:sh!=null&&sl!=null&&sh<0&&sl<0};
}
export function evaluate(c,s){
 const m=c.multi;if(!m)return {core:0,full:null,potential:false,fullPotential:false,tags:[],coverage:{},points:{}};
 const d=c.derivatives||{},b=c.breadth||{},rv=m.rvol||0;
 const anomaly=rv>=1.5||(m.tradeZ||0)>=2||((m.atrRatio||0)>=1.2&&m.rangeATR>=1.5);
 const flow=signed(m.flow15,s,.10),nowflow=signed(m.flow5,s,.10),br=m[s===1?'breakUp':'breakDown'],fastbr=m[s===1?'breakUp6':'breakDown6'],sweep=m[s===1?'sweepUp':'sweepDown'],divg=m[s===1?'bullDiv':'bearDiv'];
 const pattern=m[s===1?'doubleBottom':'doubleTop']||m[s===1?'inverseHS':'headShoulders'],wick=m[s===1?'lowerWick':'upperWick']>=.4,aligned=m[s===1?'hhhl':'lhll'];
 const absorb=rv>=1.5&&signed(m.flow5,-s,.25)&&Math.abs(m.bodyATR)<=.5&&wick;
 const exhaustion=signed(m.ret60,-s,2)&&(divg||wick)&&(fastbr||sweep),flip=nowflow&&signed(m.priorFlow15,-s,.05);
 const mc=c.minute?.series?.['9']?.close||[],fastmove=mc.length>=4&&signed(change(mc.at(-1),mc[0]),s,Math.max(.15,.5*c.atr_pct));
 const reversal=(fastbr||sweep)&&(flip||fastmove)&&(divg||wick||signed(m.priorRet15,-s,.3)),continuation=anomaly&&flow&&fastbr&&signed(m.bodyATR,s,.3);
 const trap=m[s===1?'sweepDown':'sweepUp']||(signed(m.flow5,s,.25)&&signed(m.bodyATR,-s,.25));
 const oi=d.oiDelta15,oiPrice=d.oiPriceRet15,build=oi!=null&&oi>=.5&&signed(oiPrice,s,.1),unwind=oi!=null&&oi<=-.5&&signed(oiPrice,s,.1);
 const position=d.topPositionDeltaPP,account=d.globalDeltaPP,pos=signed(position,s,.5)||signed(account,s,.5),funding=d.fundingSnapshot,crowded=funding!=null&&s*funding>=.0005;
 const breadth=b.upShare,relative=b.relativeBTC,market=breadth!=null&&(s===1?breadth>=.55:breadth<=.45),rel=signed(relative,s,.2),emaok=signed(c.close5-c.ema21_5,s),r=c.rsi5,rs=r!=null&&(s===1?r>=47&&r<=70:r>=30&&r<=53),momentum=signed(m.ret5,s)&&rs;
 const pts={trend:(c.trend1h===(s===1?'BULLISH':'BEARISH')?5:0)+(emaok?5:0)+(aligned?5:0),
 activity:(rv>=1.5?10:rv>=1.1?5:0)+((m.tradeZ||0)>=2?5:0)+((m.atrRatio||0)>=1.2?5:0),
 flow:(flow?10:0)+(nowflow?5:0)+(signed(m.bodyATR,s,.3)?5:0),structure:br||pattern?20:fastbr||sweep?15:0,
 timing:(reversal||continuation||absorb||exhaustion?10:0)+(fastmove||flip?5:0),
 momentum:(momentum?5:0)+(c.vwap!=null&&signed(c.close5-c.vwap,s)?5:0)};
 const core=sum(Object.values(pts)),fresh=Math.abs(m.ret5)<=Math.max(1,2.5*c.atr_pct),setup=continuation||reversal||absorb||exhaustion||(pattern&&anomaly),gate=setup&&!trap&&fresh,potential=core>=65&&gate;
 const have_deriv=oi!=null&&(position!=null||account!=null),have_breadth=breadth!=null&&relative!=null,derivativePts=((build||unwind)&&flow?8:0)+(pos?4:0)+(funding!=null&&!crowded?3:0),contextPts=(market?5:0)+(rel?5:0);
 const full=have_deriv&&have_breadth?Math.round((.75*core+derivativePts+contextPts)*100)/100:null,fullok=full!=null&&full>=65&&gate;
 const tags=[];for(const [ok,name] of [[continuation,'CONTINUATION'],[reversal,'FAST_REVERSAL'],[absorb,'ABSORPTION'],[exhaustion,'EXHAUSTION'],[pattern,'CHART_PATTERN'],[sweep,'LIQUIDITY_SWEEP_PROXY'],[anomaly&&flow,'ANOMALY_FLOW'],[flip&&fastbr,'FLOW_FLIP'],[build&&flow,'OI_BUILD_FLOW'],[unwind&&flow,'OI_UNWIND_FLOW'],[pos&&flow,'POSITIONING_FLOW'],[market&&rel&&anomaly,'BREADTH_RELATIVE'],[m.compression&&fastbr&&anomaly,'COMPRESSION_BREAK'],[potential,'MULTI_CORE'],[fullok,'MULTI_FULL'],[core-pts.trend>=55&&gate,'NO_TREND_ABLATION']])if(ok)tags.push('R08_'+name);
 return {core,full,potential,fullPotential:fullok,tags,points:pts,coverage:{derivatives:have_deriv,breadth:have_breadth,minute:mc.length>0,trades:m.tradeZ!=null},anomaly,trap,fresh,setup};
}
