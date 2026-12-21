# R8/Lab integration checkpoint — 20 Dec 2026 WIB
**Research only; do not deploy or merge until provenance reconciliation and independent review.**

## Source reconciliation
- GitHub `research/gemini-round5-audit` observed head `7020fdc5bf338841b1341915b45334b1afaa2b08`.
- User supplied `ScalpRadar-R8-Preview-79512ab.zip`, Lab-2054 and Lab-Heartbeat-Fix. Library metadata confirms the names, not the archive contents. Compare to 79512ab returned 404. No claim it is published, no reset of local work, no change to main or PR #26 branch.
- Managed terminal and Node runtime failed to initialize. D: production DB and local Git status are not accessible from this session. Full DETAIL ZIP bytes could not be materialized; AUDIT JSON sections were read directly. Do not confuse this partial audit with an exact replay of the ZIP.
- New candidate branch `research/r8-lab-integration-20261220` bases strictly on verified 7020fdc. Merge/cherry-pick only after local package diff; don't replace 79512ab binaries blindly.

## Latest audit packet evidence vs earlier recorded home audit
Latest DETAIL 20261220-205410 is 33,210,559 bytes. Manifest snapshot 1797774850266, session start 1797771383846, last scan 1797774833398: ~57.5 min recorded session, matched heartbeat start, commit NULL. Scan age ~16.9 seconds. Historical session 00:51–06:50 WIB is a different cohort.
- 5m: 223,488 rows / 776 symbols; 1m: 228,967 rows; technical: 12,299 rows, latest recorded 1797773418294 (23.87m lag); micro_1m: 69,736 rows, anchor matched last scan. R8 DB absent from DETAIL manifest.
- R12 rolling coverage 68,015/97,000 = 70.12% vs 271,530/279,360 = 97.20% previous home report. 27,349 SEED_OR_GAP, 1,552 PROCESSING_DEADLINE, 84 INVALID_FEATURE. Previous 6,029 SEED_OR_GAP and 1 deadline. Rolling 24h diagnostics can span sessions, not normalized throughput.
- AUDIT also records 3,523 **pending windows** (ALL regime, 6,038 windows total, 2,317 observed, 198 incomplete). This does not verify a technical writer queue of the same size. Verify actual queue depth, oldest work age, lock waits and watchdog reason on PC. User reports 3,523 snapshot backlog and ws-research restart; not independently verified here.
- User-reported Lab totals: 12,026 signals / 26 families / 7,326 configurations / 3,034 with n>=30 after top-3 exclusion / 657 positive. Exploration only; no independently replicated grid result. Prior home results remain negative for R08 & baseline R12; promising strata not promoted.

## Candidate changes
- DETAIL carries `detail/research_r8.sqlite` if present, bounded rolling 24h subset with exact coverage manifests, trigger/probe/sample joins, SHA256, row counts and explicit unavailable/size/error status. No DB writes, no live backup claim. Separate source snapshot; cross-DB atomic coherence not possible. Unknown new tables explicitly reported partial; schema changes fail closed. Main ZIP retains 96 MB cap and 1m/5m path priority.
- R8 BOOK evaluator rejects invalid quote/probe status/receipt; R7_T0 remains diagnostic, lacks exchange source timestamp. No new R8 formula.
- WS research moves 5m cache access and JSON encoding before shared writer lock and batches 1m/5m archive insertion. Intended shorter lock occupancy, not measured actual speed. No new subscriptions, no drop policy, no database deletion.
- `research/lab_grid.py` reusable offline candidate replay from DETAIL: only recorded versioned technical tags and r12 ledger; LONG/SHORT original/inverse, entry delay 0/1 by default, 5/15/30/60/120/240/480m, HOLD/fixed/ATR/trailing exits, configurable round-trip costs. Unknown ATR for R12 generic replay remains unavailable. Causal timestamp checks, complete paths, adverse-first stops, no same-bar trailing activation, same-symbol nonoverlap and whole-symbol top3 exclusion, empirical wins/expectancy/MFE/MAE/regime. Results always SAMPLE_ONLY, calibrated probability deliberately NULL. Separate source/version/rule, never pool original/inverse. Config hashed with input, reports immutable. No claim of full historical predicate re-evaluation.
- Offline test workflow for Linux+Windows; check Actions run status before declaring pass. No live benchmarks in this session.

## Run on a PC after comparing local package/branch (read-only)
From separate clone/worktree, never in the active scanner install directory:
```powershell
git status --short
git log -5 --oneline
git branch -a --contains 79512ab
git remote -v
git diff --stat 7020fdc
py -3 -m unittest discover -s tests -p "test_lab*.py" -v
py -3 -m unittest discover -s tests -p test_r8_frozen.py -v
py -3 research/lab_grid.py "D:\path\scalp-radar-DETAIL-20261220-205410-266203.zip" --config research/lab-grid.example.json --output-dir "D:\ScalpRadar-Lab-Results"
```
Only change the placeholder ZIP path. No restart, auto-order, database migration, or delete required. Run replay with existing scanner collecting in parallel; on shared HDD/CPU measure contention, pause/limit research if collector lag increases. Config edit applies next invocation, not mid-run; truly live config/forward evaluation and heartbeat-independent ingestion of the Lab package still require reconciliation.

