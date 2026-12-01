// Dedicated optional native research ledger; never opens a legacy database for writing.
import {DatabaseSync} from 'node:sqlite';
import {existsSync,statSync,realpathSync,openSync,closeSync} from 'node:fs';
import {basename,dirname,resolve} from 'node:path';
const APP_ID=0x53524e31; // SRN1
const VERSION=2;
export class ShadowJournal{
 constructor(file){
  const path=resolve(file||'');
  if(basename(path).toLowerCase()!=='node-shadow.sqlite3'||!existsSync(dirname(path)))throw Error('Use existing parent directory and dedicated node-shadow.sqlite3');
  let created=false,upgrade=false;
  if(!existsSync(path)){
   const fd=openSync(path,'wx');closeSync(fd);created=true;
  }else{
   if(!statSync(path).isFile()||realpathSync(path)!==resolve(realpathSync(dirname(path)),basename(path)))throw Error('Refusing linked or invalid shadow DB');
   const check=new DatabaseSync(path,{readOnly:true});
   try{
    const v=check.prepare('PRAGMA user_version').get().user_version;
    if(check.prepare('PRAGMA application_id').get().application_id!==APP_ID||![1,VERSION].includes(v))throw Error('Not a compatible dedicated Node shadow DB; no writes performed');
    const names=new Set(check.prepare("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'").all().map(x=>x.name));
    const expected=v===1?['shadow_cycles','shadow_observations']:['shadow_cycles','shadow_observations','early_cycles','early_observations'];
    if(names.size!==expected.length||expected.some(n=>!names.has(n)))throw Error('Unexpected database schema; no writes performed');
    upgrade=v===1;
   }finally{check.close();}
  }
  this.db=new DatabaseSync(path);
  try{
   this.db.exec('PRAGMA busy_timeout=2000; PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;');
   if(created)this.db.exec(`BEGIN;
     PRAGMA application_id=${APP_ID}; PRAGMA user_version=1;
     CREATE TABLE shadow_cycles(cutoff INTEGER PRIMARY KEY, completed_at INTEGER NOT NULL, payload TEXT NOT NULL);
     CREATE TABLE shadow_observations(cutoff INTEGER NOT NULL, instrument TEXT NOT NULL, decision_at INTEGER NOT NULL, reason TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(cutoff,instrument), FOREIGN KEY(cutoff) REFERENCES shadow_cycles(cutoff));
     COMMIT;`);
   if(created||upgrade)this.db.exec(`BEGIN;
     CREATE TABLE early_cycles(cutoff INTEGER PRIMARY KEY, completed_at INTEGER NOT NULL, payload TEXT NOT NULL);
     CREATE TABLE early_observations(cutoff INTEGER NOT NULL, instrument TEXT NOT NULL, decision_at INTEGER NOT NULL, reason TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(cutoff,instrument), FOREIGN KEY(cutoff) REFERENCES early_cycles(cutoff));
     PRAGMA user_version=${VERSION}; COMMIT;`);
   this.addEarlyCycle=this.db.prepare('INSERT OR IGNORE INTO early_cycles VALUES(?,?,?)');
   this.addEarlyRow=this.db.prepare('INSERT INTO early_observations VALUES(?,?,?,?,?)');
   this.addCycle=this.db.prepare('INSERT OR IGNORE INTO shadow_cycles VALUES(?,?,?)');
   this.addRow=this.db.prepare('INSERT INTO shadow_observations VALUES(?,?,?,?,?)');
  }catch(e){this.db.close();throw e;}
 }
 append(cycle,observations){return this.write(cycle,observations,this.addCycle,this.addRow);}
 appendEarly(cycle,observations){return this.write(cycle,observations,this.addEarlyCycle,this.addEarlyRow);}
 write(cycle,observations,cycleStmt,rowStmt){
  if(!Array.isArray(observations)||observations.length!==cycle.universe||observations.some(x=>x.cutoff!==cycle.cutoff))throw Error('Invalid shadow cycle observation count/cutoff');
  this.db.exec('BEGIN IMMEDIATE');
  try{
   const inserted=cycleStmt.run(cycle.cutoff,cycle.completedAt,JSON.stringify(cycle)).changes;
   if(inserted)for(const row of observations)rowStmt.run(row.cutoff,row.key,row.decisionAt,row.reason,JSON.stringify(row));
   this.db.exec('COMMIT');return !!inserted;
  }catch(e){this.db.exec('ROLLBACK');throw e;}
 }
 history(limit=20){
  const n=Math.max(1,Math.min(50,Number.isInteger(limit)?limit:20));
  return this.db.prepare('SELECT payload FROM shadow_cycles ORDER BY cutoff DESC LIMIT ?').all(n).map(r=>JSON.parse(r.payload));
 }
 earlyHistory(limit=20){const n=Math.max(1,Math.min(50,Number.isInteger(limit)?limit:20));return this.db.prepare('SELECT payload FROM early_cycles ORDER BY cutoff DESC LIMIT ?').all(n).map(r=>JSON.parse(r.payload));}
 close(){this.db.close();}
}
