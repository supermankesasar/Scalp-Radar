# Gemini audit response and controlled trial implementation (21 Dec 2026)

Reviewed Gemini's response against the actual `research/office-unified-20261221`
checkpoint `3fdc9267ed9b5fe6d62c995c1f15f3df04d86e8a`. Gemini acknowledged
it could only inspect main 42926e3; its checklist is hypotheses, not verified
bugs on the active branch. Do not copy its alternate barrier evaluator:
the current evaluator already uses shared paths, receipt cutoffs, gaps,
stop-first ambiguity, non-overlap, and outlier removal. Its proposed
post-event D/E labels must not be treated as features at the initial shock.

## Actual source findings
- filters/multifactor.py:evaluate: RSI **5m** 30–53 for SHORT (47–70 LONG)
  is a five-point momentum component, NOT a mandatory RSI15m gate.
  Core already includes exhaustion, reversal, absorption and sweep features.
  OI and derivative/breadth components affect FULL, not CORE; absence is
  represented explicitly. Core's freshness gate uses an ATR-scaled cap;
  don't conflate it with the dashboard/event anti-chase rule.
- app.py: processing publishes completed groups before all symbols complete;
  cross-sectional first-arrival ranking bias remains plausible, but the
  warm-cache path already parallelizes work and reuses completed features.
  Need measurement and matched-time rank challenger before changing promotion.
- signals.py:_progress: maintains peak wick, but lifecycle confirmation and
  stop use closes. This is distinct from an OHLC barrier evaluation and not
  an intrabar execution claim. Do not silently replace live lifecycle semantics.
- unified_runner.py: child research jobs already run in separate lower-priority
  processes on Windows, with one acquisition/export and shared trial grid.
- live_trial_update.py: path allowlist, immutable SHA-checked releases, smoke,
  atomic pointer and previous-version retention already exist. No replacement.
- office_batch.py: true issue: zero ATR could result in a zero stop; now excluded.
  Add explicit barrier states and resource guard instead of duplicating evaluator.

## gross-vol5-v3
Scope: trial only, auto-distributable via existing approved file list.
Keep 5/15/30/60/120m, gross no fee, min fixed/ATR target or trailing
activation 3%. R8 frozen reference untouched.

- C1_COMPRESSION_BREAK_PROXY: prior 15m range <=25% of prior 120m range,
  prior-30m quote volume z>=2.5, directional taker flow >=0.15,
  break prior 15m range, body <=1.5%.
- C2_SWEEP_RECLAIM and C2_SWEEP_FLOW: sweep prior 30m high/low and close
  back; wick >=1.5 prior 30m mean true range or >2.5% of open; flow variant.
- C3_PERP_FLOW_PROXY_NOT_SPOT: breakout, quote volume z>=2, perp taker
  flow >=0.25, directional body <=1.5%. No claim of spot leadership;
  complete C3 awaits synchronized spot, perp, funding, OI and liquidity.
- C4_EXHAUSTION_PROXY: prior 3m reverse extension >=3.5 prior 30m mean TR,
  rejection wick, reversal body and flow confirmation. No RSI/MACD parity.
- C5_R08_FRESH_LIQUID_EMA_GATE: recorded R08_MULTI_CORE signals with
  prior source metadata lag <=60s, turnover >=5m USDT, distance from EMA
  <=3 ATR. Explicit subset; not R08 reconstruction or exact anti-chase.
- All causal raw challengers use the same closed candle arrays, lookbacks
  with no gaps, prior receipts <= current receipt, fresh current receipt.
  Missing spot/OI/funding/liquidation/order-book never imputed. Separate
  experiment_track, version, and GROSS_NO_FEE label per row.
- Strict >5% extreme open-to-high/low and body, actual wick-tail >5%, dual
  ambiguous, opposite earlier received shock 5/15/30m (separate nested
  cohorts). Never infer high/low order. Entry after confirming receipt.
- State codes: time, target, stop, simultaneous ambiguous (stop-first),
  trailing stop; report their observed rates separately from full-path MFE.
  0 ATR unavailable. Refuse cache allocation if free space inadequate;
  collector DB untouched. Cache size and unique entry paths in report.
- Tests: future perturbations leave earlier challenger signals identical;
  gap and delayed receipt rejection; reversal windows; same-bar conflict;
  zero ATR; nonoverlap; state rates. Total local 49 passing.

