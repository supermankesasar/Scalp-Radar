import assert from 'node:assert/strict';
import {mkdtempSync,mkdirSync,writeFileSync,rmSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {resolveNodeLocation} from './database_location.mjs';
const root=mkdtempSync(join(tmpdir(),'scalp-location-'));
try{
 const local=join(root,'local'),app=join(local,'ScalpRadar'),target=join(root,'selected','data'),legacy=join(target,'signals.sqlite3');
 mkdirSync(app,{recursive:true});mkdirSync(target,{recursive:true});writeFileSync(legacy,'test');
 const env={LOCALAPPDATA:local},cfg=join(app,'database-location.json');
 writeFileSync(cfg,JSON.stringify({database:legacy}));
 const expected={legacy,db:join(target,'node-shadow.sqlite3'),exports:join(root,'selected','exports')};
 assert.deepEqual(resolveNodeLocation({env,checkout:root}),expected);
 assert.deepEqual(resolveNodeLocation({env:{...env,SCANNER_DB:legacy},checkout:root}),expected);
 writeFileSync(cfg,JSON.stringify({database:join(root,'missing.sqlite3')}));
 assert.throws(()=>resolveNodeLocation({env,checkout:root}),/missing/);
 writeFileSync(cfg,'invalid');assert.throws(()=>resolveNodeLocation({env,checkout:root}),/refusing fallback/);
 writeFileSync(cfg,JSON.stringify({database:legacy}));
 const previous=join(local,'ScalpRadarNode','data','node-shadow.sqlite3');
 mkdirSync(join(local,'ScalpRadarNode','data'),{recursive:true});writeFileSync(previous,'existing');
 assert.throws(()=>resolveNodeLocation({env,checkout:root}),/Previous Node journal/);
 assert.equal(resolveNodeLocation({env:{...env,SCANNER_NODE_SHADOW_DB:previous},checkout:root}).db,previous);
 rmSync(previous);assert.throws(()=>resolveNodeLocation({env:{...env,SCANNER_NODE_SHADOW_DB:legacy},checkout:root}),/dedicated/);
 console.log('PASS native location contract, missing drive, override, previous journal protection');
}finally{rmSync(root,{recursive:true,force:true});}
