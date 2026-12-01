// Read-only legacy archive seeding. No writes, no Python process and no exchange requests.
import {DatabaseSync} from 'node:sqlite';
import {parentPort,workerData} from 'node:worker_threads';
import {openStore,loadWindow} from './candle_store.mjs';
export const WINDOWS={'1m':[60000,99],'5m':[300000,309],'15m':[900000,229],'1h':[3600000,229],'4h':[14400000,229]};
const num=x=>(typeof x==='number'||typeof x==='string'&&x.trim()!=='')&&Number.isFinite(Number(x))?Number(x):null;
export function decodeArchive(record,tf,anchor,observedAt){
 const [step]=WINDOWS[tf];let a;try{a=JSON.parse(record.payload);}catch{return null;}
 if(!Array.isArray(a)||a.length<11)return null;
 const [time,open,high,low,close,volume,closeTime,quoteVolume,tradeCount,,takerBuyQuote]=a.map(num);
 if(!Number.isSafeInteger(time)||time%step!==0||closeTime!==time+step-1||closeTime!==record.source_ts||closeTime>anchor||!Number.isSafeInteger(record.received_at)||record.received_at<closeTime||record.received_at>observedAt||![open,high,low,close].every(x=>x!==null&&x>0)||low>Math.min(open,close)||high<Math.max(open,close)||high<low)return null;
 if(![volume,quoteVolume,tradeCount,takerBuyQuote].every(x=>x!==null&&x>=0)||takerBuyQuote>quoteVolume||!Number.isSafeInteger(tradeCount))return null;
 return {time,closeTime,open,high,low,close,volume,quoteVolume,tradeCount,takerBuyQuote,archiveReceivedAt:record.received_at,receivedAt:observedAt,source:'LEGACY_ARCHIVE'};
}
export class ArchiveReader{
 constructor(path){
  this.db=new DatabaseSync(path,{readOnly:true});
  try{
   this.db.exec('PRAGMA query_only=ON; PRAGMA busy_timeout=1500');
   const cols=this.db.prepare("PRAGMA table_info(market_observations)").all(),pk=cols.filter(x=>x.pk).sort((a,b)=>a.pk-b.pk).map(x=>x.name);
   if(pk.join(',')!=='kind,symbol,source_ts'||!['received_at','payload'].every(n=>cols.some(x=>x.name===n)))throw Error('Unsupported legacy market_observations schema or missing indexed key');
   this.query=this.db.prepare('SELECT source_ts,received_at,payload FROM market_observations WHERE kind=? AND symbol=? AND source_ts BETWEEN ? AND ? AND received_at<=? ORDER BY source_ts');
  }catch(e){this.db.close();throw e;}
 }
 read(symbol,tf,now=Date.now()){
  if(!WINDOWS[tf]||!(/^[A-Z0-9_]{2,60}$/).test(symbol))return [];
  const [step,count]=WINDOWS[tf],anchor=Math.floor(now/step)*step-1;
  const rows=this.query.all('kline_'+tf,symbol,anchor-(count-1)*step,anchor,now);
  const loadedAt=Math.max(now,Date.now());
  return rows.map(r=>decodeArchive(r,tf,anchor,loadedAt)).filter(Boolean);
 }
 close(){this.db.close();}
}
if(parentPort){
 let reader,checkpoint=null,checkpointError=null;try{reader=new ArchiveReader(workerData.path);}catch(e){parentPort.postMessage({error:String(e.message).slice(0,200)});parentPort.close();}
 if(reader&&workerData.cachePath){try{checkpoint=openStore(workerData.cachePath,{readOnly:true});}catch(e){checkpointError=String(e.message).slice(0,160);}}
 if(reader)parentPort.on('message',({id,symbols,now})=>{
  try{
   if(!Array.isArray(symbols)||symbols.length>12)throw Error('Seed batch limit');
   const entries=[];let checkpointRows=0,archiveRows=0;
   for(const symbol of symbols)for(const tf of Object.keys(WINDOWS)){
    const key='BINANCE:'+symbol,restored=loadWindow(checkpoint,key,tf,now),archive=reader.read(symbol,tf,now),by=new Map(archive.map(x=>[x.time,x]));
    for(const row of restored)by.set(row.time,row);
    checkpointRows+=restored.length;archiveRows+=archive.length;
    const rows=[...by.values()].sort((a,b)=>a.time-b.time);
    if(rows.length)entries.push({key,tf,rows});
   }
   parentPort.postMessage({id,entries,checkpointRows,archiveRows,checkpointError});
  }catch(e){parentPort.postMessage({id,error:String(e.message).slice(0,200)});}
 });
}
