'use strict';
const $=id=>document.getElementById(id);
const nativePipeline=document.body?.dataset?.pipeline==='native';
const monotonic=()=>globalThis.performance?.now?.()??Date.now();
let serverClock=null;
function serverNow(){
 return serverClock?Math.ceil(serverClock.at+monotonic()-serverClock.local):Date.now();
}
function syncClock(stamp,start){
 const local=monotonic(),rtt=Math.max(0,local-start);
 // Upper bound on response age. Never extend an entry by assuming symmetric latency.
 serverClock=Number.isFinite(stamp)?{at:stamp+rtt,local,rtt}:null;
}
const LABEL={POTENSI_NAIK:'Potensi naik',SUDAH_NAIK:'Sudah naik',POTENSI_TURUN:'Potensi turun',SUDAH_TURUN:'Sudah turun',NETRAL:'Netral'};
const keys=['POTENSI_NAIK','SUDAH_NAIK','POTENSI_TURUN','SUDAH_TURUN'];
const nm=(v,d=2)=>typeof v==='number'&&Number.isFinite(v)?v.toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d}):'—';
const pc=(v,d=2)=>typeof v==='number'&&Number.isFinite(v)?(v>0?'+':'')+nm(v,d)+'%':'—';
const px=v=>typeof v==='number'&&Number.isFinite(v)?nm(v,v>=100?2:v>=1?4:v>=.01?5:8):'—';
const tm=t=>t?new Date(t).toLocaleString('id-ID',{timeZone:'Asia/Jakarta',day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'}):'—';
const relTime=t=>{if(!t)return '—';const min=Math.max(0,Math.floor((serverNow()-t)/60000));return min<60?min+'m lalu':min<1440?Math.floor(min/60)+'j '+min%60+'m lalu':Math.floor(min/1440)+'h lalu'};
const dir=v=>!Number.isFinite(v)?'flat':v>0?'up':v<0?'down':'flat';
function volumeChangeText(v){
 return Number.isFinite(v)?(v>0?'↑':v<0?'↓':'→')+' '+nm(Math.abs(v),1)+'%':'—';
}
function paperRoiText(p){
 if(!p?.leverage)return '';
 const parts=['Skenario '+p.leverage+'x'];
 if(Number.isFinite(p.targetROI))parts.push('TP ROI +'+nm(p.targetROI,1)+'%');
 if(Number.isFinite(p.minTargetROI))parts.push('Min +'+nm(p.minTargetROI,0)+'%');
 parts.push('SL ROI -'+nm(p.stopROI,0)+'%','sebelum biaya');
 return parts.join(' · ');
}
let active='ALL', state=null, dashboardPreset=null, scanRequest=null, detailToken=0, detailId=null, inspection=null, overlayKind='atr';
let scannerOnline=false,scanResponseAt=0,topSnapshot=null;
const modeLabel=m=>({all:'ALL PAIRS',liquid:'LIQUID',top80:'TOP 80'}[m]||m);
function visibleRows(rows){
 const mode=$('mode').value,paper=state?.engine==='paper';
 const min=Math.max(Number($('minDisplay').value),paper&&mode==='liquid'?Number($('turnover').value):0);
 const list=rows.filter(r=>(r.turnover24h||0)>=min);
 return paper&&mode==='top80'?list.filter(r=>Number.isFinite(r.turnover24h)).sort((a,b)=>b.turnover24h-a.turnover24h).slice(0,80):list;
}
function updateModeUI(){$('turnover').hidden=$('mode').value!=='liquid'}
function el(tag,txt,cls){const z=document.createElement(tag);if(txt!==undefined)z.textContent=txt;if(cls)z.className=cls;return z}
// Exchange metadata only; never infer stocks from symbol spelling.
const FRESHNESS={signalMs:480000,candleMs:480000,quoteMs:90000,scanMs:25000,chasePct:.30};
function elapsed(at,now=serverNow()){return Number.isFinite(at)&&at>0&&at<=now?now-at:null}
function ageText(ms){if(!Number.isFinite(ms))return '—';const sec=Math.floor(ms/1000),min=Math.floor(sec/60);return min<1?sec+'s':min<60?min+'m '+sec%60+'s':Math.floor(min/60)+'j '+min%60+'m'}
function isQuoteFresh(row,now=serverNow()){const age=elapsed(row?.quoteAt,now);return age!==null&&age<=FRESHNESS.quoteMs&&Number.isFinite(row?.livePrice)&&row.livePrice>0}
function scanConnected(now=serverNow()){const age=elapsed(scanResponseAt,now);return scannerOnline&&age!==null&&age<=FRESHNESS.scanMs}
function signalQuality(event,row,{present=true,now=serverNow(),connected=scanConnected(now)}={}){
 const age=elapsed(event?.startedAt,now),seen=elapsed(event?.lastSeen,now),quoteAge=elapsed(row?.quoteAt,now),candleAge=elapsed(row?.lastClosed5m,now);
 const quoteFresh=isQuoteFresh(row,now),sign=event?.direction==='UP'?1:event?.direction==='DOWN'?-1:0;
 const drift=quoteFresh&&sign&&Number.isFinite(event?.baselinePrice)&&event.baselinePrice>0?100*(row.livePrice/event.baselinePrice-1)*sign:null;
 const reasons=[];
 if(event?.paper){
  const done=event.status==='REACHED',ok=event.setupActive&&present&&connected&&!row?.stale&&now<Math.min(event.paper.next,event.validUntil??Infinity)&&quoteAge!==null&&quoteAge<10000;
  const group=done?'HISTORICAL':ok?'FRESH':!connected||row?.stale||quoteAge===null||quoteAge>=10000?'STALE':'LATE';
  return {group,code:group,label:done?'TP FIRST':ok?'FRESH':group==='STALE'?'DATA USANG':event.paper.invalidAt?'INVALID':'JANGAN KEJAR',age,seen,quoteAge,candleAge,drift,reasons:[event.paper.invalidReason||event.paper.state]};
 }
 if(event?.episode){
  const expired=now>=event.episode.expiresAt;
  const fresh=!expired&&present&&connected&&!row?.stale&&quoteAge!==null&&quoteAge<=10000&&seen!==null&&seen<=90000&&event.episode.freshness==='FRESH';
  return {code:expired?'EXPIRED':fresh?'FRESH':'STALE',group:fresh?'FRESH':'STALE',label:expired?'EXPIRED · JANGAN KEJAR':fresh?'RISET · FRESH':'TIDAK AKTIF',age,seen,quoteAge,candleAge,drift,reasons:[expired?'Batas entry 15 menit terlewati':'Simulasi berdasarkan harga acuan']};
 }
 if(event?.candidate){
  const fresh=connected&&!row?.stale&&seen!==null&&seen<=90000&&quoteFresh;
  return {code:fresh?'FRESH':'STALE',group:fresh?'FRESH':'STALE',label:fresh?'BIAS FRESH':'DATA USANG',age,seen,quoteAge,candleAge,drift:null,reasons:['Skor arah 3+3, bukan entry tervalidasi']};
 }
 if(!event)return {code:'NO_EVENT',group:'NO_EVENT',label:'TANPA EVENT',age,seen,quoteAge,candleAge,drift,reasons:['Belum ada event dipilih']};
 if(!present)reasons.push('Event tidak ada di payload terbaru');
 if(!connected)reasons.push('Scanner offline / respons terakhir usang');
 if(row?.stale||!row)reasons.push('Data teknikal tersimpan / tidak tersedia');
 if(age===null)reasons.push('Waktu sinyal belum valid');
 if(seen===null||seen>FRESHNESS.signalMs)reasons.push('Event tidak baru dipantau');
 if(candleAge===null||candleAge>FRESHNESS.candleMs)reasons.push('Close 5m tidak fresh');
 if(!quoteFresh)reasons.push('Quote tidak fresh (>90s / tidak tersedia)');
 if(drift===null)reasons.push('Drift searah tidak tersedia');
 const invalidData=reasons.length>0;
 let code,group,label;
 if(event.status!=='PENDING'){code=event.status==='REACHED'?'REACHED':'ENDED';group='HISTORICAL';label=code==='REACHED'?'TERCAPAI':'SELESAI';reasons.push('Level historis, bukan sinyal aktif')}
 else if(!present){code='STALE';group='STALE';label='DATA USANG'}
 else if(event.setupActive!==true){code='INACTIVE';group='LATE';label='NONAKTIF';reasons.push('Setup tidak aktif')}
 else if(age!==null&&age>=FRESHNESS.signalMs){code='EXPIRED';group='LATE';label='LEWAT WAKTU';reasons.push('Umur sinyal ≥8 menit')}
 else if(connected&&!row?.stale&&drift!==null&&drift>FRESHNESS.chasePct+1e-9){code='CHASE';group='LATE';label='JANGAN KEJAR';reasons.push('Harga sudah lari >0,30% searah')}
 else if(connected&&!row?.stale&&drift!==null&&Number.isFinite(event.stopPct)&&event.stopPct>0&&drift <= -event.stopPct+1e-9){code='ADVERSE';group='LATE';label='MELAWAN SETUP';reasons.push('Quote melewati stop indikatif; outcome tetap berdasar close 5m')}
 else if(invalidData||!Number.isFinite(event.stopPct)||event.stopPct<=0){code='STALE';group='STALE';label='DATA USANG';if(!Number.isFinite(event.stopPct)||event.stopPct<=0)reasons.push('Stop indikatif belum valid')}
 else{code='FRESH';group='FRESH';label='FRESH';reasons.push('Data memenuhi batas usia dan drift tampilan; bukan kepastian profit')}
 return {code,group,label,age,seen,quoteAge,candleAge,drift,reasons};
}
function qualityTitle(q){return q.reasons.join(' · ')+' | Umur sinyal '+ageText(q.age)+' | Quote '+ageText(q.quoteAge)+' | Close 5m '+ageText(q.candleAge)}
function freshnessBadge(q){const b=el('span',q.label,'freshness-badge '+q.group.toLowerCase());b.title=qualityTitle(q);return b}
function scoreBadge(v,q){
 const valid=Number.isFinite(v)&&v>=0&&v<=100,elite=valid&&v>=90&&q?.group==='FRESH';
 const tier=q?.group==='LATE'||q?.group==='STALE'?'caution':q?.group!=='FRESH'||!valid?'neutral':elite?'elite':v>=80?'high':v>=65?'mid':'neutral';
 const b=el('span',valid?String(v):'—','score score-badge '+tier);
 b.title='Skor heuristik, bukan probabilitas'+(q?' · '+qualityTitle(q):'');return b;
}
// Optional presentation payload. No formula, promotion, DB, or ranking change.
// A score is never inferred from an R8 score, raw indicators, another event or market.
const MTF_MODES={SCALPING:['1m','5m','15m'],SWING:['15m','1h','4h']};
function mtfMode(event){return typeof event?.mtfScore?.mode==='string'&&Object.hasOwn(MTF_MODES,event.mtfScore.mode)?event.mtfScore.mode:'SCALPING'}
function readMtfScore(event){
 const p=event?.mtfScore;
 if(!p||p.schema!==1||typeof p.version!=='string'||!p.version.trim()||!Object.hasOwn(MTF_MODES,p.mode)||
    p.symbol!==event.symbol||p.direction!==event.direction||(!['UP','DOWN'].includes(p.direction)&&!(p.direction==='NEUTRAL'&&p.average===50&&event.final===50))||
    !Number.isFinite(p.cutoff)||p.cutoff<=0||!Number.isFinite(event.lastSeen)||p.cutoff>event.lastSeen||p.cutoff>Date.now()||
    !p.frames||typeof p.frames!=='object')return null;
 const tfs=MTF_MODES[p.mode],frames=[];
 if(Object.keys(p.frames).length!==3)return null;
 let order=null;
 for(const tf of tfs){
  const f=p.frames[tf];
  if(!f||!Array.isArray(f.factors)||f.factors.length!==6)return null;
  const ids=new Set(),groups={PRIMARY:0,SECONDARY:0};
  let max=0,score=0;
  for(const item of f.factors){
   if(!item||typeof item.id!=='string'||!item.id||ids.has(item.id)||typeof item.label!=='string'||!item.label.trim()||
      !Object.hasOwn(groups,item.group)||!Number.isFinite(item.max)||item.max<=0||
      !Number.isFinite(item.points)||item.points<0||item.points>item.max)return null;
   ids.add(item.id);groups[item.group]++;max+=item.max;score+=item.points;
  }
  if(groups.PRIMARY!==3||groups.SECONDARY!==3||Math.abs(max-100)>1e-6||
     (f.score!==undefined&&(!Number.isFinite(f.score)||Math.abs(f.score-score)>1e-6)))return null;
  if(!order)order=f.factors.map(a=>({id:a.id,label:a.label,group:a.group}));
  else if(order.some(a=>!f.factors.some(b=>b.id===a.id&&b.group===a.group&&b.label===a.label)))return null;
  frames.push({tf,score,factors:f.factors});
 }
 const average=frames.reduce((sum,f)=>sum+f.score,0)/3;
 if(p.average!==undefined&&(!Number.isFinite(p.average)||Math.abs(p.average-average)>1e-6))return null;
 return {mode:p.mode,version:p.version,cutoff:p.cutoff,frames,average,order};
}
const mtfNumber=v=>Number.isFinite(v)?String(Math.round(v*100)/100):'—';
const mtfTf=tf=>tf==='1h'?'1H':tf==='4h'?'4H':tf;
function mtfStrip(event,model=readMtfScore(event)){
 const strip=el('span',undefined,'mtf-strip'),tfs=MTF_MODES[model?.mode||mtfMode(event)];
 strip.setAttribute?.('aria-label','Skor MTF setiap timeframe');
 for(const tf of tfs){
  const f=model?.frames.find(x=>x.tf===tf),chip=el('span',undefined,'mtf-chip'+(f?'':' mtf-missing'));
  chip.append(el('small',mtfTf(tf)),el('b',f?mtfNumber(f.score)+'/100':'—'));
  strip.append(chip);
 }
 strip.title=model?'Skor per timeframe, masing-masing maksimum 100 · '+model.version+' · '+tm(model.cutoff)+' WIB.':'Skor MTF belum tersedia; skor engine lama tetap berlaku.';
 return strip;
}
function mtfInspector(event){
 const model=readMtfScore(event),section=el('section',undefined,'mtf-inspector');
 const head=el('div',undefined,'inspector-meta');
 head.append(el('b','Rincian skor MTF · '+(model?.mode||mtfMode(event))));
 if(model)head.append(el('strong',mtfNumber(model.average)+' / 100','score'));
 section.append(head,mtfStrip(event,model));
 if(!model){section.append(el('p','Skor baru belum tersedia. Rincian R8 di atas tetap skor lama, bukan nilai rata-rata MTF.','detail-help'));return section;}
 const table=el('table',undefined,'mtf-factors'),thead=el('thead'),tr=el('tr');
 for(const t of ['Indikator',...model.frames.map(f=>mtfTf(f.tf))])tr.append(el('th',t));
 thead.append(tr);table.append(thead);
 const tbody=el('tbody');
 for(const a of model.order){
  const line=el('tr'),label=el('td',a.label);
  label.append(el('small',a.group==='PRIMARY'?'UTAMA':'TAMBAHAN','mtf-factor-kind'));
  line.append(label);
  for(const f of model.frames){const b=f.factors.find(x=>x.id===a.id);const cell=el('td',mtfNumber(b.points)+'/'+mtfNumber(b.max));if(Array.isArray(b.periods))cell.append(el('small',' ('+b.periods.join('/')+')','mtf-factor-kind'));line.append(cell);}
  tbody.append(line);
 }
 const total=el('tr',undefined,'mtf-total');total.append(el('th','Total TF'));
 for(const f of model.frames)total.append(el('td',mtfNumber(f.score)+'/100'));
 tbody.append(total);table.append(tbody);section.append(table);
 section.append(el('p','Rata-rata: ('+model.frames.map(f=>mtfNumber(f.score)).join(' + ')+') ÷ 3 = '+mtfNumber(model.average)+' · '+model.version+' · '+tm(model.cutoff)+' WIB. Skor heuristik, bukan probabilitas. Ranking 3+3 berdasarkan kekuatan bias dari titik netral 50.','detail-help'));
 return section;
}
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
 const exchange=row?.exchange||state?.provider?.venue?.toUpperCase()||'BINANCE';
 const known=row?.underlyingType||row?.contractType?row:(state?.rows||[]).find(r=>r.symbol===row?.symbol&&(r.exchange||'BINANCE')===exchange);
 const [label,cls]=assetType(known);const tag=el('span',label==='TIPE ?'?'Tipe belum ada':label,'asset-tag '+cls);
 tag.title=label==='TIPE ?'?'Metadata underlying belum tersedia':'Jenis underlying kontrak futures; bukan kepemilikan aset spot';
 const source=el('span',['BINANCE','MEXC','OKX','GATE'].includes(exchange)?exchange:'EXCHANGE ?', 'asset-tag venue '+(exchange==='BINANCE'?'binance':exchange==='MEXC'?'mexc':''));
 const out=document.createDocumentFragment();out.append(tag,source);return out;
}
function err(id,msg){const x=$(id);x.style.display=msg?'block':'none';x.textContent=msg||''}
function selectedEvent(row){const e=row.journeys||[];if(keys.includes(active))return e.find(j=>j.direction===(active.includes('NAIK')?'UP':'DOWN')&&j.status===(active.startsWith('SUDAH')?'REACHED':'PENDING'))||null;return e.find(j=>j.status==='PENDING')||e.find(j=>j.status==='REACHED')||e[0]||null}
function categorySwitch(c,scroll=true){
 active=c;
 if(typeof switchWorkspace==='function')switchWorkspace('signals');
 document.querySelectorAll('[data-category]').forEach(z=>{
  const chosen=z.dataset.category===c;z.classList.toggle('active',chosen);z.setAttribute('aria-pressed',String(chosen));
 });
 const all=$('allBtn');all.classList.toggle('active',c==='ALL');all.setAttribute('aria-pressed',String(c==='ALL'));
 $('signalResultsTitle').textContent=c==='ALL'?'Semua sinyal':LABEL[c]||'Hasil sinyal';
 renderRows();
 // If filters consume the remaining viewport, reveal the result section on the
 // actual category click. The background scan must never move the page.
 const section=$('signalResults'),rows=$('rows');
 if(scroll&&section&&rows&&rows.getBoundingClientRect().top>Math.min(window.innerHeight-80,window.innerHeight*.63)){
  const reduced=window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  section.scrollIntoView({block:'start',behavior:reduced?'instant':'smooth'});
 }
}
function addCell(tr,label,value,cls){const td=el('td',value,cls);td.dataset.label=label;tr.append(td);return td}
function countPanels(rows){for(const [k,n,t] of [['POTENSI_NAIK','countPN','topPN'],['SUDAH_NAIK','countSN','topSN'],['POTENSI_TURUN','countPT','topPT'],['SUDAH_TURUN','countST','topST']]){const list=rows.filter(r=>r.categories?.includes(k));$(n).textContent=list.length;$(n).closest('.tab')?.classList.toggle('zero',list.length===0);$(t).replaceChildren();if(list.length){for(const row of list.slice(0,4))$(t).append(el('span',row.symbol.replace('USDT',''),'hybrid-category-chip'));}else $(t).textContent=k.startsWith('SUDAH')?'Belum ada yang mencapai target':'Belum ada sinyal'}}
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
           el('span',moveLabels[row.state],'move-state '+row.state),
           el('span',(up?'Puncak ':'Dasar ')+pc(sign*row.peakPct),up?'rise':'fall'),
           el('span','Tutup '+pc(sign*row.endPct),sign*row.endPct>=0?'rise':'fall'),
           el('span',row.closes+' tutup · '+row.longestRun+' beruntun'));
  const ret=el('span',undefined,'retention'),track=el('span',undefined,'retention-track'),fill=el('i');
  const ratio=Number.isFinite(row.peakPct)&&row.peakPct>0&&Number.isFinite(row.endPct)?row.endPct/row.peakPct:null;
  if(ratio!==null){fill.style.width=Math.max(0,Math.min(100,100*ratio))+'%';track.append(fill);ret.append(track,el('span',ratio<0?'Berbalik '+pc(row.endPct):nm(100*ratio,0)+'% puncak'));
   if(ratio<0)ret.className+=' reversal';
  }else ret.append(el('span','-'));
  ret.title='Retensi close terhadap ekstrem searah, bukan seluruh rentang harga';
  b.append(ret);
  b.title='Buka ' +px(Number(row.reference))+' · Tutup '+px(Number(row.last))+' · Sentuh pertama menit ke-'+row.touchMinute+' · Lihat detail '+row.symbol;
  b.addEventListener('click',()=>openDetail(row.symbol));list.append(b);
 }
}
async function pollMove5(){
 if(nativePipeline||moveRequest||document.hidden)return;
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
  if(nativePipeline)return;
  $('move5Coverage').textContent='Memuat '+moveWindow+' menit…';renderMove5();pollMove5();
 }));
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)pollMove5()});
 renderMove5();
 if(nativePipeline)$('move5Coverage').textContent='Tidak tersedia di server ini.';
 else{pollMove5();setInterval(pollMove5,15000)}
}
function moverType(chip,row){
 const known=row?.underlyingType||row?.contractType?row:(state?.rows||[]).find(r=>r.symbol===row.symbol);
 const [label,cls]=assetType(known);
 if(label!=='CRYPTO'&&label!=='TIPE ?')chip.append(el('span',label,'asset-tag '+cls));
 return label==='TIPE ?'?' · Tipe aset belum tersedia':'';
}
let moveBusy=false;
async function pollMovement(){
 if(nativePipeline||moveBusy)return;moveBusy=true;const node=$('liveMovers');if(!node){moveBusy=false;return}
 const ctl=new AbortController();const timer=setTimeout(()=>ctl.abort(),4500);
 try{
  const res=await fetch('/api/movement',{cache:'no-store',signal:ctl.signal});if(!res.ok)throw Error('movement');
  const d=await res.json();node.replaceChildren();
  if(!d.enabled){node.append(el('span','Ticker live tidak aktif','tiny'));return}
  const covered=d.covered1m||0;const cov=el('span','Data 1m '+covered+'/'+d.universe+' · 5m '+(d.covered5m||0)+'/'+d.universe,'tiny');node.append(cov);
  if(!d.moves.length){node.append(el('span',covered?'Tidak ada pergerakan di atas ambang pada data tersedia':'Menunggu riwayat ticker yang cukup','tiny'));return}
  for(const m of d.moves){
   if(!Number.isFinite(m.at)||Date.now()-m.at>15000)continue;
   const chip=el('div',m.symbol.replace('USDT',''),'mover');chip.title='Observasi ticker, bukan sinyal entry'+moverType(chip,m);
   if(Number.isFinite(m.pct1m))chip.append(el('span','1m '+pc(m.pct1m),dir(m.pct1m)));
   if(Number.isFinite(m.pct5m))chip.append(el('span','5m '+pc(m.pct5m),dir(m.pct5m)));
   chip.role='button';chip.tabIndex=0;chip.addEventListener('click',()=>openDetail(m.symbol));chip.addEventListener('keydown',e=>{if(e.key==='Enter')openDetail(m.symbol)});node.append(chip)
  }
 }catch(e){node.replaceChildren(el('span','Data ticker live tidak tersedia','tiny'))}finally{clearTimeout(timer);moveBusy=false}
}
let largeTradeBusy=false,largeTradeState=null,largeTradeUnavailable=false;
const largeTradeWindow=()=>Number($('largeTradeWindow')?.value||60);
function largeTradeAmount(q){return '$'+new Intl.NumberFormat('en-US',{notation:'compact',maximumFractionDigits:2}).format(q)}
function tapeWindowLabel(){return largeTradeWindow()===60?'1j':largeTradeWindow()+'m'}
function largeTradeSummary(symbol){
 const node=el('span',undefined,'large-trade-summary');node.dataset.tapeSymbol=symbol;
 paintLargeTradeSummary(node);return node;
}
function paintLargeTradeSummary(node){
 const symbol=node.dataset.tapeSymbol,summary=largeTradeState?.summary?.[symbol],label='Whale / Shark · '+tapeWindowLabel();
 let reason;
 if(largeTradeUnavailable)reason='Feed tidak tersedia';
 else if(!largeTradeState)reason='Menunggu data';
 else if(!largeTradeState.enabled)reason='Feed tidak aktif';
 else if(!largeTradeState.summary)reason='Backend belum mendukung ringkasan';
 else if(!summary)reason='Di luar cakupan Futures kripto';
 else if(!summary.observed)reason='Belum ada data teramati';
 const signature=JSON.stringify([label,reason,summary?.fresh,summary?.complete,summary?.tiers,summary?.whaleThreshold,summary?.sharkThreshold,largeTradeState?.summaryStartMs]);
 if(node.dataset.tapeSignature===signature)return;
 node.dataset.tapeSignature=signature;node.replaceChildren();
 if(reason){node.append(el('span',label+' · '+reason,'tape-summary-title'));node.title=reason;return}
 const stateLabel=!summary.fresh?'Feed usang · parsial':summary.complete?'Teramati':'Parsial / warm-up';
 node.append(el('span',label+' · '+stateLabel,'tape-summary-title'));
 node.title='Jumlah event/cluster teramati (bucket 1 menit); bukan jumlah wallet. '
  +(Number.isFinite(summary.sharkThreshold)?'Ambang kini: Shark '+largeTradeAmount(summary.sharkThreshold)+' · Whale '+largeTradeAmount(summary.whaleThreshold):'Ambang fresh tidak tersedia')
  +(Number.isFinite(largeTradeState.summaryStartMs)?' · Mulai '+tm(largeTradeState.summaryStartMs)+' WIB':'');
 for(const [tier,icon] of [['WHALE','W'],['SHARK','S']]){
  const b=summary.tiers?.[tier]?.BUY,s=summary.tiers?.[tier]?.SELL;
  if(!b||!s)continue;
  const net=b.quoteUSDT-s.quoteUSDT,row=el('span',undefined,'tape-summary-row');
  row.append(el('span',icon,'tape-tier'),el('span','BUY '+b.count+' · '+largeTradeAmount(b.quoteUSDT),'up'),
   el('span','SELL '+s.count+' · '+largeTradeAmount(s.quoteUSDT),'down'),
   el('span','Net '+(net>0?'+':net<0?'−':'')+largeTradeAmount(Math.abs(net)),'tape-net '+dir(net)));
  node.append(row);
 }
}
function updateTapeSummaries(){
 document.querySelectorAll('[data-tape-symbol]').forEach(paintLargeTradeSummary);
}
function paintTapeList(id,events,now,emptyText){
 const list=$(id);if(!list)return;
 // Three stable slots; never horizontally scroll or reflow the signal list.
 while(list.children.length<3){
  const row=el('button',undefined,'large-trade-row');row.type='button';
  row.append(el('strong'),el('span'),el('span'),el('span',undefined,'tiny'));
  row.addEventListener('click',()=>{if(row.dataset.symbol)openDetail(row.dataset.symbol)});
  list.append(row);
 }
 [...list.children].forEach((row,i)=>{
  const e=events[i],[symbol,side,amount,age]=row.children;
  row.disabled=!e;row.dataset.symbol=e?.symbol||'';
  symbol.textContent=e?e.symbol.replace(/USDT$/,''):(i===0?emptyText:'—');
  side.textContent=e?e.side+(e.kind==='CLUSTER'?' · C':''):'—';
  side.className=e?(e.side==='BUY'?'up':'down'):'tiny';
  amount.textContent=e?largeTradeAmount(e.quoteUSDT):'—';
  age.textContent=e?ageText(now-e.eventMs):'—';
  row.title=e?'WIB '+tm(e.eventMs)+' · Ambang Whale '+largeTradeAmount(e.whaleThreshold)+' · '+e.parts+' aggTrade · bukan identitas wallet':'';
 });
}
function paintTapeEvidence(d){
 const totals=$('tapeTotals'),obs=$('tapeObservations');
 if(!totals||!obs)return;
 totals.replaceChildren();obs.replaceChildren();
 if(!d?.enabled)return;
 const covered=Object.values(d.summary||{}).filter(row=>row.complete).length;
 const label=covered===d.universe&&covered?'Lengkap':'Parsial';
 totals.append(el('span',label+' · '+covered+'/'+d.universe+' koin lengkap · '+d.summaryMinutes+'m'));
 for(const [tier,name] of [['WHALE','Whale'],['SHARK','Shark']]){
  const v=d.totals?.[tier];if(!v)continue;
  const line=el('div',name+'   ');
  for(const side of ['BUY','SELL']){
   const x=v[side];if(x)line.append(el('span',side+' '+x.count+' · '+largeTradeAmount(x.quoteUSDT)+'   ',side==='BUY'?'up':'down'));
  }
  totals.append(line);
 }
 const info=d.behaviour;if(!info)return;
 obs.append(el('div','Observasi · depth segar '+info.depthFresh+' · siap cek TWAP '+info.twapReady));
 const names={TWAP_LIKE:'Transaksi berkala',REPLENISHMENT:'Antrean terisi ulang',WALL_FADE:'Dinding menipis'};
 for(const e of (info.recent||[]).slice(0,3)){
  if(!names[e.kind]||!(e.eventMs<=d.asOfMs&&d.asOfMs-e.eventMs<=120000))continue;
  const row=el('button',e.symbol+' · '+names[e.kind]+' · '+e.side+' · '+ageText(d.asOfMs-e.eventMs),'ghost');
  row.type='button';row.addEventListener('click',()=>openDetail(e.symbol));obs.append(row);
 }
 obs.append(el('div','Data teramati saja. Niat pelaku dan arah berikutnya belum diketahui.'));
}
async function pollLargeTrades(){
 const status=$('largeTradeStatus');if(document.body?.dataset?.pipeline==='native'||!status||largeTradeBusy)return;
 largeTradeBusy=true;const minutes=largeTradeWindow();
 const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),3500);
 try{
  const r=await fetch('/api/large-trades?minutes='+minutes,{cache:'no-store',signal:ctl.signal});
  if(!r.ok)throw Error('unavailable');
  const d=await r.json();
  if(minutes!==largeTradeWindow())return;
  largeTradeState=d;largeTradeUnavailable=false;paintTapeEvidence(d);
  const now=Number.isFinite(d.asOfMs)?d.asOfMs:Date.now();
  const valid=e=>['WHALE','SHARK'].includes(e.tier)&&['BUY','SELL'].includes(e.side)&&Number.isFinite(e.quoteUSDT)&&now-e.eventMs>=0&&now-e.eventMs<=120000;
  const empty=d.enabled?'Belum ada':'Feed nonaktif';
  status.textContent=d.enabled?'Trade fresh '+d.tradeReady+'/'+d.universe+' · turnover '+d.turnoverReady+'/'+d.universe+' · update 2 detik':'Feed tidak aktif';
  for(const [tier,id] of [['WHALE','whaleTradeList'],['SHARK','sharkTradeList']]){
   const items=d.enabled?(d.latestByTier?.[tier]||d.events||[]).filter(e=>valid(e)&&e.tier===tier).slice(0,3):[];
   paintTapeList(id,items,now,empty);
  }
 }catch(e){
  if(minutes!==largeTradeWindow())return;
  paintTapeEvidence(null);largeTradeState=null;largeTradeUnavailable=true;status.textContent='Feed transaksi besar tidak tersedia';
  for(const id of ['whaleTradeList','sharkTradeList'])paintTapeList(id,[],Date.now(),'Tidak tersedia');
 }finally{
  clearTimeout(timer);largeTradeBusy=false;updateTapeSummaries();
  if(minutes!==largeTradeWindow())pollLargeTrades();
 }
}
$('largeTradeWindow')?.addEventListener('change',()=>{paintTapeEvidence(null);largeTradeState=null;largeTradeUnavailable=false;updateTapeSummaries();pollLargeTrades()});
function hotMovers(snapshot){
 clearTimeout(hotMovers.timer);
 const node=$('movers');
 node.replaceChildren();
 const unavailable=()=>{node.removeAttribute('title');node.replaceChildren(el('span','Data 15m belum tersedia','tiny'))};
 if(!snapshot?.covered||!(snapshot.validUntil>snapshot.asOf)){unavailable();return}
 hotMovers.timer=setTimeout(unavailable,snapshot.validUntil-snapshot.asOf);
 node.title=snapshot.venue+' · '+snapshot.covered+'/'+snapshot.total+' pair · '+tm(snapshot.closedAt+1)+' WIB';
 if(!snapshot.rows.length){node.append(el('span','Belum ada perubahan ±2% dalam 15m pada '+snapshot.covered+' pair segar','tiny'));return}
 for(const c of snapshot.rows){
  const chip=el('button',c.symbol.replace(/USDT$/,''),'mover');
  chip.type='button';
  chip.append(el('span',pc(c.pct15m),dir(c.pct15m)));
  chip.title=node.title+' · Perubahan harga 15 menit';
  chip.onclick=()=>openDetail(c.symbol);
  node.append(chip);
 }
}
// Header sorting uses displayed values, not the absolute-magnitude legacy dropdown choices.
function rowSignalLabel(r){
 const labels=(r.categories||[]).map(c=>LABEL[c]||c);
 if(r.rsiReversalWatch)labels.push('RSI 70-80 Watch');
 if(labels.length)return labels.join(' / ');
 return state?.engine==='paper'?(r.episode?'Evaluasi':r.stale?'WAIT':r.state==='PANTAU'?'PANTAU':'WAIT'):state?.engine!=='3+3'?'Netral':!Number.isFinite(r.score)?'Menunggu data':r.score>50?'Bias naik':r.score<50?'Bias turun':'Netral';
}
function tableColumnValue(r,key,ev){
 const signed=n=>Number.isFinite(n)?(ev?.direction==='DOWN'?-n:n):null;
 if(key==='coin')return r.symbol.replace(/USDT$/,'');
 if(key==='signal')return rowSignalLabel(r);
 if(key==='last')return ev?.paper?(ev.currentMarketPct??null):ev?(ev.currentMarketPct??signed(ev.currentPct)):null;
 if(key==='peak')return ev?.paper?(ev.paper.entry?signed(ev.paper.mfe):null):ev?(ev.peakMarketPct??signed(ev.peakClosePct)):null;
 if(key==='rawScore')return ev?ev.lastScore:r.score;
 return r[key];
}
function sortTableColumn(rows,key,direction,eventFor=selectedEvent){
 const text=key==='coin'||key==='signal',valid=v=>text?typeof v==='string'&&v.length>0:Number.isFinite(v);
 const cmp=(a,b)=>a<b?-1:a>b?1:0;
 return rows.map((r,i)=>({r,i,value:tableColumnValue(r,key,eventFor(r))})).sort((a,b)=>{
  const av=valid(a.value),bv=valid(b.value);
  if(av!==bv)return av?-1:1; // missing values always last, both directions
  const primary=av?cmp(a.value,b.value):0;
  return primary*(direction==='asc'?1:-1)||cmp(a.r.symbol,b.r.symbol)||a.i-b.i;
 }).map(x=>x.r);
}
function syncTableSort(){
 const [mode,key,direction]=$('sort').value.split(':');
 for(const button of document.querySelectorAll('button[data-sort-col]')){
  const active=mode==='col'&&key===button.dataset.sortCol;
  const th=button.closest('th');
  if(active)th.setAttribute('aria-sort',direction==='asc'?'ascending':'descending');else th.removeAttribute('aria-sort');
  button.setAttribute('aria-pressed',String(active));
  button.querySelector('span').textContent=active?(direction==='asc'?'\u2191':'\u2193'):'\u2195';
 }
}
function toggleTableSort(key){
 const [mode,current,direction]=$('sort').value.split(':');
 const next=mode==='col'&&current===key?(direction==='asc'?'desc':'asc'):(key==='coin'||key==='signal'?'asc':'desc');
 $('sort').value='col:'+key+':'+next;
 syncTableSort();renderRows();
}
function renderRows(){if(state?.engine==='paper'&&state.preset!=='futures')return;
 const rows=visibleRows(state?.rows||[]);
 if(state?.engine==='paper')countPanels(rows);const term=$('search').value.trim().toUpperCase();let filtered=rows.filter(r=>((active==='ALL'?((r.categories||[]).length||r.rsiReversalWatch||state?.engine==='paper'||(state?.engine==='3+3'&&(Number.isFinite(r.score)||state.preset==='experimental'))):r.categories?.includes(active)))&&r.symbol.includes(term));const qualities=new Map(filtered.map(r=>[r,signalQuality(selectedEvent(r),r)]));const counts={FRESH:0,LATE:0,STALE:0,HISTORICAL:0,NO_EVENT:0};for(const q of qualities.values())counts[q.group]++;$('freshnessSummary').textContent=counts.FRESH+' fresh · '+counts.LATE+' tertinggal · '+counts.STALE+' data usang · '+counts.HISTORICAL+' historis'+(counts.NO_EVENT?' · '+counts.NO_EVENT+' tanpa event':'');const qualityFilter=$('freshFilter').value;if(qualityFilter!=='ALL')filtered=filtered.filter(r=>qualities.get(r).group===qualityFilter);const metric=r=>{if($('sort').value==='newest')return selectedEvent(r)?.startedAt||0;if($('sort').value==='score'){const n=selectedEvent(r)?.lastScore??r.score;return state?.engine==='3+3'?Math.abs((n??50)-50):n??0;}if($('sort').value==='change')return Math.abs(selectedEvent(r)?.currentPct||0);return Math.abs(r[$('sort').value]||0)};const [mode,key,direction]=$('sort').value.split(':');if(mode==='col')filtered=sortTableColumn(filtered,key,direction);else filtered.sort((a,b)=>metric(b)-metric(a));syncTableSort();const body=$('rows'),focused=document.activeElement?.closest?.('#rows tr'),focusKey=focused?.dataset.eventKey,focusSymbol=focused?.dataset.symbol;
 const reuse=nativePipeline&&state?.engine==='paper'&&filtered.length;
 const old=reuse?new Map(Array.from(body.rows,tr=>[tr.dataset.symbol,tr])):null;
 let index=0;
 function place(tr){
  const current=body.rows[index];
  if(current!==tr){
   if(current?.dataset.symbol===tr.dataset.symbol)current.replaceWith(tr);
   else body.insertBefore(tr,current||null);
  }
  index++;
 }
 if(!reuse)body.replaceChildren();
 if(!filtered.length){const r=el('tr');const td=addCell(r,'',state?.cacheSkipped&&!(state.successful||0)?'Pemulihan cache setelah startup: belum ada pair siap dianalisis.':state?.errorCount&&!(state.successful||0)?'Analisis belum berhasil. Periksa error scanner.': 'Belum ada hasil valid di kategori ini.','empty');td.colSpan=12;body.append(r)}for(const r of filtered){
 const prev=old?.get(r.symbol);
 // Reuse only quiet VPS rows. Event handlers for these rows resolve the latest detail by symbol.
 const paint=old&&!selectedEvent(r)&&!r.mtfScore&&!r.rsiReversalWatch&&!r.categories?.length?
  JSON.stringify([r.exchange,r.native,r.stale,relTime(r.stale?r.updatedAt:r.lastClosed5m),r.state,!!r.episode,
   r.pct15m,r.pct60m,r.pct24h,r.relVolume5m,r.volumeChange5mPct,r.oi15mPct,r.trend1h,r.trend4h,r.score,qualities.get(r).group]):null;
 if(paint&&prev?.paint===paint){
  prev.classList.toggle('is-selected',inspection?.symbol===r.symbol&&!inspection.key);
  place(prev);continue
 }
 const tr=el('tr');tr.paint=paint;tr.tabIndex=0;tr.title='Lihat analisis '+r.symbol;const first=addCell(tr,'Coin',r.symbol.replace('USDT',''),'ticker');first.append(assetTag(r));first.append(el('div',r.stale?'Data tersimpan · '+relTime(r.updatedAt):'USDT · '+relTime(r.lastClosed5m),'subline'));const td=addCell(tr,'Sinyal');const badges=el('div',undefined,'cats');for(const c of r.categories||[])badges.append(el('span',LABEL[c],`chip ${c}`));if(r.rsiReversalWatch)badges.append(el('span','RSI 70–80 ↘ · Watch','chip RSIWATCH'));if(!r.categories?.length&&!r.rsiReversalWatch){
  const bias=rowSignalLabel(r);
  badges.append(el('span',bias,'chip NETRAL'));
 };td.append(badges,largeTradeSummary(r.symbol));
 const ev=selectedEvent(r);tr.dataset.symbol=r.symbol;tr.dataset.eventKey=eventKey(ev)||'';tr.classList.toggle('is-selected',inspection?.symbol===r.symbol&&inspection.key===(eventKey(ev)||null));const ch=ev?.paper?ev.currentMarketPct:ev?(ev.currentMarketPct??(ev.direction==='DOWN'?-ev.currentPct:ev.currentPct)):null;
 const q=qualities.get(r);tr.dataset.quality=q.group;
 const v=addCell(tr,'Gerak terakhir',ev?pc(ch):'-',`delta ${dir(ch)} ${Number.isFinite(ch)&&Math.abs(ch)>=2?'super':''}`);
 if(ev){v.title='Harga terakhir event; quote atau close 5m '+tm(ev.lastSeen)+' WIB · '+qualityTitle(q);const status=el('div',undefined,'subline');status.append(freshnessBadge(q));v.append(status,el('div','Umur '+ageText(q.age)+' · Quote '+ageText(q.quoteAge),'subline'));}
 else v.append(el('div','Belum ada event','subline'));
 const peak=addCell(tr,'Puncak close 5m',ev?pc(ev.peakMarketPct??(ev.direction==='DOWN'?-ev.peakClosePct:ev.peakClosePct)):'—',ev?'weight':'flat');if(ev?.paper){peak.textContent='—';if(ev.paper.entry)peak.append(el('div','Wick '+pc(ev.direction==='DOWN'?-ev.paper.mfe:ev.paper.mfe),'subline'))}
 else if(ev){peak.title='Puncak close 5m searah sejak acuan. Nol berarti belum ada close searah; quote live tidak dihitung.';peak.append(el('div','Wick '+pc(Number.isFinite(ev.peakWickPct)?(ev.direction==='DOWN'?-ev.peakWickPct:ev.peakWickPct):null),'subline'),el('div','target '+pc(ev.direction==='DOWN'?-ev.triggerPct:ev.triggerPct),'subline'));}
 for(const [label,key,hot] of [['15m','pct15m',2],['1H','pct60m',4],['24H','pct24h',8]]){const v=r[key];addCell(tr,label,pc(v),`${dir(v)} ${Number.isFinite(v)&&Math.abs(v)>=hot?'delta super':''}`)}
 const vol=addCell(tr,'Vol 5m',Number.isFinite(r.relVolume5m)?nm(r.relVolume5m,2)+'x':'-',Number.isFinite(r.relVolume5m)&&r.relVolume5m>=5?'volume-spike extreme':Number.isFinite(r.relVolume5m)&&r.relVolume5m>=1.5?'volume-spike':'weight');
 vol.append(el('span',' '+volumeChangeText(r.volumeChange5mPct),dir(r.volumeChange5mPct)));
 vol.title='RVOL 5m vs rata-rata 20 candle sebelumnya. Panah perubahan volume USDT vs candle 5m sebelumnya, bukan arah harga';
 addCell(tr,'OI 15m',pc(r.oi15mPct),'weight');
 const trend=addCell(tr,'Tren');for(const [tf,value] of [['1H',r.trend1h],['4H',r.trend4h]]){const pill=el('span',tf+' '+({BULLISH:'↑',BEARISH:'↓',MIXED:'↔'}[value]||'?'),'trend-pill '+(value==='BULLISH'?'up':value==='BEARISH'?'down':'flat'));pill.title=tf+' '+(value||'belum ada');trend.append(pill);}
 const score=addCell(tr,'Skor'),value=ev?ev.lastScore:r.score,mtf=readMtfScore(ev||r);score.append(scoreBadge(Number.isFinite(value)?Math.round(value*100)/100:value,q));if(mtf)score.append(el('div','MTF '+mtfNumber(mtf.average)+'/100','mtf-row-final'));
 score.title='Skor heuristik, bukan probabilitas';addCell(tr,'','Detail →','view');
 tr.addEventListener('click',()=>openDetail(r.symbol,ev));tr.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();openDetail(r.symbol,ev);}});place(tr);
 }
 if(old)while(body.rows.length>index)body.lastElementChild.remove();
 if(focusSymbol&&document.activeElement!==focused){
  Array.from(body.rows).find(tr=>tr.dataset.symbol===focusSymbol&&tr.dataset.eventKey===focusKey)?.focus({preventScroll:true});
 }
 $('countNote').textContent=filtered.length+' tampil · '+rows.length+' pair berhasil dipantau'}
