// Independent public-market transport challenger. Node >=22. No credentials, orders or DB.
import { pathToFileURL } from 'node:url';
import { once } from 'node:events';
const BASE='wss://fstream.binance.com';
const TF=['1m','5m','15m','1h','4h'];
const chunks=(a,n)=>Array.from({length:Math.ceil(a.length/n)},(_,i)=>a.slice(i*n,(i+1)*n));
export function groups(symbols){
 const s=[...new Set(symbols.map(x=>x.toLowerCase()))].sort();
 const make=(route,kind,sets,streams)=>sets.map(g=>({route,kind,symbols:g,streams:streams(g)}));
 return [...make('market','candles_1m',chunks(s,60),g=>g.map(x=>x+'@kline_1m')),
 ...make('market','candles',chunks(s,45),g=>g.flatMap(x=>TF.slice(1).map(t=>x+'@kline_'+t))),
 ...make('market','trades',chunks(s,50),g=>g.map(x=>x+'@aggTrade')),
 ...make('public','depth',chunks(s,60),g=>g.map(x=>x+'@depth5@500ms')),
 ...make('market','liquidations',[s],()=>['!forceOrder@arr']),
 ...make('market','tickers',[s],()=>['!ticker@arr'])];
}
export function envelope(type,seq,received,group,fields={}){
 return {version:1,type,seq,received,kind:group.kind,symbols:group.symbols,...fields};
}
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function synthetic(n){
 const g={kind:'trades',symbols:['btcusdt']}, start=1795996800000;
 for(let i=0;i<n;i++){
   const event={e:'aggTrade',s:'BTCUSDT',a:i+1,p:'100',q:'2',m:i%2===0,T:start+i};
   const line=JSON.stringify(envelope('event',i+1,start+i+1,g,{event}))+'\n';
   if(!process.stdout.write(line))await once(process.stdout,'drain');
 }
}
async function live(symbols,seconds){
 let seq=0,failed=false,stopping=false,blocked=false;
 const sockets=new Set(), timers=new Set();
 // No silent overflow: terminate on bounded pipe backlog and require caller to invalidate session.
 function fail(reason){if(failed)return;failed=true;console.error(reason);stop();process.exitCode=1;}
 function emit(type,g,fields={},received=Date.now()){
   if(failed)return;
   if(process.stdout.writableLength>4*1024*1024){fail('IPC backlog exceeded 4 MiB');return;}
   const ok=process.stdout.write(JSON.stringify(envelope(type,++seq,received,g,fields))+'\n');
   if(!ok)blocked=true;
 }
 process.stdout.on('drain',()=>{blocked=false;});
 process.stdout.on('error',()=>fail('IPC output error'));
 function stop(){stopping=true;for(const t of timers)clearTimeout(t);for(const ws of sockets)ws.close();}
 function schedule(fn,ms){if(stopping)return;const t=setTimeout(()=>{timers.delete(t);if(!stopping)fn();},ms);timers.add(t);}
 function connect(g,attempt=0){
   if(stopping)return;
   const ws=new WebSocket(BASE+'/'+g.route+'/stream');
   sockets.add(ws);let ack=false,last=Date.now(),closed=false,watch;
   const end=()=>{if(closed)return;closed=true;sockets.delete(ws);clearInterval(watch);
     emit('connection',g,{online:false});
     if(!stopping)schedule(()=>connect(g,ack?0:attempt+1),Math.min(120000,2000*2**Math.min(attempt,6)));};
   watch=setInterval(()=>{if(Date.now()-last>(ack?90000:20000))ws.close();},1000);
   ws.addEventListener('open',()=>{last=Date.now();ws.send(JSON.stringify({method:'SUBSCRIBE',params:g.streams,id:1}));});
   ws.addEventListener('message',msg=>{
     const received=Date.now();last=received;
     if(typeof msg.data!=='string'){fail('unexpected binary frame');return;}
     if(Buffer.byteLength(msg.data)>4*1024*1024){fail('oversize frame');return;}
     let event;try{event=JSON.parse(msg.data);}catch{fail('invalid JSON frame');return;}
     if(event.id===1){if(event.result===null&&!ack){ack=true;emit('connection',g,{online:true},received);}else if(event.result!==null){console.error('subscription rejected');ws.close();}return;}
     if(!ack){return;} // pre-ACK events cannot establish coverage
     emit('event',g,{event},received);
   });
   ws.addEventListener('error',()=>{console.error('socket error '+g.kind);ws.close();});
   ws.addEventListener('close',end);
 }
 groups(symbols).forEach((g,i)=>schedule(()=>connect(g),i*400));
 process.on('SIGINT',stop);process.on('SIGTERM',stop);
 await sleep(seconds*1000);stop();
 // Allow close callbacks to report loss of coverage, then exit even if socket stalls.
 await sleep(1000);
 console.error(JSON.stringify({frames:seq,failed,blocked}));
 process.exit(failed?1:0);
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
 const [mode,arg,duration]=process.argv.slice(2);
 if(mode==='synthetic'){const n=Number(arg||10000);if(!Number.isInteger(n)||n<1||n>1000000)throw Error('invalid count');await synthetic(n);}
 else if(mode==='live'){
   const syms=[...new Set((arg||'').toUpperCase().split(',').filter(Boolean))];
   const sec=Number(duration||120);
   if(!syms.length||syms.length>600||syms.some(s=>!/^[A-Z0-9_]{3,30}$/.test(s))||!Number.isFinite(sec)||sec<1||sec>3600)throw Error('invalid symbols/duration');
   await live(syms,sec);
 }else throw Error('Usage: node collector.mjs synthetic COUNT | live BTCUSDT,ETHUSDT SECONDS');
}
