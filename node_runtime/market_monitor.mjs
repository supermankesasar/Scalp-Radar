// Native public market monitor. No keys, private APIs, orders or production DB.
import {binanceUniverse,mexcUniverse,instrumentKey} from './instruments.mjs';
import {MexcTickerSocket} from './mexc_ticker_ws.mjs';
import {routeDecision} from './primary_venue.mjs';
const URL={BINANCE:'https://fapi.binance.com',MEXC:'https://api.mexc.com'};
const num=x=>x!==null&&x!==undefined&&x!==''&&Number.isFinite(Number(x))?Number(x):null;
export class PublicRest {
 constructor(fetcher=fetch){this.fetcher=fetcher;this.cooldown=new Map();this.inflight=new Map();}
 async get(exchange,path){
  if((this.cooldown.get(exchange)||0)>Date.now())throw Error(exchange+' cooldown');
  const key=exchange+path;if(this.inflight.has(key))return this.inflight.get(key);
  const request=(async()=>{
   const r=await this.fetcher(URL[exchange]+path,{signal:AbortSignal.timeout(13000),redirect:'error',headers:{Accept:'application/json'}});
   if(r.status===429||r.status===418){
    const retry=num(r.headers?.get('retry-after'));this.cooldown.set(exchange,Date.now()+1000*Math.max(300,retry||0));
   }
   if(!r.ok)throw Error(exchange+' HTTP '+r.status);
   const b=await r.json();if(exchange==='MEXC'&&b.success!==true)throw Error('MEXC API error '+b.code);
   if(exchange==='BINANCE'&&typeof b.code==='number'&&b.code<0)throw Error('Binance API error '+b.code);
   return b;
  })();
  this.inflight.set(key,request);try{return await request;}finally{this.inflight.delete(key);}
 }
}
export function tickerRows(exchange,body,receivedAt){
 const list=exchange==='MEXC'?body?.data:body;
 if(!Array.isArray(list))throw Error(exchange+' invalid bulk ticker');
 const result=new Map();
 for(const x of list){
  if(typeof x.symbol!=='string'||!/^[A-Z0-9_]{2,60}$/.test(x.symbol))continue;
  const p=num(x.lastPrice),t=num(exchange==='MEXC'?x.timestamp:x.closeTime);
  if(!(p>0)||!Number.isSafeInteger(t)||t<1e12||t>receivedAt+2000)continue;
  const key=instrumentKey(exchange,x.symbol);
  const change=num(exchange==='MEXC'?x.riseFallRate:x.priceChangePercent);
  result.set(key,{transport:'REST',price:p,sourceTs:t,receivedAt,turnover24h:num(exchange==='MEXC'?x.amount24:x.quoteVolume),change24h:change===null?null:change*(exchange==='MEXC'?100:1),bid:num(x.bid1),ask:num(x.ask1),fundingRate:num(x.fundingRate)});
 }
 return result;
}
// Explicit common major-contract mappings. Require both listed metadata to agree on base/quote.
// Additional equivalences must be verified, not guessed from ticker text.
export const COMMON=['BTC','ETH','SOL','XRP','BNB','DOGE','ADA','AVAX','LINK','LTC','BCH','DOT','TRX'];
export function verifiedMappings(instruments,extra=[]){
 const by=new Map(instruments.map(x=>[x.key,x])),out=[],seen=new Set();
 for(const p of [...COMMON.map(base=>({binance:'BINANCE:'+base+'USDT',mexc:'MEXC:'+base+'_USDT'})),...extra]){
  const a=by.get(p.binance),b=by.get(p.mexc);
  if(!a||!b||a.exchange!=='BINANCE'||b.exchange!=='MEXC'||!a.base||a.base!==b.base||a.quote!=='USDT'||b.quote!=='USDT'||a.assetClass!=='CRYPTO'||seen.has(a.key)||seen.has(b.key))continue;
  out.push(p);seen.add(a.key);seen.add(b.key);
 }
 return out;
}
export function selectMarket(instruments,mappings,tickers,health,now){
 const by=new Map(instruments.map(x=>[x.key,x])),mapped=new Map(mappings.map(x=>[x.mexc,x.binance])),secondary=new Set(mappings.map(x=>x.binance)),mexcBases=new Set(instruments.filter(x=>x.exchange==='MEXC').map(x=>x.base)),ready=new Map();
 for(const x of instruments){
  const t=tickers.get(x.key),ok=t&&(t.transport==='WS'?health[x.exchange]?.ws?.connected===true:health[x.exchange]?.tickerOk===true)&&t.sourceTs<=now&&now-t.sourceTs<=15000&&now-t.receivedAt<=15000;
  ready.set(x.key,{ready:!!ok,observedAt:t?.receivedAt});
 }
 const rows=[];
 const add=(primary,chosen,status)=>{
  const t=chosen?tickers.get(chosen.key):null;
  rows.push({key:primary.key,symbol:chosen?.symbol??primary.symbol,base:primary.base,exchange:chosen?.exchange??primary.exchange,primaryExchange:primary.exchange,assetClass:primary.assetClass==='UNKNOWN'?(by.get(mapped.get(primary.key))?.assetClass??chosen?.assetClass??'UNKNOWN'):primary.assetClass,status,price:t?.price??null,turnover24h:t?.turnover24h??null,change24h:t?.change24h??null,sourceTs:t?.sourceTs??null,receivedAt:t?.receivedAt??null,transport:t?.transport??null,signalStatus:'PREVIEW_NO_SIGNALS'});
 };
 for(const x of instruments){
  if(x.exchange==='MEXC'){
   const b=by.get(mapped.get(x.key)),r=routeDecision(x,b,mappings,ready,now);
   add(x,r.instrument,r.status);continue;
  }
  if(secondary.has(x.key))continue;
  // Unverified shared base is not proof of equivalent underlying; hide duplicate candidate
  // until mapping is audited. Do not label unknown MEXC listing coverage as exclusivity.
  if(mexcBases.has(x.base))continue;
  if(!health.MEXC?.universeOk){add(x,ready.get(x.key)?.ready?x:null,'BINANCE_MEXC_LISTING_UNKNOWN');continue;}
  add(x,ready.get(x.key)?.ready?x:null,ready.get(x.key)?.ready?'BINANCE_ONLY_UNVERIFIED':'UNAVAILABLE');
 }
 return rows.sort((a,b)=>(b.turnover24h??-1)-(a.turnover24h??-1)||a.key.localeCompare(b.key));
}
export class MarketMonitor {
 constructor(rest=new PublicRest(),{websocket=false}={}){this.rest=rest;this.universe=new Map();this.tickers=new Map();this.health={BINANCE:{},MEXC:{}};this.refreshing=false;this.lastDiscovery=0;this.lastPoll=0;this.ws=websocket?new MexcTickerSocket(t=>{const key='MEXC:'+t.symbol;if(this.universe.has(key)&&t.sourceTs>=(this.tickers.get(key)?.sourceTs??0))this.tickers.set(key,{...t,transport:'WS'});}):null;this.wsSymbols='';if(this.ws)this.health.MEXC.ws=this.ws.status;}
 stop(){this.ws?.stop();}
 async refreshUniverse(){
  await Promise.all(['MEXC','BINANCE'].map(async e=>{
   try{const b=await this.rest.get(e,e==='MEXC'?'/api/v1/contract/detail':'/fapi/v1/exchangeInfo');
    const rows=(e==='MEXC'?mexcUniverse:binanceUniverse)(b,Date.now());
    if(!rows.length)throw Error('empty universe');
    // Replace only after successful venue discovery; preserve last known listings on failure.
    for(const [k,x] of this.universe)if(x.exchange===e)this.universe.delete(k);
    for(const x of rows)this.universe.set(x.key,x);
    this.health[e].universeOk=true;this.health[e].universeAt=Date.now();this.health[e].universeError=null;
   }catch(err){this.health[e].universeOk=false;this.health[e].universeError=String(err.message).slice(0,200);}
  }));this.lastDiscovery=Date.now();
  if(this.ws&&this.health.MEXC.universeOk){const symbols=[...this.universe.values()].filter(x=>x.exchange==='MEXC'&&COMMON.includes(x.base)).map(x=>x.symbol).sort().slice(0,20);if(symbols.join(',')!==this.wsSymbols){this.wsSymbols=symbols.join(',');this.ws.start(symbols);}}
 }
 async poll(){
  if(this.refreshing)return;this.refreshing=true;
  try{
   if(Date.now()-this.lastDiscovery>300000)await this.refreshUniverse();
   await Promise.all(['MEXC','BINANCE'].map(async e=>{
    try{const b=await this.rest.get(e,e==='MEXC'?'/api/v1/contract/ticker':'/fapi/v1/ticker/24hr');
     const rows=tickerRows(e,b,Date.now());if(!rows.size)throw Error('empty ticker');
     for(const [k,t] of rows)if(this.universe.has(k)&&t.sourceTs>=(this.tickers.get(k)?.sourceTs??0))this.tickers.set(k,t);
     this.health[e].tickerOk=true;this.health[e].tickerAt=Date.now();this.health[e].tickerError=null;
    }catch(err){this.health[e].tickerOk=false;this.health[e].tickerError=String(err.message).slice(0,200);}
   }));this.lastPoll=Date.now();
  }finally{this.refreshing=false;}
 }
 snapshot(now=Date.now()){
  const instruments=[...this.universe.values()],mappings=verifiedMappings(instruments);
  return {version:'native-market-preview-v1',at:now,lastPoll:this.lastPoll,health:this.health,counts:{MEXC:instruments.filter(x=>x.exchange==='MEXC').length,BINANCE:instruments.filter(x=>x.exchange==='BINANCE').length,mapped:mappings.length},rows:selectMarket(instruments,mappings,this.tickers,this.health,now)};
 }
}
