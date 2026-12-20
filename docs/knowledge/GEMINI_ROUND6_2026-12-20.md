# Gemini round 6 — controlled discovery, 20 Dec 2026

PR #26 only. Two previously collected ZIPs replayed independently, no
rescan, new live entry rule, order, or change to main. Prior commit
`72766db` passed all four GitHub workflows.

## Reconciliation and data diagnoses

- Home DETAIL ZIP contains all 24,937 distinct R12 entry IDs **1–24,937**
  with no holes, matching the READY census. 48,581 joined rows across
  74 decision minutes (~73 minute span). `export_detail.shadow` uses a
  time-bounded SQL query, no row LIMIT; `radar_r12.finish` INSERTs entries
  only if READY, quote and ATR exist. The observed span is not caused by
  a 50k export cap. Why READY only appeared late remains open: inspect
  gate reasons by time, quote freshness and warmup rather than assume a cap.
- `#20` is `liquidationScenario`: hypothetical leverage-price scenarios
  computed only if OI delta is positive. It is NOT a liquidation event
  count; low coverage by itself doesn't prove force-order sparsity.
- `#23` is availability of `longChaseAtr`. Added a mutually exclusive
  per-direction count: missing quote, missing ATR, missing reference,
  missing derived chase, wide spread/chase/adverse rejection, pass. New
  shadow-only SQLite table `r12_chase_diagnostics` and daily AUDIT aggregate.
  Existing candidate logic unchanged. Actual data needed on next ordinary
  session; no retroactive attribution.
- Micro's 2h sample now ends at the matched last scan (fallback export
  snapshot); rolling 24h price/decision audit freeze stays unchanged to
  preserve existing reports. No API request/data backfill.
- Gemini's FLOW_REVERSAL n=16 is the rolling_fresh 60m **disjoint**
  UTC-aligned windows, fixed-close; prior long audit uses 15m anchor stride
  (overlap), steady warmup and 120m horizon with exit/episode exclusion.
  Same underlying `precursor_study.decisions` predicate, not equal cohorts.
  At 120m the missing SHORT comparator was 46 raw, mean -0.5205%;
  ex-top3 nonoverlap 42, -0.7482% at 0.20% vs LONG 93, +0.4973%.
  Thus neither long result nor an UP/DOWN average proves directional edge.

## Executable contract (offline only)

`research/shadow_replay.py` uses matched runtime bounds plus 15m warmup.
CRYPTO-only, causal archived receipts; fixed 15s observation deadline
for new price arms, next full minute open, actual R12 decision for
ORIG_CONT, PURE_INV, ORIG_SWEEP and paired EXH_PRICE/EXH_FLOW. Separate
EXH_*_15S allows extra causal receipt time at the same original entry.
SWEEP_RECLAIM and IGNITION_UNCOILED price/flow implementations, plus
COILED_WATCH/TRIGGER require the full 96 prior ATR observations, no
shortening of history. No quote/OI/LIR enrichment or spread assumption
masquerading as actual executable fills. Fixed entry/horizon/cost across
E0–E6, adverse intrabar tie, stop gap at open, close-derived exit/trailing
updates after receipt at next full open. E0_ATR_MATCHED is the same
ATR-available cohort as E1–E6. E1–E6 are generic comparator policies,
not all of Gemini's individual structural stop/target plans.

3/5/8/10/15/20 target ladder, -3% common barrier; 5/15/30/60/120/240/480m
where complete. Median, IQR, 10% trimmed mean, MFE/MAE, giveback, gross
capture ratio, fee stress, planned/observed trial counts. Greedy per-symbol
full-horizon non-overlap within rule/side, top-1/top-3 net-contribution
exclusions. E0 median same-timestamp crypto return (leave-one-out) and
matched prior ATR quintile/turnover tertile, excluding same-side/rule
signals, minimum five controls. These are diagnostic excess metrics,
not actual hedged returns. A prior 60m causal BTC direction regime is
recorded; missing stays UNKNOWN. No p-values, FDR or bootstrap confidence
claim. Two discovery datasets were seen before, not independent holdouts.

## Results (E0, non-overlap excluding top three net contributors)

Full aggregate rows: [home 384 groups](../../research/results/gemini-round6-2026-12-20/home-dec20.csv)
and [office 672 groups](../../research/results/gemini-round6-2026-12-20/office-dec19.csv).
Coverage, censoring and trial metadata: [home](../../research/results/gemini-round6-2026-12-20/home-dec20-coverage.json)
and [office](../../research/results/gemini-round6-2026-12-20/office-dec19-coverage.json).
197 local unit tests passed.

| Separate cohort | Rule / side / H | n | Net 0.20% | Market excess net 0.20% | ATR/turnover matched excess |
|---|---|---:|---:|---:|---:|
| Home Dec20 | PURE_INV SHORT 60m | 23 | +0.1012% | -0.0175% | -0.0538% (22 matched) |
| Home Dec20 | ORIG_SWEEP SHORT 60m | 21 | -0.1304% | -0.2623% | -0.2476% (20 matched) |
| Home Dec20 | SWEEP_RECLAIM LONG 60m | 11 | -0.3924% | -0.2822% | -0.3457% |
| Office Dec19 | SWEEP_RECLAIM LONG 8h | 264 | +2.2290% | -0.3000% | unavailable |
| Office Dec19 | PURE_INV LONG 8h | 168 | +2.2090% | -0.2063% | unavailable |
| Office Dec19 | IGNITION_UNCOILED LONG 8h | 183 | +1.0963% | -0.6599% | unavailable |

Office technical profile lacks turnover, so ATR/liquidity matching is
not reported. The large apparent LONG edge is consistent with broad
market movement rather than predictive selection. Home inverse SHORT
also negative at 0.35% cost (-0.0488%) and after both controls.
At-home EXH exact-time inputs missing, not rejected; separate 15s
price arm has 22 triggers before metadata exclusions (20 crypto)
and flow-confirmed arm none. Do not relax frozen thresholds on these
same samples. No formula approved for live promotion.

## Blockers and forward queue

- DETAIL rolling history contains at most ~24 hourly bars and fewer
  than 111 causal 15m bars per symbol; coiled stage and 72h beta-fit
  runner are untested, not failures. 8h paths unavailable in the
  six-hour home collection, available on office for some price-only arms.
- Runner A/B and swing A/B specifications are retained in Gemini's
  design; not implemented here as historical backfills are not present.
  Need separate bounded 1h/4h/1d history, OI and actual funding settlements;
  do not pretend rolling 24h DETAIL can validate 7d. No fabricated funding.
- E7 remains unavailable: WATCH transitions are aggregate only in
  exported R12 entries. Need timestamped WATCH rows before testing exit.
- No historical live spread/slippage or +5s/+15s fills in these cohorts.
  Actual per-contract activity gate not enabled in R08; requires causal
  market-status/activity evidence. No global NO_SETUP relaxation.
- 7d volatility baseline, causal beta-adjusted return, independent
  holdout, block bootstrap and multiplicity-controlled promotions still
  pending. Historical positive or negative results remain in knowledge.

Reproduce using the exact archive, without writing its database:

```cmd
py -3 research\shadow_replay.py "PATH_TO_DETAIL.zip" --cohort DETAIL_20261220 --output "shadow-home.json"
```

For office, use the exact office-adaptive archive with cohort
`OFFICE_20261219`; never combine the two outputs. The reports can contain
aggregate research statistics, not raw database or credentials.
