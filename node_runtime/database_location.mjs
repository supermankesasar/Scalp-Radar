// Shared Node runtime/export location; honor the existing Python location contract.
import {existsSync,statSync,realpathSync} from 'node:fs';
import {readFileSync} from 'node:fs';
import {homedir} from 'node:os';
import {join,dirname,resolve,isAbsolute,basename} from 'node:path';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('../',import.meta.url));
const isFile=p=>existsSync(p)&&statSync(p).isFile();
export function resolveNodeLocation({env=process.env,checkout=root,home=homedir(),allowPrevious=false}={}){
 const local=env.LOCALAPPDATA||join(home,'.local','share'),app=join(local,'ScalpRadar'),cfg=join(app,'database-location.json');
 let legacy;
 if(env.SCANNER_DB)legacy=resolve(env.SCANNER_DB);
 else if(existsSync(cfg)){
  let value;try{value=JSON.parse(readFileSync(cfg,'utf8')).database;if(typeof value!=='string'||!isAbsolute(value))throw Error('absolute database path required');}
  catch(e){throw Error('Invalid saved database location; refusing fallback: '+cfg+' ('+e.message+')');}legacy=resolve(value);
 }else{
  const canonical=join(app,'data','signals.sqlite3'),old=join(checkout,'data','signals.sqlite3');
  legacy=isFile(canonical)?canonical:isFile(old)?old:canonical;
 }
 if(!isFile(legacy))throw Error('Existing Scalp Radar database missing; reconnect drive or check SCANNER_DB/database-location.json: '+legacy);
 const db=env.SCANNER_NODE_SHADOW_DB?resolve(env.SCANNER_NODE_SHADOW_DB):join(dirname(legacy),'node-shadow.sqlite3');
 if(basename(db).toLowerCase()!=='node-shadow.sqlite3')throw Error('Use dedicated node-shadow.sqlite3; legacy schema cannot be written by Node yet');
 if(resolve(db)===resolve(legacy)||(isFile(db)&&realpathSync(db)===realpathSync(legacy)))throw Error('Node journal must not be the legacy database');
 const previous=join(local,'ScalpRadarNode','data','node-shadow.sqlite3');
 const marker=db+'.migration.json';
 const fingerprint=p=>[p,p+'-wal'].map(f=>isFile(f)?[statSync(f).size,statSync(f).mtimeMs]:null);
 let migrated=false;
 if(isFile(db)&&isFile(marker)){try{const m=JSON.parse(readFileSync(marker,'utf8'));migrated=m.source===previous&&m.destination===db&&JSON.stringify(m.sourceFingerprint)===JSON.stringify(fingerprint(previous));}catch{}}
 if(!allowPrevious&&!migrated&&resolve(previous)!==resolve(db)&&isFile(previous))throw Error('Previous Node journal exists at '+previous+'; stop Node, preserve that DB and WAL, then run MIGRATE-NODE-DATABASE.bat to migrate to '+db+' or set SCANNER_NODE_SHADOW_DB to the previous path. No automatic merge.');
 return {legacy,db,exports:join(dirname(dirname(db)),'exports'),...(allowPrevious?{previous,marker,migrated,sourceFingerprint:fingerprint(previous)}:{})};
}
