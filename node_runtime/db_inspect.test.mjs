import {DatabaseSync} from 'node:sqlite';
import {mkdtempSync,rmSync,readFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
const dir=mkdtempSync(join(tmpdir(),'scalp-node-db-')),p=join(dir,'fixture.sqlite3');
try{
 const db=new DatabaseSync(p);
 db.exec('CREATE TABLE events(id INTEGER PRIMARY KEY, payload TEXT); INSERT INTO events VALUES(1,\'hello\'); PRAGMA user_version=7;');db.close();
 const before=readFileSync(p);
 const r=spawnSync(process.execPath,[fileURLToPath(new URL('./db_inspect.mjs',import.meta.url)),p,'--counts'],{encoding:'utf8'});
 assert.equal(r.status,0,r.stderr);
 const d=JSON.parse(r.stdout);assert.equal(d.readOnly,true);assert.equal(d.userVersion,7);assert.equal(d.tables[0].name,'events');assert.equal(d.tables[0].count,'1');assert.deepEqual(readFileSync(p),before);
 const missing=spawnSync(process.execPath,[fileURLToPath(new URL('./db_inspect.mjs',import.meta.url)),join(dir,'missing.db')],{encoding:'utf8'});
 assert.notEqual(missing.status,0);
 console.log('PASS: read-only SQLite fixture schema/count/unchanged bytes; missing file rejected.');
}finally{rmSync(dir,{recursive:true,force:true});}
