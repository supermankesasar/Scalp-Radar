// Primary venue selection uses verified instrument equivalence, never ticker guesses.
// Keep raw data and signal histories independent; this selects dashboard instruments only.
export function primaryUniverse(instruments,verifiedPairs,coverage){
 const by=new Map(instruments.map(x=>[x.key,x]));
 const mexcOk=coverage.some(x=>x.exchange==='MEXC'&&x.ok===true);
 const mapped=new Map(),used=new Set();
 for(const {binance,mexc} of verifiedPairs){
  if(typeof binance!=='string'||!binance.startsWith('BINANCE:')||typeof mexc!=='string'||!mexc.startsWith('MEXC:')||mapped.has(binance)||used.has(mexc))throw Error('Invalid or ambiguous verified venue mapping');
  mapped.set(binance,mexc);used.add(mexc);
 }
 const primary=[],secondary=[];
 for(const row of instruments){
  if(row.exchange==='MEXC'){primary.push({...row,venueRole:'PRIMARY'});continue;}
  const counterpart=mapped.get(row.key);
  if(counterpart&&by.has(counterpart)){
   secondary.push({...row,venueRole:'COMPARISON',primaryKey:counterpart});continue;
  }
  if(!mexcOk){
   secondary.push({...row,venueRole:'MEXC_COVERAGE_UNKNOWN'});continue;
  }
  // An absent verified counterpart is different from an unmapped instrument.
  // Until mapping completeness is audited, do not claim Binance-only listing.
  primary.push({...row,venueRole:counterpart?'SECONDARY_ONLY':'SECONDARY_UNVERIFIED'});
 }
 return {primary,secondary,mexcCoverageOk:mexcOk};
}

// Routing is per decision, not an existing signal's price source.
// Caller supplies validated point-in-time readiness (all required features/candles).
// Unknown readiness never means healthy. Only an explicit verified mapping can fail over.
export function routeDecision(mexc,binance,verifiedPairs,readiness,now,maxAgeMs=15000){
 if(!Number.isFinite(now)||!Number.isFinite(maxAgeMs)||maxAgeMs<=0)throw Error('Invalid decision time');
 if(mexc?.exchange!=='MEXC'||(binance&&binance.exchange!=='BINANCE'))throw Error('Invalid venue');
 const ready=row=>{
  if(!row)return false;
  const s=readiness.get(row.key);
  return s?.ready===true&&Number.isFinite(s.observedAt)&&s.observedAt<=now&&now-s.observedAt<=maxAgeMs;
 };
 if(ready(mexc))return {instrument:mexc,source:'MEXC',status:'PRIMARY',decisionAt:now};
 const match=binance&&verifiedPairs.some(p=>p.mexc===mexc.key&&p.binance===binance.key);
 if(match&&ready(binance))return {instrument:binance,source:'BINANCE',status:'FAILOVER_MEXC',primaryKey:mexc.key,decisionAt:now};
 return {instrument:null,source:null,status:'UNAVAILABLE',primaryKey:mexc.key,decisionAt:now};
}