## Baseline actual replay (v2)
DETAIL 21 Dec 07:20:13: 776 symbols, 193 groups, 314,070 planned,
264,418 observed, 190,275 >=30 after non-overlap/top3 exclusion,
74,340 gross-positive among >=30, 128.52s. Group memberships 1,042,932 are
not unique decisions. No cost-adjusted edge, calibrated probability or
promotion. Market HOLD comparator not matched no-trigger control.

## Still blocked/not claimed
Full original raw reconstruction (R08/R10/R11/R12), complete C1–C5 exact
proposals, C3 synchronized spot evidence, prospective live shadow decisions,
matched same-policy control, multiplicity-adjusted inference, Swing R8, and
Windows benchmark. Do not promote from discovery; perform disjoint time
validation, cost stress and independent forward evidence. Keep user
gross-only phase separate from production validation. No production edits,
schema migration, database moves, or collector restart for this update.

## Actual completed v3 replays (cloud Linux)
Research release `01ec6b1fa3eee0a114dde47bfad8590ef996a397`, 49/49 local
tests and GitHub Actions publish successful. Trial PCs not directly verified.
Three immutable DETAIL archives replayed; Dec 18/19 windows overlap each other,
so do NOT pool them. Dec 19 and Dec 21 quote/candle windows are disjoint.

| Archive | Groups | Observed grid | n>=30 | Gross positive n>=30 | Seconds |
|---|---:|---:|---:|---:|---:|
| Dec 18 23:08 | 80 | 83,412 | 24,057 | 11,826 | 16.10 |
| Dec 19 08:21 | 181 | 271,348 | 204,444 | 74,495 | 152.30 |
| Dec 21 07:20 | 221 | 305,980 | 217,245 | 83,827 | 161.00 |

660,740 observed combinations across reports, not unique configurations
or samples. 793,440 planned. Combined wall timings not an apples-to-apples
speed comparison: v3 adds cohorts/barrier states and replays ran concurrently.
Dec 18 had only 28 eligible 30m lookbacks, thus no raw challenger signals.
Dec 19/21 had 314,779/504,075 eligible 30m and 248,674/472,274 eligible 120m
lookbacks. Extreme labels 63/64, respectively, overlapping categories.

Exact key match (track, source, version, rule, original/actual side,
orientation, delay, horizon, exit), Dec 19 vs Dec 21:
146,778 settings have >=30 retained non-overlapping samples in EACH period;
14,079 gross-positive in both (10,685 recorded, 3,131 raw challenger,
263 recorded-gate). Retrospective selection and multiple testing remain;
not independent prospective confirmation or net edge.

| Base challenger (unstratified) | Same configs n>=30 each | Gross-positive both |
|---|---:|---:|
| C1 compression | 1,740 | 145 |
| C2 sweep reclaim | 1,740 | 394 |
| C2 sweep + flow | 1,740 | 398 |
| C3 perp-flow proxy | 1,740 | 389 |
| C4 exhaustion proxy | 1,740 | 90 |
| C5 R08 recorded subset | 1,740 | 125 |

C5 vs recorded R08 core, same configuration keys (distinct filtered samples,
descriptive not matched causal evidence): Dec 19, only 676/1740 C5 improved
gross, positive count baseline 705 vs C5 598. Dec 21 only 301/1740 improved,
positive baseline 789 vs C5 561. **Do not promote C5.** C2/C3 deserve further
out-of-sample evaluation, not production changes. No cost or multiple-testing
adjustment, no calibrated probability, no claim of strategy profitability.

## Archived receipt latency, not live Windows benchmark
Dec 21 DETAIL sampled records:
| Stream | Rows | p50 seconds | p95 seconds | p99 seconds | >60s |
|---|---:|---:|---:|---:|---:|
| Technical | 99,824 | 23.456 | 29.193 | 260.445 | 1,980 |
| 1m candles | 664,455 | 5.655 | 4,670.888 | 5,698.199 | 146,515 |
| 5m candles | 223,488 | 1,485.531 | 29,573.273 | 33,007.906 | 118,911 |
| Micro 1m | 93,118 | 5.536 | 5.929 | 5.983 | 0 |

Receipt distributions include historical recovery/backfill; they are not
pure live ingestion latency and should not be compared directly to Gemini
live SLO. Need separate live vs recovered metadata and phase metrics on PC.
Prioritize fresh 1m/technical data, protect history, avoid assigning delayed
backfill fresh decision times. Do not modify main blindly based on those
archived quantiles.