const radarQuotes=new Map();
let lastInspectorSelection=null;
function updateRadarQuotes(rows){
 const now=serverNow(),seen=new Set();
 for(const row of rows){if(!row.symbol||!isQuoteFresh(row,now)||row.stale)continue;seen.add(row.symbol);let a=radarQuotes.get(row.symbol)||[];const last=a.at(-1);if(!last||row.quoteAt>last.at)a.push({at:row.quoteAt,p:row.livePrice});a=a.filter(v=>now-v.at<=15*60000).slice(-24);radarQuotes.set(row.symbol,a);}
 for(const [symbol,a] of radarQuotes)if(!seen.has(symbol)&&(!a.length||now-a.at(-1).at>90000))radarQuotes.delete(symbol);
}
function quoteSpark(symbol,quotes=radarQuotes){
 const node=el('span',undefined,'hybrid-quote-spark');node.title='Grafik quote yang teramati selama sesi browser, bukan candle atau prediksi.';
 const a=quotes.get(symbol)||[],now=serverNow();
 if(a.length<2||now-a.at(-1).at>90000){node.append(el('span','Menunggu quote','tiny'));return node;}
 const lo=Math.min(...a.map(v=>v.p)),hi=Math.max(...a.map(v=>v.p)),span=hi-lo||1,dt=a.at(-1).at-a[0].at||1;
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 64 26');svg.setAttribute('aria-label','Riwayat quote sesi');svg.setAttribute('role','img');
 const line=document.createElementNS(svg.namespaceURI,'polyline');line.setAttribute('points',a.map(v=>[2+60*(v.at-a[0].at)/dt,hi===lo?13:24-22*(v.p-lo)/span].join(',')).join(' '));svg.append(line);node.append(svg);node.classList.add(dir(a.at(-1).p-a[0].p));return node;
}
function renderRadar(connected=scanConnected()){
 clearTimeout(renderRadar.timer);
 connected=connected&&globalThis.navigator?.onLine!==false;
 const rows=state?.rows||[],now=serverNow(),step=900000;
 const current=connected&&Math.floor(state?.serverTime/step)===Math.floor(now/step);
 const classified=current?rows.filter(r=>!r.stale&&isQuoteFresh(r,now)&&now-r.quoteAt<10000&&
  ['BULLISH','BEARISH','MIXED'].includes(r.trend15m)):[];
 const n=classified.length,bull=classified.filter(r=>r.trend15m==='BULLISH').length,bear=classified.filter(r=>r.trend15m==='BEARISH').length,mix=n-bull-bear;
 const pct=v=>n>=10?Math.round(100*v/n)+'%':n?String(v)+' pair':'—';for(const [id,v] of [['hybridBull',bull],['hybridBear',bear],['hybridMixed',mix],['hybridRadarPct',bull]])$(id).textContent=id==='hybridRadarPct'&&n<10?'—':pct(v);
 $('hybridRadarRing').style.background=n>=10?'conic-gradient(var(--green) 0 '+(100*bull/n)+'%,var(--red) '+(100*bull/n)+'% '+(100*(bull+bear)/n)+'%,var(--dim) '+(100*(bull+bear)/n)+'% 100%)':'var(--stroke)';
 const coverage=$('hybridBreadthCoverage');
 coverage.textContent=connected?n+' / '+rows.length+' pair terklasifikasi; '+(!n?'data 15m belum tersedia atau basi.':n<10?'cakupan terlalu kecil untuk persentase.':'mixed dihitung terpisah.'):'Scanner offline / snapshot kedaluwarsa.';
 coverage.title=connected&&n<rows.length?(rows.length-n)+' pair tanpa quote segar atau candle 15m lengkap.':'';
 if(n){
  const next=Math.min(step-now%step,...classified.map(r=>r.quoteAt+10000-now));
  renderRadar.timer=setTimeout(renderRadar,Math.max(250,next));
 }
}
function renderHybridMarket(){
 const rows=state?.rows||[],now=serverNow(),connected=scanConnected(now);
 const valid=connected?rows.filter(r=>!r.stale&&isQuoteFresh(r,now)):[];
 renderRadar(connected);
 const majors=$('hybridMajors');majors.replaceChildren();for(const symbol of ['BTCUSDT','ETHUSDT','SOLUSDT','BNBUSDT']){const r=valid.find(x=>x.symbol===symbol),m=el(r&&state?.engine==='paper'?'button':'span',undefined,'hybrid-major');if(m.tagName==='BUTTON'){m.type='button';m.onclick=()=>openDetail(symbol)}m.append(el('span',symbol.replace('USDT','')),el('b',pc(r?.pct24h),dir(r?.pct24h)));m.title='Perubahan 24 jam pada snapshot; hanya quote fresh';majors.append(m);}
 $('hybridCoverage').textContent=connected?'Cakupan '+(state.successful??'—')+' / '+(state.total??'—'):'Cakupan belum tersedia';
}

