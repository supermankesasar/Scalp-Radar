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
function categorySwitch(c){
 active=c;
 document.querySelectorAll('[data-category]').forEach(z=>{
  const chosen=z.dataset.category===c;z.classList.toggle('active',chosen);z.setAttribute('aria-pressed',String(chosen));
 });
 const all=$('allBtn');all.classList.toggle('active',c==='ALL');all.setAttribute('aria-pressed',String(c==='ALL'));
 $('signalResultsTitle').textContent=c==='ALL'?'Semua sinyal':LABEL[c]||'Hasil sinyal';
 renderRows();
 // If filters consume the remaining viewport, reveal the result section on the
 // actual category click. The background scan must never move the page.
 const section=$('signalResults'),rows=$('rows');
 if(section&&rows&&rows.getBoundingClientRect().top>window.innerHeight-80){
  const reduced=window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  section.scrollIntoView({block:'start',behavior:reduced?'instant':'smooth'});
 }
}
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
 addCell(tr,'Vol 5m',Number.isFinite(r.relVolume5m)?nm(r.relVolume5m,2)+'×':'—','weight');addCell(tr,'OI 15m',pc(r.oi15mPct),'weight');addCell(tr,'Tren',`${r.trend1h?.slice(0,4)||'?'} / ${r.trend4h?.slice(0,4)||'?'}`,'weight');const score=addCell(tr,'Skor');score.append(el('span',String((ev?ev.lastScore:r.score)??'\u2014'),'score'));addCell(tr,'','Detail ↗','view');tr.addEventListener('click',()=>openDetail(r.symbol));tr.addEventListener('keydown',e=>{if(e.key==='Enter')openDetail(r.symbol)});body.append(tr)}$('countNote').textContent=filtered.length+' tampil · '+rows.length+' pair berhasil dipantau'}
