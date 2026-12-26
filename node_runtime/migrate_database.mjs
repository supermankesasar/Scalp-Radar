// One-time, non-destructive relocation of an existing native journal.
import {DatabaseSync,backup} from 'node:sqlite';
import {existsSync,mkdtempSync,rmSync,linkSync,writeFileSync} from 'node:fs';
import {dirname,join,resolve} from 'node:path';
import {resolveNodeLocation} from './database_location.mjs';
function inspect(file){
 const db=new DatabaseSync(file,{readOnly:true});
 try{
  const version=db.prepare('PRAGMA user_version').get().user_version;
  if(db.prepare('PRAGMA application_id').get().application_id!==0x53524e31||![1,2].includes(version))throw Error('Not a dedicated Node journal: '+file);
  const expected=version===1?['shadow_cycles','shadow_observations']:['shadow_cycles','shadow_observations','early_cycles','early_observations'];
  const tables=db.prepare("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'").all().map(x=>x.name);
  if(tables.length!==expected.length||expected.some(x=>!tables.includes(x)))throw Error('Unexpected journal schema');
  if(db.prepare('PRAGMA quick_check').all().some(x=>x.quick_check!=='ok'))throw Error('Journal integrity check failed');
  const counts=Object.fromEntries(expected.map(t=>[t,db.prepare('SELECT COUNT(*) AS n FROM '+t).get().n]));
  return {version,counts};
 }finally{db.close();}
}
async function main(){
 const loc=resolveNodeLocation({allowPrevious:true});
 if(resolve(loc.previous)===resolve(loc.db)||!existsSync(loc.previous)||loc.migrated){console.log('No relocation needed: '+loc.db);return;}
 if(existsSync(loc.db)||existsSync(loc.marker)||existsSync(loc.db+'-wal')||existsSync(loc.db+'-shm'))throw Error('Destination or sidecar already exists. Both journals preserved; manual inspection required. No automatic merge.');
 console.log('Source retained: '+loc.previous);
 console.log('Destination: '+loc.db);
 const before=inspect(loc.previous);
 const tmp=mkdtempSync(join(dirname(loc.db),'.node-migration-')),candidate=join(tmp,'journal.sqlite3');
 try{
  const src=new DatabaseSync(loc.previous,{readOnly:true});
  try{await backup(src,candidate);}finally{src.close();}
  const after=inspect(candidate);
  const current=resolveNodeLocation({allowPrevious:true});
  if(JSON.stringify(before)!==JSON.stringify(after)||JSON.stringify(loc.sourceFingerprint)!==JSON.stringify(current.sourceFingerprint))throw Error('Source changed or verification failed; stop every scanner and retry');
  // Exclusive publication on the same filesystem. Never overwrite a journal.
  linkSync(candidate,loc.db);
  writeFileSync(loc.marker,JSON.stringify({source:loc.previous,destination:loc.db,sourceFingerprint:current.sourceFingerprint,version:after.version,counts:after.counts,completedAt:Date.now()},null,2),{flag:'wx'});
  console.log('Migration verified. '+JSON.stringify(after.counts));
  console.log('Original database remains intact. Use only the new Node launcher.');
 }finally{rmSync(tmp,{recursive:true,force:true});}
}
main().catch(e=>{console.error('Migration stopped: '+e.message);process.exitCode=1;});
