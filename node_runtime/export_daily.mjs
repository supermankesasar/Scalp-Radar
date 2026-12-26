// Read-only native export: all observations in a fixed 24h snapshot, JSONL, not legacy export parity.
import {DatabaseSync} from 'node:sqlite';
import {createWriteStream,existsSync,statSync,linkSync,rmSync,openSync,mkdirSync} from 'node:fs';
import {Readable} from 'node:stream';
import {pipeline} from 'node:stream/promises';
import {basename,resolve,join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {resolveNodeLocation} from './database_location.mjs';
export async function exportDaily(path,dest,end=Date.now()){
 if(!path||basename(path).toLowerCase()!=='node-shadow.sqlite3'||!existsSync(path)||!statSync(path).isFile())throw Error('Existing dedicated Node database required');
 if(!Number.isSafeInteger(end)||end<=86400000)throw Error('Invalid end time');
 const out=resolve(dest),tmp=out+'.partial';if(existsSync(out))throw Error('Export destination exists');
 const db=new DatabaseSync(resolve(path),{readOnly:true});let stream,owned=false;
 try{
  db.exec('PRAGMA query_only=ON; PRAGMA busy_timeout=3000; BEGIN');
  if(db.prepare('PRAGMA application_id').get().application_id!==0x53524e31||db.prepare('PRAGMA user_version').get().user_version!==2)throw Error('Expected native journal v2');
  const tables=['shadow_cycles','shadow_observations','early_cycles','early_observations'],start=end-86400000;
  const fd=openSync(tmp,'wx');owned=true;stream=createWriteStream(tmp,{fd,autoClose:true});
  const counts={};
  function* rows(){
   yield JSON.stringify({type:'manifest',schema:'node-native-daily-v1',startExclusive:start,endInclusive:end,production:false})+'\n';
   for(const table of tables){
    counts[table]=0;
    const sql='SELECT payload FROM '+table+' WHERE cutoff>? AND cutoff<=? ORDER BY cutoff'+(table.endsWith('observations')?', instrument':'');
    for(const r of db.prepare(sql).iterate(start,end)){yield JSON.stringify({type:table,data:JSON.parse(r.payload)})+'\n';counts[table]++;}
   }
   yield JSON.stringify({type:'complete',counts})+'\n';
  }
  await pipeline(Readable.from(rows()),stream);stream=null;
  linkSync(tmp,out);rmSync(tmp);owned=false;return counts;
 }finally{if(stream){stream.destroy();}db.close();if(owned)try{rmSync(tmp,{force:true});}catch{}}
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
 try{
  let [, ,db,out]=process.argv;
  if(!db&&!out){const loc=resolveNodeLocation();db=loc.db;mkdirSync(loc.exports,{recursive:true});out=join(loc.exports,'node-daily-'+new Date().toISOString().replace(/[:.]/g,'-')+'.jsonl');}
  if(!db||!out)throw Error('Usage: node export_daily.mjs [NODE_DB OUTPUT.jsonl]');
  console.log('Database: '+db);console.log('Export: '+out);console.log(await exportDaily(db,out));
 }catch(e){console.error(e.message);process.exitCode=1;}
}
