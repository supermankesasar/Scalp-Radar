import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const html=readFileSync(new URL('../index.html',import.meta.url),'utf8');
const js=readFileSync(new URL('../ui.js',import.meta.url),'utf8');
const order=['primaryMarketNav','marketWatch','liveMovers','movers','signalWorkspace','tabs','showSignals','showMoves','signalResults','signalResultsTitle','countNote','rows','move5Panel','detail','inspectorRail','historyRows','largeTradePanel'];
const positions=order.map(id=>html.indexOf('id="'+id+'"'));
assert.ok(positions.every((p,i)=>p>=0&&(i===0||p>positions[i-1])));
for(const id of order)assert.equal(html.split('id="'+id+'"').length-1,1);
assert.match(html,/id="allBtn" aria-pressed="true" aria-controls="signalResults"/);
assert.equal([...html.matchAll(/data-category="[^"]+" aria-pressed="false" aria-controls="signalResults"/g)].length,4);

class Control{
 constructor(category){this.dataset={category};this.attrs={};this.active=false;this.classList={toggle:(_,state)=>{this.active=state}}}
 setAttribute(k,v){this.attrs[k]=v}
}
const choices=['POTENSI_NAIK','SUDAH_NAIK','POTENSI_TURUN','SUDAH_TURUN'].map(k=>new Control(k));
const all=new Control('ALL'),title={textContent:'Semua sinyal'};
let rowTop=450,draws=0,reduce=false;
const scrolls=[];
const nodes={allBtn:all,signalResultsTitle:title,signalResults:{scrollIntoView:opts=>scrolls.push(opts)},
 rows:{getBoundingClientRect:()=>({top:rowTop})}};
const sandbox={document:{getElementById:id=>nodes[id],querySelectorAll:()=>choices},
 window:{innerHeight:900,matchMedia:()=>({matches:reduce})},renderRows:()=>draws++};
vm.runInNewContext(js.slice(0,js.indexOf('function assetType'))+
 js.slice(js.indexOf('function categorySwitch('),js.indexOf('function addCell(')),sandbox);
sandbox.categorySwitch('POTENSI_NAIK');
assert.equal(title.textContent,'Potensi naik');
assert.equal(choices[0].attrs['aria-pressed'],'true');
assert.equal(choices[2].attrs['aria-pressed'],'false');
assert.equal(all.attrs['aria-pressed'],'false');
assert.equal(draws,1);
assert.equal(scrolls.length,0);
rowTop=1000;
sandbox.categorySwitch('POTENSI_TURUN');
assert.equal(title.textContent,'Potensi turun');
assert.equal(choices[0].active,false);
assert.equal(choices[2].active,true);
assert.equal(scrolls.length,1);
assert.equal(scrolls[0].block,'start');
reduce=true;
sandbox.categorySwitch('ALL');
assert.equal(title.textContent,'Semua sinyal');
assert.equal(all.attrs['aria-pressed'],'true');
assert.equal(scrolls.at(-1).behavior,'instant');
assert.equal(draws,3);
assert.equal(choices.filter(c=>c.active).length,0);
console.log('OK: results follow tabs, Gerak 5% in same workspace, tickers above signal workspace, selected category title, viewport-aware scroll');

// Volume change is display-only, 5m.
assert.equal(sandbox.volumeChangeText(35),'↑ 35.0%');
assert.equal(sandbox.volumeChangeText(-33.3),'↓ 33.3%');
assert.equal(sandbox.volumeChangeText(0),'→ 0.0%');
assert.equal(sandbox.volumeChangeText(null),'—');
assert.equal(sandbox.volumeChangeText(NaN),'—');

assert.equal(sandbox.paperRoiText({leverage:10,targetROI:50,minTargetROI:30,stopROI:20}),'Skenario 10x · TP ROI +50.0% · Min +30% · SL ROI -20% · sebelum biaya');
assert.equal(sandbox.paperRoiText({}),'');
