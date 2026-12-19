# Data Dictionary — meaning, provenance, and missingness

## 18 Dec 2026 — move persistence v1

`GET /api/movement/held?minutes=30` accepts 15, 30 or 60. `universe` is the full exchange-metadata count and `focus` the crypto/gold subset. `ready` requires every closed 1m candle, `touchedSymbols` counts unique instruments and `counts` counts directions. `endPct` and `peakPct` use direction-relative signs internally. UI prices use actual signs. `HELD` means two latest qualifying closes, `FADED` an earlier qualifying run without two at the end, `BRIEF` one or more isolated qualifying closes, `WICK_ONLY` a touch with no qualifying close. [Gerak 5% dan hasil simulasi](archive/MOVE_WATCH_2026-12-18.md).

## 18 Dec 2026 — receipt and outcome conventions

- `firstScanByClose` keeps at most 64 first observations of distinct increasing 5m cutoffs. `ageMs` measures time from the last millisecond of the candle. `afterLaunch` excludes an inherited cutoff. `scanHistory` remains the latest 64 individual scan summaries.
- `ws_held` is the internal origin for a validated final received before local close, made available later. Scanner rows use `websocket_held`. `HELD` appears in 5m status without a normal receipt. `heldReceiptMs` and `heldAvailableMs` retain both clocks. A subsequent normal packet may supply a separate TIMELY or LATE receipt. `beforeLocalClose` includes ineligible packets. Counters track held, heldDuplicate, heldConflict, heldReleased, heldSuperseded and heldExpired.
- `r08-session-reach-v1` uses price changes in percent and one-based touch minutes ordered by `targetsPct`. A null touch means no hit in an observed horizon. `gapped` and `pending` are unscored. `first` counts target strictly before adverse 3% or target alone. `ambiguous` is a same-minute tie. `endAt5` and `touch5ThenNegative` distinguish touching from ending at the target. The horizon endpoint uses directional gross price change without costs.
- [Handoff 18 Desember](archive/HANDOFF_2026-12-18.md) includes source bounds, group definitions and prior negative evidence.

## 17 Dec evening — additive recovery fields

`successful` includes reused publications. `readyAll` counts complete core windows. `wsFinalCounters` counts received finals by timeframe, including `beforeLocalClose`, `timely`, `late`, `duplicate` and selected `invalid` cases. `recoveryDispatch` records weight reservations and starts by interval, pacing mode and deferrals across recovery workers. `repairTotals` still describes 5m attempts. The open kline fast path no longer increments the global message count. [Details](archive/LIVE_RECOVERY_2026-12-17.md).

## 17 Dec 2026 - candle-recovery-session-v1

`scanHistory` retains up to 64 chronological scan summaries with `cutoffMs`,
`observedMs`, `denominator`, `readyAll`, `successful`, `readyByTf`,
`missingByTf`, `wsFinal5m` and `archiveLate5m`. `scanHistoryOmitted` counts older
summaries removed from the rolling list. Use the decision timestamps to separate
warmup from the measured interval. Session totals include all scans.

`source.preserveHistory` records whether automatic signal-history pruning is
disabled. The default is true. `SCANNER_PRESERVE_HISTORY=0` restores the old
30-day event and 36-hour stale-row purge policy.

The sidecar records `sessionId`, `startedMs`, source Git HEAD and runtime SHA-256, `scans`, `opportunities`, `readyAll`, `readyByTf`, `missingByTf`, `repairTotals` and `lastScan`. Counts are cumulative for the current process only. `lastScan.symbols` contains per-timeframe reasons, 5m stored-source counts, archive lateness, and distinct `wsFinal` / `wsLagMs` values when present. `symbolsTruncated` marks omitted detail. Millisecond times are UTC epoch values. See [full definitions and limits](archive/CANDLE_RECOVERY_2026-12-17.md).

