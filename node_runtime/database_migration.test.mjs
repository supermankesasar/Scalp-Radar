import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {mkdtempSync,mkdirSync,existsSync,rmSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {fileURLToPath} from 'node:url';
import {spawnSync} from 'node:child_process';
import {resolveNodeLocation} from './database_location.mjs';
const root=mkdtempSync(join(tmpdir(),'scalp-node-relocation-'));
try{
 const local=join(root,'local'),src=join(local,'ScalpRadarNode','data','node-shadow.sqlite3'),legacy=join(root,'D','data','signals.sqlite3'),dest=join(root,'D','data','node-shadow.sqlite3');
 mkdirSync(join(local,'ScalpRadarNode','data'),{recursive:true});mkdirSync(join(root,'D','data'),{recursive:true});
 let db=new DatabaseSync(legacy);db.exec('CREATE TABLE sentinel(x); INSERT INTO sentinel VALUES(123)');db.close();
 db=new DatabaseSync(src);db.exec('PRAGMA application_id=0x53524e31; PRAGMA user_version=1; CREATE TABLE shadow_cycles(x); CREATE TABLE shadow_observations(x); INSERT INTO shadow_cycles VALUES(11); INSERT INTO shadow_observations VALUES(22)');db.close();
 const env={...process.env,LOCALAPPDATA:local,SCANNER_DB:legacy,SCANNER_NODE_SHADOW_DB:''},script=fileURLToPath(new URL('./migrate_database.mjs',import.meta.url));
 const run=()=>spawnSync(process.execPath,[script],{env,encoding:'utf8'});
 assert.throws(()=>resolveNodeLocation({env}),/Previous Node journal/);
 // An existing destination must never be overwritten.
 db=new DatabaseSync(dest);db.exec('CREATE TABLE sentinel(x); INSERT INTO sentinel VALUES(456)');db.close();
 assert.notEqual(run().status,0);db=new DatabaseSync(dest,{readOnly:true});assert.equal(db.prepare('SELECT x FROM sentinel').get().x,456);db.close();rmSync(dest);
 const first=run();assert.equal(first.status,0,first.stderr);
 assert.equal(resolveNodeLocation({env}).db,dest);assert.ok(existsSync(src));assert.ok(existsSync(dest+'.migration.json'));
 db=new DatabaseSync(dest,{readOnly:true});assert.equal(db.prepare('SELECT x FROM shadow_cycles').get().x,11);assert.equal(db.prepare('SELECT x FROM shadow_observations').get().x,22);db.close();
 db=new DatabaseSync(legacy,{readOnly:true});assert.equal(db.prepare('SELECT x FROM sentinel').get().x,123);db.close();
 assert.match(run().stdout,/No relocation needed/);
 db=new DatabaseSync(src);db.exec('INSERT INTO shadow_cycles VALUES(33)');db.close();assert.throws(()=>resolveNodeLocation({env}),/Previous Node journal/);assert.notEqual(run().status,0);
 console.log('PASS native journal relocation, exclusive destination, original preserved and stale marker rejection');
}finally{rmSync(root,{recursive:true,force:true});}
