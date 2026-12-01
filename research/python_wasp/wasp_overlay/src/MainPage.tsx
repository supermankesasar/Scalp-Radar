import React from "react";
import { getPreview, useQuery } from "wasp/client/operations";

export function MainPage() {
  const {data,error,isLoading,refetch} = useQuery(getPreview, undefined,
    {retry:false, refetchOnWindowFocus:false});
  return <main style={{maxWidth:840,margin:"32px auto",padding:16,fontFamily:"system-ui"}}>
    <h1>Scalp Radar — Research Preview</h1>
    <p>Diagnostic only. No ranking, trade signal or automated order.</p>
    <button onClick={()=>void refetch()}>Reload saved snapshot</button>
    {isLoading && <p>Reading saved snapshot…</p>}
    {error && <p>Snapshot unavailable. Check the configured preview file.</p>}
    {!error && data && <>
      <h2>{data.source === "SYNTHETIC_FIXTURE" ? "SYNTHETIC — NOT MARKET DATA" : "One-shot REST observation — NOT LIVE"}</h2>
      <p>{data.exchange} · {data.symbol} · {data.timeframe} · {data.barCount} closed bars</p>
      <p>Cutoff UTC: {new Date(data.asof_ms).toISOString()} · close: {data.close}</p>
      <p>Saved UTC: {new Date(data.generated_ms).toISOString()}</p>
      <table style={{width:"100%",textAlign:"left"}}>
        <thead><tr><th>Indicator</th><th>TA-Lib</th><th>Legacy</th><th>Difference</th></tr></thead>
        <tbody>{Object.entries(data.indicators.talib).map(([name,val])=>
          <tr key={name}><td>{name}</td><td>{val?.toPrecision(8) ?? "N/A"}</td>
            <td>{data.indicators.legacy[name]?.toPrecision(8) ?? "N/A"}</td>
            <td>{data.indicators.delta[name]?.toPrecision(8) ?? "N/A"}</td></tr>)}</tbody>
      </table>
      <p>Order flow and signals are not available in this preview.</p>
    </>}
  </main>;
}
