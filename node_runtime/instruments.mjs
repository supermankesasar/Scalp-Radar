// Public instrument discovery only. Each venue has its own identity and units.
import {pathToFileURL} from 'node:url';
export const VENUES=['BINANCE','MEXC'];
const clean=x=>typeof x==='string'&&/^[A-Z0-9_]{2,60}$/.test(x);
export function instrumentKey(exchange,symbol){
 if(!VENUES.includes(exchange)||!clean(symbol))throw Error('Invalid instrument identity');
 return exchange+':'+symbol;
}
export function assetClass(type,contract){
 if(['EQUITY','KR_EQUITY','HK_EQUITY','CN_EQUITY'].includes(type))return 'EQUITY';
 if(['COMMODITY','INDEX','FX','PREMARKET'].includes(type))return type;
 if(type==='COIN'&&contract==='PERPETUAL')return 'CRYPTO';
 return contract==='TRADIFI_PERPETUAL'?'TRADFI':'UNKNOWN';
}
export function binanceUniverse(body,observedAt){
 if(!Array.isArray(body?.symbols))throw Error('Invalid Binance exchangeInfo');
 return body.symbols.filter(s=>clean(s.symbol)&&s.status==='TRADING'&&s.quoteAsset==='USDT'&&s.marginAsset==='USDT'&&['PERPETUAL','TRADIFI_PERPETUAL'].includes(s.contractType)).map(s=>({
 key:instrumentKey('BINANCE',s.symbol),exchange:'BINANCE',symbol:s.symbol,base:s.baseAsset,quote:s.quoteAsset,contractType:s.contractType,underlyingType:s.underlyingType??null,assetClass:assetClass(s.underlyingType,s.contractType),observedAt
 }));
}
export function mexcUniverse(body,observedAt){
 if(body?.success!==true||!Array.isArray(body.data))throw Error('Invalid MEXC contract detail');
 return body.data.filter(s=>clean(s.symbol)&&s.state===0&&s.quoteCoin==='USDT'&&s.settleCoin==='USDT'&&Number.isFinite(Number(s.contractSize))&&Number(s.contractSize)>0).map(s=>({
 key:instrumentKey('MEXC',s.symbol),exchange:'MEXC',symbol:s.symbol,base:s.baseCoin,quote:s.quoteCoin,contractSize:Number(s.contractSize),contractType:null,underlyingType:null,assetClass:'UNKNOWN',observedAt
 }));
}
export function mergeUniverses(...sets){
 const m=new Map();
 for(const row of sets.flat()){
  if(row.key!==instrumentKey(row.exchange,row.symbol)||m.has(row.key))throw Error('Duplicate or invalid venue key '+row.key);
  m.set(row.key,row);
 }
 return [...m.values()].sort((a,b)=>a.key.localeCompare(b.key));
}
export function mexcQuoteNotional(price,contracts,contractSize){
 if(![price,contracts,contractSize].every(x=>typeof x==='number'&&Number.isFinite(x))||price<=0||contracts<0||contractSize<=0)return null;
 const q=price*contracts*contractSize;return Number.isFinite(q)?q:null;
}
export async function discover(fetcher=fetch){
 const specs=[['BINANCE','https://fapi.binance.com/fapi/v1/exchangeInfo',binanceUniverse],['MEXC','https://api.mexc.com/api/v1/contract/detail',mexcUniverse]];
 const results=await Promise.all(specs.map(async ([exchange,url,normalize])=>{
  try{const r=await fetcher(url,{signal:AbortSignal.timeout(13000),redirect:'error',headers:{Accept:'application/json'}});
   if(!r.ok)throw Error('HTTP '+r.status);
   const data=normalize(await r.json(),Date.now());return {exchange,ok:true,data};
  }catch(e){return {exchange,ok:false,error:String(e.message).slice(0,200),data:[]};}
 }));
 return {instruments:mergeUniverses(...results.map(x=>x.data)),coverage:results.map(({data,...x})=>({...x,count:data.length}))};
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
 const result=await discover();console.log(JSON.stringify(result,null,2));if(result.coverage.some(x=>!x.ok))process.exitCode=1;
}