| Term/field | Definition and correct interpretation | Source/cadence | Caveat |
|---|---|---|---|
| Pair/symbol | Binance USDⓈ-M USDT perpetual contract | `/fapi/v1/exchangeInfo`; active `TRADING` | Not spot wallet or forex; listing universe changes |
| OHLCV | Open/high/low/close and base/quote traded volume | REST / futures kline WS; 1m,5m,15m,1h,4h | Only **fully closed** contiguous bars for decisions |
| `closeTime` / cutoff | Exchange bar close timestamp in milliseconds | Kline | Do not replace with receipt or display time |
| `recorded_at` / `received_at` | Local observation/arrival timestamp | Collector/WS ledger | Needed to quantify latency and prevent hindsight |
| `decision` | When rule could actually act on received data | R10 setup ledger | Entry proxy uses first fully future minute open |
| `quoteVolume`, turnover | USDT volume; 24h turnover for liquidity gate | Kline/ticker 24h | High activity does not identify a whale |
| trade count, average size proxy | Number of trades and quote volume divided by count | Klines | Not individual trade identities |
| `takerBuyQuote` / taker delta | Aggressive buy proportion; `2*takerBuyQuote - quoteVolume` used as signed delta proxy | Futures klines | CVD/flow proxy not precise order-by-order identity |
| RVOL / Z score | Current bar quote volume vs prior-20 mean; standardized volume/trade activity | Closed 5m/1m bars | High RVOL can mean exhaustion **or** continuation |
| ATR%, EMA, RSI14, MACD, VWAP | Volatility, trend/momentum and average-volume-price features | Derived from closed candles | Warmup, timeframe and code version matter |
| OI | Open interest, aggregate outstanding contracts | Archived REST, timestamp lag | Matched longs/shorts; sign does not identify whale direction |
| Global account ratio | Share of accounts long versus short | Binance global account ratio history | **Account count**, not net notional or trade direction |
| Top trader account/position ratio | Aggregated top-account vs position orientation | REST collector | Not named wallet; stale inputs must be excluded |
| Funding | Last realized or current snapshot rate as explicitly recorded | REST archive | Last realized ≠ forecast funding; not included in realized P&L |
| `aggTrade`, large print | Exchange aggregate trade / size bucket | R09 WS | Big aggregate print ≠ verified whale |
| `depth5@500ms` | Five-level order-book snapshot | R09 WS public market | Not full order book reconstruction / cancellation proof |
| `!forceOrder@arr` | Exchange sampled liquidation event stream | R09 WS market | Missing/zero reports ≠ no liquidations |
| breadth / relative BTC | Synchronized cross-symbol rise share and relative return | R08 point-in-time archive; R10 synchronized 15m | R10 requires ≥60% of current universe, ≥20 and BTC |
| `Potensi` / `Sudah` | UI state machine before/after close-confirmed movement | `signals.py` | Neither is an executable order or realized profit |
| `UNOBSERVED` | Outcome cannot be determined with contiguous required future observations | Research ledgers | Never coerce to win, loss, or zero |
| net proxy | Directional move from entry proxy less *assumed* total cost | Offline replay/report | No actual spread/fees/funding/order slippage |
| `source`, `version`, `horizon`, `policy` | Coverage, rule reproducibility and outcome grouping | R09/R10 research tables | Multiple tags can share the **same** trade-like event |

## Timing and data boundaries

- v0.5/R01–R08 primarily use 5m decision grid and 15/30/60m follow-up, even when 1m timing is an ingredient. R09/R10 add independent **1m** closed-minute research, with separately defined ATR and outcomes; do not pool horizons blindly.
- R08 derivative/positioning inputs require known receipt and source-age **≤10m** in FULL. R09 minute candidate latency cap **15s**; stale depth/trades excluded.
- R10 distinguishes acquisition, decision, first eligible future open, outcomes, and missing paths; fixed holdout starts **7 days after table creation**, not necessarily migration date.
- In R09 gaps cannot reconstruct historical aggTrade/depth/liquidation stream from 5m OHLCV. Persisted minute summaries are **not** raw tick archives.

Primary sources: [README](../../README.md), [R08](../../research/R08_MULTI.md), [R09](../../research/R09_WEBSOCKET.md), [R10](../../research/R10_RESEARCH.md), [r10.py](../../filters/r10.py).

