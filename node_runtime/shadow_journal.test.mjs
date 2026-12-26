import assert from 'node:assert/strict';
import {mkdtempSync,rmSync,mkdirSync,readFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {DatabaseSync} from 'node:sqlite';
import {ShadowJournal} from './shadow_journal.mjs';
const root=mkdtempSync(join(tmpdir(),'scalp-node-shadow-'));
try{
 const path=join(root,'node-shadow.sqlite3');
 const c={cutoff:100,completedAt:110,universe:1,evaluated:1,top10:[]};
 const row={key:'BINANCE:BTCUSDT',cutoff:100,decisionAt:105,reason:'EVALUATED',score:1};
 let j=new ShadowJournal(path);
 try{
  assert.equal(j.append(c,[row]),true);
  assert.equal(j.append(c,[row]),false);
  assert.deepEqual(j.history(),[c]);
  assert.equal(j.appendEarly(c,[row]),true);assert.equal(j.appendEarly(c,[row]),false);assert.deepEqual(j.earlyHistory(),[c]);
  assert.throws(()=>j.append({...c,cutoff:200},[row]),/cutoff/);
 }finally{j.close();}
 j=new ShadowJournal(path);
 try{assert.deepEqual(j.history(),[c]);assert.deepEqual(j.earlyHistory(),[c]);}finally{j.close();}
 const other=join(root,'legacy');mkdirSync(other);
 const bad=join(other,'node-shadow.sqlite3'),db=new DatabaseSync(bad);
 try{db.exec('CREATE TABLE signals(x INTEGER); INSERT INTO signals VALUES(123)');}finally{db.close();}
 assert.throws(()=>new ShadowJournal(bad),/no writes/);
 const check=new DatabaseSync(bad,{readOnly:true});
 try{assert.equal(check.prepare('SELECT x FROM signals').get().x,123);assert.equal(check.prepare('PRAGMA user_version').get().user_version,0);}finally{check.close();}
 assert.throws(()=>new ShadowJournal(join(root,'signals.sqlite3')),/dedicated/);
 const html=readFileSync(new URL('./preview.html',import.meta.url),'utf8');
 const script=html.match(/<script>([\s\S]*?)<\/script>/)?.[1];assert.ok(script);
 new Function(script); // syntax only; no browser execution or exchange requests
}finally{rmSync(root,{recursive:true,force:true});}
console.log('PASS dedicated journal: immutable duplicate, reopen, wrong cutoff, legacy refusal, inline UI syntax.');
