'use strict';
const $=id=>document.getElementById(id);
const LABEL={POTENSI_NAIK:'Potensi naik',SUDAH_NAIK:'Sudah naik',POTENSI_TURUN:'Potensi turun',SUDAH_TURUN:'Sudah turun',NETRAL:'Netral'};
const keys=['POTENSI_NAIK','SUDAH_NAIK','POTENSI_TURUN','SUDAH_TURUN'];
const nm=(v,d=2)=>typeof v==='number'&&Number.isFinite(v)?v.toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d}):'—';
const pc=(v,d=2)=>typeof v==='number'&&Number.isFinite(v)?(v>0?'+':'')+nm(v,d)+'%':'—';
const px=v=>typeof v==='number'&&Number.isFinite(v)?nm(v,v>=100?2:v>=1?4:v>=.01?5:8):'—';
const tm=t=>t?new Date(t).toLocaleString('id-ID',{timeZone:'Asia/Jakarta',day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'}):'—';
const relTime=t=>{if(!t)return '—';const min=Math.max(0,Math.floor((Date.now()-t)/60000));return min<60?min+'m lalu':min<1440?Math.floor(min/60)+'j '+min%60+'m lalu':Math.floor(min/1440)+'h lalu'};
const dir=v=>!Number.isFinite(v)?'flat':v>0?'up':v<0?'down':'flat';
let active='ALL', state=null, busy=false, detailToken=0, detailId=null;
const modeLabel=m=>({all:'ALL PAIRS',liquid:'LIQUID',top80:'TOP 80'}[m]||m);
const visibleRows=rows=>rows.filter(r=>(r.turnover24h||0)>=Number($('minDisplay').value));
function updateModeUI(){$('turnover').hidden=$('mode').value!=='liquid'}
function el(tag,txt,cls){const z=document.createElement(tag);if(txt!==undefined)z.textContent=txt;if(cls)z.className=cls;return z}
// Exchange metadata only; never infer stocks from symbol spelling.
function assetType(row){
 const t=String(row?.underlyingType||'').toUpperCase(),c=row?.contractType;
 if(['EQUITY','KR_EQUITY','HK_EQUITY','CN_EQUITY'].includes(t))return ['SAHAM/ETF','equity'];
 if(t==='COMMODITY')return ['KOMODITAS','commodity'];
 if(t==='INDEX')return ['INDEKS',''];
 if(t==='FX')return ['FOREX',''];
 if(t==='PREMARKET')return ['PREMARKET',''];
 if(t==='COIN'&&c==='PERPETUAL')return ['CRYPTO',''];
 if(c==='TRADIFI_PERPETUAL')return ['TRADFI',''];
 return ['TIPE ?',''];
}
function assetTag(row){
 const exchange=row?.exchange||'BINANCE'; // Existing Python dashboard endpoints are Binance-only.
 const known=row?.underlyingType||row?.contractType?row:(state?.rows||[]).find(r=>r.symbol===row?.symbol&&(r.exchange||'BINANCE')===exchange);
 const [label,cls]=assetType(known);const tag=el('span',label,'asset-tag '+cls);
 tag.title='Jenis underlying kontrak futures; bukan kepemilikan aset spot';
 const source=el('span',exchange==='BINANCE'||exchange==='MEXC'?exchange:'EXCHANGE ?', 'asset-tag venue '+(exchange==='BINANCE'?'binance':exchange==='MEXC'?'mexc':''));
 const out=document.createDocumentFragment();out.append(tag,source);return out;
}
function err(id,msg){const x=$(id);x.style.display=msg?'block':'none';x.textContent=msg||''}
function selectedEvent(row){const e=row.journeys||[];if(keys.includes(active))return e.find(j=>j.direction===(active.includes('NAIK')?'UP':'DOWN')&&j.status===(active.startsWith('SUDAH')?'REACHED':'PENDING'))||null;return e.find(j=>j.status==='PENDING')||e.find(j=>j.status==='REACHED')||e[0]||null}
function categorySwitch(c){active=c;document.querySelectorAll('[data-category]').forEach(z=>z.classList.toggle('active',z.dataset.category===c));$('allBtn').classList.toggle('active',c==='ALL');renderRows()}
function addCell(tr,label,value,cls){const td=el('td',value,cls);td.dataset.label=label;tr.append(td);return td}
function countPanels(rows){for(const [k,n,t] of [['POTENSI_NAIK','countPN','topPN'],['SUDAH_NAIK','countSN','topSN'],['POTENSI_TURUN','countPT','topPT'],['SUDAH_TURUN','countST','topST']]){const list=rows.filter(r=>r.categories?.includes(k));$(n).textContent=list.length;$(t).textContent=list.length?list.slice(0,3).map(r=>r.symbol.replace('USDT','')).join(' · '):k.startsWith('SUDAH')?'Belum ada yang mencapai target':'Belum ada sinyal'}}
// Native minute observations are independent of the ranked R08 watchlist.
const moveLabels={HELD:'Bertahan',FADED:'Mereda',BRIEF:'Tutup singkat',WICK_ONLY:'Hanya sentuh'};
const moveNotes={
 HELD:'Dua candle 1 menit terakhir ditutup minimal 5% searah.',
 FADED:'Pernah bertahan dua penutupan beruntun, tetapi dua penutupan terakhir tidak lagi memenuhi syarat.',
 BRIEF:'Ada penutupan di 5% atau lebih, belum pernah dua kali beruntun.',
 WICK_ONLY:'Harga menyentuh 5% tanpa satu pun penutupan di ambang itu.'
};
let moveWindow=30,moveFilter=null,moveReport=null,moveRequest=null;
function renderMove5(){
 const d=moveReport,stats=$('move5States'),list=$('move5List');
 list.replaceChildren();
 const note=moveFilter?moveNotes[moveFilter]:'Bertahan jika dua penutupan 1 menit terakhir tetap di ambang 5% atau lebih. Pilih status untuk menyaring.';
 $('move5Note').textContent=note+' Acuan harga buka awal rentang. Observasi harga saja.';
 for(const [key,label] of Object.entries(moveLabels)){
  let b=stats.querySelector('[data-state="'+key+'"]');
  if(!b){
   b=el('button',label,'move5-stat');b.type='button';b.dataset.state=key;b.title=moveNotes[key];
   b.append(el('b','–'));b.addEventListener('click',()=>{moveFilter=moveFilter===key?null:key;renderMove5()});
   stats.append(b);
  }
  b.setAttribute('aria-pressed',String(moveFilter===key));
  b.querySelector('b').textContent=d?.ready?String(d.counts[key]):'–';
 }
 if(!d)return;
 if(!d.ready){list.append(el('p','Belum ada rentang dengan data lengkap.'));return}
 const matches=d.moves.filter(row=>!moveFilter||row.state===moveFilter);
 if(!matches.length){list.append(el('p',moveFilter?'Tidak ada gerakan dengan status ini.':'Belum ada pergerakan 5% pada data lengkap.'));return}
 for(const row of matches){
  const up=row.side==='UP',sign=up?1:-1,b=el('button',undefined,'move5-row');b.type='button';
  b.append(el('strong',row.symbol+' '+(up?'↑':'↓')),
           el('span',moveLabels[row.state],row.state==='HELD'?'persist':''),
           el('span',(up?'Puncak ':'Dasar ')+pc(sign*row.peakPct),up?'rise':'fall'),
           el('span','Tutup '+pc(sign*row.endPct),sign*row.endPct>=0?'rise':'fall'),
           el('span',row.closes+' tutup · '+row.longestRun+' beruntun'));
  b.title='Buka '+px(Number(row.reference))+' · Tutup '+px(Number(row.last))+' · Sentuh pertama menit ke-'+row.touchMinute+' · Lihat detail '+row.symbol;
  b.addEventListener('click',()=>openDetail(row.symbol));list.append(b);
 }
}
async function pollMove5(){
 if(moveRequest||document.hidden)return;
 const ctl=new AbortController(),mins=moveWindow;
 moveRequest=ctl;
 const timer=setTimeout(()=>ctl.abort(),8000);
 try{
  const res=await fetch('/api/movement/held?minutes='+mins,{cache:'no-store',signal:ctl.signal});
  if(!res.ok)throw Error('unavailable');
  const d=await res.json();if(moveRequest!==ctl)return;
  if(!d.enabled){moveReport=null;$('move5Coverage').textContent='Pemantauan candle live tidak aktif.'}
  else{
   if(d.minutes!==mins||!Number.isFinite(d.cutoffMs)||d.observedMs-d.cutoffMs>75000||!Array.isArray(d.moves))throw Error('invalid window');
   moveReport=d;
   const time=new Date(d.cutoffMs+1).toLocaleTimeString('id-ID',{hour:'2-digit',minute:'2-digit',timeZone:'Asia/Jakarta'});
   $('move5Coverage').textContent=time+' WIB · '+d.ready+'/'+d.focus+' pair lengkap · '+d.touchedSymbols+' pair menyentuh 5%';
  }
  renderMove5();
 }catch(e){
  if(moveRequest===ctl){moveReport=null;renderMove5();$('move5Coverage').textContent='Data gerak 5% belum tersedia.'}
 }finally{clearTimeout(timer);if(moveRequest===ctl)moveRequest=null}
}
if($('move5Panel')){
 const options=document.querySelectorAll('[data-move-window]');
 options.forEach(b=>b.addEventListener('click',()=>{
  moveWindow=Number(b.dataset.moveWindow);moveRequest?.abort();moveRequest=null;moveReport=null;moveFilter=null;
  options.forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
  $('move5Coverage').textContent='Memuat '+moveWindow+' menit…';renderMove5();pollMove5();
 }));
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)pollMove5()});
 renderMove5();pollMove5();setInterval(pollMove5,15000);
}
let moveBusy=false;
async function pollMovement(){
 if(moveBusy)return;moveBusy=true;const node=$('liveMovers');if(!node){moveBusy=false;return}
 const ctl=new AbortController();const timer=setTimeout(()=>ctl.abort(),4500);
 try{
  const res=await fetch('/api/movement',{cache:'no-store',signal:ctl.signal});if(!res.ok)throw Error('movement');
  const d=await res.json();node.replaceChildren();
  if(!d.enabled){node.append(el('span','Ticker live tidak aktif','tiny'));return}
  const covered=d.covered1m||0;const cov=el('span','Data 1m '+covered+'/'+d.universe+' · 5m '+(d.covered5m||0)+'/'+d.universe,'tiny');node.append(cov);
  if(!d.moves.length){node.append(el('span',covered?'Tidak ada pergerakan di atas ambang pada data tersedia':'Menunggu riwayat ticker yang cukup','tiny'));return}
  for(const m of d.moves){
   if(!Number.isFinite(m.at)||Date.now()-m.at>15000)continue;
   const chip=el('div',m.symbol.replace('USDT',''),'mover');chip.append(assetTag(m));chip.title='Observasi ticker, bukan sinyal entry';
   if(Number.isFinite(m.pct1m))chip.append(el('span','1m '+pc(m.pct1m),dir(m.pct1m)));
   if(Number.isFinite(m.pct5m))chip.append(el('span','5m '+pc(m.pct5m),dir(m.pct5m)));
   chip.role='button';chip.tabIndex=0;chip.addEventListener('click',()=>openDetail(m.symbol));chip.addEventListener('keydown',e=>{if(e.key==='Enter')openDetail(m.symbol)});node.append(chip)
  }
 }catch(e){node.replaceChildren(el('span','Data ticker live tidak tersedia','tiny'))}finally{clearTimeout(timer);moveBusy=false}
}
function hotMovers(rows){const hot=[...rows].filter(r=>!r.stale&&Date.now()-(r.lastClosed5m||0)<15*60000&&Number.isFinite(r.pct60m)&&Math.abs(r.pct60m)>=2).sort((a,b)=>Math.abs(b.pct60m)-Math.abs(a.pct60m)).slice(0,6);const node=$('movers');node.replaceChildren();if(!hot.length){node.append(el('span','Tidak ada pair dengan perubahan ≥ 2% dalam 1H','tiny'));return}for(const c of hot){const chip=el('div',c.symbol.replace('USDT',''),'mover');chip.append(assetTag(c));chip.append(el('span',pc(c.pct60m),dir(c.pct60m)));chip.title='Pergerakan 1H (tidak otomatis masuk kategori Sudah)';chip.role='button';chip.tabIndex=0;chip.addEventListener('click',()=>openDetail(c.symbol));chip.addEventListener('keydown',e=>{if(e.key==='Enter')openDetail(c.symbol)});node.append(chip)}}
function renderRows(){const rows=visibleRows(state?.rows||[]);const term=$('search').value.trim().toUpperCase();let filtered=rows.filter(r=>((active==='ALL'?((r.categories||[]).length||r.rsiReversalWatch):r.categories?.includes(active)))&&r.symbol.includes(term));const metric=r=>{if($('sort').value==='newest')return selectedEvent(r)?.startedAt||0;if($('sort').value==='score')return selectedEvent(r)?.lastScore??r.score??0;if($('sort').value==='change')return Math.abs(selectedEvent(r)?.currentPct||0);return Math.abs(r[$('sort').value]||0)};filtered.sort((a,b)=>metric(b)-metric(a));const body=$('rows');body.replaceChildren();if(!filtered.length){const r=el('tr');const td=addCell(r,'',state?.cacheSkipped&&!(state.successful||0)?'Pemulihan cache setelah startup: belum ada pair siap dianalisis.':state?.errorCount&&!(state.successful||0)?'Analisis belum berhasil. Periksa error scanner.': 'Belum ada hasil valid di kategori ini.','empty');td.colSpan=12;body.append(r)}for(const r of filtered){const tr=el('tr');tr.tabIndex=0;tr.title='Lihat analisis '+r.symbol;const first=addCell(tr,'Coin',r.symbol.replace('USDT',''),'ticker');first.append(assetTag(r));first.append(el('div',r.stale?'Data tersimpan · '+relTime(r.updatedAt):'$ USDT · '+relTime(r.lastClosed5m),'subline'));const td=addCell(tr,'Sinyal');const badges=el('div',undefined,'cats');for(const c of r.categories||[])badges.append(el('span',LABEL[c],`chip ${c}`));if(r.rsiReversalWatch)badges.append(el('span','RSI 70–80 ↘ · Watch','chip RSIWATCH'));if(!r.categories?.length&&!r.rsiReversalWatch)badges.append(el('span','Netral','chip NETRAL'));td.append(badges);
 const ev=selectedEvent(r);const ch=ev?(ev.currentMarketPct??(ev.direction==='DOWN'?-ev.currentPct:ev.currentPct)):null;
 const quoteFresh=Number.isFinite(r.quoteAt)&&Date.now()-r.quoteAt<=90000;
 const drift=ev&&quoteFresh&&Number.isFinite(r.livePrice)?100*(r.livePrice/ev.baselinePrice-1)*(ev.direction==='UP'?1:-1):null;
 const ageMin=ev?(Date.now()-ev.startedAt)/60000:0;
 const lifecycle=ev?.status==='PENDING'?(ageMin>=8?'Sudah tua untuk entry':drift!==null&&drift>.30?'Jangan kejar · harga sudah lari':drift!==null&&drift<-(ev.stopPct||.4)?'Bergerak melawan setup':'Pantau · bukan perintah entry'):(ev?'Target historis tercapai':'');const v=addCell(tr,'Sejak sinyal',ev?pc(ch):'—',`delta ${dir(ch)} ${Number.isFinite(ch)&&Math.abs(ch)>=2?'super':''}`);if(ev)v.append(el('div',lifecycle+' · '+relTime(ev.startedAt)+(quoteFresh?' · quote baru':' · quote tidak live'),'subline'));else v.append(el('div','Belum ada sinyal','subline'));
 const peak=addCell(tr,'Terbaik sejak sinyal',ev?pc(ev.peakMarketPct??(ev.direction==='DOWN'?-ev.peakClosePct:ev.peakClosePct)):'—',ev?'weight':'flat');if(ev)peak.append(el('div','target '+pc(ev.direction==='DOWN'?-ev.triggerPct:ev.triggerPct),'subline'));
 for(const [label,key,hot] of [['15m','pct15m',2],['1H','pct60m',4],['24H','pct24h',8]]){const v=r[key];addCell(tr,label,pc(v),`${dir(v)} ${Number.isFinite(v)&&Math.abs(v)>=hot?'delta super':''}`)}
 addCell(tr,'Vol 5m',Number.isFinite(r.relVolume5m)?nm(r.relVolume5m,2)+'×':'—','weight');addCell(tr,'OI 15m',pc(r.oi15mPct),dir(r.oi15mPct));addCell(tr,'Tren',`${r.trend1h?.slice(0,4)||'?'} / ${r.trend4h?.slice(0,4)||'?'}`,'weight');const score=addCell(tr,'Skor');score.append(el('span',String(ev?ev.lastScore:r.score),'score'));addCell(tr,'','Detail ↗','view');tr.addEventListener('click',()=>openDetail(r.symbol));tr.addEventListener('keydown',e=>{if(e.key==='Enter')openDetail(r.symbol)});body.append(tr)}$('countNote').textContent=filtered.length+' tampil · '+rows.length+' pair berhasil dipantau'}
