// Native Node preview. Localhost only, public market data. No production DB or order APIs.
import {createServer} from 'node:http';
import {readFileSync} from 'node:fs';
import {MarketMonitor} from './market_monitor.mjs';
import {CandleCache,summarizeCandles} from './candle_cache.mjs';
import {pathToFileURL} from 'node:url';
const html=readFileSync(new URL('./preview.html',import.meta.url));
export function buildServer(monitor,cache){
 return createServer(async(req,res)=>{
  const reply=(status,body,type='application/json; charset=utf-8')=>{res.writeHead(status,{'Content-Type':type,'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'"});res.end(type.startsWith('application/json')?JSON.stringify(body):body);};
  try{
   if(req.method!=='GET'){reply(405,{error:'GET only'});return;}
   const url=new URL(req.url,'http://127.0.0.1');
   if(url.pathname==='/'){reply(200,html,'text/html; charset=utf-8');return;}
   if(url.pathname==='/api/market'){reply(200,monitor.snapshot());return;}
   if(url.pathname==='/api/candles'){
    const key=url.searchParams.get('key'),tf=url.searchParams.get('tf')||'5m',instrument=monitor.universe.get(key);
    if(!instrument||!['1m','5m','15m','1h','4h'].includes(tf)){reply(400,{error:'Unknown instrument or interval'});return;}
    const now=Date.now(),rows=await cache.get(instrument,tf,now);
    reply(200,{instrument,interval:tf,...summarizeCandles(rows,tf,now)});return;
   }
   reply(404,{error:'Not found'});
  }catch(e){reply(503,{error:String(e.message).slice(0,200)});}
 });
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
 const port=Number(process.env.SCANNER_NODE_PORT||8799);if(!Number.isInteger(port)||port<1024||port>65535)throw Error('Invalid port');
 const monitor=new MarketMonitor(undefined,{websocket:true}),cache=new CandleCache(monitor.rest);
 const server=buildServer(monitor,cache);
 const tick=()=>monitor.poll().catch(e=>console.error(String(e.message).slice(0,200)));
 let timer;
 server.on('error',e=>{console.error(e.message);clearInterval(timer);monitor.stop();process.exitCode=1;});
 server.listen(port,'127.0.0.1',()=>{console.log('Native market PREVIEW: http://127.0.0.1:'+port);console.log('Public data only. No production signals/DB. Shared exchange REST budget: avoid simultaneous heavy scans.');tick();timer=setInterval(tick,5000);});
 const stop=()=>{clearInterval(timer);monitor.stop();server.close();};
 process.on('SIGINT',stop);process.on('SIGTERM',stop);
}
