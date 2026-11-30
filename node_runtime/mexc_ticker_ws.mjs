// MEXC public ticker subset, wire fields from official ContractWrapper/TickerDetail.
const decoder=new TextDecoder('utf-8',{fatal:true});
function fields(bytes){
 const result=new Map();let i=0;
 function varint(){let v=0n;for(let j=0;j<10;j++){if(i>=bytes.length)throw Error('truncated varint');const b=bytes[i++];v|=BigInt(b&127)<<BigInt(j*7);if(!(b&128))return v;}throw Error('oversize varint');}
 while(i<bytes.length){
  const tag=varint(),id=Number(tag>>3n),wire=Number(tag&7n);if(!id)throw Error('invalid field');
  let value;
  if(wire===0)value=varint();
  else if(wire===2){const len=Number(varint());if(!Number.isSafeInteger(len)||len<0||i+len>bytes.length)throw Error('invalid length');value=bytes.subarray(i,i+len);i+=len;}
  else if(wire===1||wire===5){i+=wire===1?8:4;if(i>bytes.length)throw Error('truncated fixed field');continue;}
  else throw Error('unsupported wire type');
  result.set(id,value);
 }
 return result;
}
const str=(m,id)=>m.get(id) instanceof Uint8Array?decoder.decode(m.get(id)):null;
const num=(m,id)=>{const v=str(m,id);return v!==null&&v!==''&&Number.isFinite(Number(v))?Number(v):null;};
export function decodeTicker(frame,receivedAt){
 if(!(frame instanceof Uint8Array)||frame.length<1||frame.length>4*1024*1024)throw Error('invalid frame');
 const root=fields(frame),inner=root.get(2017);if(!(inner instanceof Uint8Array)||str(root,2)!=='push.ticker')return null;
 const m=fields(inner),symbol=str(root,1)||str(m,1),sourceTs=Number(m.get(12)||root.get(3)),price=num(m,2);
 if(!symbol||!/^[A-Z0-9_]{2,60}$/.test(symbol)||!(price>0)||!Number.isSafeInteger(sourceTs)||sourceTs<1e12||sourceTs>receivedAt+2000)return null;
 const change=num(m,3);
 return {symbol,price,sourceTs,receivedAt,turnover24h:num(m,7),change24h:change===null?null:100*change,bid:num(m,13),ask:num(m,14),fundingRate:num(m,17)};
}
export class MexcTickerSocket{
 constructor(onTicker){this.onTicker=onTicker;this.ws=null;this.timer=null;this.retry=null;this.stopped=true;this.status={connected:false,frames:0,decoded:0,errors:0};}
 start(symbols){
  this.stop();this.stopped=false;this.symbols=[...new Set(symbols)].slice(0,20);if(this.symbols.length)this.connect();
 }
 connect(){
  if(this.stopped)return;
  const ws=new WebSocket('wss://contract.mexc.com/edge?Trans-Protocol=Protobuf');this.ws=ws;ws.binaryType='arraybuffer';
  let last=Date.now(),subscriptions=[];
  ws.addEventListener('open',()=>{if(this.ws!==ws)return;this.status.connected=true;last=Date.now();
   for(const [i,symbol] of this.symbols.entries())subscriptions.push(setTimeout(()=>{if(ws.readyState===WebSocket.OPEN)ws.send(JSON.stringify({method:'sub.ticker',param:{symbol}}));},i*250));
  });
  ws.addEventListener('message',e=>{if(this.ws!==ws)return;last=Date.now();this.status.frames++;
   if(typeof e.data==='string')return; // control responses are not proof of symbol readiness
   try{const t=decodeTicker(new Uint8Array(e.data),last);if(t&&this.symbols.includes(t.symbol)){this.status.decoded++;this.onTicker(t);}}catch{this.status.errors++;}
  });
  const end=()=>{for(const t of subscriptions)clearTimeout(t);if(this.ws!==ws)return;clearInterval(this.timer);this.status.connected=false;this.ws=null;if(!this.stopped)this.retry=setTimeout(()=>this.connect(),5000);};
  ws.addEventListener('close',end);ws.addEventListener('error',()=>{this.status.errors++;ws.close();});
  this.timer=setInterval(()=>{if(Date.now()-last>30000)ws.close();else if(ws.readyState===WebSocket.OPEN)ws.send(JSON.stringify({method:'ping'}));},10000);
 }
 stop(){this.stopped=true;clearInterval(this.timer);clearTimeout(this.retry);const ws=this.ws;this.ws=null;this.status.connected=false;if(ws)ws.close();}
}