let liveSource=null,liveAt=0;
function renderTop(signals,source,at){
 const box=$('topLiveCards'),status=$('topLiveStatus');if(!box||!status)return;
 topSnapshot={signals,source,at};box.replaceChildren();status.textContent=source+' · '+tm(at)+' WIB';
 const list=(signals||[]).filter(e=>!(e.episode||e.paper)||signalQuality(e,state?.rows?.find(r=>r.symbol===e.symbol)).group==='FRESH').filter(e=>e.status==='PENDING'&&e.setupActive&&Number.isFinite(e.lastSeen)&&serverNow()-e.lastSeen<=8*60000&&e.lastSeen<=serverNow()).slice(0,3);
 if(!list.length){
  let note='Tidak ada sinyal aktif segar.';
  if(state?.engine==='3+3')note=state.researchReady?'WAIT · Belum ada entry riset yang layak dan segar.':'WAIT · Profil seleksi belum aktif. Skor tetap dicatat.';
  box.append(el('p',note,'tiny'));return
 }
 for(const e of list)appendTopCard(box,e);
}
function appendTopCard(box,e,scope=null){
  const up=e.direction==='UP',r=scope?.row||(state?.rows||[]).find(x=>x.symbol===e.symbol),q=scope?.quality||signalQuality(e,r),elite=q.group==='FRESH'&&Number.isFinite(e.lastScore)&&e.lastScore>=90&&e.lastScore<=100,card=el('button',undefined,'live-card '+(up?'rise':'fall')+' status-'+q.group.toLowerCase()+(elite?' elite-card':''));
  card.type='button';card.setAttribute('aria-label','Lihat detail '+e.symbol+' - '+(up?'Potensi naik':'Potensi turun'));card.title='Harga sinyal '+px(e.baselinePrice)+' · Harga terakhir '+px(e.lastPrice)+' · Klik untuk detail transaksi dan chart.';
  card.addEventListener('click',()=>scope?openBoardDetail(scope.board,r):openDetail(e.symbol,e));
  const head=el('span',undefined,'live-card-head'),identity=el('span',undefined,'live-card-identity');
  const symbol=el('strong',e.symbol,'live-symbol'),tags=el('span',undefined,'live-tags');
  tags.append(scope?boardTag(scope.board.formula):assetTag(e));identity.append(symbol,tags);
  head.append(identity,el('span',scope?.board.formula.market==='spot'?'BELI':up?'POTENSI NAIK':'POTENSI TURUN','chip '+(up?'POTENSI_NAIK':'POTENSI_TURUN')));
  const metric=(label,value,cls='')=>{
   const m=el('span',undefined,'live-metric');
   m.append(el('span',label,'live-label'),el('strong',value,cls));return m;
  };
  const body=el('span',undefined,'live-card-body');
  const scoreMetric=el('span',undefined,'live-metric');scoreMetric.append(el('span','Skor','live-label'),scoreBadge(Math.round(e.lastScore*100)/100,q));body.append(scoreMetric,quoteSpark(e.symbol,scope?.quotes),metric('Gerak sejak sinyal',pc(e.currentMarketPct),'live-change '+dir(e.currentMarketPct)));
  const prices=el('span',undefined,'live-prices');
  prices.append(metric(e.candidate&&!e.episode?'Harga acuan belum ada':'Harga sinyal',px(e.baselinePrice)),metric('Harga terakhir',px(e.lastPrice)));
  const foot=el('span',undefined,'live-card-foot');
  foot.append(freshnessBadge(q),el('span','Umur '+ageText(q.age),'tiny'));foot.title=(e.filterId||'Heuristik')+' · '+qualityTitle(q);
  const mtf=readMtfScore(e),mtfBox=el('span',undefined,'mtf-top');mtfBox.append(el('span',mtf?((e.episode||dashboardPreset==='experimental')?'AVG '+mtfNumber(mtf.average)+' / 100':'MTF '+mtfNumber(mtf.average)+'/100 · skor baru'):'MTF · belum tersedia','mtf-caption'),mtfStrip(e,mtf));
   if(scope)card.append(head,body,prices,foot);
   else card.append(head,body,prices,foot,largeTradeSummary(e.symbol));
   if((e.episode||e.paper)&&q.group==='FRESH'&&e.triggerPct>10){
    card.classList.add('high-potential');card.append(el('span','HIGH POTENTIAL · TP '+pc(e.triggerPct),'potential-tag'));
   }
   if(e.paper||scope){
    const plan=e.paper?.plan||r;
    card.append(el('span','Zona '+plan.zone.map(px).join(' - ')+' · TP harga '+pc(e.triggerPct)+' · SL harga '+pc(e.stopPct),'tiny'));
    const roi=paperRoiText(plan);if(roi)card.append(el('span',roi,'tiny'));
   }
   else card.append(mtfBox);
   box.append(card);
}
async function connectLocalEvents(){
 if(location.hostname!=='127.0.0.1'||location.protocol!=='http:'||!window.EventSource)return;
 try{
  const r=await fetch('/api/live-config',{cache:'no-store'}),cfg=await r.json();
  if(!cfg.enabled||!Number.isInteger(cfg.port)||cfg.port<1||cfg.port>65535)return;
  liveSource=new EventSource('http://127.0.0.1:'+cfg.port+'/events');
  liveSource.addEventListener('snapshot',e=>{
   if(dashboardPreset!=='futures'||['3+3','paper'].includes(state?.engine))return;
   try{const d=JSON.parse(e.data);if(!Number.isFinite(d.at)||Date.now()-d.at>15000||d.at>Date.now())return;
    liveAt=Date.now();renderTop(d.signals,'Local SSE',d.at);
   }catch(_){}
  });
  liveSource.onerror=()=>{liveAt=0};
 }catch(_){}
}
function scanError(summary,details){
 const box=$('scanErrorBox');box.hidden=!summary;$('scanErrorSummary').textContent=summary||'Gangguan scanner';err('error',details||'');if(!summary)box.open=false;
}
function stalePaper(){
 clearTimeout(renderPaper.timer);
 scannerOnline=false;
 marketBadges();hotMovers();renderRadar(false);
 if(state?.engine!=='paper')return;
 $('dot').className='dot bad';$('live').textContent='Offline';
 $('scanCompact').textContent='Snapshot '+tm(state.serverTime)+' WIB · data usang · 0 sinyal aktif';
 if(state.offline)return;
 state.offline=true;
 for(const b of state.boards){b.fresh=false;b.signals=[]}
 state.signals=[];
 topSnapshot=null;
 // Keep the last observation and its inspector. No card may retain an action label.
 for(const card of document.querySelectorAll('.live-card')){
  card.className='live-card status-stale';
  card.setAttribute('aria-label','Snapshot usang · '+card.querySelector('.live-symbol').textContent);
  for(const tag of card.querySelectorAll('.chip,.freshness-badge')){
   tag.className='freshness-badge stale';tag.textContent='DATA USANG';tag.title='Snapshot terakhir';
  }
 }
 for(const title of document.querySelectorAll('.board > summary')){
  title.textContent=title.textContent.replace(/\d+ sinyal$/,'0 sinyal · data usang');
 }
 for(const tag of document.querySelectorAll('.paper-line b')){
  if(['LONG','SHORT','BELI'].includes(tag.textContent)){tag.textContent='DATA USANG';tag.className='flat'}
 }
 for(const r of state.rows||[]){
  r.stale=true;r.categories=[];
  for(const e of r.journeys||[])e.setupActive=false;
 }
 renderRows();syncInspector(false);
}

