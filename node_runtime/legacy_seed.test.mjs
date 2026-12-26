import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {ArchiveReader,decodeArchive} from './legacy_seed.mjs';
import {openStore,saveWindows,loadWindow} from './candle_store.mjs';
import {missingRange,closedWindow,TF} from './native_shadow.mjs';
const root=mkdtempSync(join(tmpdir(),'scalp-seed-')),legacy=join(root,'signals.sqlite3'),cache=join(root,'node-candles.sqlite3');
const now=Math.floor(Date.now()/60000)*60000+20000,end=Math.floor(now/60000)*60000-1;
const raw=t=>[t-59999,'100','102','99','101','10',t,'1000',12,'5','600',0];
try{
 const db=new DatabaseSync(legacy);try{
 db.exec('CREATE TABLE market_observations(kind TEXT,symbol TEXT,source_ts INTEGER,received_at INTEGER,payload TEXT,PRIMARY KEY(kind,symbol,source_ts))');
 const put=db.prepare('INSERT INTO market_observations VALUES(?,?,?,?,?)');
 for(let i=0;i<99;i++){const t=end-i*60000;put.run('kline_1m','BTCUSDT',t,t+1,JSON.stringify(raw(t)));}
 put.run('kline_1m','FUTUREUSDT',end,now+100000,JSON.stringify(raw(end)));
 }finally{db.close();}
 const reader=new ArchiveReader(legacy);let rows;
 try{rows=reader.read('BTCUSDT','1m',now);assert.equal(rows.length,99);assert.equal(rows[0].source,'LEGACY_ARCHIVE');assert.equal(rows.at(-1).archiveReceivedAt,end+1);assert.equal(reader.read('FUTUREUSDT','1m',now).length,0);}finally{reader.close();}
 assert.equal(missingRange(rows,'1m',now),null);
 assert.deepEqual(missingRange(rows.slice(0,-2),'1m',now),{startTime:end-119999,endTime:end,limit:2});
 const gap=rows.filter((_,i)=>i!==35&&i!==40);assert.equal(missingRange(gap,'1m',now).limit,1);
 const record={source_ts:end,received_at:end+1,payload:JSON.stringify(raw(end))};assert.equal(decodeArchive({...record,received_at:end-1},'1m',end,now),null);
 const bad=raw(end);bad[10]=null;assert.equal(decodeArchive({...record,payload:JSON.stringify(bad)},'1m',end,now),null);
 const savedAt=Math.max(Date.now(),now)+1;let store=openStore(cache);try{assert.equal(saveWindows(store,[{key:'BINANCE:BTCUSDT',tf:'1m',rows}],savedAt),1);}finally{store.close();}
 store=openStore(cache,{readOnly:true});try{const loaded=loadWindow(store,'BINANCE:BTCUSDT','1m',savedAt+1);assert.equal(loaded.length,99);assert.equal(loaded[0].source,'NODE_CHECKPOINT');assert.equal(loadWindow(store,'BINANCE:BTCUSDT','1m',savedAt-1).length,0);assert.equal(loadWindow(store,'MEXC:BTC_USDT','1m',savedAt+1).length,0);}finally{store.close();}
 assert.throws(()=>openStore(legacy),/dedicated/);
 console.log('PASS archive seeding, missing range planning, future/invalid rows, native checkpoint reopen');
}finally{rmSync(root,{recursive:true,force:true});}
