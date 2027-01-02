import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const js=readFileSync(new URL('../ui.js',import.meta.url),'utf8');
const html=readFileSync(new URL('../index.html',import.meta.url),'utf8');
class Node{
 constructor(tag){this.tag=tag;this.children=[];this.style={};this.textContent=''}
 append(...nodes){this.children.push(...nodes)}
 replaceChildren(...nodes){this.children=nodes}
}
const nodes={eventSummary:new Node('div'),scoreBreakdown:new Node('div')};
const requested=[];
const sandbox={document:{getElementById:id=>nodes[id],createElement:tag=>new Node(tag)},requestDetail:(...args)=>requested.push(args)};
vm.createContext(sandbox);
vm.runInContext(js.slice(0,js.indexOf('function assetType'))+
 js.slice(js.indexOf('function eventKey('),js.indexOf('function renderPlan('))+
 'let detailView=null,detailRequest=null,detailTimer=null;'+
 js.slice(js.indexOf('function inspectorRow('),js.indexOf('function requestDetail(')),sandbox);
const run=code=>vm.runInContext(code,sandbox);
const now=Date.now();
sandbox.fixture={id:1,direction:'UP',status:'PENDING',setupActive:true,baselinePrice:100,triggerPct:1,stopPct:.4,startedAt:now-60000,lastSeen:now-5000,lastPrice:100.5,currentMarketPct:.5,peakClosePct:0,peakWickPct:.7,filterId:'R08_MULTI_CORE'};
assert.equal(run('recordedPlan(fixture).tp'),101);
assert.equal(run('recordedPlan(fixture).sl'),99.6);
assert.equal(run("recordedPlan({...fixture,direction:'DOWN'}).tp"),99);
assert.equal(run("recordedPlan({...fixture,direction:'DOWN'}).sl"),100.4);
assert.equal(run('recordedPlan({...fixture,stopPct:0})'),null);
assert.equal(run('recordedPlan(null)'),null);
sandbox.future={quoteAt:now+60000,livePrice:100};
assert.equal(run('isQuoteFresh(future)'),false);
sandbox.fresh={quoteAt:now-100,livePrice:100};
assert.equal(run('isQuoteFresh(fresh)'),true);
run(`
 inspection={symbol:'TESTUSDT',key:eventKey(fixture),event:fixture,eventPresent:true};
 state={signals:[],rows:[{symbol:'TESTUSDT',journeys:[{...fixture,id:2,direction:'DOWN',lastSeen:Date.now()},{...fixture,lastPrice:101,lastSeen:Date.now()}],lastClosed5m:100,
 r08Breakdown:{UP:{core:80,points:{trend:15,activity:20,flow:15,structure:15,timing:10,momentum:5}},DOWN:{core:70,points:{trend:10}}}}]};
 detailView={data:{indicators:{'5m':{time:100}}}};
 syncInspector();
`);
assert.equal(run('inspection.event.id'),1);
assert.equal(run('inspection.event.lastPrice'),101);
assert.equal(requested.length,0);
assert.equal(nodes.scoreBreakdown.children[0].children[1].textContent,'80 / 100');
assert.match(nodes.scoreBreakdown.children[0].children[0].textContent,/R8 Signal Engine/);
assert.equal(nodes.eventSummary.children[0].children[1].textContent,'R8 Signal Engine · Core');
assert.equal(nodes.eventSummary.children[0].children[1].title,'R08_MULTI_CORE');
assert.equal(run("engineFilterLabel('R08_MULTI_FULL')"),'R8 Signal Engine · Full');
assert.equal(run("engineFilterLabel('BASELINE')"),'BASELINE');
assert.equal(run("engineFilterLabel(null)"),'Formula belum diketahui');
assert.match(html,/R8 Research Engine/);
assert.match(html,/R8 Signal Engine/);
run('state.rows[0].journeys=[{...fixture,id:2,direction:"DOWN"}];syncInspector()');
assert.equal(run('inspection.event.id'),1);
assert.equal(run('inspection.eventPresent'),false);
assert.ok(nodes.eventSummary.children.some(n=>n.textContent.includes('Event tidak ada di payload terbaru')));
run('state.rows[0].lastClosed5m=200;syncInspector();syncInspector()');
assert.equal(requested.length,1);
run('state.rows[0].r08Breakdown.UP={core:0,points:{}};syncInspector()');
assert.match(nodes.scoreBreakdown.children[1].textContent,/belum tersedia/);
// Presentation-only freshness: never decorate high scores when data/age/price is invalid.
sandbox.qnow=now;
sandbox.qrow={lastClosed5m:now-60000,quoteAt:now-1000,livePrice:100.1};
const quality=(event,row='qrow',opts='{}')=>run(`signalQuality(${event},${row},{now:qnow,connected:true,...${opts}})`);
assert.equal(quality('fixture').code,'FRESH');
assert.equal(quality('{...fixture,startedAt:qnow-480000}').code,'EXPIRED');
assert.equal(quality('fixture','{...qrow,livePrice:100.31}').code,'CHASE');
assert.equal(quality('{...fixture,direction:"DOWN"}','{...qrow,livePrice:99.69}').code,'CHASE');
assert.equal(quality('fixture','{...qrow,livePrice:99.6}').code,'ADVERSE');
assert.equal(quality('fixture','{...qrow,quoteAt:qnow-90001}').code,'STALE');
assert.equal(quality('fixture','{...qrow,lastClosed5m:qnow-480001}').code,'STALE');
assert.equal(quality('fixture','{...qrow,stale:true}').code,'STALE');
assert.equal(quality('fixture','qrow','{connected:false}').code,'STALE');
assert.equal(quality('fixture','qrow','{present:false}').code,'STALE');
assert.equal(quality('{...fixture,startedAt:qnow+1}').code,'STALE');
assert.equal(quality('{...fixture,status:"REACHED"}').group,'HISTORICAL');
assert.equal(quality('{...fixture,setupActive:false}').code,'INACTIVE');
assert.equal(quality('fixture','{...qrow,livePrice:100.30}').code,'FRESH');
assert.match(run('scoreBadge(90,signalQuality(fixture,qrow,{now:qnow,connected:true})).className'),/elite/);
assert.match(run('scoreBadge(99,signalQuality(fixture,{...qrow,livePrice:101},{now:qnow,connected:true})).className'),/caution/);
assert.equal(run('scoreBadge(99,signalQuality(fixture,{...qrow,livePrice:101},{now:qnow,connected:true})).textContent'),'99');
assert.doesNotMatch(run('scoreBadge(89,signalQuality(fixture,qrow,{now:qnow,connected:true})).className'),/elite/);
for(const id of ['showSignals','showMoves','fullTable','drawerBackdrop','overlayKind','scoreBreakdown','technicalPanel','toggleTop']){
 assert.equal(html.split('id="'+id+'"').length-1,1);
}
assert.match(html,/min-width:1440px/);
assert.match(html,/max-width:767px/);
assert.match(html,/<nav class="primary-market-nav" id="primaryMarketNav"/);
console.log('OK: selected event identity, recorded levels LONG/SHORT, quote freshness, missing event, R08 factors, once-per-new-close refresh, responsive controls');