function repaintFreshness(){
 if(state?.engine==='paper'&&!scannerOnline){stalePaper();return}
 renderHybridMarket();
 if(topSnapshot)renderTop(topSnapshot.signals,topSnapshot.source,topSnapshot.at);
 if(state){renderRows();syncInspector(false)}
}
function paperPhase(e){
 if(!e)return '';
 if(e.state==='OPEN'&&e.tp1)return e.follow?'TP1 tercapai · CONTINUATION':'TP1 tercapai · cek kelanjutan';
 if(e.state==='OPEN')return e.outcomePolicy==='first-touch-v1'?'ENTRY KEDALUWARSA · EVALUASI':'EVALUASI';
 return e.state;
}
function paperFollow(e){
 if(!e?.tp1)return '';
 const f=e.follow;
 return ['TP1 '+px(e.tp1.price),f?'TP lanjutan '+px(f.target)+' · Invalidation '+px(f.invalidation):null,
  f?.state&&f.state!=='OPEN'?f.state:null,e.gapReason?'Menunggu data: '+e.gapReason:null].filter(Boolean).join(' · ');
}
function boardTag(f){
 return el('span',(f.venue||'Venue tidak diketahui')+' · '+(f.market==='spot'?'Spot':'Futures')+' · '+f.code,'asset-tag venue');
}
function boardSignal(b,r,now=serverNow()){
 if(!b?.fresh||b.closed||r.incomplete||r.stale||!scanConnected(now))return;
 return b.signals.find(s=>s.symbol===r.symbol&&s.observedAt===r.observedAt&&s.episode?.id===r.episode?.id&&
  !s.incomplete&&!s.episode?.invalidAt&&s.validUntil>now&&s.zone?.length===2&&isQuoteFresh(s,now)&&now-s.quoteAt<10000&&
  (b.formula.market==='spot'?s.state==='BELI':['LONG','SHORT'].includes(s.state)));
}
const boardQuotes=new Map();
function boardTop(grid,b){
 const now=serverNow(),f=b.formula;
 const key=[f.market,f.venue,f.id].join('/');
 const quotes=boardQuotes.get(key)||new Map();
 boardQuotes.set(key,quotes);
 if(boardQuotes.size>16)boardQuotes.delete(boardQuotes.keys().next().value);
 const top=b.signals.filter(r=>boardSignal(b,r,now)).slice(0,3);
 for(const s of quotes.keys())if(!top.some(r=>r.symbol===s))quotes.delete(s);
 for(const row of top){
  const {symbol,episode,reference,livePrice,quoteAt}=row;
  const a=quotes.get(symbol)||[];
  if(!a.length||quoteAt>a.at(-1).at)a.push({at:quoteAt,p:livePrice});
  quotes.set(symbol,a.filter(x=>now-x.at<900000).slice(-24));
  const quality={group:'FRESH',label:'FRESH',age:elapsed(episode?.decision??row.observedAt,now),quoteAge:elapsed(quoteAt,now),
   candleAge:elapsed(row.lastClosed5m,now),reasons:[f.code,row.state]};
  appendTopCard(grid,{symbol,paper:episode,direction:row.state==='SHORT'?'DOWN':'UP',lastScore:row.score,
   baselinePrice:reference,lastPrice:livePrice,currentMarketPct:reference>0?100*(livePrice/reference-1):null,
   triggerPct:row.tp,stopPct:row.sl,filterId:f.code},{board:b,row,quality,quotes});
 }
 if(!top.length)grid.append(el('p',b.closed?'Eksperimen ditutup.':b.profile==='NO_PROFILE'?'NO_PROFILE · '+b.reason:!b.fresh?'Menunggu data segar.':'Belum ada setup valid.','tiny'));
}
function paperCard(r,clickable=false,valid=false,board=null){
 const e=r.episode, p=e?.plan||r, live=valid&&!e?.invalidAt&&scannerOnline&&(!e||serverNow()<e.next);
 const tone=live?(p.state==='SHORT'?'down':'up'):'flat';
 const card=el(clickable?'button':'div',undefined,'paper-card');
 if(clickable){card.type='button';card.onclick=()=>board?openBoardDetail(board,r):openDetail(r.symbol)}
 const line=el('span',undefined,'paper-line');
 line.append(el('strong',r.symbol.replace(/USDT$/,'')+' / USDT'),el('b',live?p.state:e?.state==='OPEN'?paperPhase(e):e?.invalidAt?'INVALID':r.state==='PANTAU'?'PANTAU':'WAIT',tone));
 card.append(line,el('span',[(p.score!=null?'Skor '+nm(p.score,1):'Belum ada skor'),p.dominant,p.bias,p.capacity!=null?'Range '+nm(p.capacity,2)+'% · '+p.horizon+'m':''].filter(Boolean).join('  ·  '),'tiny'));
 card.append(el('span',e?.invalidReason?tm(e.invalidAt)+' · '+e.invalidReason:p.reason));
 const roi=r.stale?'':paperRoiText(p);if(roi)card.append(el('span',roi,'tiny'));
 if(Number.isFinite(p.relVolume5m)||Number.isFinite(p.volumeChange5mPct)){
  const vol=el('span',undefined,'tiny');
  vol.append(el('span','VOL 5m '+(Number.isFinite(p.relVolume5m)?nm(p.relVolume5m,2)+'x':'—')+' '),
   el('span',volumeChangeText(p.volumeChange5mPct),dir(p.volumeChange5mPct)));
  vol.title='Perubahan volume candle 5m tertutup vs sebelumnya; bukan arah harga';
  card.append(vol);
 }
 if(live&&p.zone){
  const levels=el('span','Zona '+p.zone.map(px).join(' – ')+'  ·  TP '+nm(p.tp,2)+'%  ·  SL '+nm(p.sl,2)+'%',p.tp>10?'paper-extreme':'tiny');
  card.append(levels);
 }
 if(e?.state==='OPEN'&&e.outcomePolicy==='first-touch-v1'){
  card.append(el('span',[p.venue,e.entry?'Entry '+px(e.entry):null,'TP awal '+px(e.tpPrice),'SL awal '+px(e.slPrice),e.gapReason?'Menunggu data: '+e.gapReason:null].filter(Boolean).join(' · '),'tiny'));
  if(e.tp1)card.append(el('span',paperFollow(e),'tiny'));
 }
 card.append(el('span',[e?.continued?'CONTINUATION':null,p.structure,p.riskFlag,p.observedAt?tm(p.observedAt)+' WIB':null].filter(Boolean).join(' · '),'tiny'));
 return card;
}
function paperSection(parent,title,rows,render,open=false){
 const node=el('details',undefined,'paper-section'),key=parent.id+'-'+title;
 node.id=key.replace(/\s/g,'-');node.open=open;
 node.append(el('summary',title+'  ·  '+rows.length));
 for(const row of rows)node.append(render(row));
 parent.append(node);return node;
}
function paperBoard(parent,b,main=false){
 const f=b.formula;
 const node=el('details',undefined,'paper-section board');node.id='board-'+f.code;node.open=main;
 node.append(el('summary',f.code+'  /  '+f.name+'  ·  '+(f.venue||'')+' · '+b.scored+'/'+b.total+'  ·  '+(b.closed?'Ditutup':b.profile==='NO_PROFILE'?'NO_PROFILE':!b.fresh?'Menunggu data':b.signals.length+' sinyal')));
 node.append(el('p',f.slots.map(k=>k.id+' '+k.weight).join('  ·  '),'tiny'),el('p',f.rule+'  ·  ≥'+f.threshold+'  ·  '+f.horizon+'m · '+(b.at?tm(b.at)+' WIB':'—')+' · '+f.id,'tiny'));
 const top=el('div',undefined,'hybrid-sidebar paper-top'),grid=el('div',undefined,'live-cards');
 const actions=el('div',undefined,'top-overview-actions'),toggle=el('button');
 grid.id='top-'+f.code;
 toggle.type='button';toggle.setAttribute('aria-controls',grid.id);
 const expand=show=>{grid.hidden=!show;toggle.setAttribute('aria-expanded',String(show));toggle.textContent=show?'Ringkas':'Tampilkan'};
 toggle.onclick=()=>{expand(grid.hidden);paperBoard.collapsed[f.code]=grid.hidden};
 expand(!paperBoard.collapsed[f.code]);
 actions.append(el('strong','Top 3'),toggle);
 boardTop(grid,b);
 top.append(actions,grid);node.append(top);
 const card=r=>paperCard(r,true,!!boardSignal(b,r),b);
 paperSection(node,'Semua sinyal',b.signals,card);
 if(b.closed)paperSection(node,'Pratinjau skor · bukan sinyal',b.preview||[],card);
 if(f.market==='spot'&&!main&&b.rows){
  const watch=el('details',undefined,'paper-section');watch.id='spot-list-'+f.code;
  watch.append(el('summary','Analisis BELI / WAIT · '+b.total));
  const rows=el('div',undefined,'paper-grid');
  const show=()=>{if(watch.open&&!rows.childElementCount){for(const r of b.rows)rows.append(card(r))}};
  watch.ontoggle=show;watch.append(rows);node.append(watch);
 }
 if(f.market==='futures'){
  paperSection(node,'PANTAU',b.watch,card);
  paperSection(node,'Dalam evaluasi',b.tracking,e=>card({...e.plan,episode:e}));
  if(b.history?.length)paperSection(node,'Riwayat',b.history,e=>episodeLink(b,e));
 }
 parent.append(node);
}
paperBoard.collapsed={};
function paperRows(b,now){
 const valid=new Map(b.signals.map(r=>[r.symbol,r.validUntil??Infinity]));
 const recent=new Map();
 for(const e of b.history)if(e.state==='TP_FIRST'&&e.entry&&e.endedAt<=now&&!recent.has(e.symbol))recent.set(e.symbol,e);
 return b.rows.map(r=>{
  const exchange=b.formula.venue.toUpperCase(),journeys=[],categories=[];
  const stale=!b.fresh||!Number.isFinite(r.livePrice)||elapsed(r.quoteAt,now)===null||now-r.quoteAt>=10000;
  function append(e,done){
   const p=e.plan,up=p.state==='LONG',base=e.entry??p.reference;
   const price=done?e.tpPrice:stale?null:r.livePrice;
   const change=Number.isFinite(price)&&base>0?100*(price/base-1):null;
   const activeEntry=!done&&!stale&&now<valid.get(r.symbol)&&now<e.next&&!e.invalidAt&&
     e.state==='WAIT_ENTRY'&&price>=p.zone[0]&&price<=p.zone[1];
   const item={paper:e,validUntil:valid.get(r.symbol),id:e.id,symbol:r.symbol,exchange,direction:up?'UP':'DOWN',status:done?'REACHED':'PENDING',
    setupActive:activeEntry,filterId:b.formula.code,lastScore:p.score,startedAt:e.decision,lastSeen:done?e.endedAt:r.quoteAt,
    baselinePrice:base,lastPrice:price,currentMarketPct:change,currentPct:change===null?null:up?change:-change,
    triggerPct:p.tp,stopPct:p.sl,peakWickPct:e.entry?e.mfe:null};
   journeys.push(item);
   if(activeEntry||done)categories.push((done?'SUDAH_':'POTENSI_')+(up?'NAIK':'TURUN'));
  }
  if(r.episode)append(r.episode,false);
  if(recent.has(r.symbol))append(recent.get(r.symbol),true);
  return {...r,underlyingType:'COIN',contractType:'PERPETUAL',exchange,journeys,categories,stale,updatedAt:r.observedAt};
 });
}

function paperHistory(b){
 const box=$('historyRows'),filter=$('historyFilter').value;
 box.replaceChildren();
 for(const e of [...b.tracking,...b.history]){
  const group=(e.state==='TP_FIRST'||e.tp1)?(e.plan.state==='LONG'?'UP':'DOWN'):['WAIT_ENTRY','OPEN'].includes(e.state)?'PENDING':'OTHER';
  if(filter!=='ALL'&&filter!==group)continue;
  const line=el('p',undefined,'tiny');line.append(episodeLink(b,e,true));box.append(line);
 }
 if(!box.childElementCount)box.append(el('p','Belum ada riwayat yang sesuai.','tiny'));
}