let liveSource=null,liveAt=0;
function renderTop(signals,source,at){
 const box=$('topLiveCards'),status=$('topLiveStatus');if(!box||!status)return;
 box.replaceChildren();status.textContent=source+' · '+tm(at)+' WIB';
 const list=(signals||[]).filter(e=>e.status==='PENDING'&&e.setupActive&&Number.isFinite(e.lastSeen)&&Date.now()-e.lastSeen<=8*60000&&e.lastSeen<=Date.now()).slice(0,3);
 if(!list.length){box.append(el('p','Tidak ada sinyal aktif segar.','tiny'));return}
 for(const e of list){
  const up=e.direction==='UP',card=el('article',undefined,'live-card '+(up?'rise':'fall'));
  card.tabIndex=0;card.role='button';card.addEventListener('click',()=>openDetail(e.symbol));card.addEventListener('keydown',k=>{if(k.key==='Enter')openDetail(e.symbol)});
  const head=el('div',undefined,'live-card-head');const symbol=el('strong',e.symbol);symbol.append(assetTag(e));head.append(symbol,el('span',up?'POTENSI NAIK':'POTENSI TURUN','chip '+(up?'POTENSI_NAIK':'POTENSI_TURUN')));
  const body=el('div',undefined,'live-card-body'),score=el('div',nm(e.lastScore,0),'live-score '+(up?'up':'down')),info=el('div');
  info.append(el('p','Harga sinyal: '+px(e.baselinePrice),'tiny'),el('p','Harga terakhir: '+px(e.lastPrice),'tiny'),el('p','Gerak: '+pc(e.currentMarketPct),dir(e.currentMarketPct)));
  body.append(score,info);card.append(head,body,el('span','Skor '+(e.filterId||'heuristik')+' · '+relTime(e.lastSeen),'tiny'));box.append(card);
 }
}
async function connectLocalEvents(){
 if(location.hostname!=='127.0.0.1'||location.protocol!=='http:'||!window.EventSource)return;
 try{
  const r=await fetch('/api/live-config',{cache:'no-store'}),cfg=await r.json();
  if(!cfg.enabled||!Number.isInteger(cfg.port)||cfg.port<1||cfg.port>65535)return;
  liveSource=new EventSource('http://127.0.0.1:'+cfg.port+'/events');
  liveSource.addEventListener('snapshot',e=>{
   try{const d=JSON.parse(e.data);if(!Number.isFinite(d.at)||Date.now()-d.at>15000||d.at>Date.now())return;
    liveAt=Date.now();renderTop(d.signals,'Local SSE',d.at);
   }catch(_){}
  });
  liveSource.onerror=()=>{liveAt=0};
 }catch(_){}
}
function render(st){
 state=st;
 if(Date.now()-liveAt>15000)renderTop(st.signals,'HTTP snapshot',Date.now());
 const done=st.processed||0, total=st.total||0;
 const pctDone=total?Math.min(100,Math.round(done/total*100)):0;
 $('progress').style.width=pctDone+'%';
 const activeMode=modeLabel(st.mode);
 $('message').textContent=st.configPending?`Scan ${activeMode} berjalan. Mode pilihan akan dimulai sesudahnya.`:st.message;
 $('scanDetails').textContent=`Top ${st.activeSignals||0}/${st.activeLimit||10} aktif · ${done}/${total||'…'} pair · ${st.computed??st.successful??0} dihitung · ${st.successful||0} siap (${st.reused||0} reuse) · ${st.trackedSignals||0} dipantau · ${st.failed||0} gagal · ${st.cacheSkipped||0} menunggu cache · ${st.startedAt?Math.max(0,Math.round(((st.completedAt||Date.now())-st.startedAt)/1000))+'s':'—'} · ${st.updatePending?'UPDATE PENDING':st.phase||'—'} · candle 5m, quote watch ±30 detik`;
 const p=st.phaseMetrics?.promotion;const ps=$('promotionStats');if(ps)ps.textContent=p?'Promosi: '+(p.PROMOTED||0)+' diterima / '+(p.ELIGIBLE||0)+' lolos gate · '+(p.NO_SETUP||0)+' arah tanpa setup · '+(p.NO_FRESH_QUOTE||0)+' quote kosong · '+(p.STALE_CANDLE||0)+' candle tua · '+(p.CHASE||0)+' terlambat · '+(p.LOW_TURNOVER||0)+' volume rendah · '+(p.ADVERSE||0)+' adverse · '+(p.COOLDOWN||0)+' cooldown · '+(p.RANK_LIMIT||0)+' ranking · '+(p.RANK_DISPLACED||0)+' geser tampilan · '+(p.TRACKING_LIMIT||0)+' batas tracking · '+(st.phaseMetrics.publicationErrors||0)+' error publikasi':'';
 $('scanStats').replaceChildren();
 for(const [name,value] of [['Pair aktif',st.universe||'…'],['Sesuai mode',st.eligible||'…'],['Dalam antrean',total||'…'],['Tanpa ticker',st.missingTicker||0]]){
   const b=el('span',undefined,'stat-item');b.append(el('b',String(value)),el('span',name));$('scanStats').append(b);
 }
 $('time').textContent=tm(st.completedAt||st.startedAt);
 $('live').textContent=st.running?`${activeMode} · ${pctDone}%`:`${activeMode} · siklus selesai`;
 $('dot').className='dot '+(st.running?'busy':st.errorCount&&st.processed===0?'bad':'');
 const filtered=visibleRows(st.rows||[]);
 countPanels(filtered);hotMovers(filtered);renderRows();
 err('error',st.errors?.length?'Error Binance ('+st.errorCount+'): '+st.errors.slice(0,2).join(' | '):'');
}

