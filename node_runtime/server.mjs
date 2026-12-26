// Native Node preview. Localhost only, public market data. No production DB or order APIs.
import {createServer} from 'node:http';
import {readFileSync} from 'node:fs';
import {MarketMonitor} from './market_monitor.mjs';
import {CandleCache,summarizeCandles} from './candle_cache.mjs';
import {NativeShadow} from './native_shadow.mjs';
import {pathToFileURL} from 'node:url';
import {spawn} from 'node:child_process';
import {join,dirname} from 'node:path';
import {monitorEventLoopDelay} from 'node:perf_hooks';
import {COMPUTE_ENGINE} from './scan_math.mjs';
import {resolveNodeLocation} from './database_location.mjs';
const html=readFileSync(new URL('./preview.html',import.meta.url));
function openBrowser(url){
 if(process.platform!=='win32'||process.env.SCANNER_NODE_OPEN_BROWSER!=='1')return;
 try{
  const child=spawn('rundll32.exe',['url.dll,FileProtocolHandler',url],{windowsHide:true,stdio:'ignore'});
  child.on('error',e=>console.error('Browser tidak terbuka; buka manual '+url+' ('+e.message+')'));
  child.on('exit',code=>{if(code!==0)console.error('Browser launcher exit '+code+'; buka manual '+url);});
 }catch(e){console.error('Browser tidak terbuka; buka manual '+url+' ('+e.message+')');}
}