/* UI contract only: synthetic fixtures, no score inferred from legacy R8. */
const factorSpecs=[['macd','MACD','PRIMARY',25],['rsi','RSI','PRIMARY',25],['rvol','RVOL','PRIMARY',20],['ema','EMA','SECONDARY',12],['flow','Taker Flow','SECONDARY',10],['oi','Open Interest','SECONDARY',8]];
const frame=(points)=>({score:points.reduce((a,b)=>a+b,0),factors:factorSpecs.map(([id,label,group,max],i)=>({id,label,group,max,points:points[i]}))});
sandbox.mtfFixture={...sandbox.fixture,symbol:'TESTUSDT',mtfScore:{schema:1,version:'synthetic-ui-test',symbol:'TESTUSDT',direction:'UP',cutoff:now-65000,mode:'SCALPING',average:85,frames:{'1m':frame([20,22,15,10,8,5]),'5m':frame([24,24,19,11,9,7]),'15m':frame([22,20,16,10,7,6])}}};
assert.equal(run('readMtfScore(mtfFixture).average'),85);
assert.equal(run('readMtfScore(fixture)'),null);
assert.equal(run('readMtfScore({...mtfFixture,direction:"DOWN"})'),null);
assert.equal(run('readMtfScore({...mtfFixture,symbol:"OTHER"})'),null);
assert.equal(run('readMtfScore({...mtfFixture,mtfScore:{...mtfFixture.mtfScore,average:86}})'),null);
assert.equal(run('readMtfScore({...mtfFixture,mtfScore:{...mtfFixture.mtfScore,cutoff:Date.now()+1}})'),null);
assert.equal(run('readMtfScore({...mtfFixture,mtfScore:{...mtfFixture.mtfScore,frames:{"1m":mtfFixture.mtfScore.frames["1m"]}}})'),null);
assert.equal(run('mtfMode({mtfScore:{mode:"__proto__"}})'), 'SCALPING');
assert.equal(run('mtfStrip(fixture).children.length'),3);
assert.equal(run('mtfStrip(fixture).children[0].children[1].textContent'),'—');
assert.equal(run('mtfStrip(mtfFixture).children[1].children[1].textContent'),'94/100');
assert.equal(run('mtfInspector(mtfFixture).children[2].tag'),'table');
assert.equal(run('mtfInspector(fixture).children[2].textContent.includes("belum tersedia")'),true);
run('inspection.event=mtfFixture;renderScore(state.rows[0])');
assert.equal(nodes.scoreBreakdown.children.at(-1).children[0].children[1].textContent,'85 / 100');
assert.match(html,/\.mtf-factors/);
console.log('OK: MTF independent timeframe average, event/direction binding, missing/invalid evidence, detailed points and legacy fallback');