let liveSource=null,liveAt=0;
function renderTop(signals,source,at){
 const box=$('topLiveCards'),status=$('topLiveStatus');if(!box||!status)return;
 box.replaceChildren();status.textContent=source+' · '+tm(at)+' WIB';
 const list=(signals||[]).filter(e=>e.status==='PENDING'&&e.setupActive&&Number.isFinite(e.lastSeen)&&Date.now()-e.lastSeen<=8*60000&&e.lastSeen<=Date.now()).slice(0,3);
 if(!list.length){box.append(el('p','Tidak ada sinyal aktif segar.','tiny'));return}
 for(const e of list){
  const up=e.direction==='UP',card=el('button',undefined,'live-card '+(up?'rise':'fall'));
  card.type='button';card.setAttribute('aria-label','Lihat detail '+e.symbol+' - '+(up?'Potensi naik':'Potensi turun'));
  card.addEventListener('click',()=>openDetail(e.symbol));
  const head=el('span',undefined,'live-card-head'),identity=el('span',undefined,'live-card-identity');
  const symbol=el('strong',e.symbol,'live-symbol'),tags=el('span',undefined,'live-tags');
  tags.append(assetTag(e));identity.append(symbol,tags);
  head.append(identity,el('span',up?'POTENSI NAIK':'POTENSI TURUN','chip '+(up?'POTENSI_NAIK':'POTENSI_TURUN')));
  const metric=(label,value,cls='')=>{
   const m=el('span',undefined,'live-metric');
   m.append(el('span',label,'live-label'),el('strong',value,cls));return m;
  };
  const body=el('span',undefined,'live-card-body');
  body.append(metric('Skor',nm(e.lastScore,0),'live-score '+(up?'up':'down')),
   metric('Gerak sejak sinyal',pc(e.currentMarketPct),'live-change '+dir(e.currentMarketPct)));
  const prices=el('span',undefined,'live-prices');
  prices.append(metric('Harga sinyal',px(e.baselinePrice)),metric('Harga terakhir',px(e.lastPrice)));
  const foot=el('span',undefined,'live-card-foot');
  foot.append(el('span',e.filterId||'Heuristik'),el('span',relTime(e.lastSeen)));
  card.append(head,body,prices,foot);box.append(card);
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
// Coin detail. The inspected bar is historical, the indicator cards always use the latest close.
const periods={'1m':60000,'5m':300000,'15m':900000,'1h':3600000,'4h':14400000};
let detailView=null;
function chartBars(d,tf){
 const bars=tf==='5m'?d.chart5m:d.charts?.[tf];
 return (bars||[]).filter(c=>[c.t,c.open,c.high,c.low,c.close].every(Number.isFinite)&&
  c.low>0&&c.low<=Math.min(c.open,c.close)&&c.high>=Math.max(c.open,c.close)&&
  c.t+periods[tf]-1===c.closeTime&&c.closeTime<d.generatedAt);
}
function pressure(bar){
 const q=bar?.quoteVolume,b=bar?.takerBuyQuote;
 if(!Number.isFinite(q)||!Number.isFinite(b)||q<=0||b<0||b>q)return null;
 return {net:2*b-q,buy:b,sell:q-b,share:100*b/q};
}
function quoteLabel(q){
 if(!Number.isFinite(q))return '—';
 return (q<0?'-':'')+nm(Math.abs(q),Math.abs(q)<.01&&q!==0?6:2)+' USDT';
}
function control(label,pressed,action){
 const b=el('button',label);
 b.type='button';
 if(pressed!==null)b.setAttribute('aria-pressed',String(pressed));
 b.addEventListener('click',action);
 return b;
}
// The detail WATCH setup is independent of the R08 ranked signal.
// Never manufacture levels for WAIT or draw today's setup as a historical signal.
function detailPlan(d){
 const status=d.analysis?.status,r=d.analysis?.riskIllustration;
 const side=status==='WATCH LONG'?'LONG':status==='WATCH SHORT'?'SHORT':null;
 if(!side||!r||(r.direction&&r.direction!==side))return null;
 const entry=r.referenceClose,tp=r.targetCandidate,sl=r.stopCandidate,sign=side==='LONG'?1:-1;
 if(![entry,tp,sl].every(v=>Number.isFinite(v)&&v>0)||
    !(sign*(tp-entry)>0&&sign*(entry-sl)>0))return null;
 const riskPct=Math.abs(entry-sl)/entry*100,rewardPct=Math.abs(tp-entry)/entry*100,rr=rewardPct/riskPct;
 if(![riskPct,rewardPct,rr].every(v=>Number.isFinite(v)&&v>0))return null;
 const quote=Number.isFinite(d.lastPrice)&&d.lastPrice>0?d.lastPrice:null;
 const outside=quote!==null&&(quote<=Math.min(sl,tp)||quote>=Math.max(sl,tp));
 return {side,entry,tp,sl,riskPct,rewardPct,rr,quote,outside};
}
function levelPrice(v){return Number.isFinite(v)?v.toLocaleString('en-US',{maximumSignificantDigits:10,useGrouping:false}):'-'}
function renderPlan(d){
 const box=$('levels'),p=detailPlan(d);
 box.replaceChildren();
 const title=el('div',undefined,'plan-title');
 title.append(el('h3','Rencana entry'),el('strong',p&&!p.outside?'WATCH '+p.side:'WAIT',p&&!p.outside?(p.side==='LONG'?'up':'down'):'flat'));
 box.append(title);
 if(!p){
  box.append(el('p','Setup detail belum lengkap atau level tidak valid. Tidak ada entry, TP atau SL.','detail-help'));
  return;
 }
 const grid=el('div',undefined,'plan-grid');
 for(const [label,value,sub,cls] of [
  ['Entry acuan',p.entry,'Close 5m','plan-entry'],
  ['Take Profit',p.tp,pc(p.rewardPct)+' bruto','plan-tp'],
  ['Stop Loss',p.sl,pc(-p.riskPct)+' bruto','plan-sl']
 ]){
  const card=el('div',undefined,'plan-tile '+cls);
  card.append(el('span',label),el('strong',levelPrice(value)),el('small',sub));grid.append(card);
 }
 box.append(grid,el('p','R:R bruto 1 : '+nm(p.rr,2)+'  |  USDT  |  Acuan '+tm(d.indicators['5m'].time+1)+' WIB','plan-rr'));
 const quoteNote=p.outside?'WAIT: harga snapshot berada di luar batas TP/SL. Level lama tidak aktif.':
  p.quote===null?'Harga terakhir tidak tersedia. Level hanya ilustrasi.':
  'Harga snapshot '+levelPrice(p.quote)+' ('+pc(100*(p.quote/p.entry-1))+' dari entry). Entry adalah harga acuan, bukan harga market.';
 box.append(el('p',quoteNote,p.outside?'plan-alert':'detail-help'),
  el('p','Setup detail 5m terpisah dari R08; SL 1.5 ATR, TP 1.5 kali risiko. Belum diuji, belum termasuk biaya/slippage atau tick size. Buka ulang detail untuk snapshot baru.','detail-help'));
}
function plot(){
 const svg=$('chart'),tools=$('chartTools'),info=$('chartInfo');
 const {data,tf,offset,zoom,showEma,showPlan}=detailView,all=chartBars(data,tf),step=periods[tf];
 const p=detailPlan(data);
 const w=Math.max(296,Math.round(svg.getBoundingClientRect().width)||620),h=w<470?280:330;
 const right=w-88,top=18,bottom=h-91,base=h-26;
 const count=Math.max(10,Math.min(120,Math.floor((right-8)/[5,8,13,20][zoom])));
 const end=all.length-Math.min(offset,Math.max(0,all.length-count)),start=Math.max(0,end-count);
 const bars=all.slice(start,end);
 function refresh(next,back){
  detailView.tf=next;detailView.offset=back;plot();renderIndicators();
 }
 tools.replaceChildren();
 for(const k of Object.keys(periods)){
  const b=control(k,k===tf,()=>refresh(k,0));b.disabled=!chartBars(data,k).length;
  if(b.disabled)b.title='Candle belum tersedia';
  tools.append(b);
 }
 const emaButton=control('EMA 21',showEma,()=>{detailView.showEma=!showEma;plot()});
 emaButton.className='ema-switch';
 tools.append(emaButton);
 const planButton=control('Entry / TP / SL',showPlan&&!!p&&!p.outside,()=>{detailView.showPlan=!showPlan;plot()});
 planButton.disabled=!p||p.outside;
 planButton.className='plan-switch';
 tools.append(planButton);
 for(const delta of [-1,1]){
  const b=control(delta<0?'−':'+',null,()=>{detailView.zoom+=delta;plot()});
  b.setAttribute('aria-label',delta<0?'Perkecil candle':'Perbesar candle');
  b.disabled=zoom+delta<0||zoom+delta>3;
  tools.append(b);
 }
 const prev=control('‹',null,()=>refresh(tf,all.length-end+Math.floor(count*.7)));
 const next=control('›',null,()=>refresh(tf,Math.max(0,all.length-end-Math.floor(count*.7))));
 const latest=control('Kini',null,()=>refresh(tf,0));
 prev.className='page-start';prev.disabled=start===0;next.disabled=latest.disabled=end===all.length;
 prev.setAttribute('aria-label','Candle lebih lama');next.setAttribute('aria-label','Candle lebih baru');
 tools.append(prev,next,latest);
 svg.replaceChildren();info.replaceChildren();
 svg.onpointermove=svg.onpointerdown=svg.onpointerleave=svg.onkeydown=null;
 $('chartWindow').textContent=bars.length?tf+' · '+(start+1)+'–'+end+' / '+all.length+' candle':'';
 $('chartNote').textContent='';
 if(!bars.length){info.textContent='Candle belum tersedia.';return}
 svg.setAttribute('viewBox','0 0 '+w+' '+h);
 svg.setAttribute('aria-label','Candlestick '+tf+' dan volume USDT. Gunakan panah kiri dan kanan untuk membaca harga.');
 const averages=showEma?bars.map(c=>c.ema21).filter(Number.isFinite):[];
 const overlay=showPlan&&p&&!p.outside&&end===all.length?p:null;
 const priceLevels=overlay?[overlay.entry,overlay.tp,overlay.sl]:[];
 const low=Math.min(...bars.map(c=>c.low),...averages,...priceLevels),high=Math.max(...bars.map(c=>c.high),...averages,...priceLevels);
 const range=Math.max(high-low,high*.00001),mid=(high+low)/2;
 const vmax=Math.max(1,...bars.map(c=>Number.isFinite(c.quoteVolume)?c.quoteVolume:0));
 const gaps=[],slots=[];
 let n=0;
 bars.forEach((c,i)=>{
  if(i&&c.t-bars[i-1].t!==step)gaps.push(n++);
  slots.push(n++);
 });
 const dx=(right-8)/Math.max(10,n),width=Math.min(13,dx*.7);
 const x=slot=>right-(n-slot-.5)*dx,y=v=>(top+bottom)/2-(v-mid)*(bottom-top)/range;
 const digits=Math.min(12,Math.max(2,Math.ceil(-Math.log10(range/4))+1));
 function add(tag,attrs,txt){
  const node=document.createElementNS('http://www.w3.org/2000/svg',tag);
  for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);
  if(txt!==undefined)node.textContent=txt;
  svg.append(node);return node;
 }
 function line(x1,y1,x2,y2,cls){return add('line',{x1,y1,x2,y2,class:cls})}
 const last=bars.at(-1),lastY=y(last.close),lastColor=dir(last.close-last.open);
 if(overlay){
  for(const [value,cls] of [[overlay.tp,'plan-tp'],[overlay.sl,'plan-sl']]){
   add('rect',{x:6,y:Math.min(y(value),y(overlay.entry)),width:right-6,
    height:Math.abs(y(value)-y(overlay.entry)),class:'plan-zone '+cls});
  }
 }
 for(let j=0;j<=4;j++){
  const value=mid+range*(.5-j/4),cy=y(value);
  line(6,cy,right,cy,'gridline');
  if(Math.abs(cy-lastY)>16)add('text',{x:right+5,y:cy+4},nm(value,digits));
 }
 line(6,base,right,base,'gridline');
 for(const g of gaps){
  line(x(g),top,x(g),base,'cursor');add('text',{x:x(g),y:11,'text-anchor':'middle'},'!');
 }
 let nextTick=0;
 const fmt=new Intl.DateTimeFormat('id-ID',tf==='4h'?{timeZone:'Asia/Jakarta',day:'2-digit',month:'short'}:
  {timeZone:'Asia/Jakarta',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
 bars.forEach((c,i)=>{
  const cx=x(slots[i]),color=dir(c.close-c.open),a=y(c.open),b=y(c.close);
  line(cx,y(c.high),cx,y(c.low),'wick '+color);
  add('rect',{class:'body '+color,x:cx-width/2,y:Math.min(a,b),width,height:Math.max(1.4,Math.abs(b-a)),fill:'currentColor'});
  if(Number.isFinite(c.quoteVolume)&&c.quoteVolume>0){
   const vol=48*c.quoteVolume/vmax;
   add('rect',{class:'volume '+color,x:cx-width/2,y:base-vol,width,height:vol,fill:'currentColor',opacity:.55});
  }
  if(cx>=nextTick){
   add('text',{x:Math.max(cx,23),y:h-8,'text-anchor':'middle'},fmt.format(c.t));
   nextTick=cx+Math.max(60,right/5);
  }
 });
 if(showEma){
  for(let i=1;i<bars.length;i++){
   const prev=bars[i-1],cur=bars[i];
   if(cur.t-prev.t===step&&Number.isFinite(prev.ema21)&&Number.isFinite(cur.ema21))
    line(x(slots[i-1]),y(prev.ema21),x(slots[i]),y(cur.ema21),'ema-line');
  }
 }
 // Keep badge labels separate even when levels lie within a few pixels.
 if(overlay){
  const labels=[
   ['TP',overlay.tp,'plan-tp'],['ENTRY',overlay.entry,'plan-entry'],['SL',overlay.sl,'plan-sl']
  ].map(([label,price,cls])=>({label,price,cls,raw:y(price)})).sort((a,b)=>a.raw-b.raw);
  const gap=19,minY=top+8,maxY=bottom-8;
  let nextY=minY;
  for(const l of labels){l.labelY=Math.max(nextY,Math.min(maxY,l.raw));nextY=l.labelY+gap}
  if(labels.at(-1).labelY>maxY){
   labels.at(-1).labelY=maxY;
   for(let j=labels.length-2;j>=0;j--)labels[j].labelY=Math.min(labels[j].labelY,labels[j+1].labelY-gap);
  }
  for(const l of labels){
   const label=l.label+' '+levelPrice(l.price),badgeW=Math.min(right-12,Math.max(44,label.length*6.3+12));
   line(6,l.raw,right,l.raw,'plan-line '+l.cls);
   if(Math.abs(l.labelY-l.raw)>1)line(9,l.raw,9,l.labelY,'plan-line '+l.cls);
   add('rect',{x:9,y:l.labelY-8,width:badgeW,height:16,rx:3,class:'plan-badge'});
   add('text',{x:14,y:l.labelY+3,class:'plan-label '+l.cls},label);
  }
 }
 add('text',{x:right+5,y:base},'Vol · USDT');
 add('rect',{x:right,y:lastY-10,width:88,height:20,rx:4,fill:'currentColor',class:lastColor});
 add('text',{x:right+44,y:lastY+4,class:'last-label','text-anchor':'middle'},nm(last.close,digits));
 const cursor=line(0,top,0,base,'cursor');
 const cross=line(6,top,right,top,'cursor');
 let selected=-1;
 function inspect(i){
  if(i===selected)return;
  selected=i;
  const c=bars[i],cx=x(slots[i]);
  cursor.setAttribute('x1',cx);cursor.setAttribute('x2',cx);
  cross.setAttribute('y1',y(c.close));cross.setAttribute('y2',y(c.close));
  info.replaceChildren();
  info.append(el('b',tm(c.t)+' WIB · '+pc(100*(c.close/c.open-1)),dir(c.close-c.open)));
  for(const [label,val] of [['O',c.open],['H',c.high],['L',c.low],['C',c.close]])info.append(el('span',label+' '+px(val)));
  info.append(el('span','Vol '+quoteLabel(c.quoteVolume)));
  if(showEma)info.append(el('span','EMA 21 '+px(c.ema21),'ema-value'));
 }
 svg.onpointermove=svg.onpointerdown=e=>{
  const rect=svg.getBoundingClientRect(),at=(e.clientX-rect.left)*w/rect.width;
  const i=slots.reduce((best,s,j)=>Math.abs(x(s)-at)<Math.abs(x(slots[best])-at)?j:best,0);
  inspect(i);
 };
 svg.onpointerleave=e=>{if(e.pointerType==='mouse')inspect(bars.length-1)};
 svg.onkeydown=e=>{
  if(e.key==='ArrowLeft'||e.key==='ArrowRight'){
   e.preventDefault();inspect(Math.max(0,Math.min(bars.length-1,selected+(e.key==='ArrowLeft'?-1:1))));
  }
 };
 inspect(bars.length-1);
 $('chartNote').textContent='Candle tertutup · jam buka WIB. Sentuh atau arahkan kursor untuk membaca harga.'+
  (gaps.length?' Tanda ! menunjukkan jeda data.':'')+(end<all.length?' Menampilkan riwayat. Indikator tetap terkini.':'')+
  (overlay?' Garis entry, TP, SL adalah acuan setup 5m saat snapshot; bukan sinyal historis.':'');
}
function renderIndicators(){
 const {data:d,tf,filter}=detailView,oi=d.openInterest,a=d.analysis,ind=d.indicators;
 const bar=chartBars(d,tf).at(-1),flow=bar?.closeTime===ind[tf].time?pressure(bar):null;
 const card=$('flowCard'),color=dir(flow?.net);
 $('flowHeading').textContent='Arus transaksi · '+tf+' · tutup '+tm(bar?.closeTime+1)+' WIB';
 card.replaceChildren();
 const title=el('div',undefined,'flow-title');
 title.append(el('b',color==='up'?'▲ Beli dominan · Long':color==='down'?'▼ Jual dominan · Short':flow?'Seimbang':'Belum tersedia',color),
  el('strong',(flow?.net>0?'+':'')+quoteLabel(flow?.net),color));
 card.append(title);
 if(flow){
  const track=el('div',undefined,'flow-bar'),buy=el('i');
  buy.style.width=flow.share+'%';track.append(buy);
  card.append(track,el('span','Beli agresif '+nm(flow.share,1)+'%  ·  Jual agresif '+nm(100-flow.share,1)+'%'));
 }
 const compare=(v,ref)=>Number.isFinite(v)&&Number.isFinite(ref)?v-ref:null;
 const fields=[
  ['Selisih taker '+tf,quoteLabel(flow?.net),flow?.net],
  ['Porsi beli '+tf,flow?nm(flow.share,1)+'%':'—',flow?.net],
  ['MACD hist '+tf,nm(ind[tf].macdHistogram,8),ind[tf].macdHistogram],
  ['EMA 21 · '+tf,px(ind[tf].ema21),compare(ind[tf].close,ind[tf].ema21)],
  ['RSI · '+tf,nm(ind[tf].rsi14,1),rsiBias(ind[tf].rsi14)],
  ['VWAP UTC · 5m',px(d.vwap.value),compare(ind['5m'].close,d.vwap.value)],
  ...['1h','4h'].map(k=>['EMA 200 · '+k,px(ind[k].ema200),compare(ind[k].close,ind[k].ema200)]),
  ['Tren 1h / 4h',a.trend1h+' / '+a.trend4h,a.marketRegime==='BULLISH'?1:a.marketRegime==='BEARISH'?-1:0],
  ['Vol relatif '+tf,Number.isFinite(ind[tf].volumeRatio)?nm(ind[tf].volumeRatio)+'×':'—'],
  ['ATR '+tf,px(ind[tf].atr14)],
  ['Mark price',px(d.markPrice)],
  ...['5m','15m','60m'].map(k=>['OI '+k,oi.available?pc(oi['delta'+k+'Pct'],3):'—']),
  ['Funding',pc(d.fundingRatePct,4)],
  ['Nilai OI',oi.available&&Number.isFinite(oi.notionalUSDT)?'$'+nm(oi.notionalUSDT/1e6,2)+'M':'—']
 ];
 if(tf!=='15m')fields.push(['EMA 21 · 15m',px(ind['15m'].ema21),compare(ind['15m'].close,ind['15m'].ema21)],
  ['RSI · 15m',nm(ind['15m'].rsi14,1),rsiBias(ind['15m'].rsi14)]);
 const box=$('detailData'),tools=$('directionTools');
 tools.replaceChildren();box.replaceChildren();
 const labels={all:'Semua',up:'▲ Long',down:'▼ Short',flat:'Netral'};
 for(const [key,label] of Object.entries(labels)){
  const button=control(label,filter===key,()=>{detailView.filter=key;renderIndicators()});
  if(key==='up'||key==='down')button.className=key;
  tools.append(button);
 }
 for(const [label,value,measure] of fields){
  const side=dir(measure);
  if(filter!=='all'&&filter!==side)continue;
  const stat=el('div',undefined,'mini-stat '+side);
  stat.append(el('span',label),el('strong',value),el('small',value==='—'?'Data belum ada':labels[side]));
  box.append(stat);
 }
 if(!box.children.length)box.append(el('span','Tidak ada indikator searah.','tiny'));
}
function rsiBias(value){
 return Number.isFinite(value)&&value>=30&&value<=70?value-50:null;
}
function renderDetail(d){
 detailView={data:d,tf:'5m',offset:0,filter:'all',zoom:1,showEma:true,showPlan:true};
 $('detailGrid').hidden=false;
 $('detailTime').textContent='Penutupan 5m terakhir '+tm(d.indicators['5m'].time+1)+' WIB';
 $('priceDetail').textContent=px(d.lastPrice??d.indicators['5m'].close)+' USDT';
 $('statusDetail').className=d.analysis.status==='WATCH LONG'?'up':d.analysis.status==='WATCH SHORT'?'down':'';
 $('statusDetail').textContent=d.analysis.status+' · '+d.analysis.marketRegime+' · analisis 5m';
 const ul=$('reasons');ul.replaceChildren();
 for(const line of d.analysis.reasons)ul.append(el('li',line));
 renderPlan(d);
 $('issues').textContent=d.issues?.length?'Catatan API · '+d.issues.join(' | '):'Data read-only. Belum divalidasi backtest.';
 plot();renderIndicators();
}
async function openDetail(symbol){
 detailId=symbol;detailView=null;
 const token=++detailToken;
 $('detailGrid').hidden=true;
 $('detailTime').textContent='';
 $('detail').classList.add('open');
 $('detailSymbol').textContent=symbol+' · memuat…';
 err('detailError','');
 $('detail').scrollIntoView({behavior:'smooth',block:'start'});
 try{
  const r=await fetch('/api/snapshot?symbol='+encodeURIComponent(symbol),{cache:'no-store'});
  const data=await r.json();
  if(!r.ok)throw Error(data.error||'Gagal mengambil detail');
  if(token===detailToken){
   $('detailSymbol').textContent=symbol;
   $('detailSymbol').append(assetTag({symbol}));renderDetail(data);
  }
 }catch(e){
  if(token===detailToken){
   detailView=null;$('detailGrid').hidden=true;
   $('detailSymbol').textContent=symbol;err('detailError',e.message);
  }
 }
}
window.addEventListener('resize',()=>{if(detailView&&detailId)plot()});
async function loadHistory(){const box=$('historyRows');if(!box)return;box.textContent='Mengambil riwayat…';try{const resp=await fetch('/api/events',{cache:'no-store'});if(!resp.ok)throw Error('API error');const data=await resp.json();const selected=$('historyFilter')?.value||'ALL';const events=(data.events||[]).filter(e=>selected==='ALL'||(selected==='UP'||selected==='DOWN'?e.status==='REACHED'&&e.direction===selected:selected==='PENDING'?e.status==='PENDING':!['PENDING','REACHED'].includes(e.status))).slice(0,30);box.replaceChildren();if(!events.length){box.textContent='Belum ada event tersimpan.';return}for(const e of events){const reason=e.status==='REACHED'?'Target tercapai':e.endReason==='STOP_HIT'?'Stop indikatif tersentuh':e.endReason==='RANK_REPLACED'?'Tergeser skor lain':e.endReason?.startsWith('TIMEOUT')?'Waktu habis':e.status==='PENDING'?'Sedang dipantau':e.endReason||'Selesai';const d=el('div',undefined,'history-item');const name=el('strong',e.symbol+' · '+(e.direction==='UP'?'NAIK':'TURUN'));name.append(assetTag(e));d.append(name,el('span',e.status+' · '+reason+' · '+tm(e.startedAt)+' WIB · harga sinyal '+px(e.baselinePrice)+' · skor awal '+nm(e.initialScore,0)+' · gerak terakhir '+pc(e.currentMarketPct)));box.append(d)}}catch(e){box.textContent='Gagal memuat riwayat: '+e.message}}
$('historyToggle')?.addEventListener('click',()=>{const box=$('historyRows');const open=box.hidden;box.hidden=!open;if(open)loadHistory()});
document.querySelectorAll('[data-category]').forEach(b=>b.addEventListener('click',()=>categorySwitch(b.dataset.category)));
$('allBtn').addEventListener('click',()=>categorySwitch('ALL'));$('search').addEventListener('input',renderRows);$('sort').addEventListener('change',renderRows);$('refresh').addEventListener('click',()=>poll(true));$('mode').addEventListener('change',()=>{updateModeUI();poll()});$('turnover').addEventListener('change',()=>poll());$('minDisplay').addEventListener('change',()=>{if(state){const rows=visibleRows(state.rows||[]);countPanels(rows);hotMovers(rows);renderRows()}});updateModeUI();$('closeDetail').addEventListener('click',()=>{$('detail').classList.remove('open');detailToken++;detailId=null;detailView=null});poll();connectLocalEvents();$('historyFilter')?.addEventListener('change',()=>{if(!$('historyRows').hidden)loadHistory()});setInterval(()=>poll(),5000);pollMovement();setInterval(pollMovement,5000);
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
