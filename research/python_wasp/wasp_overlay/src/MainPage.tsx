import React from "react";
import { getHybridStatus,useQuery } from "wasp/client/operations";
export function MainPage(){
 const {data,error,isLoading}=useQuery(getHybridStatus,undefined,{retry:false,refetchInterval:2000,refetchOnWindowFocus:false});
 return <main style={{maxWidth:1050,margin:"32px auto",padding:16,fontFamily:"system-ui"}}>
 <h1>Scalp Radar Hybrid V2</h1><p>Binance primary · MEXC price backup · research only</p>
 {isLoading&&<p>Reading snapshot…</p>}{error&&<p>Snapshot unavailable; check SCANNER_WASP_V2.</p>}
 {!error&&data&&<><p>{data.status} · cycle {data.cycle??0} · {data.cutoff_ms?new Date(data.cutoff_ms).toLocaleString():"No cutoff"}</p><p>{JSON.stringify(data.counts)}</p><p>{JSON.stringify(data.resources??{})}</p><p>WS {JSON.stringify(data.ws?.counts??{})}</p>
 <table style={{width:"100%",textAlign:"left"}}><thead><tr>{["Exchange","Pair","Status","Source","Age ms","Compute ms","Close"].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{data.events.map(e=><tr key={e.exchange+e.symbol}><td>{e.exchange}</td><td>{e.symbol}</td><td>{e.status} {e.reason}</td><td>{e.source??"—"}</td><td>{e.age_ms??"—"}</td><td>{e.compute_ms??"—"}</td><td>{e.snapshot?.close??"—"}</td></tr>)}</tbody></table></>}
 </main>
}
