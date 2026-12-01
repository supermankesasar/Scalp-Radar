// Explicit read-only inspection. Never creates or migrates the production DB.
import {DatabaseSync} from 'node:sqlite';
import {existsSync,statSync,realpathSync} from 'node:fs';
export function inspect(path,{counts=false}={}){
 if(!path||!existsSync(path)||!statSync(path).isFile())throw Error('Existing SQLite file required');
 const db=new DatabaseSync(realpathSync(path),{readOnly:true});
 try{
  db.exec('PRAGMA query_only=ON; PRAGMA busy_timeout=3000; BEGIN');
  const schema=db.prepare("SELECT type,name,tbl_name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name").all();
  const tables=schema.filter(x=>x.type==='table').map(x=>{
   const entry={name:x.name,columns:db.prepare('SELECT * FROM pragma_table_info(?)').all(x.name)};
   if(counts){const quoted='"'+x.name.replaceAll('"','""')+'"';const stmt=db.prepare('SELECT count(*) AS n FROM '+quoted);stmt.setReadBigInts(true);entry.count=stmt.get().n.toString();}
   return entry;
  });
  return {readOnly:true,schema,tables,userVersion:db.prepare('PRAGMA user_version').get().user_version};
 }finally{db.close();}
}
if(process.argv[2])console.log(JSON.stringify(inspect(process.argv[2],{counts:process.argv.includes('--counts')}),null,2));
else {console.error('Usage: node node_runtime/db_inspect.mjs EXISTING_DB [--counts]');process.exitCode=2;}