## Independent AI assignments (separate branches, no scanner changes)
**Qwen/Bionic (local PC):** read INDEX/CURRENT_HANDOFF/R8_FROZEN/LAB_INTEGRATION. Locate actual install and clone; report current branch/HEAD/status/diff/remote, ZIP source hash and package file manifest, compare 79512ab/R8 Preview and both Lab packages against remote base. Do not commit owner data or raw export. Preserve dirty work; create a separate branch/worktree only after verifying paths. Run current tests locally; add regression tests for R8 export frozen cutoff, probe failures, same-bar stops, bad timestamps, source version and missing paths; inspect bottlenecks with actual queue depth, oldest age, WS message lag, WAL growth, per-stage wall/CPU and peak memory; do not restart or stop scanner. Provide reproduction commands/log summary, isolated code commit and exact SHA. Ask before any broad cleanup or deployment.
**Gemini:** independent math and leakage audit, compare frozen R8 specification and eval_r8.py to new grid. Audit causal receipt, horizon/entry timing, trailing stops, coverage codes, controls (same-minute direction/family/lane actual NO_TRIGGER only), beta/alpha, lifecycle and E3, top3 exclusion, regime-balanced independent validation and multiple testing correction. Produce exact failing examples and candidate patch/test list, not new production thresholds; separate missing evidence from negative evidence. No promotion from exploratory counts.

## Outstanding work
Reconcile local 79512ab + actual Lab sources and existing heartbeat fix; replay latest full ZIP vs prior independent period; complete R8 lifecycle/episode attribution, matched controls and alpha, regime features, E3, aligned paired windows, FOCUS/OTHER, swing DQ/parity/S1/S2; add full R10/R11/R111/R112 ledgers and causal feature adapters; hot-reload/live evaluation process, performance benchmarks and stale/late UI regression. Preserve frozen R08 and R7 logic and legacy First5; true R8 remains incomplete. Statistical validation, calibrated probability, risk invalidation/execution model, independent holdout and multiple-testing correction remain required.

## Verified baseline re-aggregation and subsequent candidate
Recomputed all 236 formulaAudit rows from AUDIT JSON (weights = observed; rounding of source means prevents exact last-decimal parity). Rolling 24h, all asset groups; R08 events include UNKNOWN version/asset; R12 file includes R7 ledger variants, not isolated pure R12. Multiple overlapping samples. Assumed cost 0.20 percentage points, first whole minute entry, last close; no actual fills.
| Horizon | R08 observed / 105 | mean net | prior home mean net | R12 ledger observed / 30,305 | mean net | prior home mean net |
|---|---:|---:|---:|---:|---:|---:|
| 5m | 96 | -0.1998% | -0.2132% | 27,827 | -0.1993% | -0.2055% |
| 15m | 73 | -0.1505% | -0.2797% | 24,372 | -0.1863% | -0.2138% |
| 30m | 60 | -0.1664% | -0.2811% | 19,475 | -0.1774% | -0.2256% |
| 60m | 42 | -0.5291% | -0.2284% | 15,184 | -0.2724% | -0.2311% |
Ledger comparisons 20,177 / 20,057 / 16,245 / 15,178 at 5/15/30/60; zero mismatches in exported aggregates, not independent replay of raw ZIP. Latest R08 60m 49 pending, 14 incomplete; R12 ledger 15,121 pending. Do not compare cohort means as paired improvement.

First commit 2688adb1a341e2447f4ac164de0502f23a0a3546 passed both [Windows and Ubuntu regression jobs](https://github.com/supermankesasar/Scalp-Radar/actions/runs/50643083802), compilation + Lab, frozen R8, DETAIL, stream tests. This verifies fixture behavior only, not live performance.

Follow-up candidate: DETAIL now includes bounded full-window R10 setup tags (split 1m/5m) and R11/R111/R112 entry ledgers with versioned causal joins. Lab reads these sections when available; existing ZIPs lack them and cannot backfill absent decisions. R08 actual events use only exact-baseline technical snapshot versions recorded before decision; unknown remains unknown. The generic grid preserves separate cohorts and adds config reload via --watch on completed exports, with stable-file polling independent of scanner heartbeat. No direct live DB ingestion; collector can forward-test while Lab reads immutable exports. R8 robustness now excludes entire contributing symbols. ResearchHistory prepares snapshot/candles outside write lock and limits pending lookup to possible contiguous paths; effect on PC throughput not yet measured. Existing UI source already implements FRESH/LEWAT WAKTU/JANGAN KEJAR/DATA USANG, do not modify locked R08 UI; run existing top-card regression in CI.

Watch example (replace folder; results remain separate):
```powershell
py -3 research/lab_grid.py "D:\ScalpRadar-Exports" --watch --poll-seconds 30 --config research/lab-grid.example.json --output-dir "D:\ScalpRadar-Lab-Results"
```
The default grid is deliberately bounded (two entry offsets, two directions, original/inverse, seven horizons, five exits, three cost sensitivities). Additional combinations are possible through the JSON, but all outputs remain exploration; no independent p-values or matched causal control. Watch mode sequential per completed export/config; does not kill/launch collector, does not depend on stale heartbeat.
