import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const read = name => readFileSync(new URL('../'+name,import.meta.url),'utf8');
const js = read('ui.js'), html = read('index.html');
class Node {
 constructor(tag){Object.assign(this,{tag,children:[],attrs:{},style:{},textContent:''})}
 append(...nodes){this.children.push(...nodes)}
 replaceChildren(){this.children=[]}
 setAttribute(k,v){this.attrs[k]=v}
 addEventListener(k,fn){this[k]=fn}
 getBoundingClientRect(){return {width:330,left:0}}
}
const nodes=Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(m=>[m[1],new Node(m[1])]));
const sandbox={
 document:{getElementById:id=>nodes[id],createElement:tag=>new Node(tag),createElementNS:(_,tag)=>new Node(tag)},
 window:{addEventListener(){}}
};
vm.runInNewContext(js.slice(0,js.indexOf('function assetType'))+
 js.slice(js.indexOf('// Coin detail.'),js.indexOf('async function loadHistory')),sandbox);
const data={generatedAt:1800000000000,analysis:{status:'WAIT',marketRegime:'MIXED',reasons:[]},
 vwap:{value:100},openInterest:{available:true,delta5mPct:3},charts:{},indicators:{}};
for(const [tf,step] of Object.entries({'1m':60000,'5m':300000,'15m':900000,'1h':3600000,'4h':14400000})){
 const bars=Array.from({length:121},(_,i)=>{
  const t=data.generatedAt-(120-i)*step;
  return {t,closeTime:t+step-1,open:100,close:i%2?99:101,high:102,low:98,
   ema21:100,quoteVolume:100,takerBuyQuote:tf==='5m'?35:65};
 });
 if(tf==='5m')data.chart5m=bars;
 else data.charts[tf]=tf==='1m'?[]:bars;
 data.indicators[tf]={time:bars[119].closeTime,close:99,ema21:100,macdHistogram:0.2,rsi14:85};
}
const chart=nodes.chart;
const items=cls=>chart.children.filter(c=>c.attrs.class?.split(' ').includes(cls));
const controls=id=>nodes[id].children.flatMap(b=>b.className==='chart-nav'?b.children:[b]);
const button=(id,text)=>controls(id).find(b=>b.textContent===text);
const tool=text=>button('chartTools',text);
const filter=side=>nodes.directionTools.children.find(b=>b.className===side);
sandbox.renderDetail(data);
assert.equal(tool('1m').disabled,true);
assert.match(nodes.chartWindow.textContent,/120 \/ 120/);
const count=items('wick').length;
assert.ok(count>10);
assert.equal(items('body').length,count);
assert.equal(items('volume').length,count);
assert.equal(items('ema-line').length,count-1);
assert.equal(nodes.flowCard.children[0].children[1].textContent,'-30.00 USDT');
assert.equal(nodes.flowCard.children[0].children[0].className,'down');
assert.equal(nodes.flowCard.children[1].children[0].style.width,'35%');
const last=nodes.chartInfo.children[0].textContent;
chart.onkeydown({key:'ArrowLeft',preventDefault(){}});
assert.notEqual(nodes.chartInfo.children[0].textContent,last);
chart.onpointerleave({pointerType:'mouse'});
assert.equal(nodes.chartInfo.children[0].textContent,last);
tool('+').click();
assert.ok(items('wick').length<count);
tool('‹').click();
assert.match(nodes.chartNote.textContent,/riwayat/);
tool('Kini').click();
tool('EMA 21').click();
assert.equal(items('ema-line').length,0);
filter('down').click();
assert.ok(nodes.detailData.children.every(c=>c.className==='mini-stat down'));
tool('15m').click();
assert.equal(nodes.flowCard.children[0].children[0].className,'up');
filter('up').click();
assert.ok(nodes.detailData.children.some(c=>c.children[0].textContent==='Porsi beli 15m'));
button('directionTools','Netral').click();
for(const label of ['RSI · 15m','OI 5m','Funding'])
 assert.ok(nodes.detailData.children.some(c=>c.children[0].textContent===label));
assert.equal(sandbox.pressure({quoteVolume:0,takerBuyQuote:0}),null);
assert.equal(sandbox.pressure({quoteVolume:10,takerBuyQuote:11}),null);
data.charts['4h'].splice(115,1);
tool('4h').click();
assert.match(nodes.chartNote.textContent,/jeda/);
// WAIT has no fabricated plan. Watch levels use the same reference in all intervals.
assert.equal(items('plan-line').length,0);
assert.equal(tool('Entry / TP / SL').disabled,true);
assert.match(nodes.levels.children[1].textContent,/Tidak ada entry/);
data.analysis={status:'WATCH LONG',marketRegime:'BULLISH',reasons:[],
 riskIllustration:{direction:'LONG',referenceClose:100,stopCandidate:90,targetCandidate:115,rr:1.5}};
data.lastPrice=101;
sandbox.renderDetail(data);
assert.equal(tool('Entry / TP / SL').disabled,false);
assert.equal(nodes.levels.children[0].children[1].textContent,'WATCH LONG');
assert.deepEqual(nodes.levels.children[1].children.map(c=>c.children[1].textContent),['100','115','90']);
assert.equal(items('plan-zone').length,2);
assert.equal(items('plan-label').length,3);
assert.deepEqual(items('plan-label').map(c=>c.textContent),['TP 115','ENTRY 100','SL 90']);
assert.ok(items('plan-line').every(l=>Number(l.attrs.y1)>=18&&Number(l.attrs.y1)<=189));
tool('Entry / TP / SL').click();
assert.equal(items('plan-label').length,0);
tool('Entry / TP / SL').click();
tool('15m').click();
assert.equal(items('plan-label').length,3);
controls('chartTools').find(c=>c.attrs['aria-label']==='Candle lebih lama').click();
assert.equal(items('plan-label').length,0);
tool('Kini').click();
assert.equal(items('plan-label').length,3);
data.analysis={status:'WATCH SHORT',marketRegime:'BEARISH',reasons:[],
 riskIllustration:{direction:'SHORT',referenceClose:100,stopCandidate:110,targetCandidate:85,rr:1.5}};
sandbox.renderDetail(data);
assert.deepEqual(items('plan-label').map(c=>c.textContent),['SL 110','ENTRY 100','TP 85']);
data.lastPrice=85;
sandbox.renderDetail(data);
assert.equal(nodes.levels.children[0].children[1].textContent,'WAIT');
assert.equal(items('plan-label').length,0);
assert.equal(tool('Entry / TP / SL').disabled,true);
data.lastPrice=100;
data.analysis.riskIllustration.stopCandidate=80; // invalid order
sandbox.renderDetail(data);
assert.equal(items('plan-label').length,0);
assert.match(nodes.levels.children[1].textContent,/Tidak ada entry/);
assert.notEqual(sandbox.levelPrice(0.000000001), '0');
const cheap={entry:0.05224,tp:0.0527624,sl:0.05203104};
assert.equal(sandbox.prettyLevel(cheap,cheap.entry),'0.05224');
assert.equal(sandbox.prettyLevel(cheap,cheap.tp),'0.05276');
assert.equal(sandbox.prettyLevel(cheap,cheap.sl),'0.05203');
const narrow={entry:100,tp:100.01,sl:99.99};
assert.equal(sandbox.prettyLevel(narrow,narrow.tp),'100.01');
assert.equal(sandbox.prettyLevel(narrow,narrow.sl),'99.99');
assert.equal(cheap.tp,0.0527624);
console.log('OK: closed bars, colors, filters, pressure, gaps, EMA, keyboard, zoom, paging, entry/TP/SL');
