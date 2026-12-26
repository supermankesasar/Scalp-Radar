import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const html=readFileSync(new URL('./preview.html',import.meta.url),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
class Elem{
 constructor(tag='div'){this.tagName=tag;this.children=[];this.dataset={};this.value='';this.hidden=false;this.disabled=false;this.listeners={};this.attributes={};this.style={};this._text='';}
 set textContent(t){this._text=String(t);this.children=[];}get textContent(){return this._text+this.children.map(x=>x.textContent).join('');}
 append(...x){this.children.push(...x);}replaceChildren(...x){this._text='';this.children=x;}
 setAttribute(k,v){this.attributes[k]=String(v);}addEventListener(k,fn){this.listeners[k]=fn;}
}
const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(x=>x[1]);assert.equal(new Set(ids).size,ids.length);
const nodes=Object.fromEntries(ids.map(x=>[x,new Elem()]));
const names=['radar','market','journal','system'];
const panels=names.map(x=>{const e=nodes['view-'+x];e.dataset.panel=x;e.hidden=x!=='radar';return e;});
const nav=names.map(x=>{const e=new Elem('button');e.dataset.view=x;return e;});
const document={getElementById:id=>nodes[id]??null,createElement:t=>new Elem(t),querySelectorAll:s=>s==='[data-panel]'?panels:s==='[data-view]'?nav:[]};
const ctx=vm.createContext({document,console,navigator:{},setInterval:()=>0});
const boot=script.indexOf('let sseLast=0,source=null;poll();pollShadow();');
assert.ok(boot>0);
vm.runInContext(script.slice(0,boot),ctx);
nodes.venue.value=nodes.asset.value='ALL';nodes.sortMarket.value='volume';
vm.runInContext("state={counts:{MEXC:70,BINANCE:0},rows:Array.from({length:70},(_,i)=>({symbol:'X'+i,exchange:'MEXC',assetClass:'UNKNOWN',price:i+1,turnover24h:1000-i,change24h:1,status:'PRIMARY'}))};render()",ctx);
assert.equal(nodes.rows.children.length,0); // default radar does not create market rows
vm.runInContext("changeView('market')",ctx);
assert.equal(nodes['view-market'].hidden,false);assert.equal(nodes['view-radar'].hidden,true);
assert.equal(nodes.rows.children.length,30);assert.equal(nodes.prevPage.disabled,true);
nodes.nextPage.onclick();assert.equal(nodes.rows.children.length,30);assert.equal(nodes.count.textContent,'31–60 / 70 pair');
nodes.nextPage.onclick();assert.equal(nodes.rows.children.length,10);assert.equal(nodes.nextPage.disabled,true);
vm.runInContext("renderShadow({enabled:true,at:2000,cycle:{cutoff:1000,evaluated:9,universe:10,candidateDirections:4,top10:Array.from({length:4},(_,i)=>({key:'BINANCE:X'+i,side:i%2?'UP':'DOWN',score:80-i,price:1,cutoff:1000,tags:[]}))}})",ctx);
assert.equal(nodes.topCards.children.length,3);assert.equal(nodes.shadow.children.length,4);assert.equal(nodes.copyTop3.disabled,false);
vm.runInContext("renderShadow({enabled:true,at:400000,cycle:{cutoff:1000}})",ctx);
assert.equal(nodes.copyTop10.disabled,true);assert.equal(nodes.copyTop3.disabled,true);assert.match(nodes.radarState.textContent,/stale/);
vm.runInContext("renderEarly({enabled:true,at:2000,earlyCycle:{cutoff:1000,evaluated:1,universe:2,activeCount:1,flowCount:1,active:[{key:'BINANCE:BTCUSDT',r11:{state:'PREPARE',direction:'UP',reason:'QUOTE_OR_SPREAD_UNKNOWN'},flow5:{tfi:.4}}]}})",ctx);
assert.match(nodes.earlyRows.textContent,/PREPARE/);
vm.runInContext("renderEarly({enabled:true,at:100000,earlyCycle:{cutoff:1000}})",ctx);assert.equal(nodes.earlyRows.children.length,0);
vm.runInContext("renderReadiness({enabled:true,universe:10,cycle:{evaluated:0,reasons:{MISSING_5m:10}}})",ctx);
assert.match(nodes.radarHealthCounts.textContent,/MISSING_5m/);
console.log('PASS radar default, bounded market rows, navigation, real shadow Top3/Top10 and stale hiding (synthetic DOM).');