async function poll(force=false){if(busy)return;busy=true;try{const url=`/api/scan?mode=${encodeURIComponent($('mode').value)}&min_turnover=${$('turnover').value}${force?'&force=1':''}`;const ctl=new AbortController();const t=setTimeout(()=>ctl.abort(),18000);let r;try{r=await fetch(url,{signal:ctl.signal,cache:'no-store'})}finally{clearTimeout(t)}const d=await r.json();if(!r.ok)throw Error(d.error||'Server error');render(d)}catch(e){$('dot').className='dot bad';$('live').textContent='Offline';err('error','Tidak tersambung ke server scanner: '+e.message)}finally{busy=false}}
function plot(points){const svg=$('chart');svg.replaceChildren();if(!points?.length)return;const vals=points.map(x=>x.close),min=Math.min(...vals),max=Math.max(...vals),range=Math.max((max-min)*1.16,max*.0001);const x=i=>48+(i/(vals.length-1))*665,y=v=>220-(v-(min-range*.07))/range*185;const ns='http://www.w3.org/2000/svg';const node=(tag,attrs={})=>{const e=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);return e};for(let i=0;i<5;i++){svg.append(node('line',{x1:45,x2:718,y1:25+i*47,y2:25+i*47,stroke:'#2a3b50','stroke-width':1}));const txt=node('text',{x:4,y:29+i*47,fill:'#879bb5','font-size':10});txt.textContent=px(max+range*.07-i*range*.25);svg.append(txt)}const path=node('path',{d:vals.map((v,i)=>(i?'L':'M')+x(i).toFixed(2)+','+y(v).toFixed(2)).join(' '),stroke:'#6cded1','stroke-width':2.6,fill:'none'});svg.append(path);svg.append(node('circle',{cx:x(vals.length-1),cy:y(vals.at(-1)),r:4.5,fill:'#8bf3d5'}));for(const i of [0,Math.floor(vals.length/2),vals.length-1]){const n=node('text',{x:x(i),y:249,fill:'#92a4bc','text-anchor':'middle','font-size':11});n.textContent=new Date(points[i].t).toLocaleTimeString('id-ID',{timeZone:'Asia/Jakarta',hour:'2-digit',minute:'2-digit'});svg.append(n)}}
function renderDetail(d){$('detailTime').textContent='Candle terakhir '+tm(d.indicators['5m'].time)+' WIB';$('priceDetail').textContent=px(d.lastPrice)+' USDT';$('statusDetail').textContent=d.analysis.status+' · '+d.analysis.marketRegime;const ul=$('reasons');ul.replaceChildren();for(const line of d.analysis.reasons)ul.append(el('li',line));const risk=d.analysis.riskIllustration;$('levels').textContent=risk?`Ilustrasi level, bukan order · SL ${px(risk.stopCandidate)} · TP ${px(risk.targetCandidate)} · R:R ${nm(risk.rr,1)}. Belum termasuk biaya.`:'Belum ada setup lengkap untuk ilustrasi TP/SL.';$('issues').textContent=d.issues?.length?'Catatan API: '+d.issues.join(' | '):'Data read-only. Belum divalidasi backtest.';const oi=d.openInterest;const fields=[['OI 5m',oi.available?pc(oi.delta5mPct,3):'N/A'],['OI 15m',oi.available?pc(oi.delta15mPct,3):'N/A'],['OI 60m',oi.available?pc(oi.delta60mPct,3):'N/A'],['Funding',pc(d.fundingRatePct,4)],['EMA 200 · 1H',px(d.indicators['1h'].ema200)],['EMA 200 · 4H',px(d.indicators['4h'].ema200)],['EMA 21 · 15m',px(d.indicators['15m'].ema21)],['RSI 15m',nm(d.indicators['15m'].rsi14,1)],['VWAP UTC',px(d.vwap.value)],['MACD hist 5m',nm(d.indicators['5m'].macdHistogram,6)],['Rel. Volume 5m',nm(d.indicators['5m'].volumeRatio)+'×'],['ATR 5m',px(d.indicators['5m'].atr14)],['Taker buy share',pc(d.indicators['5m'].takerBuySharePct,1)],['Regime',d.analysis.trend1h+'/'+d.analysis.trend4h],['Mark price',px(d.markPrice)],['Open interest value',oi.available?('$'+nm((oi.notionalUSDT||0)/1e6,1)+'M'):'N/A']];const box=$('detailData');box.replaceChildren();for(const [label,val] of fields){const b=el('div',undefined,'mini-stat');b.append(el('span',label),el('strong',val));box.append(b)}plot(d.chart5m)}
async function openDetail(symbol){detailId=symbol;const token=++detailToken;$('detail').classList.add('open');$('detailSymbol').textContent=symbol+' · loading…';err('detailError','');$('detail').scrollIntoView({behavior:'smooth',block:'start'});try{const r=await fetch('/api/snapshot?symbol='+encodeURIComponent(symbol),{cache:'no-store'});const data=await r.json();if(!r.ok)throw Error(data.error||'Gagal mengambil detail');if(token===detailToken){$('detailSymbol').textContent=symbol;$('detailSymbol').append(assetTag({symbol}));renderDetail(data)}}catch(e){if(token===detailToken){$('detailSymbol').textContent=symbol;err('detailError',e.message)}}}
async function loadHistory(){const box=$('historyRows');if(!box)return;box.textContent='Mengambil riwayat…';try{const resp=await fetch('/api/events',{cache:'no-store'});if(!resp.ok)throw Error('API error');const data=await resp.json();const selected=$('historyFilter')?.value||'ALL';const events=(data.events||[]).filter(e=>selected==='ALL'||(selected==='UP'||selected==='DOWN'?e.status==='REACHED'&&e.direction===selected:selected==='PENDING'?e.status==='PENDING':!['PENDING','REACHED'].includes(e.status))).slice(0,30);box.replaceChildren();if(!events.length){box.textContent='Belum ada event tersimpan.';return}for(const e of events){const reason=e.status==='REACHED'?'Target tercapai':e.endReason==='STOP_HIT'?'Stop indikatif tersentuh':e.endReason==='RANK_REPLACED'?'Tergeser skor lain':e.endReason?.startsWith('TIMEOUT')?'Waktu habis':e.status==='PENDING'?'Sedang dipantau':e.endReason||'Selesai';const d=el('div',undefined,'history-item');const name=el('strong',e.symbol+' · '+(e.direction==='UP'?'NAIK':'TURUN'));name.append(assetTag(e));d.append(name,el('span',e.status+' · '+reason+' · '+tm(e.startedAt)+' WIB · harga sinyal '+px(e.baselinePrice)+' · skor awal '+nm(e.initialScore,0)+' · gerak terakhir '+pc(e.currentMarketPct)));box.append(d)}}catch(e){box.textContent='Gagal memuat riwayat: '+e.message}}
$('historyToggle')?.addEventListener('click',()=>{const box=$('historyRows');const open=box.hidden;box.hidden=!open;if(open)loadHistory()});
document.querySelectorAll('[data-category]').forEach(b=>b.addEventListener('click',()=>categorySwitch(b.dataset.category)));
$('allBtn').addEventListener('click',()=>categorySwitch('ALL'));$('search').addEventListener('input',renderRows);$('sort').addEventListener('change',renderRows);$('refresh').addEventListener('click',()=>poll(true));$('mode').addEventListener('change',()=>{updateModeUI();poll()});$('turnover').addEventListener('change',()=>poll());$('minDisplay').addEventListener('change',()=>{if(state){const rows=visibleRows(state.rows||[]);countPanels(rows);hotMovers(rows);renderRows()}});updateModeUI();$('closeDetail').addEventListener('click',()=>{$('detail').classList.remove('open');detailToken++;detailId=null});poll();connectLocalEvents();$('historyFilter')?.addEventListener('change',()=>{if(!$('historyRows').hidden)loadHistory()});setInterval(()=>poll(),5000);pollMovement();setInterval(pollMovement,5000);
async function loadHybridTrialValidation(){
  const panel=$('hybridTrialPanel'),status=$('hybridTrialStatus');
  if(!panel||!status)return;
  const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),3000);
  try{
    const r=await fetch('/api/hybrid-v3-validation',{cache:'no-store',signal:ctl.signal});
    if(!r.ok)throw Error('validation unavailable');
    const d=await r.json();
    if(!d.available||d.mode!=='HISTORICAL_DIAGNOSTIC'||d.signalAvailable!==false)return;
    status.textContent=`${d.ok}/${d.observations} OK (${d.coveragePct.toFixed(2)}%) · ${d.planned} pair · ${d.cycles} siklus · ${new Date(d.finishedAt).toLocaleString('id-ID',{timeZone:'Asia/Jakarta'})} WIB · ${d.sourceCommit.slice(0,7)}. Sinyal live tetap memakai engine aktif yang tertera pada dashboard, bukan hasil trial V3.`;
    panel.hidden=false;panel.style.display='flex';
  }catch(e){/* optional historical diagnostic must never block live scanner */}
  finally{clearTimeout(timer)}
}
loadHybridTrialValidation();
if('serviceWorker' in navigator&&location.protocol==='https:')navigator.serviceWorker.register('/sw.js').catch(()=>{});
