# MTF score presentation contract (29 Dec 2026)

Owner decision: **each timeframe independently scores 0–100; final score is the equal arithmetic mean of three timeframe scores**. Scalping 1m, 5m, 15m; swing 15m, 1H, 4H; Spot 15m, 1H, 4H via a separate Spot engine. The earlier 1m-only candidate in #30/#31 remains a separate experiment; no historical 5m baseline or R8 Frozen is changed.

## Presentation only

Keep current Futures, Spot, Course, Top 3 and inspector layout, market feed, ranking, filters, chart, recorded Entry/TP/SL, freshness and Whale/Shark. Top 3 displays three compact timeframe chips and the MTF mean when available. Other rows show only the mean in addition to their existing engine score; clicking a row opens the existing inspector and full six-indicator breakdown. No mock scores; if no valid payload, Top 3 uses em dashes and the inspector explains unavailability. Old rank stays based on the old operational score until a separately validated engine and migration are approved. Spot is still a feed, not Futures signal relabeling. S/R engine remains independent. No scanner, formula, schema or release change.

## Optional event payload `mtfScore`

Producer is responsible for bar availability, correct market, causal receipt and provenance. The display adapter requires:
- `schema: 1`, nonblank `version`, `symbol` and `direction` matching the embedded event (UP/DOWN).
- `mode: "SCALPING"` or `"SWING"` for the Futures event, `cutoff` positive epoch ms no later than event.lastSeen or wall time.
- `frames`: object keyed by exactly three lowercase timeframe keys: `1m,5m,15m` for SCALPING, `15m,1h,4h` for SWING.
- Each frame: `factors`: six objects with same six unique `id` and `label` across frames, three `group: "PRIMARY"` + three `group: "SECONDARY"`, numeric positive `max` and numeric `points` between zero and max. Sum of max per frame equals 100. All six per frame must be present. Optional frame `score` and top level `average` must match derived sums/mean unrounded if supplied.
- No fixed factor names or weights in this adapter. No partial denominator, no guessing or cross-market substitution; invalid/incomplete payload is unavailable. The figures in UI tests are synthetic presentation tests, not actual trading signals.
- Do not use a row's current indicator values as an event's original scores. Embed the actual intended event snapshot, with correct cutoff. Spot later needs an independent producer and UI adapter (Open Interest is not native Spot data).

## Next decisions

Owner and Gemini are discussing the final three main and three secondary indicators and parameterization/thresholds by timeframe. MACD, RSI, RVOL + EMA, Taker Flow, OI were illustrative Futures candidates only. Separate research validation is needed before enabling ranking/production, and both HOME and OFFICE must be verified independently.