<!-- migration-note:2026-11-26-r09-r10-operational-audit -->
## R10 additive ledger / operational telemetry
`r10_cycles`: cutoff, decision, universe, observed/fresh/ATR-ready count, regime, coverage. `r10_setups`: symbol/source/cutoff/direction unique, decision, entry_at, ATR%, context JSON, deduplicated rule/version tags, completion marker. `r10_outcomes`: setup_id/horizon/policy key, state TARGET/STOP/TRAIL/TIMEOUT/UNOBSERVED, proxy entry, gross_pct, exit_at, threshold params. `r10_meta`: fixed holdout_start (creation +7 days). R10 report groups by filter/version, source, side, regime, period, horizon/policy, symbol/day clusters; observed-only mean costs and removal of top2 contributors (descriptive). Runtime heartbeat JSON and JSONL events exported alongside SQLite when available. Keep raw exports private; never confuse ledger row count with independent trades.

<!-- migration-note:2026-11-26-early-45-pair-chat-detail -->
Historical discovery RVOL uses prior20 **quote-volume median** (upper-middle approximation in earlier batches; true median batch3), distinct from current code's mean-based metric. Normalized 30m delta = sum(2*takerBuyQuote−quoteVolume)/sum(quoteVolume) over six 5m bars. Raw CVD would be cumulative signed volume, not this normalized ratio. Body/previous ATR, wick fractions, price efficiency and exact timing are defined in [appendix §D](research/EARLY_DISCOVERY_2026-11-22_24.md). Do not compare differently scaled metrics or use future OI snapshots as leading data.

<!-- migration-note:2026-11-26-claude-v1-original-artifacts -->
## Claude V1 derived CSV schema (not R10 ledger)
[Field dictionary and exact unit/timestamp conventions](research/CLAUDE_V1_ARTIFACT_AUDIT.md#f-original-csv-field-dictionary). Event/snapshot timestamps reference open, features available after close, trade returns fractional, summary percent, OI/funding backward fill, RVOL prior288 median, Kaufman eff12 versus early price/volume efficiency. Separate from live R08/R10. Manifest in appendix permits identifying original local artifacts.

<!-- migration-note:2026-11-26-v05-scalp-swing-desktop-chat -->
## Historical feature-branch V0.5 profile fields (not R10 ledger schema)

- `strategy`: `scalping` or `swing`; `timeframes`: fixed closed-candle inputs per profile. `rsi5m` is Scalp RSI14; `rsi1h` is Swing RSI14. `rsiRiskValue/rsiRiskTimeframe/rsiRiskLongThreshold/rsiRiskShortThreshold/rsiRiskLong/rsiRiskShort` are threshold values/flags at last indicator scan, **not live tick-level triggers**.
- `pct24h` is *percent price movement* (ignored/None for Scalp directional logic); `turnover24h` is *24h USDT quote volume* used for universe selection/liquidity including TOP80. TOP80 = 80 high-turnover tickers *before* technical indicators, plus potential tracked-event extras. `lastClosed1m` vs `lastClosed1h` identifies event bar cadence.
- The branch wrote separate `data/signals_scalping.sqlite3` and `data/signals_swing.sqlite3`; old `data/signals.sqlite3` remained legacy. `events` retains original score and terminal reason; replaceable `last_rows` is **not an immutable indicator timeline**. `setup_active` is last known Boolean only. `STOP_HIT` = *close-based proxy*; `TIMEOUT_UNOBSERVED` = insufficient observation; `RANK_REPLACED` = queue rotation; none alone implies executed P&L. The current main R10 canonical Windows DB is separate and must not be overwritten by a feature-branch folder.
- Precise version-level definitions in [feature appendix](research/V05_SCALPING_SWING_FEATURE_CHAT_2026-11-22_25.md#c4-top5-candidates--persistence--event-reasoning).

<!-- migration-note:2026-11-26-r01-r06-modular-overnight-chat -->
## Historical v0.5 UI direction and candidate storage distinction
`currentMarketPct` = raw signed market-price return (positive price rise even for SHORT), `currentPct` = direction-adjusted favorable return, `peakMarketPct` = market-signed favorable peak; `initialScore` at setup vs `lastScore` latest full refresh; `setupActive` last known technical eligibility, separate from outcome. Quote may be stale even if candle/score recently updated. Historical `research_snapshots`, `research_candidates`, `research_outcomes` and `research_archive` schema keys and raw market observation source/receipt times in [appendix §E](research/R01_R06_MODULAR_OVERNIGHT_CHAT_2026-11-24.md#e-modular-implementation-and-chronology-historically-at-24-nov). Do not pool with R10 entry-time/ledger semantics.
