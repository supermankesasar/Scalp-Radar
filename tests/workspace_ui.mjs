import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const js=readFileSync(new URL('../ui.js',import.meta.url),'utf8');
const html=readFileSync(new URL('../index.html',import.meta.url),'utf8');
class Node{
 constructor(tag){this.tag=tag;this.children=[];this.style={};this.textContent=''}
 append(...nodes){this.children.push(...nodes)}
 replaceChildren(){this.children=[]}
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
run('state.rows[0].journeys=[{...fixture,id:2,direction:"DOWN"}];syncInspector()');
assert.equal(run('inspection.event.id'),1);
assert.equal(run('inspection.eventPresent'),false);
assert.ok(nodes.eventSummary.children.some(n=>n.textContent.includes('Event tidak ada di payload terbaru')));
run('state.rows[0].lastClosed5m=200;syncInspector();syncInspector()');
assert.equal(requested.length,1);
run('state.rows[0].r08Breakdown.UP={core:0,points:{}};syncInspector()');
assert.match(nodes.scoreBreakdown.children[1].textContent,/belum tersedia/);
for(const id of ['showSignals','showMoves','fullTable','drawerBackdrop','overlayKind','scoreBreakdown','technicalPanel','toggleTop']){
 assert.equal(html.split('id="'+id+'"').length-1,1);
}
assert.match(html,/min-width:1440px/);
assert.match(html,/max-width:767px/);
assert.match(html,/<nav class="bottom-nav"/);
console.log('OK: selected event identity, recorded levels LONG/SHORT, quote freshness, missing event, R08 factors, once-per-new-close refresh, responsive controls');
