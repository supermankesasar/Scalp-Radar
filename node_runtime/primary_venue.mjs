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
