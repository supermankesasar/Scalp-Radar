// Dependency-free DOM contract test for the live observation panel.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const read=name=>readFileSync(new URL('../'+name,import.meta.url),'utf8');
const html=read('index.html'), js=read('ui.js');
class Element{
 constructor(tag){this.tag=tag;this.dataset={};this.children=[];this.attrs={};this.textContent='';this.style={};}
 append(...nodes){this.children.push(...nodes)}
 replaceChildren(){this.children=[]}
 setAttribute(k,v){this.attrs[k]=v}
 addEventListener(name,fn){this[name]=fn}
 querySelector(s){return this.children.find(c=>s==='b'?c.tag==='b':s==='[data-state="'+c.dataset.state+'"]')}
}
const ids={};
for(const key of ['move5Panel','move5List','move5States','move5Coverage','move5Note']){
 assert.ok(html.includes('id="'+key+'"'));
 ids[key]=new Element('div');
}
const options=[...html.matchAll(/data-move-window="(\d+)"/g)].map(x=>{
 const b=new Element('button');b.dataset.moveWindow=x[1];return b;
});
assert.deepEqual(options.map(x=>x.dataset.moveWindow),['15','30','60']);
const requests=[];
let callback,selected;
const sandbox={
 document:{getElementById:id=>ids[id],createElement:tag=>new Element(tag),querySelectorAll:()=>options,addEventListener(){}},
 setTimeout,clearTimeout,AbortController,setInterval:fn=>{callback=fn},
 fetch:(url,opts)=>new Promise(resolve=>requests.push({url,resolve,signal:opts.signal})),
 openDetail:s=>{selected=s}
};
const start=js.indexOf('// Native minute observations'),end=js.indexOf('let moveBusy=');
assert.ok(start>0&&end>start);
vm.runInNewContext(js.slice(0,js.indexOf('function assetType'))+js.slice(start,end),sandbox);
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const reply=(i,minutes)=>requests[i].resolve({ok:true,json:async()=>({
 enabled:true,minutes,observedMs:1800000016000,cutoffMs:1799999999999,
 ready:2,focus:3,touchedSymbols:2,counts:{HELD:1,FADED:1,BRIEF:0,WICK_ONLY:0},
 moves:['HELD','FADED'].map((state,j)=>({state,symbol:'AAA'+j+'USDT',side:j?'DOWN':'UP',
 peakPct:7,endPct:j?-2:5.2,reference:'100',last:'102',touchMinute:1,closes:3,longestRun:2}))
})});
assert.equal(requests[0].url,'/api/movement/held?minutes=30');
options[2].click();
assert.ok(requests[0].signal.aborted);
reply(1,60);await tick();reply(0,30);await tick();
assert.equal(options[2].attrs['aria-pressed'],'true');
assert.equal(ids.move5List.children.length,2);
assert.match(ids.move5Coverage.textContent,/2\/3 pair/);
const faded=ids.move5States.children[1];
faded.click();assert.equal(ids.move5List.children.length,1);
const row=ids.move5List.children[0];
assert.match(row.children[2].textContent,/-7.00%/);
assert.match(row.children[3].textContent,/\+2.00%/);
assert.match(row.children[5].className,/reversal/);
assert.match(row.children[5].children[1].textContent,/Berbalik/);
row.click();assert.equal(selected,'AAA1USDT');
faded.click();assert.equal(ids.move5List.children.length,2);
const poll=callback();requests[2].resolve({ok:false});await poll;
assert.equal(ids.move5List.children.length,0);
assert.match(ids.move5Coverage.textContent,/belum tersedia/);
console.log('OK: window changes, request races, counts, filters, signed moves, drill-down, stale cleanup');
