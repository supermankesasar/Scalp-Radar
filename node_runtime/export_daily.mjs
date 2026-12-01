// Read-only native export: all observations in a fixed 24h snapshot, JSONL, not legacy export parity.
import {DatabaseSync} from 'node:sqlite';
import {createWriteStream,existsSync,statSync,renameSync,rmSync} from 'node:fs';
import {once} from 'node:events';
import {basename,resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
export async function exportDaily(path,dest,end=Date.now()){
 if(!path||basename(path).toLowerCase()!=='node-shadow.sqlite3'||!existsSync(path)||!statSync(path).isFile())throw Error('Existing dedicated Node database required');
 if(!Number.isSafeInteger(end)||end<=86400000)throw Error('Invalid end time');
 const out=resolve(dest),tmp=out+'.partial';if(existsSync(out))throw Error('Export destination exists');
 const db=new DatabaseSync(resolve(path),{readOnly:true});let stream,owned=false;
 try{
  db.exec('PRAGMA query_only=ON; PRAGMA busy_timeout=3000; BEGIN');
  if(db.prepare('PRAGMA application_id').get().application_id!==0x53524e31||db.prepare('PRAGMA user_version').get().user_version!==2)throw Error('Expected native journal v2');
  const tables=['shadow_cycles','shadow_observations','early_cycles','early_observations'],start=end-86400000;
  stream=createWriteStream(tmp,{flags:'wx'});await once(stream,'open');owned=true;
  const emit=async obj=>{if(!stream.write(JSON.stringify(obj)+'\n'))await once(stream,'drain');};
  await emit({type:'manifest',schema:'node-native-daily-v1',startExclusive:start,endInclusive:end,production:false});
  const counts={};
  for(const table of tables){
   counts[table]=0;
   const sql='SELECT payload FROM '+table+' WHERE cutoff>? AND cutoff<=? ORDER BY cutoff'+(table.endsWith('observations')?', instrument':'');
   for(const r of db.prepare(sql).iterate(start,end)){await emit({type:table,data:JSON.parse(r.payload)});counts[table]++;}
  }
  await emit({type:'complete',counts});stream.end();await once(stream,'finish');await once(stream,'close');stream=null;
  if(existsSync(out))throw Error('Export destination appeared');renameSync(tmp,out);owned=false;return counts;
 }finally{if(stream){stream.destroy();}db.close();if(owned)try{rmSync(tmp,{force:true});}catch{}}
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){const [, ,db,out]=process.argv;if(!db||!out){console.error('Usage: node export_daily.mjs NODE_DB OUTPUT.jsonl');process.exitCode=2;}else try{console.log(await exportDaily(db,out));}catch(e){console.error(e.message);process.exitCode=1;}}