function paperList(){
 const b=state.boards[0],list=$('paperList');
 list.replaceChildren();
 const watch=b.watch.filter(r=>!r.episode);
 if(b.tracking?.length)paperSection(list,'Dalam evaluasi',b.tracking,e=>paperCard({...e.plan,episode:e},true));
 if(watch.length)paperSection(list,'PANTAU · di luar sinyal',watch,r=>paperCard(r,true));
 $('paperHistory').replaceChildren();
 $('historyToggle').textContent='Riwayat paper terbaru ▾';
 $('historyNote').textContent='Evaluasi berdasarkan candle tertutup. Maksimal 10 hasil terakhir yang tersedia.';
 if(!$('historyRows').hidden)paperHistory(b);
}
function paperInspector(row,f=state.boards[0].formula,valid=row?.journeys?.some(e=>signalQuality(e,row).group==='FRESH')){
 const node=$('paperDetail');node.replaceChildren();
 if(!row)return;
 const info=$('eventSummary'),score=$('scoreBreakdown'),e=inspection?.event?.paper||row.episode;
 info.hidden=!e;score.hidden=!row.points?.length;
 info.replaceChildren();score.replaceChildren();
 if(e)info.append(el('p',[f.venue,e.plan.state,tm(e.decision)+' WIB',paperPhase(e),paperFollow(e),e.gapReason,e.entry?'Entry '+px(e.entry)+' · TP '+px(e.tpPrice)+' · SL '+px(e.slPrice):'Tanpa entry',e.invalidReason].filter(Boolean).join(' · '),'tiny'));
 node.append(el('strong',valid?'SINYAL VALID · PAPER':'ANALISIS MANUAL'),paperCard(row,false,valid));
 if(row.points?.length){
  score.append(el('p',f.slots.map((v,i)=>v.id+' '+nm(row.points[i],1)+'/'+v.weight).join('  ·  '),'tiny'));
 }
 if(row.zones&&!row.stale)node.append(el('p',['support','resistance'].map(s=>s.toUpperCase()+' '+(row.zones[s].map(z=>px(z.price)).join(', ')||'belum terkonfirmasi')).join('  ·  '),'tiny'));
}
async function loadAdmin(){
 const box=$('vpsAdmin');
 try{
  const response=await fetch('/api/admin',{cache:'no-store'});
  if(!response.ok){box.hidden=true;return}
  const d=await response.json(),mb=x=>nm(x/1048576,1)+' MiB',usage=x=>x.map(mb).join(' / ');
  const lines=[
   (d.ok?'Siap':'Menunggu feed')+' · Uptime '+ageText(d.uptime*1000)+' · CPU '+nm(d.cpu,1)+'%',
   'RAM '+usage(d.ram)+' · Swap '+usage(d.swap)+' · Disk '+usage(d.disk),
   'Market '+mb(d.db.market)+' · Sinyal '+mb(d.db.signals),
   ...Object.values(d.markets).map(m=>[m.market,m.formula,m.venue||'OFFLINE',m.status,m.readySymbols+'/'+m.total,'Quote '+ageText(elapsed(m.lastQuote,d.at)),'Candle '+ageText(elapsed(m.lastClosed,d.at))].join(' · ')),
   'Versi '+d.sha+' · Update '+(d.enabled?'diizinkan':'dijeda')+' · '+d.updater
  ];
  box.querySelector('div').replaceChildren(...lines.map(s=>el('p',s)));box.hidden=false;
  setTimeout(loadAdmin,30000);
 }catch{box.hidden=true}
}
let badgeTimer;
function marketBadges(data={},elapsed=0){
 clearTimeout(badgeTimer);
 let next=Infinity;
 for(const badge of document.querySelectorAll('.nav-count')){
  const button=badge.parentNode,key=button.dataset.marketView;
  const deadlines=(data[key]||[]).filter(t=>Number.isFinite(t)&&t>elapsed);
  const count=deadlines.length;
  for(const t of deadlines)next=Math.min(next,t-elapsed);
  badge.hidden=!count;badge.textContent=count?String(count):'';
  badge.setAttribute('aria-hidden','true');
  const label=button.querySelector('strong').textContent;
  const what=key==='experimental'?' sinyal aktif, dihitung per versi dan simbol':' sinyal aktif';
  button.title=count?label+' · '+count+what:label;
  button.setAttribute('aria-label',button.title);
 }
 if(Number.isFinite(next)){
  badgeTimer=setTimeout(()=>marketBadges(data,serverNow()),next+1);
 }
}
window.addEventListener('offline',stalePaper);
function binanceListNote(parent,list,market=''){
 if(!list?.canonical||!Number.isFinite(list.ageMs))return;
 const mins=Math.floor(list.ageMs/60000);
 const age=mins<1?'<1 menit':mins<60?mins+' menit':Math.floor(mins/60)+' jam';
 const stamp=new Date(list.checkedAt).toLocaleString('id-ID',{timeZone:'Asia/Jakarta',day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'});
 const line=el('span',market+'Daftar Binance · '+list.matched+'/'+list.canonical+' cocok · ','tiny');
 line.style.display='block';
 const status=el('strong',list.status);
 if(list.status==='STALE')status.style.color='var(--yellow)';
 line.append(status,' · '+stamp+' WIB · usia '+age);
 parent.append(line);
}

function renderPaper(st,expiry=false){
 clearTimeout(renderPaper.timer);
 const previous=state;
 if(!expiry&&previous?.engine==='paper'&&previous.preset===st.preset&&st.provider&&
    (!st.provider.venue||!st.provider.metadataCurrent||(!st.boards[0]?.at&&previous.boards[0]?.at&&
      st.provider.venue===previous.provider?.venue))){
  stalePaper();return;
 }
 if(!expiry&&previous?.engine==='paper'&&st.preset==='experimental'){
  st.boards=st.boards.map(b=>{
   if(b.formula.venue!=='OFFLINE')return b;
   const old=previous.boards.find(v=>v.formula.code===b.formula.code);
   return old?{...old,fresh:false,signals:[],scored:0,reason:'Snapshot terakhir'}:b;
  });
 }
 const now=serverNow();
 let next=Infinity;
 for(const board of st.boards){
  board.signals=board.signals.filter(r=>{
   const end=Math.min(r.validUntil??Infinity,r.quoteAt+10000,r.episode?.next??Infinity);
   if(end<=now)return false;
   if(Number.isFinite(end))next=Math.min(next,end);
   return true;
  });
 }
 if(Number.isFinite(next))renderPaper.timer=setTimeout(()=>{
  if(state===st&&scannerOnline&&!document.hidden)renderPaper(st,true);
 },Math.max(1,next-now+1));
 if(st.provider&&!renderPaper.admin){renderPaper.admin=true;loadAdmin()}
 state=st;
 if(!expiry){scannerOnline=true;scanResponseAt=now;scanError(null)}
 const b=st.boards[0],exp=st.preset==='experimental',spot=st.preset==='spot';
 const saved=new Map(Array.from(document.querySelectorAll('details.paper-section'),x=>[x.id,x.open]));
 marketBadges(st.navDeadlines,now);
 $('showMoves').textContent='Gerak 5% · Kripto';
 $('move5Title').textContent='Gerak 5% · Kripto';
 $('scanCompact').textContent=st.errors?'Scanner terganggu · '+st.errors:exp?'Experimental · '+st.boards.length+' formula':b?(st.provider?.readySymbols??b.scored)+'/'+(st.provider?.total??b.total)+' siap · '+b.signals.length+' sinyal':'Tidak tersedia';
 if(st.provider&&b?.rows){
  let missingCount=0,conflicts=0;
  for(const r of b.rows){
   if(r.barConflict){
    r.reason='Konflik candle '+r.barConflict.tf+' · '+tm(r.barConflict.close+1)+' WIB · menunggu konfirmasi REST';
    conflicts++;
   }else if(b.formula.code==='V1'&&['Gate','OKX'].includes(st.provider.venue)&&r.reason==='Input aktivitas tidak tersedia'){
    r.reason='Jumlah transaksi tidak tersedia · kontribusi aktivitas V1 belum pasti';
    missingCount++;
   }
  }
  const expired=b.rows.filter(r=>!r.barConflict&&r.reason==='Quote kedaluwarsa').length;
  if(expired)$('scanCompact').textContent+=' · '+expired+' quote usang';
  if(missingCount)$('scanCompact').textContent+=' · '+missingCount+' menunggu jumlah transaksi';
  if(conflicts)$('scanCompact').textContent+=' · '+conflicts+' konflik candle';
  if(!spot)binanceListNote($('scanCompact'),st.provider.binance);
 }
 $('scanCompactTime').textContent=b?.at?tm(b.at)+' WIB':'';
 $('live').textContent=st.provider?[st.provider.venue,st.provider.status].filter(Boolean).join(' · '):b?.fresh?'Paper · online':'Menunggu feed';
 $('dot').className='dot '+(b?.fresh?'':'busy');
 $('time').textContent=tm(st.serverTime);
 if(exp){
  const parent=$('paperBoards');parent.replaceChildren();
  binanceListNote(parent,st.binance?.futures,'Futures · ');
  binanceListNote(parent,st.binance?.spot,'Spot · ');
  if(!b)parent.append(el('p','Belum ada formula eksperimental aktif.','tiny'));
  for(const [title,group] of [['Formula Lama',st.boards.filter(i=>i.formula.code.startsWith('V'))],['Formula Baru',st.boards.filter(i=>['A','B','C','D'].includes(i.formula.code))],['Spot · sementara',st.boards.filter(i=>i.formula.market==='spot')]]){
   if(!group.length)continue;
   const item=paperSection(parent,title,[],()=>null,!title.startsWith('Spot'));
   item.firstChild.textContent=title+'  /  '+group.length;
   group.forEach(v=>paperBoard(item,v));
  }
 }else if(spot){
  const parent=$('paperSpot');parent.replaceChildren();
  parent.append(el('p',b.formula.venue+' Spot · 15m / 1h / 4h · sementara · '+st.spotStatus.online+' koneksi WS · '+(st.spotStatus.error||'BELI hanya saat close 1h terkonfirmasi'),'tiny'));
  binanceListNote(parent,st.provider?.binance);
  paperBoard(parent,b,true);
  const renderAll=()=>{
   const list=$('paperSpotList'),term=$('paperSpotSearch').value.trim().toUpperCase();
   list.replaceChildren();for(const r of b.rows.filter(x=>x.symbol.includes(term)))list.append(paperCard(r,true,!!boardSignal(b,r),b));
  };
  $('paperSpotSearch').oninput=renderAll;renderAll();
 }else if(b){
  if(renderPaper.venue!==b.formula.venue){
   renderPaper.venue=b.formula.venue;radarQuotes.clear();snapshotCache.clear();if(!inspection?.context)closeInspector();
  }
  if(inspection&&!inspection.context){
   const current=b.rows.find(r=>r.symbol===inspection.symbol);
   const prior=previous?.rows?.find(r=>r.symbol===inspection.symbol);
   if(current?.native&&prior?.native&&current.native!==prior.native){snapshotCache.clear();closeInspector()}
  }
  st.rows=paperRows(b,now);
  st.signals=st.rows.flatMap(r=>r.journeys.filter(e=>e.setupActive)).sort((a,b)=>b.lastScore-a.lastScore);
  updateRadarQuotes(st.rows);renderHybridMarket();hotMovers(st.highMove);
  renderTop(st.signals,b.formula.venue+' · '+b.formula.code,b.at||st.serverTime);
  $('marketWatchTitle').nextElementSibling.textContent=b.formula.venue+' · Futures USDT';
  $('categoryNote').textContent='Potensi dari sinyal aktif · Sudah dari TP pertama yang tercatat';
  renderRows();
  $('engineNote').textContent=b.formula.code+' · '+b.formula.name+' · Paper saja. Skor bukan probabilitas.';
  if(b.formula.code==='V1'&&['Gate','OKX'].includes(st.provider?.venue))$('engineNote').textContent+=' Jumlah transaksi tidak disediakan. V1 menunggu jika kontribusi aktivitas belum pasti.';
  $('methodNote').textContent='Harga entry memakai open candle penuh pertama di dalam zona. TP dan SL dihitung dari entry proksi. PANTAU tidak dihitung sebagai sinyal.';
  $('search').placeholder='Cari semua koin';
  paperList();syncInspector();
 }
 if((exp||spot)&&inspection?.context)syncInspector();
 for(const d of document.querySelectorAll('details.paper-section'))if(saved.has(d.id))d.open=saved.get(d.id);
}

function render(st){
 if(st.engine==='paper'){renderPaper(st);return}
 state=st;scannerOnline=true;scanResponseAt=Date.now();updateRadarQuotes(st.rows||[]);renderHybridMarket();
 if(st.preset==='experimental')renderFormula(st);
 if(st.engine==='3+3'){
  $('historyToggle').textContent='Riwayat AVG · 6 jam terakhir';
  for(const [id,note] of Object.entries({
    researchNote:'Engine 3+3 · Futures dan Experimental dievaluasi terpisah.',
    engineNote:'Engine 3+3 · skor arah, bukan probabilitas. Harga entry hanya jika tersedia.',
    categoryNote:'Potensi menampilkan entry riset segar. Sudah menampilkan target simulasi AVG selama 6 jam.',
    historyNote:'Hasil uji target/stop dari candle 1m asli; bukan profit atau order yang dieksekusi.',
    methodNote:'Binance USDⓈ-M · Skor menunjukkan bias. Entry riset berlaku 15 menit. Lihat Data untuk evaluasi 30 menit.'
  })){if($(id))$(id).textContent=note;}
 }
 if(Date.now()-liveAt>15000||!topSnapshot)renderTop(st.signals,'HTTP snapshot',Date.now());
 else renderTop(topSnapshot.signals,topSnapshot.source,topSnapshot.at);
 const done=st.processed||0, total=st.total||0;
 const pctDone=total?Math.min(100,Math.round(done/total*100)):0;
 $('progress').style.width=pctDone+'%';
 const activeMode=modeLabel(st.mode);
 $('message').textContent=st.configPending?`Scan ${activeMode} berjalan. Mode pilihan akan dimulai sesudahnya.`:st.message;
 $('scanCompact').textContent=(st.running?'Scan berjalan':'Scan selesai')+' · '+(st.activeSignals||0)+'/'+(st.activeLimit||10)+' aktif · '+done+'/'+(total||'—')+' diproses · '+(st.successful||0)+' siap'+(st.failed?' · '+st.failed+' gagal':'')+(st.cacheSkipped?' · '+st.cacheSkipped+' cache tertunda':'')+(st.updatePending?' · Update pending':'');
 $('scanCompactTime').textContent=tm(st.completedAt||st.startedAt)+' WIB';
 $('scanDetails').textContent=st.engine==='3+3'?'3+3 · '+(st.successful||0)+'/'+total+' skor siap · hasil uji terpisah' : `Top ${st.activeSignals||0}/${st.activeLimit||10} aktif · ${done}/${total||'…'} pair · ${st.computed??st.successful??0} dihitung · ${st.successful||0} siap (${st.reused||0} reuse) · ${st.trackedSignals||0} dipantau · ${st.failed||0} gagal · ${st.cacheSkipped||0} menunggu cache · ${st.startedAt?Math.max(0,Math.round(((st.completedAt||Date.now())-st.startedAt)/1000))+'s':'—'} · ${st.updatePending?'UPDATE PENDING':st.phase||'—'} · candle 5m, quote watch ±30 detik`;
 const p=st.phaseMetrics?.promotion;const ps=$('promotionStats');if(ps)ps.textContent=p?'Promosi: '+(p.PROMOTED||0)+' diterima / '+(p.ELIGIBLE||0)+' lolos gate · '+(p.NO_SETUP||0)+' arah tanpa setup · '+(p.NO_FRESH_QUOTE||0)+' quote kosong · '+(p.STALE_CANDLE||0)+' candle tua · '+(p.CHASE||0)+' terlambat · '+(p.LOW_TURNOVER||0)+' volume rendah · '+(p.ADVERSE||0)+' adverse · '+(p.COOLDOWN||0)+' cooldown · '+(p.RANK_LIMIT||0)+' ranking · '+(p.RANK_DISPLACED||0)+' geser tampilan · '+(p.TRACKING_LIMIT||0)+' batas tracking · '+(st.phaseMetrics.publicationErrors||0)+' error publikasi':'';
 $('scanStats').replaceChildren();
 for(const [name,value] of [['Pair aktif',st.universe||'…'],['Sesuai mode',st.eligible||'…'],['Dalam antrean',total||'…'],['Tanpa ticker',st.missingTicker||0]]){
   const b=el('span',undefined,'stat-item');b.append(el('b',String(value)),el('span',name));$('scanStats').append(b);
 }
 $('time').textContent=tm(st.completedAt||st.startedAt);
 $('live').textContent=st.running?`${activeMode} · ${pctDone}%`:`${activeMode} · siklus selesai`;
 $('dot').className='dot '+(st.running?'busy':st.errorCount&&st.processed===0?'bad':'');
 const filtered=visibleRows(st.rows||[]);
 countPanels(filtered);hotMovers(st.highMove);renderRows();syncInspector();
 scanError(st.errors?.length?'Gangguan Binance · '+(st.errorCount??st.errors.length)+' error · klik detail':'',st.errors?.length?st.errors.slice(0,5).join('\n'):'');
}

function selectDashboard(next){
 if(next===dashboardPreset)return;
 clearTimeout(renderPaper.timer);
 dashboardPreset=next;closeInspector();
 scanRequest?.abort();scanRequest=null;
 state=topSnapshot=lastInspectorSelection=null;
 scannerOnline=false;liveAt=0;
 $('historyRows').replaceChildren();$('historyRows').hidden=true;
 $('search').value='';
 $('topLiveCards').replaceChildren();$('topLiveStatus').textContent='Menunggu skor';
 $('scanCompact').textContent='Memuat '+(next==='experimental'?'Experimental':'Futures')+'…';
 $('scanCompactTime').textContent='';
 $('engineNote').textContent='';
 $('topTitle').textContent=next==='experimental'?'Top 3 entry riset':'Top 3 sinyal aktif';
 $('countNote').textContent='';
 scanError(null);countPanels([]);categorySwitch('ALL',false);
 if(next==='experimental')renderFormula({});
 poll();
}
function renderFormula(st){
 const f=st.formula,counts=st.counts,p=f?.evaluation;
 const version=f?.version||'',cut=version.lastIndexOf('-');
 $('formulaName').textContent=(cut>0?version.slice(0,cut):version)||'—';
 $('formulaVersion').textContent=cut>0?'Versi '+version.slice(cut+1):'';
 $('formulaFrames').textContent=f?MTF_MODES.SCALPING.map(tf=>tf+(f.windows?' ('+f.windows[tf]+')':'')).join(' / '):'';
 for(const [group,id] of [['PRIMARY','formulaPrimary'],['SECONDARY','formulaSecondary']]){
  const box=$(id);box.replaceChildren();
  for(const slot of f?.slots||[]){
   if(slot.group!==group)continue;
   const cell=el('div'),label=el('b',slot.id);
   label.append(el('span',slot.weight+'%'));
   cell.append(label,el('small',slot.periods.join(' / ')+(slot.periods15m?' | 15m: '+slot.periods15m.join('/') : '')));box.append(cell);
  }
 }
 const total=counts?Object.values(counts).reduce((a,b)=>a+b,0):null;
 $('formulaSample').textContent=counts?nm(total,0)+' observasi':'';
 const bar=$('formulaBar'),grid=$('formulaCounts');bar.replaceChildren();grid.replaceChildren();
 const states=[['TARGET','Target','green'],['STOP','Stop','red'],['TIMEOUT','Timeout','dim'],
  ['AMBIGUOUS','Ambigu','yellow'],['PENDING','Pending','cyan'],['UNOBSERVED','Tanpa data','stroke'],['NEUTRAL','Netral','text']];
 for(const [key,label,color] of states){
  const n=counts?counts[key]||0:null,tint='var(--'+color+')';
  if(!n&&['UNOBSERVED','NEUTRAL'].includes(key))continue;
  const cell=el('span',label);cell.style.setProperty('--ink',tint);cell.append(el('b',nm(n,0)));grid.append(cell);
  if(n){const segment=el('i');segment.style.background=tint;segment.style.flex=n;bar.append(segment)}
 }
 const problem={WARMUP:'Menunggu candle tertutup',NO_PRESET:'Preset Experimental belum dipilih',
  CONFIG_ERROR:'Periksa preset Experimental di formulas.json',WEBSOCKET_OFF:'WebSocket tidak aktif'};
 $('formulaPolicy').textContent=problem[st.status]||(p?
  'Simulasi '+p.horizons.AVG+' menit · TP '+p.targetPct+'% / SL '+p.stopPct+'% · Sampel bisa tumpang tindih':
  f?'Riwayat evaluasi belum tersedia':'Menunggu data Experimental');
}

// Keep the regular refresh for quotes. Probe only a small version counter near close.
let probing=false;
async function probePublication(){
 if(!nativePipeline||document.hidden||probing||scanRequest||!Number.isFinite(state?.publication))return;
 const phase=serverNow()%60000;
 if(phase<1500||phase>17000)return;
 probing=true;
 const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),1800),current=state;
 try{
  const r=await fetch('/api/publication',{cache:'no-store',signal:ctl.signal});
  if(!r.ok)return;
  const d=await r.json();
  if(!document.hidden&&state===current&&d.version!==current.publication&&!scanRequest)await poll();
 }catch{}finally{clearTimeout(timer);probing=false}
}

function measurePublication(data,renderStart){
 if(!nativePipeline||!serverClock||document.hidden)return;
 const published=data.metrics?.[data.preset]?.publishedAt;
 if(!published||published===measurePublication.last)return;
 measurePublication.last=published;
 const clock=serverClock;
 requestAnimationFrame(()=>requestAnimationFrame(()=>{
  if(document.hidden||state!==data)return;
  const now=monotonic(),upper=Math.ceil(clock.at+now-clock.local-published);
  const samples=measurePublication.samples??=[];
  samples.push({market:data.preset,version:data.publication,published,paintUpperMs:upper,
    paintLowerMs:Math.max(0,Math.floor(upper-clock.rtt)),rttMs:Math.ceil(clock.rtt),renderMs:Math.ceil(now-renderStart)});
  if(samples.length>60)samples.shift();
 }));
}

