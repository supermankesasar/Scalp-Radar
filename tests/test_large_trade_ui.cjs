// Node-only DOM contract test; synthetic data, never a live trading feed.
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const root=path.join(__dirname,'..'),js=fs.readFileSync(path.join(root,'ui.js'),'utf8'),html=fs.readFileSync(path.join(root,'index.html'),'utf8');
class Node{
 constructor(tag,txt='',cls=''){this.tagName=tag;this.text=txt;this.className=cls;this.children=[];this.dataset={};this.listeners={}}
 get textContent(){return (this.text??'')+this.children.map(x=>x.textContent).join(' ')}
 set textContent(t){this.text=t;this.children=[]}
 append(...xs){this.children.push(...xs)}
 replaceChildren(...xs){this.text='';this.children=xs}
 addEventListener(name,fn){this.listeners[name]=fn}
}
const nodes=Object.fromEntries(['largeTradeWindow','largeTradeStatus','whaleTradeList','sharkTradeList'].map(id=>[id,new Node('div')]));
nodes.largeTradeWindow.value='60';
const summaryNodes=[],calls=[];let opened,offline=false;
const now=Date.now(),sym='SOLUSDT';
const event=(tier,side,quoteUSDT,age)=>({tier,side,quoteUSDT,eventMs:now-age,symbol:sym,parts:1,whaleThreshold:20000});
const events=[event('WHALE','BUY',25000,1000),event('WHALE','SELL',22000,2000),event('SHARK','BUY',8000,3000),event('SHARK','SELL',6000,4000),event('SHARK','BUY',7000,5000),event('SHARK','BUY',5000,6000)];
const fixture=m=>({enabled:true,asOfMs:now,universe:1,turnoverReady:1,tradeReady:1,events,summaryMinutes:m,summaryStartMs:now-m*60000,summary:{[sym]:{observed:true,fresh:true,complete:m!==60,sharkThreshold:5000,whaleThreshold:20000,tiers:{WHALE:{BUY:{count:m===5?1:8,quoteUSDT:2400000},SELL:{count:3,quoteUSDT:1100000}},SHARK:{BUY:{count:24,quoteUSDT:820000},SELL:{count:12,quoteUSDT:410000}}}}}});
const ctx={document:{querySelectorAll:()=>summaryNodes},$:id=>nodes[id],el:(...args)=>new Node(...args),ageText:ms=>Math.floor(ms/1000)+'s',tm:()=> '12:00',dir:n=>n>0?'up':n<0?'down':'flat',openDetail:s=>opened=s,AbortController,setTimeout,clearTimeout,Intl,Date,fetch:async url=>{calls.push(url);return {ok:!offline,json:async()=>fixture(Number(url.split('=')[1]))}}};
const code=js.slice(js.indexOf('let largeTradeBusy='),js.indexOf('function hotMovers'));
vm.runInNewContext(code,ctx);
(async()=>{
 assert(html.indexOf('id="largeTradePanel"')>html.indexOf('class="tablewrap"'));
 assert(html.indexOf('id="largeTradePanel"')>html.indexOf('id="historyRows"'));
 assert.equal(html.split('id="largeTradePanel"').length,2);
 assert(html.includes('id="largeTradeInspector"'));
 assert(js.includes('td.append(badges,largeTradeSummary(r.symbol))'));
 assert(js.includes('card.append(head,body,prices,foot,largeTradeSummary(e.symbol))'));
 const node=ctx.largeTradeSummary(sym);summaryNodes.push(node);
 await ctx.pollLargeTrades();
 for(const id of ['whaleTradeList','sharkTradeList'])assert.equal(nodes[id].children.length,3);
 assert(nodes.whaleTradeList.children[2].disabled);
 assert.equal(nodes.sharkTradeList.children.filter(n=>!n.disabled).length,3);
 assert(node.textContent.includes('1j · Parsial')&&node.textContent.includes('BUY 8')&&node.textContent.includes('Net +$1.3M')&&node.textContent.includes('SELL 12'));
 const first=nodes.whaleTradeList.children[0];first.listeners.click();assert.equal(opened,sym);
 nodes.largeTradeWindow.value='5';await ctx.pollLargeTrades();
 assert(node.textContent.includes('5m · Teramati')&&node.textContent.includes('BUY 1'));
 assert.strictEqual(first,nodes.whaleTradeList.children[0]);
 assert.equal(calls.at(-1),'/api/large-trades?minutes=5');
 offline=true;await ctx.pollLargeTrades();assert(node.textContent.includes('Feed tidak tersedia'));assert(nodes.whaleTradeList.children.every(n=>n.disabled));
 console.log('PASS: panel ordering, 3 fixed slots/tier, summary, timeframe, offline, coin action');
})().catch(e=>{console.error(e);process.exitCode=1});
