# OFFICE integrated MTF research (2026-12-23)

## Operational contract
- OFFICE collector/web stays running; use the existing START.bat and existing
  `D:\ScalpRadar\{main,trial,database}`. No extra launcher, collector, DB,
  subscription, or network feed. HOME is not a continuous collector.
- The existing unified runner exports a single rolling DETAIL at cutoff T,
  concurrently invokes office_batch and office_r8, and packages their outputs.
  Updates to the two allowlisted trial modules are staged by live_trial_update,
  after the release workflow passes its tests. The next batch takes the staged
  commit. Main and R8 Frozen are not changed.
- MTF uses the same future path memmap as the legacy grid (no duplicate forward
  outcomes). MTF compares HOLD, the configured fixed TP ladder with SL 1.5% if
  available, and the existing trailing stops at all configured horizons,
  using the next full minute after the actual decision receipt; both
  ORIGINAL and INVERSE. Legacy grid remains unchanged. No live orders.
- Each batch adds *-mtf-status.json and *-mtf-scorecard.csv, both automatically
  included in RESEARCH-BATCH.zip. The legacy batch JSON embeds the MTF status.
  Check scorecardStatus separately from batch-status.grid. A failed/partial
  supplement does not kill the collector or silently become a complete result.
  Current batch can finish with its captured previous release. No restart.
- This is rolling causal exploratory replay alongside live collection, NOT a
  real-time trading signal or first-seen prospective execution ledger.
  Overlapping batches and historical archives are not independent validation.
  Historical public backfill remains a separate data provenance for independent
  replay; no repeated download or merging of live vs reconstructed receipts.

## Scope
- MACD(5,13,4) crossover, histogram turn, two-bar weakening, MACD(12,26,9);
  1m/5m trigger with 15m and 1h line-slope agreement individually and jointly,
  optional 5m confirmation, unconstrained and opposite-direction RSI cohorts;
  RSI14 extreme and relaxed bands as requested. 35 continuous bars before
  evaluating; gap resets and actual receipts gate all information.
- RSI/quote relative volume statistics per 1m/5m/15m/1h split by band and
  turning back vs deeper/flat, plus price+volume and absorption proxies.
- Existing stored bigBuy/bigSell (max aggregate trade quote), signed CVD and
  causal 24h turnover. Fixed, raw dynamic .05%/.2%, and bounded dollar
  thresholds: altcoin shark 1k-10k / whale 5k-50k; BTC/ETH/SOL 10k-100k /
  50k-500k. Use complete 1/5/15/60 minute micro windows; compare price WITH,
  AGAINST and FLAT and RSI extremes for 1m/5m. This is not evidence of who owns
  the assets or proof of manipulation. No invented iceberg/spoof/TWAP/ownership
  labels where sequence data are absent. Existing C2 sweep stays in legacy grid.
- Scorecard includes gross%, count, non-overlap, after-top-three, long/short,
  original/inverse, MFE/MAE, SL-first ambiguity, 10x ROE fee sensitivities
  .10/.20/.30 percentage points, PF, closed sleeve drawdown (10% margin at 10x),
  broad same-time directional HOLD comparison (HOLD rows only; NOT matched alpha).
  No calibrated win probability or production promotion.
- Native data supplements from SQLite query_only + mode=ro, each query bounded
  by symbol, time and receipt cutoff, with one-second busy timeout, 120-second
  batch-wide supplement budget. These reads use the same T, not an atomic SQLite
  snapshot. Early budget exhaustion or SQLite errors are visible; no missing
  feature is interpreted as zero. Prefer captured native candles, otherwise
  complete 1m buckets. Missing higher TF warmup prevents an alignment claim.

## Evidence before publication
- Latest uploaded DETAIL 20261223-091900-079432: 776 1m symbols,
  1,115,722 rows, 513 crypto metadata-matched symbols; 15m and 1h omitted by
  export size limit, 177 micro rows. Archive-only MTF feature pass: 20 groups,
  669,891 cohort memberships, 0 fresh warmed 1h rows. This is coverage evidence,
  not a profitable strategy; the local supplement is needed.
- Smoke replay using 40 selected symbols of the earlier OFFICE FULL archive,
  reconstructing a disposable SQLite fixture from original capture fields:
  158 groups, 70,203 memberships, 21,271 quote/time/turnover-aligned micro rows,
  432 fresh warmed 1h rows, 21,600 scorecard rows. Fixture SQLite SHA-256 unchanged.
  Not a benchmark of the physical OFFICE computer or independent returns.
- 14 related regression tests passed locally (9 existing + 5 new).
  GitHub's full test and manifest gate must pass before auto-distribution.
- No deploy confirmation from physical OFFICE. Inspect active.json,
  batch-status.json and *-mtf-status.json in latest complete batch.