async function poll(force=false){
 if(scanRequest)return;
 const started=monotonic(),ctl=scanRequest=new AbortController(),timer=setTimeout(()=>ctl.abort(),nativePipeline?4500:18000);
 try{
  const query=new URLSearchParams({mode:$('mode').value,min_turnover:$('turnover').value,preset:dashboardPreset});
  if(force)query.set('force','1');
  const r=await fetch('/api/scan?'+query,{signal:ctl.signal,cache:'no-store'});
  const d=await r.json();
  if(ctl!==scanRequest)return;
  if(!r.ok)throw Error(d.error||'Server error');
  if(dashboardPreset==='experimental'&&d.preset!=='experimental')throw Error('Server belum menyediakan dashboard Experimental');
  syncClock(d.engine==='paper'?d.serverTime:null,started);
  const before=monotonic();
  render(d);
  measurePublication(d,before);
 }catch(e){
  if(ctl!==scanRequest)return;
  marketBadges();hotMovers();scannerOnline=false;$('dot').className='dot bad';$('live').textContent='Offline';
  $('scanCompact').textContent='Scanner offline · data terakhir tidak fresh';
  scanError('Scanner offline · klik detail','Tidak tersambung ke server scanner: '+e.message);repaintFreshness();
 }finally{
  clearTimeout(timer);if(scanRequest===ctl)scanRequest=null;
 }
}
// Coin detail. The inspected bar is historical, the indicator cards always use the latest close.
const periods={'1m':60000,'5m':300000,'15m':900000,'1h':3600000,'4h':14400000};
let detailView=null,detailRequest=null,detailTimer=null,detailFocus=null;const snapshotCache=new Map();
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
function eventKey(e){
 return e?String(e.id??[e.direction,e.startedAt,e.baselinePrice].join(':')):null;
}
function recordedPlan(e){
 if(e?.paper&&!e.paper.entry)return null;
 const entry=e?.baselinePrice,sign=e?.direction==='UP'?1:e?.direction==='DOWN'?-1:0;
 const rewardPct=e?.triggerPct,riskPct=e?.stopPct;
 if(!sign||![entry,rewardPct,riskPct].every(v=>Number.isFinite(v)&&v>0))return null;
 const tp=entry*(1+sign*rewardPct/100),sl=entry*(1-sign*riskPct/100);
 if(![tp,sl].every(v=>Number.isFinite(v)&&v>0))return null;
 return {entry,tp,sl,riskPct,rewardPct,rr:rewardPct/riskPct,side:sign===1?'LONG':'SHORT',outside:false,recorded:true};
}
function chartPlan(d){if(state?.engine==='paper')return inspection?.event?.paper?.entry?recordedPlan(inspection.event):null;return state?.engine==='3+3'?(inspection?.event?.candidate&&!inspection?.event?.episode?null:recordedPlan(inspection?.event)):overlayKind==='event'?recordedPlan(inspection?.event):detailPlan(d)}
function levelPrice(v){return Number.isFinite(v)?v.toLocaleString('en-US',{maximumSignificantDigits:10,useGrouping:false}):'-'}
function levelDigits(value){
 const [base,exp='0']=String(value).toLowerCase().split('e');
 return Math.max(0,(base.split('.')[1]?.length||0)-Number(exp));
}
function prettyLevel(plan,value){
 if(!Number.isFinite(value)||!plan)return levelPrice(value);
 const entry=plan.entry,tp=plan.tp,sl=plan.sl;
 if(![entry,tp,sl].every(v=>Number.isFinite(v)&&v>0))return levelPrice(value);
 let digits=Math.min(20,Math.max(entry>=1?2:0,levelDigits(entry)));
 for(;digits<20;digits++){
  const e=Number(entry.toFixed(digits)),t=Number(tp.toFixed(digits)),s=Number(sl.toFixed(digits));
  if(e>0&&t>0&&s>0&&(t-e)*(tp-entry)>0&&(s-e)*(sl-entry)>0&&
     Math.abs((t-e)-(tp-entry))<=Math.abs(tp-entry)*.10+1e-15&&Math.abs((s-e)-(sl-entry))<=Math.abs(sl-entry)*.10+1e-15)break;
 }
 const str=value.toFixed(digits);
 return Number(str)>0?(str.includes('.')?str.replace(/0+$/,'').replace(/\.$/,''):str):levelPrice(value);
}
function renderPlan(d){
 const box=$('levels'),p=detailPlan(d);
 box.replaceChildren();
 const title=el('div',undefined,'plan-title');
 title.append(el('h3','Ilustrasi setup ATR 5m'),el('strong',p&&!p.outside?'WATCH '+p.side:'WAIT',p&&!p.outside?(p.side==='LONG'?'up':'down'):'flat'));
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
  const number=el('strong',prettyLevel(p,value));number.title='Level asli '+String(value)+' · pembulatan tampilan';card.append(el('span',label),number,el('small',sub));grid.append(card);
 }
 box.append(grid,el('p','R:R bruto 1 : '+nm(p.rr,2)+'  |  USDT  |  Acuan '+tm(d.indicators['5m'].time+1)+' WIB','plan-rr'));
 const quoteNote=p.outside?'WAIT: harga snapshot berada di luar batas TP/SL. Level lama tidak aktif.':
  p.quote===null?'Harga terakhir tidak tersedia. Level hanya ilustrasi.':
  'Harga snapshot '+levelPrice(p.quote)+' ('+pc(100*(p.quote/p.entry-1))+' dari entry). Entry adalah harga acuan, bukan harga market.';
 box.append(el('p',quoteNote,p.outside?'plan-alert':'detail-help'),
  el('p','Setup detail 5m terpisah dari R8 Signal Engine; SL 1.5 ATR, TP 1.5 kali risiko. Belum diuji, belum termasuk biaya/slippage atau tick size. Level dibulatkan untuk tampilan. Buka ulang detail untuk snapshot baru.','detail-help'));
}
function renderZones(zones,tf,latest){
 const box=$('zonePanel');box.hidden=!zones;box.replaceChildren();
 if(!zones)return [];
 const swing=tf==='1h'||tf==='4h',set=zones[swing?'swing':'scalping'];
 box.append(el('h3','Support & resistance · '+(swing?'Swing':'Scalping')));
 if(!set){
  box.append(el('p','Menunggu 99 candle tertutup berurutan pada '+MTF_MODES[swing?'SWING':'SCALPING'].join(', '),'detail-help'));
  return [];
 }
 const list=el('div',undefined,'zone-list'),levels=[];
 for(let i=0;i<3;i++){
  if(!set.support[i]&&!set.resistance[i])break;
  for(const [series,key,cls] of [[set.support,'S','up'],[set.resistance,'R','down']]){
   const zone=series[i],cell=el('div'),label=key+(i+1);
   cell.append(el('b',label,cls));
   if(zone){
    cell.append(el('span',levelPrice(zone.price)),el('small',pc(zone.distancePct)+' · '+zone.strength+' pivot'),
     el('small',zone.frames.join(' / ')+(zone.confirmedAt?' · '+tm(zone.confirmedAt):'')));
    levels.push({label,cls,price:zone.price});
   }else cell.append(el('span','—'));
   list.append(cell);
  }
 }
 const note=(set.quote?'Harga snapshot ':'Close '+(swing?'15m ':'1m '))+levelPrice(set.reference)+
  (levels.length<6?' · Hanya zona dengan ≥2 pivot terkonfirmasi ditampilkan':' · Kekuatan dihitung dari jumlah pivot')+
  (latest?'':' · Garis hanya di jendela terbaru');
 box.append(list,el('p',note,'detail-help'));
 return latest?levels:[];
}
function plot(){
 const svg=$('chart'),tools=$('chartTools'),info=$('chartInfo');
 const {data,tf,offset,zoom,showEma,showPlan}=detailView,all=chartBars(data,tf),step=periods[tf];
 const p=chartPlan(data);
 const w=Math.max(296,Math.round(svg.getBoundingClientRect().width)||620),h=w<470?280:330;
 const right=w-88,top=18,bottom=h-91,base=h-26;
 const count=Math.max(10,Math.min(120,Math.floor((right-8)/[5,8,13,20][zoom])));
 const end=all.length-Math.min(offset,Math.max(0,all.length-count)),start=Math.max(0,end-count);
 const bars=all.slice(start,end);
 const zones=renderZones(data.zones,tf,end===all.length);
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
 if(zones.length)tools.append(control('S/R',detailView.showZones,()=>{detailView.showZones=!detailView.showZones;plot()}));
 for(const delta of [-1,1]){
  const b=control(delta<0?'−':'+',null,()=>{detailView.zoom+=delta;plot()});
  b.setAttribute('aria-label',delta<0?'Perkecil candle':'Perbesar candle');
  b.disabled=zoom+delta<0||zoom+delta>3;
  tools.append(b);
 }
 const nav=el('span',undefined,'chart-nav');
 const prev=control('‹',null,()=>refresh(tf,all.length-end+Math.floor(count*.7)));
 const next=control('›',null,()=>refresh(tf,Math.max(0,all.length-end-Math.floor(count*.7))));
 const latest=control('Kini',null,()=>refresh(tf,0));
 prev.className='page-start';prev.disabled=start===0;next.disabled=latest.disabled=end===all.length;
 prev.setAttribute('aria-label','Candle lebih lama');next.setAttribute('aria-label','Candle lebih baru');
 nav.append(prev,next,latest);tools.append(nav);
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
 if(detailView.showZones)priceLevels.push(...zones.map(z=>z.price));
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
 if(detailView.showZones){
  for(const z of zones){
   const cy=y(z.price);
   line(6,cy,right,cy,'sr-line '+z.cls);
  }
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
   const label=l.label+' '+prettyLevel(overlay,l.price),badgeW=Math.min(right-12,Math.max(44,label.length*6.3+12));
   line(6,l.raw,right,l.raw,'plan-line '+l.cls);
   if(Math.abs(l.labelY-l.raw)>1)line(9,l.raw,9,l.labelY,'plan-line '+l.cls);
   add('rect',{x:9,y:l.labelY-8,width:badgeW,height:16,rx:3,class:'plan-badge'});
   add('text',{x:14,y:l.labelY+3,class:'plan-label '+l.cls},label);
  }
 }
 if(detailView.showZones){
  for(const z of zones){
   add('text',{x:(overlay?right-66:8)+(Number(z.label[1])-1)*22,y:y(z.price)+4,class:'sr-tag '+z.cls},z.label);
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
  (overlay?(overlay.recorded?' Garis entry, TP dan SL berasal dari observasi tercatat, tanpa order.':' Garis entry, TP, SL adalah acuan setup ATR 5m saat snapshot; bukan sinyal historis.'):'');
}
function renderIndicators(){
 const {data:d,tf,filter}=detailView,oi=d.openInterest,a=d.analysis,ind=d.indicators;
 const bar=chartBars(d,tf).at(-1),flow=bar?.closeTime===ind[tf].time?pressure(bar):null;
 const card=$('flowCard'),color=dir(flow?.net);
 $('flowHeading').textContent='Arus transaksi · '+tf+' · tutup '+tm(bar?.closeTime+1)+' WIB';
 card.replaceChildren();
 const title=el('div',undefined,'flow-title');
 const spot=d.market==='spot';
 title.append(el('b',color==='up'?(spot?'▲ Beli dominan':'▲ Beli dominan · Long'):color==='down'?(spot?'▼ Jual dominan':'▼ Jual dominan · Short'):flow?'Seimbang':'Belum tersedia',color),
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
 const labels={all:'Semua',up:spot?'▲ Naik':'▲ Long',down:spot?'▼ Turun':'▼ Short',flat:'Netral'};
 for(const [key,label] of Object.entries(labels)){
  const button=control(label,filter===key,()=>{detailView.filter=key;renderIndicators()});
  if(key==='up'||key==='down')button.className=key;
  tools.append(button);
 }
 for(const [label,value,measure] of fields){
  if(spot&&/^(VWAP|Mark price|OI |Funding|Nilai OI)/.test(label))continue;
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
 const tf=inspection?.context?[d.market==='spot'?'15m':'5m',...Object.keys(periods)].find(k=>chartBars(d,k).length):'5m';
 if(!tf)throw Error('Candle tertutup belum tersedia.');
 detailView={data:d,tf,offset:0,filter:'all',zoom:1,showEma:true,showPlan:true,showZones:true};
 $('detailGrid').hidden=false;$('technicalPanel').hidden=false;
 $('detailTime').textContent=(inspection?.context?'Grafik pasar terkini · '+d.source+' · ':'')+'Penutupan '+tf+' terakhir '+tm(d.indicators[tf].time+1)+' WIB';
 $('priceDetailLabel').textContent=Number.isFinite(d.lastPrice)?'Harga snapshot (bukan live)':'Close '+tf+' terakhir';$('priceDetail').textContent=px(d.lastPrice??d.indicators[tf].close)+' USDT';$('priceDetail').title=Number.isFinite(d.lastPrice)?'Harga snapshot saat detail diambil; bukan ticker live':'Penutupan '+tf+' terakhir; harga snapshot tidak tersedia';
 $('statusDetail').className=d.analysis.status==='WATCH LONG'?'up':d.analysis.status==='WATCH SHORT'?'down':'';
 $('statusDetail').textContent=d.analysis.status+' · '+d.analysis.marketRegime+' · analisis '+tf;
 const ul=$('reasons');ul.replaceChildren();
 for(const line of d.analysis.reasons)ul.append(el('li',line));
 renderPlan(d);
 $('atrDetails').open=!inspection||overlayKind==='atr';
 if(inspection){$('overlayControls').hidden=!recordedPlan(inspection.event);$('overlayKind').value=overlayKind;}
 $('issues').textContent=d.issues?.length?'Catatan API · '+d.issues.join(' | '):'Data read-only. Belum divalidasi backtest.';
 plot();renderIndicators();
}
function switchWorkspace(view){
 const signals=view==='signals';$('signalResults').hidden=!signals;$('move5Panel').hidden=signals;
 $('showSignals').setAttribute('aria-pressed',String(signals));$('showMoves').setAttribute('aria-pressed',String(!signals));
 if(!signals){document.querySelectorAll('[data-category]').forEach(b=>{b.classList.remove('active');b.setAttribute('aria-pressed','false')});}
 document.querySelectorAll('[data-nav]').forEach(b=>b.setAttribute('aria-current',String(b.dataset.nav===view)));
}
function selectWorkspace(view){
 if(view==='signals'){categorySwitch(active);return}
 switchWorkspace('moves');$('move5Panel').scrollIntoView({block:'nearest',behavior:'instant'});
}
function drawerMode(){return !!(inspection?.context&&!inspection.context.inline)||window.innerWidth<1440||$('signalWorkspace').classList.contains('wide-table')}
function syncDrawer(){
 const modal=!!inspection&&drawerMode(),detail=$('detail');$('signalWorkspace').classList.toggle('inspector-open',!!inspection);$('inspectorRail').hidden=!!inspection;
 $('drawerBackdrop').hidden=!modal;document.body.classList.toggle('drawer-open',modal);
 if(modal){detail.setAttribute('role','dialog');detail.setAttribute('aria-modal','true')}
 else{detail.removeAttribute('role');detail.removeAttribute('aria-modal')}
}
function inspectorRow(){return (state?.rows||[]).find(r=>r.symbol===inspection?.symbol)}
function renderEventSummary(row){
 const box=$('eventSummary');box.hidden=false;box.replaceChildren();
 const e=inspection.event,plan=recordedPlan(e),q=signalQuality(e,row,{present:inspection.eventPresent});
 const headerScore=$('inspectorScore');if(headerScore){headerScore.hidden=!e;headerScore.replaceChildren();if(e)headerScore.append(scoreBadge(Math.round(e.lastScore*100)/100,q));}
 const head=el('div',undefined,'inspector-meta');
 head.append(el('b',e?(e.direction==='UP'?'LONG':'SHORT')+' · '+e.status:'Pantauan pair',e?(e.direction==='UP'?'up':'down'):'flat'));
 if(e){const label=el('span',engineFilterLabel(e.filterId),'tiny');if(e.filterId)label.title=e.filterId;head.append(label);}
 box.append(head);
 if(e){const meta=el('div',undefined,'freshness-meta');meta.append(freshnessBadge(q),el('span','Umur '+ageText(q.age)+' · Quote '+ageText(q.quoteAge)+' · Close '+ageText(q.candleAge)));box.append(meta);if(q.group!=='FRESH')box.append(el('p',q.reasons.join(' · '),'freshness-info'));}
 const episode=e?.episode||(!e&&row?.episode);
 if(episode){
  const p=episode.plan,o=episode.result,expired=Date.now()>=episode.expiresAt;
  box.append(el('p','Snapshot riset · '+tm(episode.decision)+' WIB · '+episode.state+' · '+(expired?'EXPIRED · JANGAN KEJAR':episode.freshness),'detail-help'));
  box.append(el('p','Entry '+px(o.entry)+' · TP '+px(o.tp)+' ('+pc(p.target)+') · SL '+px(o.sl)+' ('+pc(-p.stop)+')','detail-help'));
  if(Number.isFinite(p.risk90))box.append(el('p','MAE P90 '+pc(-p.risk90)+' · Wick P90 '+pc(p.wick90)+' · n '+p.n+' / '+p.blocks+' blok. Risiko dapat melampaui P90.','detail-help'));
  if(p.range)box.append(el('p','Rentang estimasi antarblok '+pc(p.range[0])+' hingga '+pc(p.range[1])+(p.obstacle?' · Ada zona sebelum target':''),'detail-help'));
  if(p.sr)box.append(el('p','Zona saat keputusan · S1 '+px(p.sr.support[0]?.price)+' · R1 '+px(p.sr.resistance[0]?.price),'detail-help'));
 }else if(!e&&row?.gate?.reasons?.length){
  box.append(el('p','WAIT · '+row.gate.reasons.map(k=>gateLabels[k]||k).join(' · '),'detail-help'));
 }else if(!e){box.append(el('p',state?.engine==='3+3'?'Pantauan skor. Belum ada sinyal entry terverifikasi.':'Tidak ada event dipilih. Analisis snapshot terpisah dari R8 Signal Engine.','detail-help'))}
 else if(e.candidate){box.append(el('p','Bias skor 3+3, bukan entry. Entry, TP dan SL belum tersedia untuk sinyal ini.','detail-help'))}
 else{
  if(plan){
   const grid=el('div',undefined,'event-grid');
   for(const [label,v,sub,cls] of [['Entry acuan',plan.entry,'Harga sinyal','plan-entry'],['TP target',plan.tp,pc(plan.rewardPct)+' bruto','plan-tp'],['SL indikatif',plan.sl,pc(-plan.riskPct)+' bruto','plan-sl']]){
    const c=el('div',undefined,'plan-tile '+cls),number=el('strong',prettyLevel(plan,v));number.title='Level asli '+String(v)+' · pembulatan tampilan';c.append(el('span',label),number,el('small',sub));grid.append(c);
   }
   box.append(grid,el('p','R:R bruto 1 : '+nm(plan.rr,2)+' · '+tm(e.startedAt)+' WIB','plan-rr'));
  }
  const direction=e.direction==='DOWN'?-1:1;
  box.append(el('p',(e.evaluation?'Harga saat horizon selesai ':'Harga terakhir event (quote/close) ')+px(e.lastPrice)+' · '+pc(e.currentMarketPct??(direction*e.currentPct))+' · '+tm(e.lastSeen)+' WIB','detail-help'),
   el('p','Puncak close 5m '+pc(e.peakMarketPct??(direction*e.peakClosePct))+' · Puncak wick '+pc(Number.isFinite(e.peakWickPct)?direction*e.peakWickPct:null),'detail-help'),
   el('p',(!inspection.eventPresent?'Event tidak ada di payload terbaru; status terakhir, bukan sinyal baru. ':e.status!=='PENDING'||!e.setupActive?'Level historis; setup tidak aktif. ':'')+'Acuan / target / stop tercatat, bukan harga eksekusi. '+(e.evaluation?'Hasil uji candle 1m, bukan transaksi.':'Outcome berdasarkan close 5m; biaya belum termasuk.')+'','detail-help'));
 }
 const fresh=isQuoteFresh(row)&&scanConnected()&&!row?.stale;
 if(fresh)box.append(el('p','Quote scanner segar '+px(row.livePrice)+' · '+tm(row.quoteAt)+' WIB','detail-help'));
 else if(Number.isFinite(row?.livePrice)&&Number.isFinite(row?.quoteAt))box.append(el('p','Quote scanner lama '+px(row.livePrice)+' · '+tm(row.quoteAt)+' WIB (bukan live)','detail-help'));
 else box.append(el('p','Quote scanner segar tidak tersedia.','detail-help'));
 if(row)box.append(el('p','15m '+pc(row.pct15m)+' · 1H '+pc(row.pct60m)+' · 24H '+pc(row.pct24h)+' · OI 15m '+pc(row.oi15mPct),'detail-help'));
}
const FACTORS=[['trend','Trend',15],['activity','Activity',20],['flow','Flow',20],['structure','Structure',20],['timing','Timing',15],['momentum','Momentum',10]];
function engineFilterLabel(id){
 if(id==='R08_MULTI_CORE')return 'R8 Signal Engine · Core';
 if(id==='R08_MULTI_FULL')return 'R8 Signal Engine · Full';
 return id||'Formula belum diketahui';
}
function renderScore(row){
 const box=$('scoreBreakdown');box.hidden=false;box.replaceChildren();
 const side=inspection.event?.direction;
 const breakdown=side?row?.r08Breakdown?.[side]:null;
 if(state?.engine==='3+3'){
  const model=inspection.event?.candidate?inspection.event:row;
  box.append(el('b',inspection.event?.episode?'Skor saat keputusan · 3+3':inspection.event?.evaluation?'Skor terkini · terpisah dari hasil historis':'Engine 3+3 · rincian skor'),mtfInspector(model));return;
 }
 const head=el('div',undefined,'inspector-meta');head.append(el('b','R8 Signal Engine · skor terbaru'));
 if(breakdown&&Number.isFinite(breakdown.core)&&Object.keys(breakdown.points||{}).length)head.append(el('strong',nm(breakdown.core,0)+' / 100','score'));
 box.append(head);
 if(!breakdown||!Object.keys(breakdown.points||{}).length){box.append(el('p',side?'Rincian R8 Signal Engine untuk arah ini belum tersedia.':'Pilih event dengan arah UP/DOWN untuk rincian faktor.','detail-help'),mtfInspector(inspection.event));return}
 const grid=el('div',undefined,'factor-grid');
 for(const [key,label,max] of FACTORS){
  const val=breakdown.points[key],valid=Number.isFinite(val)&&val>=0&&val<=max;
  const line=el('div',undefined,'factor'),track=el('div',undefined,'factor-track'),fill=el('i');
  if(valid){fill.style.width=100*val/max+'%';track.append(fill)}
  line.append(el('span',label),track,el('span',(valid?nm(val,0):'—')+'/'+max,'factor-value'));grid.append(line);
 }
 box.append(grid,el('p',(row.stale?'Data tersimpan · ':'')+'Dihitung '+tm(row.computedAt)+' WIB · close 5m '+tm(row.lastClosed5m)+' WIB. Skor heuristik, bukan probabilitas. Bukan rincian skor pada waktu event pertama muncul.','detail-help'));
 if(inspection.event?.filterId!=='R08_MULTI_CORE')box.append(el('p','Formula event berbeda dari R8 Signal Engine Core; faktor ini hanya konteks.','detail-help'));
 box.append(mtfInspector(inspection.event));
}
function openBoardDetail(board,row){
 const p=row.episode?.plan||row,f=board.formula;
 const formula={...f,venue:p.venue||f.venue,id:row.episode?.version||f.id};
 const context={formula,row,native:p.native};
 if(row.episode&&(formula.id!==f.id||formula.venue!==f.venue))context.record=episodeRecord(board,row.episode);
 openDetail(row.symbol,null,context);
 if(!board.closed&&!row.stale&&!row.episode&&row.reference&&!row.zones){
  fetch('/api/paper/inspect?'+new URLSearchParams({code:f.code,symbol:row.symbol}),{cache:'no-store'})
   .then(r=>r.json()).then(x=>{
    if(inspection?.context!==context||x.symbol!==row.symbol||x.code!==f.code||x.observedAt!==row.observedAt||
       (x.venue||'Binance')!==formula.venue||x.native!==p.native||!x.zones)return;
    context.zones=x.zones;renderContext(context);
   }).catch(()=>{});
 }
}
function recordLink(r,label,inline=false){
 const button=el('button',label||r.symbol,'coin-link');
 button.type='button';
 button.onclick=()=>openDetail(r.symbol,null,{record:r,inline,native:r.native,
  formula:{market:'futures',venue:r.venue,code:r.formula,id:r.version}});
 return button;
}
function episodeRecord(b,e){
 const p=e.plan;
 return {symbol:e.symbol,formula:e.code,version:e.version,venue:p.venue||b.formula.venue,native:p.native,
  direction:p.state,timeWib:new Date(e.decision).toLocaleString('id-ID',{timeZone:'Asia/Jakarta'}),
  score:p.score,outcome:paperPhase(e),entry:e.entry,tp:e.tpPrice,sl:e.slPrice};
}
function episodeLink(b,e,inline=false){
 const p=e.plan;
 const label=[tm(e.decision)+' WIB',e.symbol,p.state,paperPhase(e),paperFollow(e),e.gapReason,
  e.entry?'Entry '+px(e.entry):'Tanpa entry',e.invalidAt?'Invalid '+tm(e.invalidAt):null].filter(Boolean).join(' · ');
 return recordLink(episodeRecord(b,e),label,inline);
}
function renderContext(c){
 const f=c.formula,info=$('eventSummary'),score=$('scoreBreakdown'),node=$('paperDetail');
 $('largeTradeInspector').hidden=true;
 $('inspectorScore').hidden=true;
 if(c.record){
  const r=c.record;
  info.hidden=score.hidden=true;
  node.replaceChildren(el('strong','Rekaman · '+r.timeWib+' WIB'),
   el('p',[f.code,f.id,f.venue,r.direction||r.predicted,r.outcome,r.actual?'Gerak '+r.horizonMin+'m · '+r.actual:null,
    Number.isFinite(r.score)?'Skor '+nm(r.score,2):'Skor tidak tersedia'].filter(Boolean).join(' · '),'tiny'));
  if(r.entry!=null)node.append(el('p','Entry '+px(r.entry)+' · TP '+px(r.tp)+' · SL '+px(r.sl),'tiny'));
  if(r.actual)node.append(el('p','Naik '+pc(r.maxUpPct)+' · Turun '+pc(r.maxDownPct),'tiny'));
  return;
 }
 const board=state?.boards?.find(b=>b.formula.id===f.id&&b.formula.venue===f.venue&&b.formula.market===f.market);
 if(!board&&state?.boards){closeInspector();return}
 const symbol=inspection.symbol;
 if(c.native&&board?.rows?.some(r=>r.symbol===symbol&&r.native&&r.native!==c.native)){
  snapshotCache.clear();closeInspector();return
 }
 const episode=c.row.episode&&board?.tracking.find(e=>e.id===c.row.episode.id);
 const current=episode?{...episode.plan,episode}:c.row.episode?null:
  (board?.rows||board?.preview||board?.watch||[]).find(r=>r.symbol===symbol&&(!c.native||r.native===c.native));
 const raw=current||c.row;
 // A retained raw decision is only a snapshot; archived/open episodes keep their recorded plan.
 const row=!raw.episode&&(!board?.fresh||!scanConnected()||!current)?{...raw,stale:true}:raw;
 const valid=!!boardSignal(board,row);
 paperInspector(!row.stale&&c.zones&&row.observedAt===c.row.observedAt?{...row,zones:c.zones}:row,f,valid);
 node.prepend(el('p',[f.name,f.id,(row.stale||!board?.fresh||!scanConnected()||!current)&&!valid?'Snapshot terakhir':null].filter(Boolean).join(' · '),'tiny'));
}
function snapshotQuery(symbol,c){
 const f=c.formula;
 const q=new URLSearchParams({symbol,market:f.market,venue:f.venue||''});
 if(c.native)q.set('native',c.native);
 if(!c.record){q.set('code',f.code);q.set('version',f.id)}
 return q;
}
function syncInspector(allowRefresh=true){
 if(!inspection)return;
 if(inspection.context)return renderContext(inspection.context);
 const row=inspectorRow(),items=[...(row?.journeys||[]),...(state?.signals||[]).filter(e=>e.symbol===inspection.symbol)];
 if(inspection.key){
  const match=items.filter(e=>eventKey(e)===inspection.key&&e.direction===inspection.event.direction).sort((a,b)=>(b.lastSeen||0)-(a.lastSeen||0))[0];
  inspection.eventPresent=!!match;if(match)inspection.event=match;
 }
 if(state?.engine==='paper')paperInspector(row);else {renderEventSummary(row);renderScore(row);}
 const tape=$('largeTradeInspector');if(tape){if(tape.firstElementChild?.dataset.tapeSymbol!==inspection.symbol)tape.replaceChildren(largeTradeSummary(inspection.symbol));tape.hidden=false;}
 // Use the scanner's existing poll only. Refresh a selected chart once a newer
 // closed 5m bar is visible, not on every scan request or on every ticker update.
 const latest=row?.lastClosed5m;
 if(allowRefresh&&detailView&&Number.isFinite(latest)&&latest>detailView.data.indicators?.['5m']?.time&&latest!==inspection.requestedClose&&!detailRequest&&!detailTimer){
  inspection.requestedClose=latest;requestDetail(false,true);
 }
}
function requestDetail(force=false,keep=false){
 if(!inspection)return;
 const {symbol,context}=inspection,token=detailToken;
 const f=context?.formula||state?.boards?.[0]?.formula;
 const key=JSON.stringify([symbol,context?'cache':'main',f?.market,f?.venue||state?.provider?.venue,context?.native,f?.code,f?.id]);
 clearTimeout(detailTimer);detailTimer=null;
 if(detailRequest){detailRequest.abort();detailRequest=null}
 const cached=snapshotCache.get(key),latest=context?null:inspectorRow()?.lastClosed5m;
 const current=!context||Math.floor(cached?.data.generatedAt/60000)===Math.floor(serverNow()/60000);
 if(!force&&cached&&current&&Date.now()-cached.at<(context?5000:20000)&&(!Number.isFinite(latest)||latest<=cached.data.indicators?.['5m']?.time)){
  renderDetail(cached.data);return;
 }
 if(!keep){$('detailGrid').hidden=true;$('technicalPanel').hidden=true;$('detailTime').textContent='Memuat chart…';}
 else $('detailTime').textContent='Memperbarui chart…';
 detailTimer=setTimeout(async()=>{
  detailTimer=null;if(token!==detailToken)return;
  const ctl=new AbortController();detailRequest=ctl;
  const timeout=setTimeout(()=>ctl.abort(),12000);
  try{
   const query=context?snapshotQuery(symbol,context):'symbol='+encodeURIComponent(symbol)+(state?.provider?'&venue='+encodeURIComponent(state.provider.venue):'');
   const r=await fetch('/api/snapshot?'+query,{cache:'no-store',signal:ctl.signal}),data=await r.json();
   if(!r.ok)throw Error(data.error||'Gagal mengambil detail');
   if(token!==detailToken||detailRequest!==ctl)return;
   if(context&&(data.symbol!==symbol||data.market!==f.market||data.venue!==f.venue||
     (context.native&&data.native!==context.native)))throw Error('Sumber grafik tidak cocok.');
   snapshotCache.set(key,{data,at:Date.now()});
   if(snapshotCache.size>12)snapshotCache.delete(snapshotCache.keys().next().value);
   const prev=keep?detailView:null;
   renderDetail(data);
   if(prev&&(!context||chartBars(data,prev.tf).length)){Object.assign(detailView,{tf:prev.tf,offset:prev.offset,filter:prev.filter,zoom:prev.zoom,showEma:prev.showEma,showPlan:prev.showPlan,showZones:prev.showZones});plot();renderIndicators()}
   err('detailError','');
  }catch(e){if(token===detailToken&&detailRequest===ctl){err('detailError',ctl.signal.aborted?'Permintaan chart habis waktu. Coba refresh.':e.message);if(context){detailView=null;$('detailTime').textContent='Grafik pasar tidak tersedia';$('detailGrid').hidden=$('technicalPanel').hidden=true;}else if(!keep)$('detailGrid').hidden=true;else if(detailView)$('detailTime').textContent='Snapshot sebelumnya · '+tm(detailView.data.indicators?.['5m']?.time+1)+' WIB';}}
  finally{clearTimeout(timeout);if(detailRequest===ctl)detailRequest=null}
 },force?0:180);
}
function openDetail(symbol,event=null,context=null){
 const same=!context&&!inspection?.context&&inspection?.symbol===symbol,prevView=same?detailView:null;
 if(!same){detailToken++;detailRequest?.abort();detailRequest=null;clearTimeout(detailTimer);detailTimer=null;detailView=null}
 if(!context&&state?.engine==='paper'){
   event=event||selectedEvent((state.rows||[]).find(r=>r.symbol===symbol)||{});
   const code=state.boards[0].formula.code,token=detailToken;
   fetch('/api/paper/inspect?'+new URLSearchParams({code,symbol})).then(r=>r.json()).then(x=>{
    if(token===detailToken&&!inspection?.context&&inspection?.symbol===symbol&&x.symbol===symbol&&x.venue===inspectorRow()?.venue&&x.observedAt===inspectorRow()?.observedAt){inspectorRow().zones=x.zones;paperInspector(inspectorRow())}
   }).catch(()=>{});
 }
 if(context&&!context.inline){
  $('inspectorPortal').append($('detail'),$('drawerBackdrop'));
  $('detail').scrollTop=0;
  if(!history.state?.inspector)history.pushState({inspector:true},'',location.href);
 }
 if(!inspection)detailFocus=document.activeElement;
 detailId=symbol;inspection={symbol,context,key:eventKey(event),event,eventPresent:!!event,requestedClose:null};overlayKind=recordedPlan(event)?'event':'atr';
 $('detail').classList.add('open');$('detailPlaceholder').hidden=true;$('closeDetail').hidden=false;$('refreshDetail').hidden=false;
 $('detailSymbol').textContent=symbol;$('detailSymbol').append(context?boardTag(context.formula):assetTag({symbol}));
 err('detailError','');syncDrawer();syncInspector();
 if(prevView){$('overlayControls').hidden=!recordedPlan(event);$('overlayKind').value=overlayKind;$('atrDetails').open=overlayKind==='atr';plot()}
 else if(!detailRequest&&!detailTimer)requestDetail();
 document.querySelectorAll('#rows tr').forEach(tr=>tr.classList.toggle('is-selected',tr.dataset.symbol===symbol&&tr.dataset.eventKey===(eventKey(event)||'')));
 if(drawerMode())$('closeDetail').focus({preventScroll:true});
 else {const rect=$('detail').getBoundingClientRect();if(rect.top>Math.min(200,window.innerHeight*.3)||rect.bottom<80)$('signalWorkspace').scrollIntoView({block:'start',behavior:'instant'});}
}
function closeInspector(){
 if(!inspection)return;
 const last=inspection;
 if(!last.context)lastInspectorSelection={symbol:last.symbol,key:last.key};
 else{
  $('paperDetail').replaceChildren();
  if(!last.context.inline){
   $('inspectorRail').before($('detail'));$('signalWorkspace').after($('drawerBackdrop'));
   if(history.state?.inspector)history.back();
  }
 }
 inspection=null;detailId=null;detailToken++;clearTimeout(detailTimer);detailTimer=null;detailRequest?.abort();detailRequest=null;detailView=null;
 $('detail').classList.remove('open');$('detailGrid').hidden=true;$('technicalPanel').hidden=true;$('detailPlaceholder').hidden=false;$('closeDetail').hidden=true;$('refreshDetail').hidden=true;$('eventSummary').hidden=true;$('scoreBreakdown').hidden=true;$('largeTradeInspector').hidden=true;
 $('detailSymbol').textContent='—';$('inspectorScore').hidden=true;$('inspectorScore').replaceChildren();$('detailTime').textContent='';err('detailError','');syncDrawer();
 document.querySelectorAll('#rows tr').forEach(tr=>tr.classList.remove('is-selected'));
 if(detailFocus?.isConnected)detailFocus.focus({preventScroll:true});
 else if(last.context&&!last.context.inline)($('board-'+last.context.formula.code)?.querySelector('summary')||document.querySelector('[data-market-view][aria-pressed=true]'))?.focus({preventScroll:true});
 else [...document.querySelectorAll('#rows tr')].find(tr=>tr.dataset.symbol===last.symbol)?.focus({preventScroll:true});
}
$('inspectorRail').addEventListener('click',()=>{const last=lastInspectorSelection;if(!last){$('search').focus();return;}const row=(state?.rows||[]).find(r=>r.symbol===last.symbol);if(!row){$('search').focus();return;}const event=(row.journeys||[]).find(e=>eventKey(e)===last.key)||null;openDetail(row.symbol,event);});
window.addEventListener('popstate',()=>{if(inspection?.context&&!inspection.context.inline)closeInspector()});
window.addEventListener('resize',()=>{if(inspection)syncDrawer();if(detailView&&detailId)plot()});
async function loadHistory(){const box=$('historyRows');if(!box)return;if(state?.engine==='paper')return paperHistory(state.boards[0]);box.textContent='Mengambil riwayat…';try{const preset=dashboardPreset,resp=await fetch('/api/events?preset='+preset,{cache:'no-store'});if(!resp.ok)throw Error('API error');const data=await resp.json();if(preset!==dashboardPreset)return;const selected=$('historyFilter')?.value||'ALL';const events=(data.events||[]).filter(e=>selected==='ALL'||(selected==='UP'||selected==='DOWN'?e.status==='REACHED'&&e.direction===selected:selected==='PENDING'?e.status==='PENDING':!['PENDING','REACHED'].includes(e.status))).slice(0,30);box.replaceChildren();if(!events.length){box.textContent='Belum ada event tersimpan.';return}for(const e of events){const reason=e.status==='REACHED'?'Target tercapai':e.endReason==='STOP_HIT'?'Stop indikatif tersentuh':e.endReason==='RANK_REPLACED'?'Tergeser skor lain':e.endReason?.startsWith('TIMEOUT')?'Waktu habis':e.status==='PENDING'?'Sedang dipantau':e.endReason||'Selesai';const d=el('div',undefined,'history-item');const name=el('strong',e.symbol+' · '+(e.direction==='UP'?'NAIK':'TURUN'));name.append(assetTag(e));d.append(name,el('span',e.status+' · '+reason+' · '+tm(e.startedAt)+' WIB · harga sinyal '+px(e.baselinePrice)+' · skor awal '+nm(e.initialScore,0)+' · gerak terakhir '+pc(e.currentMarketPct)));box.append(d)}}catch(e){box.textContent='Gagal memuat riwayat: '+e.message}}
$('historyToggle')?.addEventListener('click',()=>{const box=$('historyRows');const open=box.hidden;box.hidden=!open;if(open)loadHistory()});
document.querySelectorAll('[data-category]').forEach(b=>b.addEventListener('click',()=>categorySwitch(b.dataset.category)));
$('allBtn').addEventListener('click',()=>categorySwitch('ALL'));$('search').addEventListener('input',renderRows);$('sort').addEventListener('change',()=>{syncTableSort();renderRows()});for(const button of document.querySelectorAll('button[data-sort-col]'))button.addEventListener('click',()=>toggleTableSort(button.dataset.sortCol));syncTableSort();$('freshFilter').addEventListener('change',renderRows);$('refresh').addEventListener('click',()=>poll(true));$('mode').addEventListener('change',()=>{updateModeUI();poll()});$('turnover').addEventListener('change',()=>poll());$('minDisplay').addEventListener('change',()=>{if(state){const rows=visibleRows(state.rows||[]);countPanels(rows);renderRows()}});updateModeUI();$('closeDetail').addEventListener('click',closeInspector);$('drawerBackdrop').addEventListener('click',closeInspector);$('refreshDetail').addEventListener('click',()=>requestDetail(true,!!detailView));
$('overlayKind').addEventListener('change',()=>{overlayKind=$('overlayKind').value;$('atrDetails').open=overlayKind==='atr';if(detailView)plot()});
$('toggleTop').addEventListener('click',()=>{const box=$('topLiveCards');box.hidden=!box.hidden;$('toggleTop').setAttribute('aria-expanded',String(!box.hidden));$('toggleTop').textContent=box.hidden?'Tampilkan':'Ringkas'});
$('showSignals').addEventListener('click',()=>selectWorkspace('signals'));$('showMoves').addEventListener('click',()=>selectWorkspace('moves'));
$('fullTable').addEventListener('click',()=>{const wide=$('signalWorkspace').classList.toggle('wide-table');$('fullTable').setAttribute('aria-pressed',String(wide));$('fullTable').textContent=wide?'Split pane':'Tabel lengkap';syncDrawer();if(detailView)plot()});
document.querySelectorAll('[data-nav]').forEach(b=>b.addEventListener('click',()=>{const v=b.dataset.nav;if(v==='signals'||v==='moves'){selectWorkspace(v);$('signalWorkspace').scrollIntoView({block:'start',behavior:'instant'})}else{document.querySelectorAll('[data-nav]').forEach(x=>x.setAttribute('aria-current',String(x===b)));$(v==='market'?'marketWatch':'historyPanel').scrollIntoView({block:'start',behavior:'instant'})}}));
document.addEventListener('keydown',e=>{
 if(!inspection)return;if(e.key==='Escape'){closeInspector();return}
 if(e.key==='Tab'&&drawerMode()){
  const focusable=[...$('detail').querySelectorAll('button:not([disabled]),select,summary,[tabindex="0"]')].filter(x=>x.getClientRects().length),first=focusable[0],last=focusable.at(-1);
  if(!first)return;
  if(e.shiftKey&&(document.activeElement===first||!$('detail').contains(document.activeElement))){e.preventDefault();last.focus()}
  else if(!e.shiftKey&&(document.activeElement===last||!$('detail').contains(document.activeElement))){e.preventDefault();first.focus()}
 }
});connectLocalEvents();$('historyFilter')?.addEventListener('change',()=>{if(!$('historyRows').hidden)loadHistory()});setInterval(()=>{if(!document.hidden)poll()},5000);
document.addEventListener('visibilitychange',()=>{
 if(document.hidden)return;
 if(state?.engine==='paper'){
  if(!scanConnected())stalePaper();else renderPaper(state,true);
 }else repaintFreshness();
 poll();
});
if(nativePipeline){
 $('liveMovers').textContent='Tidak tersedia di server ini.';
 $('largeTradeStatus').textContent='Tidak tersedia di server ini.';
 setInterval(probePublication,500);
}else{
 pollMovement();setInterval(pollMovement,5000);pollLargeTrades();setInterval(pollLargeTrades,2000);
}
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


/* OFFICE health belongs to diagnostics, never to the signal score. */
;(() => {
  const box = document.getElementById('officeEvidence');
  if (!box || !document.currentScript || !document.currentScript.src) return;
  const rev = new URL(document.currentScript.src).searchParams.get('v');
  const pct = n => Number.isFinite(n) ? n.toFixed(1) + '%' : '—';
  const set = (id, msg) => {document.getElementById(id).textContent = msg};
  async function refreshOffice() {
    try {
      const res = await fetch('/api/office-status', {cache:'no-store'});
      if (!res.ok) throw Error();
      const d = await res.json();
      if (!d.enabled) return;
      box.hidden = false;
      const w = d.ws || {}, s = d.spot || {};
      const stale = !d.timeMs || Date.now() - d.timeMs > 150000;
      set('officeReliability', stale ? 'Belum ada sampel baru dari monitor.' :
        'WS segar ' + pct(w.freshPct) + ' dalam ' + w.sampledMinutes + ' menit teramati · Spot siap ' + pct(s.decisionReadyPct) + ' · Gap baru ' + (w.tradeGapIncrements ?? '—'));
      set('officeVersion', 'Main ' + d.revision + ' · Trial ' + (d.trial || '—') + ' · Swing ' + (d.history || '—') +
        (d.paused ? ' · Update dijeda' : d.pending ? ' · Build ' + d.pending + ' menunggu start aman' : '') +
        (rev && rev !== d.ui ? ' · Tampilan baru aktif, muat ulang tab' : ''));
      set('officeReaction', stale ? '' : (d.groups || []).filter(g=>g.horizon===15 && ['SHARK','WHALE'].includes(g.tier))
        .map(g=>g.tier+' '+g.side+' 15m '+pct(g.sideWinPct)+' ('+g.n+'/'+g.due+')').join(' · ') || 'Menunggu hasil Whale dan Shark 15m');
    } catch (_) {if (!box.hidden) set('officeReliability','Monitor tidak terhubung.')}
    setTimeout(refreshOffice, 30000);
  }
  refreshOffice();
})();

async function refreshUsdt(){
 const panel=$('usdtQuotes');
 if(!panel)return;
 if(!document.hidden && panel.getClientRects().length){
  let markets;
  try{
   const response=await fetch('/api/usdt',{signal:AbortSignal.timeout(9000)});
   if(response.ok)markets=(await response.json()).markets;
  }catch{}
  for(const key of ['IDR','BTC']){
   const feed=markets?.[key], section=$('usdt'+key), status=section.querySelector('small');
   if(!feed){
    status.textContent='Offline · sumber tidak tersedia';status.className='down';
    section.querySelector('strong').textContent='—';section.querySelector('b').textContent='';
    section.querySelector('polyline').setAttribute('points','');continue
   }
   const points=feed.points, prices=points.map(p=>p[1]);
   const delta=feed.changePct, start=points[0]?.[0], span=feed.at-start;
   section.querySelector('strong').textContent=key==='IDR'?feed.price?.toLocaleString('id-ID')??'—':nm(feed.price,2);
   const line=section.querySelector('svg'), change=section.querySelector('b');
   change.className=dir(delta);change.textContent=pc(delta,3);
   const lo=Math.min(...prices), range=Math.max(...prices)-lo;
   const path=points.map(([t,p],i)=>[span?100*(t-start)/span:100*i/(points.length-1),range?22-20*(p-lo)/range:12].join(','));
   line.setAttribute('class',dir(delta));
   line.querySelector('polyline').setAttribute('points',points.length>1?path.join(' '):'');
   const stamp=feed.at?new Date(feed.at).toLocaleTimeString('id-ID',{timeZone:'Asia/Jakarta'})+' WIB':'';
   const flag={FRESH:'Segar',STALE:'Kedaluwarsa',OFFLINE:'Offline'}[feed.status];
   const duration=span>=60000?Math.round(span/60000)+' mnt':Math.round(span/1000)+' dtk';
   status.textContent=[feed.source,flag,stamp,points.length>1?duration:''].filter(Boolean).join(' · ');
   status.title=feed.error||[tm(start),tm(feed.at)].join(' – ');
   status.className=feed.status==='FRESH'?'':'down';
  }
 }
 setTimeout(refreshUsdt,60000);
}
refreshUsdt();

const gateLabels={NEUTRAL:'Netral',MIXED_TF:'TF berlawanan',STALE_CANDLE:'Candle usang',STALE_QUOTE:'Quote usang',NO_PROFILE:'Belum dikalibrasi',COUNTER_MOVE:'Melawan momentum',NO_HISTORY:'Sampel terbatas',BELOW_3:'Estimasi di bawah 3%',NO_RISK_SAMPLE:'Sampel risiko terbatas',WIDE_STOP:'Stop terlalu lebar',TARGET_RANGE:'Target di luar batas',VOLUME:'Volume rendah',MOMENTUM:'Momentum lemah',STRENGTH:'Bias lemah',ATR:'Volatilitas rendah'};
let dataRequest=0;
let exportPage=1,calPage=1,calQuery='',calRequest=0;
async function exportCsv(path,button,info){
 button.disabled=true;
 try{
  const res=await fetch(path,{cache:'no-store'});
  if(!res.ok||res.status===204){info.textContent='CSV belum tersedia untuk pilihan ini.';return}
  const a=el('a');a.href=URL.createObjectURL(await res.blob());a.download=path.split('?')[0].split('/').pop();
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  if(button.id==='entryExport'){
   exportPage=res.headers.get('X-Next-Page')==='1'?exportPage+1:1;
   button.textContent=exportPage===1?'Export CSV':'CSV halaman '+exportPage;
  }
 }catch{info.textContent='Ekspor gagal. Periksa koneksi.'}
 finally{button.disabled=false}
}
$('entryExport').onclick=()=>exportCsv('/api/data.csv?preset='+$('entryPreset').value+'&page='+exportPage,$('entryExport'),$('entryInfo'));
for(let h=0;h<24;h++)$('calHour').add(new Option(String(h).padStart(2,'0')+'.00 WIB',h));
$('calFilters').onsubmit=e=>{e.preventDefault();loadCalibration()};
$('calPrev').onclick=()=>loadCalibration(calPage-1);
$('calNext').onclick=()=>loadCalibration(calPage+1);
$('calExport').onclick=()=>exportCsv('/api/calibration.csv?'+calQuery,$('calExport'),$('calInfo'));
async function loadCalibration(page=1){
 const form=$('calFilters'),query=new URLSearchParams(page===1?new FormData(form):calQuery),id=++calRequest;
 query.set('page',page);
 for(const k of ['calExport','calNext','calPrev'])$(k).disabled=true;
 $('calRows').replaceChildren();$('calCounts').textContent=$('calPage').textContent='';
 $('calInfo').textContent='Memeriksa arsip…';
 try{
  const res=await fetch('/api/calibration?'+query,{cache:'no-store'});
  if(!res.ok)throw Error();
  const d=await res.json();
  if(id!==calRequest)return;
  if(!d.available){$('calInfo').textContent='Arsip audit tersegel belum tersedia di server ini.';return}
  form.elements.date.value=d.hour.slice(0,10);$('calHour').value=String(Number(d.hour.slice(11,13)));
  query.set('date',form.elements.date.value);query.set('hour',$('calHour').value);
  calQuery=query.toString();calPage=d.page;
  $('calInfo').textContent=d.matched?d.complete+'/'+d.matched+' episode lengkap · arah sesuai '+d.correct+'/'+d.assessed+' dinilai · PANTAU '+d.watch:'Tidak ada episode untuk pilihan ini.';
  $('calCounts').textContent=['UP','DOWN','BOTH','NO_MOVE','MISSING'].map(k=>k+' '+(d.counts[k]||0)).join(' · ');
  for(const r of d.rows){
   const tr=el('tr');
   const coin=el('td');coin.append(recordLink(r));
   tr.append(el('td',r.timeWib.slice(11,19)),coin);
   for(const v of [r.formula+' · '+r.version,r.predicted,r.actual,nm(r.maxUpPct),nm(r.maxDownPct),r.correct===null?'—':r.correct?'Ya':'Tidak'])tr.append(el('td',v));
   $('calRows').append(tr);
  }
  $('calPage').textContent='Halaman '+page;
  $('calPrev').disabled=page<=1;$('calNext').disabled=!d.more;$('calExport').disabled=!d.rows.length;
 }catch{if(id===calRequest)$('calInfo').textContent='Arsip belum dapat diverifikasi. Coba lagi.'}
}
async function loadEntryData(){
 exportPage=1;$('entryExport').textContent='Export CSV';
 const id=++dataRequest, preset=$('entryPreset').value, info=$('entryInfo');
 const performance=$('entryPerformance'),missed=$('entryMissed'),regime=$('entryRegime'),history=$('entryHistory');
 const boxes=[performance,missed,regime,history];
 for(const box of boxes)box.replaceChildren();
 info.textContent='Memuat hasil riset…';
 const note=(box,t)=>box.append(el('p',t,'tiny'));
 function line(box,label,value){
  const item=el('div',undefined,'entry-line');item.append(el('span',label),el('b',value));box.append(item);
 }
 try{
  const response=await fetch('/api/entry-data?preset='+preset);
  if(!response.ok)throw Error();
  const d=await response.json();
  if(id!==dataRequest)return;
  if(!d.enabled){
   info.textContent=d.episodes?.length?'Maksimal 100 episode terbaru · pilih koin untuk detail.':d.liveOnly?'Server live-only · CSV hanya untuk episode yang tersimpan.':'Belum ada episode tersimpan untuk preset ini.';
   for(const r of d.episodes||[]){
    const line=el('div',undefined,'entry-line');
    line.append(recordLink(r),el('span',[r.timeWib+' WIB',r.formula,r.direction,r.outcome].join(' · ')));
    history.append(line);
   }
   return;
  }
  info.textContent=[tm(d.asOf)+' WIB',d.revision,d.policy,d.calibrated?'Simulasi riset':'WAIT · profil seleksi belum diaktifkan'].join(' · ');
  const g=d.grid, n=Object.values(d.states).reduce((a,b)=>a+b,0);
  line(performance,'Episode riset',n);
  for(const key of ['TARGET','STOP','TIMEOUT','AMBIGUOUS','PENDING','UNOBSERVED'])line(performance,key,d.states[key]||0);
  note(performance,'Sentuhan pertama hingga 30 menit. Timeout tidak menentukan untung atau rugi.');
  line(missed,'Jendela lengkap',g.total||0);
  line(missed,'Pending / tanpa data',(g.PENDING||0)+' / '+(g.UNOBSERVED||0));
  line(missed,'Lolos seleksi',g.eligible||0);
  line(missed,'Gerak ≥3%',g.large||0);
  line(missed,'Terdeteksi searah',g.detected||0);
  line(missed,'Terlewat',(g.large||0)-(g.detected||0));
  note(missed,'Grid 30 menit per koin. Gerak dihitung dari ekstrem harga, termasuk setelah stop.');
  const reject=el('details');reject.append(el('summary','Alasan ditolak'));
  for(const [key,n] of Object.entries(d.reasons).sort((a,b)=>b[1]-a[1]))line(reject,gateLabels[key]||key,n);
  note(reject,'Seluruh keputusan grid, termasuk yang masih pending. Satu kandidat bisa punya beberapa alasan.');
  missed.append(reject);
  for(const [label,key] of [['Naik','UP'],['Turun','DOWN'],['Datar','FLAT']]){
   const v=d.regimes[key];
   line(regime,label,v?v.detected+' / '+v.large+' · n '+v.total:'—');
  }
  note(regime,'Deteksi searah / gerak ≥3% · n jendela lengkap. Tren tiap koin mengikuti perubahan satu jam saat keputusan.');
  if(!d.episodes.length)note(history,'Belum ada episode untuk periode dan profil ini.');
  else note(history,'Maksimal 100 episode terbaru. Pilih baris untuk melihat checkpoint dan kelanjutan intraday.');
  for(const e of d.episodes){
   const detail=el('details'), out=e.result;
   detail.append(el('summary',[tm(e.decision)+' WIB',e.symbol,e.side==='UP'?'LONG':'SHORT','AVG '+nm(e.score),e.state,d.asOf>=e.expiresAt?'EXPIRED · Jangan kejar':''].filter(Boolean).join(' · ')));
   detail.append(recordLink({symbol:e.symbol,formula:preset,version:d.revision,direction:e.side,
    timeWib:new Date(e.decision).toLocaleString('id-ID',{timeZone:'Asia/Jakarta'}),score:e.score,
    entry:out.entry,tp:out.tp,sl:out.sl,outcome:e.state},'Detail '+e.symbol));
   note(detail,'Entry '+px(out.entry)+' · TP '+px(out.tp)+' ('+pc(e.target)+') · SL '+px(out.sl)+' ('+pc(-e.stop)+')');
   for(const [t,c] of Object.entries(out.checkpoints||{}))line(detail,t+' menit',c.state+' · close '+pc(c.closePct)+' · MAE '+pc(c.mae));
   if(out.hitMinute)note(detail,'Sentuhan pertama di menit '+out.hitMinute+(out.recoveryMinute?' · TP setelah stop di menit '+out.recoveryMinute:''));
   if(e.continuation)note(detail,'Intraday 60m dari entry · '+e.continuation.state+' · close '+pc(e.continuation.closePct));
   history.append(detail);
  }
 }catch{if(id===dataRequest)info.textContent='Data tidak tersedia. Periksa koneksi lalu perbarui.'}
}
