// Bounded native candle checkpoints; one JSON window per instrument/timeframe, no raw tape.
import {DatabaseSync} from 'node:sqlite';
import {parentPort,workerData} from 'node:worker_threads';
import {existsSync,openSync,closeSync,statSync,realpathSync} from 'node:fs';
import {basename,dirname,resolve} from 'node:path';
const APP_ID=0x53524331,VERSION=1;
export const LIMITS={'1m':[60000,99],'5m':[300000,309],'15m':[900000,229],'1h':[3600000,229],'4h':[14400000,229]};
const valid=(key,tf)=>/^BINANCE:[A-Z0-9_]{2,60}$/.test(key)&&Object.hasOwn(LIMITS,tf);
function identity(db){
 if(db.prepare('PRAGMA application_id').get().application_id!==APP_ID||db.prepare('PRAGMA user_version').get().user_version!==VERSION)throw Error('Not native candle checkpoint database');
 const names=db.prepare("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'").all();
 if(names.length!==1||names[0].name!=='candle_windows')throw Error('Unexpected checkpoint schema');
}
export function openStore(file,{readOnly=false}={}){
 const path=resolve(file);
 if(basename(path).toLowerCase()!=='node-candles.sqlite3')throw Error('Expected dedicated node-candles.sqlite3');
 let created=false;
 if(!existsSync(path)){
  if(readOnly)return null;
  const fd=openSync(path,'wx');closeSync(fd);created=true;
 }else if(!statSync(path).isFile()||realpathSync(path)!==resolve(realpathSync(dirname(path)),basename(path)))throw Error('Refusing linked checkpoint');
 if(!created){const check=new DatabaseSync(path,{readOnly:true});try{identity(check);}finally{check.close();}}
 const db=new DatabaseSync(path,{readOnly});
 try{
  db.exec('PRAGMA busy_timeout=1500');
  if(readOnly)db.exec('PRAGMA query_only=ON');
  else {
   db.exec('PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL');
   if(created)db.exec(`BEGIN; PRAGMA application_id=${APP_ID}; PRAGMA user_version=${VERSION}; CREATE TABLE candle_windows(instrument TEXT NOT NULL,tf TEXT NOT NULL,saved_at INTEGER NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(instrument,tf)); COMMIT;`);
  }
  return db;
 }catch(e){db.close();throw e;}
}
export function loadWindow(db,key,tf,now){
 if(!db||!valid(key,tf))return [];
 const row=db.prepare('SELECT saved_at,payload FROM candle_windows WHERE instrument=? AND tf=?').get(key,tf);
 if(!row||row.saved_at>now)return [];
 const [step,count]=LIMITS[tf],end=Math.floor(now/step)*step-1;
 let rows;try{rows=JSON.parse(row.payload);}catch{return [];}
 if(!Array.isArray(rows)||rows.length>count)return [];
 return rows.filter(r=>Number.isSafeInteger(r.time)&&r.time%step===0&&r.closeTime===r.time+step-1&&r.closeTime<=end&&r.closeTime>=end-(count-1)*step&&Number.isFinite(r.receivedAt)&&r.receivedAt<=now&&r.receivedAt>=r.closeTime&&[r.open,r.high,r.low,r.close].every(x=>Number.isFinite(x)&&x>0)&&r.low<=Math.min(r.open,r.close)&&r.high>=Math.max(r.open,r.close)&&[r.volume,r.quoteVolume,r.tradeCount,r.takerBuyQuote].every(x=>Number.isFinite(x)&&x>=0)&&r.takerBuyQuote<=r.quoteVolume).map(r=>({...r,checkpointReceivedAt:r.checkpointReceivedAt??r.receivedAt,source:'NODE_CHECKPOINT'}));
}
export function saveWindows(db,entries,now=Date.now()){
 if(!Array.isArray(entries)||entries.length>32)throw Error('Checkpoint batch too large');
 const put=db.prepare('INSERT INTO candle_windows VALUES(?,?,?,?) ON CONFLICT(instrument,tf) DO UPDATE SET saved_at=excluded.saved_at,payload=excluded.payload');
 db.exec('BEGIN IMMEDIATE');
 try{for(const {key,tf,rows} of entries){if(!valid(key,tf)||!Array.isArray(rows)||rows.length>LIMITS[tf][1])throw Error('Invalid candle checkpoint');put.run(key,tf,now,JSON.stringify(rows));}db.exec('COMMIT');return entries.length;}catch(e){db.exec('ROLLBACK');throw e;}
}
if(parentPort&&workerData?.role==='writer'){
 let db;try{db=openStore(workerData.path);}catch(e){parentPort.postMessage({error:String(e.message)});parentPort.close();}
 if(db)parentPort.on('message',({id,entries})=>{try{parentPort.postMessage({id,count:saveWindows(db,entries)});}catch(e){parentPort.postMessage({id,error:String(e.message).slice(0,160)});}});
}