export function buildServer(monitor,cache,shadow=null){
 const clients=new Set();let timer=null;
 const shadowSnapshot=()=>({...(shadow?.snapshot()??{enabled:false,mode:'PREVIEW_ONLY',promotion:false,persisted:false}),computeEngine:COMPUTE_ENGINE});
 const publish=()=>{if(!clients.size)return;let payload;try{payload='data: '+JSON.stringify({market:monitor.snapshot(),shadow:shadowSnapshot()})+'\n\n';}catch{return;}for(const res of clients){if(!res.destroyed&&!res.writableEnded&&res.writableLength<65536)res.write(payload);}};
 const server=createServer(async(req,res)=>{
  const reply=(status,body,type='application/json; charset=utf-8')=>{res.writeHead(status,{'Content-Type':type,'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'"});res.end(type.startsWith('application/json')?JSON.stringify(body):body);};
  try{
   if(req.method!=='GET'){reply(405,{error:'GET only'});return;}
   const url=new URL(req.url,'http://127.0.0.1');
   if(url.pathname==='/'){reply(200,html,'text/html; charset=utf-8');return;}
   if(url.pathname==='/api/events'){
    if(clients.size>=4){reply(503,{error:'SSE client limit'});return;}
    res.writeHead(200,{'Content-Type':'text/event-stream; charset=utf-8','Cache-Control':'no-cache, no-transform','Connection':'keep-alive','X-Content-Type-Options':'nosniff'});
    clients.add(res);res.on('close',()=>{clients.delete(res);if(!clients.size&&timer){clearInterval(timer);timer=null;}});
    res.write('retry: 5000\n\n');publish();if(!timer)timer=setInterval(publish,5000);return;
   }
   if(url.pathname==='/api/market'){reply(200,monitor.snapshot());return;}
   if(url.pathname==='/api/shadow'){reply(200,shadowSnapshot());return;}
   if(url.pathname==='/api/research/early'){reply(200,{enabled:!!shadow?.enabled,cycle:shadow?.earlyCycle??null});return;}
   if(url.pathname==='/api/research/early/history'){reply(200,{enabled:!!shadow?.journal,cycles:shadow?.earlyHistory()??[]});return;}
   if(url.pathname==='/api/shadow/history'){reply(200,{enabled:!!shadow?.journal,cycles:shadow?.history()??[]});return;}
   if(url.pathname==='/api/candles'){
    const key=url.searchParams.get('key'),tf=url.searchParams.get('tf')||'5m',instrument=monitor.universe.get(key);
    if(!instrument||!['1m','5m','15m','1h','4h'].includes(tf)){reply(400,{error:'Unknown instrument or interval'});return;}
    const now=Date.now(),rows=await cache.get(instrument,tf,now);
    reply(200,{instrument,interval:tf,...summarizeCandles(rows,tf,now),candles:rows.slice(-120).map(({time,closeTime,open,high,low,close})=>({time,closeTime,open,high,low,close}))});return;
   }
   reply(404,{error:'Not found'});
  }catch(e){reply(503,{error:String(e.message).slice(0,200)});}
 });
 server.closeStreams=()=>{if(timer)clearInterval(timer);timer=null;for(const res of clients)res.end();clients.clear();};
 return server;
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
 const port=Number(process.env.SCANNER_NODE_PORT||8799);if(!Number.isInteger(port)||port<1024||port>65535)throw Error('Invalid port');
 const monitor=new MarketMonitor(undefined,{websocket:true}),cache=new CandleCache(monitor.rest);
 const enabled=process.env.SCANNER_NODE_SHADOW==='1';
 let journal=null,legacyPath=null,cachePath=null;
 if(enabled&&process.env.SCANNER_NODE_FOLLOW_LEGACY==='1'){const location=resolveNodeLocation();legacyPath=location.legacy;cachePath=join(dirname(location.db),'node-candles.sqlite3');console.log('Native candle checkpoint: '+cachePath);process.env.SCANNER_NODE_SHADOW_DB=location.db;console.log('Existing database (untouched): '+location.legacy);console.log('Node journal: '+location.db);}
 if(enabled&&process.env.SCANNER_NODE_SHADOW_DB){const {ShadowJournal}=await import('./shadow_journal.mjs');journal=new ShadowJournal(process.env.SCANNER_NODE_SHADOW_DB);}
 const shadow=new NativeShadow(monitor,{enabled,journal,legacyPath,cachePath});
 const server=buildServer(monitor,cache,shadow);
 const tick=()=>monitor.poll().catch(e=>console.error(String(e.message).slice(0,200)));
 let timer,shadowTimer,heartbeatTimer;
 const loop=monitorEventLoopDelay({resolution:20});
 const heartbeat=()=>{const s=shadow.snapshot(),p95=loop.percentile(95)/1e6;console.log('[PROGRESS] '+COMPUTE_ENGINE+' | Binance '+s.universe+' | seed '+s.seedDone+'/'+s.seedTotal+' ('+s.seedRows+' bars) | windows '+s.cacheWindows+' | checkpoint rows '+(s.checkpointRows||0)+' | saved '+s.cacheSaved+' | pending '+s.cachePending+' | seed error '+s.seedErrors+' | WS closed '+s.wsClosed+' | REST '+s.restCalls+' / error '+s.restErrors+' | evaluated '+(s.cycle?.evaluated??'waiting')+' | loop p95 '+p95.toFixed(1)+'ms');loop.reset();};
 server.on('error',e=>{console.error('SERVER GAGAL START: '+(e.code||'')+' '+e.message);if(e.code==='EADDRINUSE')console.error('Port '+port+' sudah digunakan; tutup instance lama terlebih dahulu.');clearInterval(timer);clearInterval(shadowTimer);clearInterval(heartbeatTimer);loop.disable();shadow.stop();monitor.stop();process.exitCode=1;});
 server.listen(port,'127.0.0.1',()=>{const url='http://127.0.0.1:'+port;console.log('SERVER READY: '+url);console.log('Compute engine: '+COMPUTE_ENGINE);loop.enable();heartbeatTimer=setInterval(heartbeat,15000);openBrowser(url);console.log('Public data only. No production signals/DB. Shared exchange REST budget: avoid simultaneous heavy scans.');tick();timer=setInterval(tick,5000);if(shadow.enabled){console.log('Binance R08 formula shadow enabled; MEXC remains price preview, no production promotion.');shadowTimer=setInterval(()=>{try{shadow.tick();}catch(e){console.error('Shadow tick:',e.message);}},1000);}});
 const stop=()=>{clearInterval(timer);clearInterval(shadowTimer);clearInterval(heartbeatTimer);loop.disable();shadow.stop();monitor.stop();server.closeStreams();server.close();};
 process.on('SIGINT',stop);process.on('SIGTERM',stop);
}
