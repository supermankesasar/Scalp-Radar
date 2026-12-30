const {chromium}=require(process.env.SCANNER_PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path');
const root=path.resolve(__dirname,'..');
const html=fs.readFileSync(path.join(root,'index.html'),'utf8'), js=fs.readFileSync(path.join(root,'ui.js'),'utf8');
const now=Date.now(),end=Math.floor(now/300000)*300000-1;
const ev=(id,symbol,direction,category)=>({id,symbol,direction,status:category.startsWith('SUDAH')?'REACHED':'PENDING',startedAt:now-120000,lastSeen:now-2000,setupActive:true,baselinePrice:100,lastPrice:100.6,currentPct:direction==='UP'?.6:-.6,currentMarketPct:.6,peakClosePct:0,peakMarketPct:0,peakWickPct:.9,triggerPct:1,stopPct:.4,initialScore:74,lastScore:94,filterId:'R08_MULTI_CORE'});
const up=ev('A','AVAXUSDT','UP','POTENSI_NAIK'),down=ev('B','AVAXUSDT','DOWN','POTENSI_TURUN'),other={...ev('C','SOLUSDT','UP','POTENSI_NAIK'),startedAt:now-9*60000};
const breakdown={core:82,points:{trend:12,activity:18,flow:16,structure:16,timing:12,momentum:8}};
const row=(symbol,events,categories)=>({symbol,underlyingType:'COIN',contractType:'PERPETUAL',lastClosed5m:end,computedAt:now-5000,quoteAt:now-2000,livePrice:100.1,turnover24h:20000000,pct15m:.2,pct60m:3.2,pct24h:4.4,relVolume5m:5.5,oi15mPct:.2,trend1h:'BULLISH',trend4h:'BEARISH',score:82,categories,journeys:events,r08Breakdown:{UP:breakdown,DOWN:{...breakdown,core:74,points:{...breakdown.points,flow:8}}}});
const scan={rows:[row('AVAXUSDT',[up,down],['POTENSI_NAIK','POTENSI_TURUN']),row('SOLUSDT',[other],['POTENSI_NAIK'])],signals:[up,down,other],mode:'all',running:false,processed:520,total:520,successful:510,failed:10,completedAt:now,activeSignals:3,activeLimit:10,universe:520,eligible:520,message:'Scan selesai',phaseMetrics:{promotion:{PROMOTED:3,ELIGIBLE:7}},errors:[]};
const data={generatedAt:now,lastPrice:100.6,analysis:{status:'WATCH LONG',marketRegime:'BULLISH',trend1h:'BULLISH',trend4h:'BULLISH',reasons:['Contoh EMA 1h searah.'],riskIllustration:{direction:'LONG',referenceClose:100,stopCandidate:97.5,targetCandidate:103.75,rr:1.5}},vwap:{value:99},openInterest:{available:true,delta5mPct:3,delta15mPct:5,delta60mPct:7},charts:{},indicators:{}};
for(const [tf,step] of Object.entries({'1m':60000,'5m':300000,'15m':900000,'1h':3600000,'4h':14400000})){
 const cutoff=Math.floor(now/step)*step;
 const bars=Array.from({length:120},(_,i)=>{const t=cutoff-(120-i)*step,o=96+i*.035+Math.sin(i*.4)*.55,c=o+Math.sin(i*1.9)*.5;return {t,closeTime:t+step-1,open:o,close:c,high:Math.max(o,c)+.15,low:Math.min(o,c)-.15,ema21:o-.3,quoteVolume:10000+Math.abs(Math.sin(i))*15000,takerBuyQuote:8000}});
 if(tf==='5m')data.chart5m=bars;else data.charts[tf]=bars;
 data.indicators[tf]={time:bars.at(-1).closeTime,close:bars.at(-1).close,ema21:99,ema200:96,macdHistogram:.12,rsi14:62,atr14:1.667,volumeRatio:1.4};
}
const moves={enabled:true,minutes:30,observedMs:now,cutoffMs:Math.floor(now/60000)*60000-1,ready:516,focus:520,touchedSymbols:2,counts:{HELD:1,FADED:1,BRIEF:0,WICK_ONLY:0},moves:[{symbol:'COIN1USDT',side:'UP',state:'HELD',peakPct:8.7,endPct:6.4,closes:4,longestRun:3,reference:'1',last:'1.064',touchMinute:22},{symbol:'COIN2USDT',side:'DOWN',state:'FADED',peakPct:5.7,endPct:-1.4,closes:2,longestRun:1,reference:'2',last:'2.028',touchMinute:12}]};
const frame={score:80,factors:[25,25,20,10,10,10].map((max,i)=>({
 id:'factor'+i,label:'Indikator '+i,max,points:max*.8,group:i<3?'PRIMARY':'SECONDARY'}))};
const example={symbol:'ADAUSDT',direction:'UP',status:'ALIGNED',lastSeen:now,final:80,
 mtfScore:{schema:1,symbol:'ADAUSDT',mode:'SCALPING',direction:'UP',version:'test',cutoff:now-1000,
 frames:{'1m':frame,'5m':frame,'15m':frame},average:80}};
const candidate={...example,candidate:true,lastScore:80,status:'PENDING',setupActive:true,startedAt:now};
const experiment={...scan,engine:'3+3',preset:'experimental',signals:[candidate],
 rows:[{...row('ADAUSDT',[candidate],['POTENSI_NAIK']),...example,score:80},{symbol:'XYZUSDT',categories:[],journeys:[]}],
 formula:{version:'test-v1',slots:frame.factors.map(f=>({...f,periods:[14],weight:f.max})),evaluation:{targetPct:3,stopPct:1.5,horizons:{AVG:15}}},
 counts:{TARGET:7,STOP:9,AMBIGUOUS:2,TIMEOUT:20,PENDING:5}};
const zone={strength:3,frames:['1m','5m']};
const zones={scalping:{reference:100,quote:true,support:[{...zone,price:99,distancePct:-1}],
 resistance:[{...zone,price:101,distancePct:1}]}};
(async()=>{
 const browser=await chromium.launch({headless:true,...(process.env.SCANNER_BROWSER_EXE?{executablePath:process.env.SCANNER_BROWSER_EXE}:{}),args:['--no-sandbox','--disable-gpu']});
 for(const [width,height,theme] of [[320,720,'dark'],[390,844,'dark'],[768,1024,'light'],[1024,768,'dark'],[1366,768,'dark'],[1440,900,'dark'],[1920,1080,'light']]){
  const page=await browser.newPage({viewport:{width,height},colorScheme:theme,reducedMotion:'reduce',serviceWorkers:'block'});
  const errors=[];page.on('pageerror',e=>errors.push(e.message));let snapshots=0;
  await page.route('**/*',async route=>{
   const u=new URL(route.request().url()),p=u.pathname;
   if(p==='/')return route.fulfill({contentType:'text/html',body:html});
   if(p==='/ui.js')return route.fulfill({contentType:'application/javascript',body:js});
   let body={};
   if(p==='/api/scan')body=u.searchParams.get('preset')==='experimental'?experiment:scan;
   else if(p==='/api/snapshot'){snapshots++;body={...data,zones};}
   else if(p==='/api/movement/held')body={...moves,minutes:Number(u.searchParams.get('minutes'))};
   else if(p==='/api/movement')body={enabled:true,covered1m:500,covered5m:500,universe:520,moves:[{symbol:'AVAXUSDT',at:now,pct1m:.9,pct5m:2.2}]};
   else if(p==='/api/events')body={events:[]};
   else if(p==='/api/entry-data')body={enabled:true,policy:'test',revision:u.searchParams.get('preset'),asOf:now,grid:{total:6,large:3,detected:1},episodes:[],states:{},regimes:{},reasons:{}};
   return route.fulfill({contentType:'application/json',body:JSON.stringify(body)});
  });
  await page.goto('http://scalp.test/');
  await page.locator('#rows tr[data-symbol]').first().waitFor();
  assert.equal(await page.locator('#rows tr[data-symbol]').count(),2);
  if(width>=1440){const tops=await page.locator('#signalResults .tools').evaluate(e=>['#sort','#mode','#minDisplay','#freshFilter'].map(id=>e.querySelector(id).getBoundingClientRect().top));assert.ok(Math.max(...tops)-Math.min(...tops)<1,JSON.stringify(tops));}
  assert.equal(await page.locator('#topLiveCards .elite-card').count(),2);
  assert.equal(await page.locator('#rows tr[data-quality="FRESH"] .elite').count(),1);
  assert.equal(await page.locator('#rows tr[data-quality="LATE"] .caution').count(),1);
  assert.equal(await page.locator('#rows .volume-spike.extreme').count(),2);
  await page.locator('#freshFilter').selectOption('LATE');
  assert.equal(await page.locator('#rows tr[data-symbol="SOLUSDT"]').count(),1);
  assert.equal(await page.locator('#rows tr[data-symbol="AVAXUSDT"]').count(),0);
  await page.locator('#freshFilter').selectOption('FRESH');
  assert.equal(await page.locator('#rows tr[data-symbol="AVAXUSDT"]').count(),1);
  await page.locator('#freshFilter').selectOption('ALL');
  await page.locator('[data-category="POTENSI_TURUN"]').click();
  assert.equal(await page.locator('#rows tr[data-symbol]').count(),1);
  await page.locator('#rows tr[data-symbol]').first().click();
  await page.locator('#chart .plan-label').first().waitFor();
  assert.match(await page.locator('#eventSummary').innerText(),/SHORT/);
  assert.equal(await page.locator('#inspectorScore .elite').count(),1);
  assert.match(await page.locator('#eventSummary').innerText(),/FRESH/);
  await page.evaluate(s=>{const bad=structuredClone(s);bad.rows[0].livePrice=100.6;render(bad)},scan);
  assert.equal(await page.locator('#inspectorScore .elite').count(),0);
  assert.match(await page.locator('#eventSummary').innerText(),/MELAWAN SETUP/);
  await page.evaluate(s=>render(s),scan);
  await page.evaluate(()=>{scannerOnline=false;repaintFreshness()});
  assert.equal(await page.locator('.elite').count(),0);
  assert.match(await page.locator('#eventSummary').innerText(),/DATA USANG/);
  await page.evaluate(s=>render(s),scan);
  assert.equal(await page.locator('#inspectorScore .elite').count(),1);
  const nav=await page.locator('#chartTools .chart-nav').evaluate(e=>[...e.children].map(x=>x.getBoundingClientRect().top));
  assert.ok(Math.max(...nav)-Math.min(...nav)<1);
  assert.match(await page.locator('#scoreBreakdown').innerText(),/74 \/ 100/);
  assert.deepEqual((await page.locator('#chart .plan-label').allTextContents()).sort(),['ENTRY 100','SL 100.4','TP 99']);
  assert.equal(await page.locator('#detail').evaluate(e=>e.getAttribute('aria-modal')),width<1440?'true':null);
  const old=snapshots;
  await page.evaluate(s=>render(s),scan);
  assert.equal(snapshots,old);
  assert.equal(await page.locator('#detail').evaluate(e=>e.scrollWidth<=e.clientWidth+1),true);
  if(process.env.SCANNER_UI_SCREENS&&(width===390||width===1440||width===1920))await page.screenshot({path:path.join(process.env.SCANNER_UI_SCREENS,'workspace-'+width+'-'+theme+'.png')});
  await page.locator('#overlayKind').selectOption('atr');assert.ok((await page.locator('#chart .plan-label').allTextContents()).includes('TP 103.75'));
  await page.keyboard.press('Escape');assert.equal(await page.locator('#drawerBackdrop').isVisible(),false);
  await page.locator('#showMoves').click();assert.equal(await page.locator('#move5Panel').isVisible(),true);assert.equal(await page.locator('#signalResults').isVisible(),false);
  assert.equal(await page.locator('#move5List .move5-row').count(),2);
  assert.match(await page.locator('#move5List .reversal').innerText(),/Berbalik/);
  const over=await page.evaluate(()=>({document:document.documentElement.scrollWidth,view:innerWidth,move:document.getElementById('move5Panel').scrollWidth,moveClient:document.getElementById('move5Panel').clientWidth}));
  assert.ok(over.document<=over.view+1,JSON.stringify(over));assert.ok(over.move<=over.moveClient+1,JSON.stringify(over));
  await page.locator('[data-category="POTENSI_NAIK"]').click();assert.equal(await page.locator('#signalResults').isVisible(),true);
  await page.locator('#rows tr[data-symbol="AVAXUSDT"]').click();await page.locator('#chart .plan-label').first().waitFor();
  assert.match(await page.locator('#eventSummary').innerText(),/LONG/);assert.match(await page.locator('#scoreBreakdown').innerText(),/82 \/ 100/);assert.equal(snapshots,old);
  await page.keyboard.press('Escape');
  if(width>=1440){await page.locator('#fullTable').click();assert.equal(await page.locator('#signalWorkspace').evaluate(e=>e.classList.contains('wide-table')),true);await page.locator('#rows tr[data-symbol="AVAXUSDT"]').click();assert.equal(await page.locator('#detail').getAttribute('aria-modal'),'true');await page.keyboard.press('Escape')}
  await page.locator('#navExperimental').click();
  await page.locator('#topLiveCards .live-card').first().click({timeout:3000});
  await page.locator('#chart .sr-tag').first().waitFor({timeout:3000});
  assert.equal(await page.locator('#detailSymbol').innerText().then(t=>t.startsWith('ADAUSDT')),true);
  assert.equal(await page.locator('#scoreBreakdown .mtf-factors tbody tr').count(),7);
  assert.equal(await page.locator('#topLiveCards .mtf-chip').count(),3);
  assert.match(await page.locator('#topLiveCards').innerText(),/AVG 80/);
  assert.ok(await page.locator('#topLiveCards .mtf-chip').evaluateAll(chips=>chips.every(c=>c.scrollWidth<=c.clientWidth+1)));
  assert.equal(await page.locator('.hybrid-pulse').isVisible(),false);
  assert.equal(await page.locator('#hybridRadarTitle').isVisible(),false);
  assert.equal(await page.locator('#formulaPrimary b,#formulaSecondary b').count(),6);
  assert.match(await page.locator('#formulaSample').innerText(),/43 observasi/);
  assert.equal(await page.locator('#chart .sr-line').count(),2);
  assert.match(await page.locator('#zonePanel').innerText(),/3 pivot/);
  await page.getByRole('button',{name:'S/R',exact:true}).click();
  assert.equal(await page.locator('#chart .sr-line').count(),0);
  await page.locator('#closeDetail').click();
  assert.equal(await page.locator('#rows tr[data-symbol]').count(),2);
  await page.locator('#search').fill('xyz');
  assert.match(await page.locator('#rows').innerText(),/Menunggu data/);
  assert.equal(await page.locator('#tabs [data-category]').count(),4);
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1),'Experimental overflows at '+width);
  await page.evaluate(()=>{
    const d=Date.now(),e=state.signals[0],row=state.rows.find(r=>r.symbol===e.symbol);
    row.quoteAt=d-100;scanResponseAt=d;scannerOnline=true;
    e.episode={expiresAt:d+100000,freshness:'FRESH',plan:{target:11,stop:2},result:{entry:100,tp:111,sl:98}};
    e.triggerPct=11;renderTop([e],'fixture',d);
  });
  assert.equal(await page.locator('#topLiveCards .high-potential').count(),1);
  await page.evaluate(()=>{const e=state.signals[0];e.episode.expiresAt=Date.now()-1;renderTop([e],'fixture',Date.now())});
  assert.equal(await page.locator('#topLiveCards .high-potential').count(),0);
  await page.locator('#navData').click();
  await page.locator('#entryMissed .entry-line').first().waitFor({timeout:3000});
  assert.match(await page.locator('#entryMissed').innerText(),/Terlewat\s+2/);
  await page.locator('#entryPreset').selectOption('experimental');
  await page.locator('#entryInfo').filter({hasText:'experimental'}).waitFor({timeout:3000});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1),'Data overflows at '+width);
  await page.locator('#navFutures').click();
  assert.equal(await page.locator('#scalpingPanel').isVisible(),true);
  assert.equal(await page.locator('#experimentalPanel').isVisible(),false);
  await page.locator('#rows tr[data-symbol="AVAXUSDT"]').waitFor({timeout:3000});
  assert.equal(await page.locator('.hybrid-pulse').isVisible(),true);
  assert.equal(await page.locator('#rows tr[data-symbol="ADAUSDT"]').count(),0);
  assert.deepEqual(errors,[]);console.log('PASS',width,theme,'mocked snapshots',snapshots,over);
  await page.close();
 }
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)})
