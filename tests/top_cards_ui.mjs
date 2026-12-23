import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const js=readFileSync(new URL('../ui.js',import.meta.url),'utf8');
const html=readFileSync(new URL('../index.html',import.meta.url),'utf8');
class Node {
 constructor(tag){Object.assign(this,{tag,children:[],attrs:{},textContent:''})}
 append(...nodes){this.children.push(...nodes)}
 replaceChildren(){this.children=[]}
 setAttribute(k,v){this.attrs[k]=v}
 addEventListener(k,fn){this[k]=fn}
}
const nodes=Object.fromEntries(['topLiveCards','topLiveStatus'].map(id=>[id,new Node(id)]));
const opened=[];
const sandbox={document:{getElementById:id=>nodes[id],createElement:tag=>new Node(tag),
 createDocumentFragment:()=>new Node('fragment')},openDetail:symbol=>opened.push(symbol)};
vm.runInNewContext(js.slice(0,js.indexOf('function err('))+
 js.slice(js.indexOf('let largeTradeBusy='),js.indexOf('async function pollLargeTrades('))+
 js.slice(js.indexOf('function renderTop('),js.indexOf('async function connectLocalEvents')),sandbox);

const now=Date.now();
const signal=(symbol,direction,overrides={})=>({
 symbol,direction,status:'PENDING',setupActive:true,lastSeen:now-1000,
 lastScore:85,baselinePrice:100,lastPrice:101,currentMarketPct:1,
 underlyingType:'COIN',contractType:'PERPETUAL',filterId:'R08_MULTI_CORE',...overrides
});
const rows=[
 signal('STALEUSDT','UP',{lastSeen:now-9*60000}),
 signal('FUTUREUSDT','DOWN',{lastSeen:now+60000}),
 signal('DONEUSDT','UP',{status:'REACHED'}),
 signal('INACTIVEUSDT','DOWN',{setupActive:false}),
 signal('AAAUSDT','UP',{lastScore:89,currentMarketPct:-.23,lastPrice:99.77}),
 signal('BBBUSDT','DOWN',{lastScore:83,currentMarketPct:-.5,lastPrice:99.5}),
 signal('CCCUSDT','UP',{lastScore:80,currentMarketPct:.9,lastPrice:100.9}),
 signal('DDDUSDT','UP',{lastScore:99})
];
sandbox.renderTop(rows,'HTTP snapshot',now);
const cards=nodes.topLiveCards.children;
assert.equal(cards.length,3); // Existing source order and freshness gating are preserved.
assert.deepEqual(cards.map(c=>c.children[0].children[0].children[0].textContent),['AAAUSDT','BBBUSDT','CCCUSDT']);
assert.equal(cards[0].tag,'button');
assert.equal(cards[0].type,'button');
assert.match(cards[0].attrs['aria-label'],/AAAUSDT/);
assert.match(cards[0].className,/live-card rise status-stale/);
assert.match(cards[1].className,/live-card fall status-stale/);
assert.equal(cards[0].children[1].children[0].children[1].textContent,'89');
assert.match(cards[0].children[1].children[1].children[1].className,/down/);
assert.equal(cards[0].children[1].children[1].children[1].textContent,'-0.23%');
assert.equal(cards[0].children[2].children[0].children[1].textContent,'100.00');
assert.equal(cards[0].children[2].children[1].children[1].textContent,'99.7700');
cards[1].click();
assert.deepEqual(opened,['BBBUSDT']);
assert.match(nodes.topLiveStatus.textContent,/HTTP snapshot/);
sandbox.renderTop([rows[0]],'HTTP snapshot',now);
assert.equal(nodes.topLiveCards.children.length,1);
assert.match(nodes.topLiveCards.children[0].textContent,/Tidak ada sinyal aktif segar/);
assert.match(html,/\.live-cards\{display:grid;grid-template-columns:repeat\(3,minmax\(0,1fr\)\)/);
assert.match(html,/@media\(max-width:860px\)\{\.live-cards,[^}]+grid-template-columns:1fr/);
// Isolated fixtures only; exercise the actual production badge formatter.
vm.runInContext("largeTradeEvents.set('AAAUSDT',{tier:'WHALE',side:'BUY',kind:'AGG_TRADE',quoteUSDT:250000,eventMs:Date.now()-1000}); largeTradeEvents.set('BBBUSDT',{tier:'SHARK',side:'SELL',kind:'CLUSTER',quoteUSDT:10000,eventMs:Date.now()-1000}); largeTradeEvents.set('CCCUSDT',{tier:'WHALE',side:'SELL',kind:'AGG_TRADE',quoteUSDT:250000,eventMs:Date.now()-61000})",sandbox);
sandbox.renderTop(rows,'HTTP snapshot',now);
const badges=nodes.topLiveCards.children.map(c=>c.children[0].children[0].children[1].children);
assert.match(badges[0][1].textContent,/WHALE BUY/);assert.match(badges[0][1].className,/up/);
assert.match(badges[1][1].textContent,/SHARK SELL/);assert.match(badges[1][1].className,/down/);
assert.equal(badges[2].length,1);
assert.match(js,/setInterval\(pollLargeTrades,2000\)/);
console.log('OK: Top 3 source order, freshness, direction, prices, card action, desktop and mobile grid');