vm.runInContext(js.slice(js.indexOf('function paperRows('),js.indexOf('function paperHistory(')),sandbox);
const pending={symbol:'BTCUSDT',id:'paper',state:'WAIT_ENTRY',decision:now-3000,next:now+30000,
 plan:{state:'LONG',zone:[99,101],reference:100,score:80,tp:3,sl:1.5}};
const board={fresh:true,formula:{venue:'Gate'},rows:[
 {symbol:'BTCUSDT',livePrice:100,quoteAt:now,episode:pending},
 {symbol:'ETHUSDT',livePrice:20,quoteAt:now,state:'PANTAU'}],signals:[pending],history:[]};
const map=()=>sandbox.paperRows(board,now);
assert.equal(map()[0].categories[0],'POTENSI_NAIK');
assert.equal(map()[0].exchange,'GATE');
assert.equal(map()[1].journeys.length,0);
assert.equal(map()[1].categories.length,0);
board.rows[0].livePrice=103;
assert.equal(map()[0].categories.length,0);
board.history=[{...pending,state:'AMBIGUOUS',entry:100,endedAt:now}];
assert.equal(map()[0].categories.length,0);
board.history[0].state='TP_FIRST';board.history[0].tpPrice=103;
assert.equal(map()[0].categories[0],'SUDAH_NAIK');
assert.doesNotMatch(html,/\.paper #signalResults \.tablewrap/);
console.log('OK: paper entry, watch, venue, drift and real reached categories');

const requests=[],rendered=[],inflight=[];
for(const id of ['paperDetail','largeTradeInspector','inspectorScore','detailGrid','technicalPanel','detailTime'])nodes[id]=new Node('div');
Object.assign(sandbox,{URLSearchParams,AbortController,clearTimeout,
 setTimeout:(fn,delay)=>delay===0?inflight.push(fn()):null,
 fetch:url=>new Promise(resolve=>requests.push({url,resolve})),
 renderDetail:d=>rendered.push(d.market),err:()=>{}});
run(js.slice(js.indexOf('function boardSignal('),js.indexOf('const boardQuotes='))+
 'const snapshotCache=new Map();'+js.slice(js.indexOf('function requestDetail('),js.indexOf('function openDetail(')));
const symbol='BTCUSDT',venue='Gate',native='BTC_USDT';
const spot={formula:{id:'spot-id',code:'S2',market:'spot',venue},native};
const fut={formula:{id:'fut-id',code:'C',market:'futures',venue},native};
const signal={symbol,livePrice:10,quoteAt:now,state:'BELI',validUntil:now+6000,zone:[9,11]};
sandbox.spot={...spot,fresh:true,signals:[signal]};sandbox.signal=signal;
run('scannerOnline=true;scanResponseAt=Date.now()');
assert.equal(run('boardSignal(spot,signal)'),signal);
for(const change of [{state:'SHORT'},{validUntil:now-1},{quoteAt:now-11000},{incomplete:true}]){
 sandbox.spot.signals=[{...signal,...change}];
 assert.equal(run('boardSignal(spot,signal)'),undefined);
}
const open=context=>{
 sandbox.ctx=context;
 run("inspection={symbol:'BTCUSDT',context:ctx};detailToken++;requestDetail(true)");
 return inflight.at(-1);
};
const previous=open(spot),next=open(fut);
assert.match(requests[0].url,/market=spot.*code=S2.*version=spot-id/);
assert.match(requests[1].url,/market=futures.*code=C.*version=fut-id/);
function respond(i,market){
 requests[i].resolve({ok:true,json:async()=>({market,symbol,native,venue,generatedAt:Date.now()})});
}
respond(1,'futures');await next;
respond(0,'spot');await previous;
assert.deepEqual(rendered,['futures']);
const third=open(spot);respond(2,'spot');await third;
assert.equal(run('snapshotCache.size'),2);
const other=open({...spot,formula:{...spot.formula,id:'s1',code:'S1'}});
respond(3,'futures');await other;
assert.deepEqual(rendered,['futures','spot']);
assert.equal(nodes.detailGrid.hidden,true);
sandbox.archive={...fut,record:{score:17,actual:'UP',predicted:'PANTAU',timeWib:'2027-01-01 18:00:00',horizonMin:30}};
run('renderContext(archive)');
assert.match(nodes.paperDetail.children[1].textContent,/fut-id.*PANTAU.*UP.*17/);
assert.doesNotMatch(run('snapshotQuery("BTCUSDT",archive).toString()'),/code|version/);
console.log('OK: native chart request identity, stale response, board eligibility and historical score separation');

for(const id of ['hybridBull','hybridBear','hybridMixed','hybridRadarPct','hybridRadarRing','hybridBreadthCoverage'])nodes[id]=new Node(id);
const start=1800000004000;
let clock=start,expire;
Object.assign(sandbox,{Date:{now:()=>clock},setTimeout:fn=>{expire=fn}});
run(js.slice(js.indexOf('function renderRadar('),js.indexOf('function renderHybridMarket(')));
const radarRow={trend1h:'BEARISH',trend4h:'BEARISH',state:'WAIT',livePrice:11,quoteAt:start,trend15m:'BULLISH'};
sandbox.radar={serverTime:start,rows:[
 ...Array.from({length:6},()=>({...radarRow})),
 ...Array.from({length:3},()=>({...radarRow,trend15m:'BEARISH'})),
 {...radarRow,trend15m:'MIXED',quoteAt:start-9500},
 {...radarRow,trend15m:null},{...radarRow,stale:true},{...radarRow,quoteAt:start-10000}
]};
run('state=radar;scanResponseAt=state.serverTime;renderRadar()');
assert.deepEqual(['hybridRadarPct','hybridBear','hybridMixed'].map(id=>nodes[id].textContent),['60%','30%','10%']);
assert.match(nodes.hybridBreadthCoverage.textContent,/^10 \/ 13 /);
clock+=500;expire();
assert.equal(nodes.hybridBull.textContent,'6 pair');
assert.equal(nodes.hybridRadarPct.textContent,'—');
assert.equal(nodes.hybridRadarRing.style.background,'var(--stroke)');
run('renderRadar(false)');
assert.match(nodes.hybridBreadthCoverage.textContent,/offline/);
sandbox.radar.serverTime-=900000;
run('renderRadar()');
assert.match(nodes.hybridBreadthCoverage.textContent,/^0 \/ 13 /);
assert.equal(nodes.hybridMixed.textContent,'—');
console.log('OK: native 15m radar, partial coverage, quote expiry, offline and stale snapshot');

let monotime=1000;
sandbox.performance={now:()=>monotime};
sandbox.radar.serverTime=start;
for(const delta of [-500,500]){
 clock=start+delta;
 run('syncClock(radar.serverTime,performance.now()-60);scannerOnline=true;scanResponseAt=serverNow();renderRadar()');
 assert.equal(run('serverNow()'),start+60);
 assert.equal(nodes.hybridRadarPct.textContent,'60%');
 sandbox.boundary={...signal,observedAt:start,quoteAt:start-9700,validUntil:start+300};
 sandbox.testboard={...spot,fresh:true,signals:[sandbox.boundary]};
 assert.equal(run('boardSignal(testboard,boundary)'),sandbox.boundary);
 monotime+=240;
 assert.equal(run('boardSignal(testboard,boundary)'),undefined);
 assert.equal(run('serverNow()'),start+300);
}
console.log('OK: client ±500 ms, conservative response age, monotonic deadline, radar and entry');

for(const id of ['live','dot','scanCompact'])nodes[id]=new Node('div');
let retained=false;
Object.assign(sandbox,{renderPaper:()=>{},marketBadges:()=>{},hotMovers:()=>{},renderRows:()=>{},
 syncInspector:refresh=>{retained=refresh===false},tm:()=> '12.00'});
sandbox.document.querySelectorAll=()=>[];
run(js.slice(js.indexOf('function stalePaper()'),js.indexOf('function repaintFreshness()')));
run(`state={engine:'paper',boards:[{fresh:true,signals:[boundary]}],signals:[boundary],
 rows:[{symbol:'BTCUSDT',score:77,categories:['POTENSI_NAIK'],journeys:[{setupActive:true}]}]};
 stalePaper();stalePaper()`);
assert.equal(run('scannerOnline'),false);
assert.equal(run('state.boards[0].signals.length'),0);
assert.equal(run('state.rows[0].score'),77);
assert.equal(run('state.rows[0].journeys[0].setupActive'),false);
assert.ok(retained);
assert.match(nodes.scanCompact.textContent,/0 sinyal aktif/);
console.log('OK: offline retains observed scores, closes admission and keeps inspector');

// Old raw decision retained during offline state is historical, not an actionable setup.
sandbox.Date=Date;
Node.prototype.prepend=function(...items){this.children.unshift(...items)};
run(js.slice(js.indexOf('function paperPhase('),js.indexOf('function boardTag('))+
 js.slice(js.indexOf('function paperCard('),js.indexOf('function paperSection('))+
 js.slice(js.indexOf('function paperInspector('),js.indexOf('async function loadAdmin(')));
sandbox.retainedRaw={...fut,formula:{...fut.formula,slots:[{id:'RSI',weight:20}]},
 row:{symbol,venue,native,code:'C',state:'LONG',score:77,points:[12],observedAt:start,
 quoteAt:start,livePrice:100,reference:100,zone:[99,101],tp:3,sl:1.5,leverage:10,targetROI:30,stopROI:20,
 zones:{support:[{price:98}],resistance:[{price:103}]},reason:'fixture'}};
run(`scannerOnline=false;state={boards:[{formula:retainedRaw.formula,fresh:false,signals:[],rows:[retainedRaw.row]}]};
 inspection={symbol:"BTCUSDT",context:retainedRaw};renderContext(retainedRaw)`);
const flatten=n=>[n.textContent,...n.children.flatMap(flatten)].join(' ');
const staleText=flatten(nodes.paperDetail);
assert.match(staleText,/Snapshot terakhir/);
assert.match(staleText,/Skor 77/);
assert.doesNotMatch(staleText,/TP ROI|SL ROI|SUPPORT|RESISTANCE|Zona/);
assert.equal(run('retainedRaw.row.stale'),undefined);
// Historical episode retains its exact original TP/SL as evaluation, not fresh entry.
sandbox.retainedEpisode={...sandbox.retainedRaw,row:{...sandbox.retainedRaw.row,episode:{id:'historical',state:'OPEN',outcomePolicy:'first-touch-v1',decision:start-1000,entry:100,tpPrice:103,slPrice:98.5,plan:sandbox.retainedRaw.row}}};
run(`state.boards[0].tracking=[retainedEpisode.row.episode];inspection={symbol:"BTCUSDT",context:retainedEpisode};renderContext(retainedEpisode)`);
const historicText=flatten(nodes.paperDetail);
assert.match(historicText,/TP awal 103.*SL awal 98/);
console.log('OK: retained raw read-only snapshot suppresses S/R and ROI; episode TP/SL retained');

// Header and mobile-dropdown sort share the same state; signed gains/losses, not magnitude.
run(js.slice(js.indexOf('function rowSignalLabel('),js.indexOf('function renderRows()')));
run("state={engine:'paper'}");
sandbox.sortFixture=[
 {symbol:'MISSINGUSDT',pct15m:null},
 {symbol:'BETAUSDT',pct15m:-4,event:{direction:'DOWN',currentPct:4,peakClosePct:5}},
 {symbol:'ZETAUSDT',pct15m:3,event:{direction:'UP',currentMarketPct:3,peakMarketPct:7}},
 {symbol:'ALPHAUSDT',pct15m:3,event:{direction:'DOWN',paper:{entry:10,mfe:8},currentMarketPct:-2}},
 {symbol:'ZEROUSDT',pct15m:0,event:{direction:'DOWN',paper:{entry:null,mfe:8},currentMarketPct:0}},
];
const ordered=(key,direction)=>Array.from(run(`sortTableColumn(sortFixture,'${key}','${direction}',r=>r.event).map(r=>r.symbol)`));
assert.deepEqual(ordered('pct15m','asc'),['BETAUSDT','ZEROUSDT','ALPHAUSDT','ZETAUSDT','MISSINGUSDT']);
assert.deepEqual(ordered('pct15m','desc'),['ALPHAUSDT','ZETAUSDT','ZEROUSDT','BETAUSDT','MISSINGUSDT']);
assert.deepEqual(ordered('last','desc'),['ZETAUSDT','ZEROUSDT','ALPHAUSDT','BETAUSDT','MISSINGUSDT']);
assert.deepEqual(ordered('peak','asc'),['ALPHAUSDT','BETAUSDT','ZETAUSDT','MISSINGUSDT','ZEROUSDT']);
assert.deepEqual(ordered('coin','asc'),['ALPHAUSDT','BETAUSDT','MISSINGUSDT','ZEROUSDT','ZETAUSDT']);
run("sortFixture[0].state='PANTAU';sortFixture[1].episode={};sortFixture[2].state='WAIT'");
assert.deepEqual(ordered('signal','asc'),['BETAUSDT','MISSINGUSDT','ALPHAUSDT','ZEROUSDT','ZETAUSDT']);
assert.equal(run('sortFixture[0].symbol'),'MISSINGUSDT');
const sortButtons=['coin','last'].map(key=>{
 const attrs={},thAttrs={},span=new Node('span');
 return {dataset:{sortCol:key},attrs,thAttrs,span,closest:()=>({setAttribute:(k,v)=>thAttrs[k]=v,removeAttribute:k=>delete thAttrs[k]}),
 setAttribute:(k,v)=>attrs[k]=v,querySelector:()=>span};
});
nodes.sort={value:'score'};sandbox.document.querySelectorAll=()=>sortButtons;
run('syncTableSort()');assert.equal(sortButtons[0].thAttrs['aria-sort'],undefined);
run("toggleTableSort('coin')");assert.equal(nodes.sort.value,'col:coin:asc');assert.equal(sortButtons[0].thAttrs['aria-sort'],'ascending');
run("toggleTableSort('coin')");assert.equal(nodes.sort.value,'col:coin:desc');assert.equal(sortButtons[0].thAttrs['aria-sort'],'descending');
run("toggleTableSort('last')");assert.equal(nodes.sort.value,'col:last:desc');assert.equal(sortButtons[0].thAttrs['aria-sort'],undefined);assert.equal(sortButtons[1].thAttrs['aria-sort'],'descending');
nodes.sort.value='score';run('syncTableSort()');assert.equal(sortButtons[1].thAttrs['aria-sort'],undefined);
for(const key of ['coin','signal','last','peak','pct15m','pct60m','pct24h','relVolume5m','oi15mPct','rawScore']){
 assert.ok(html.includes(`data-sort-col="${key}"`));
 for(const direction of ['asc','desc'])assert.ok(html.includes(`value="col:${key}:${direction}"`));
}
console.log('OK: signed column sorting, missing last, stable ties, header toggle, accessible sort state and mobile options');
