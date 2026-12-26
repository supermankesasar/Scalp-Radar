# Unified office research — 21 Dec 2026 WIB

Research branch only. No orders, no ranking promotion, no changes to production source or archived user databases. This is execution in a Linux/cloud workspace using user-uploaded immutable raw DETAIL files, not a benchmark on the user's Windows PC.

## Source and operation

Actual Lab results archive contains live.json status LIVE (04:21:54–07:21:54 WIB, 70,503 signal memberships, 10,360 Lab combinations, 7,030 >=30 after exclusions, 791 positive net 0.20pp and 380 positive net 0.35pp). That corrects the assumption no Lab ran. Pending queue reported 0 in that Lab snapshot, not a continuous benchmark. No new R8: r8_minutes null. Existing R8 snapshot quick_check OK, 111 coverage minutes, 1,639 raw triggers (1,005 PATH, 634 BOOK), 2,536 probes (1,338 OK, 269 missed, 293 stale, 634 R7 T0, 2 shutdown), 28,893 quote samples. This is older D: history, not evidence of recent capture.

Inspected exact 79512ab archive bytes, SHA256 6364c721174676626efca9caf011b4255ac71097f1f9402c36e1abd8a0582544. Selected START-WINDOWS, local_runner, radar_r12, r8_shadow, database_location and migrate_database match the research branch bytes; export_lite differs at append_detail production=source. This is not a claim 79512ab is a GitHub commit or full package parity. Lab heartbeat fix changes radar_lab.py only among compared files; START-LAB.bat and settings.json match. We inspected these archives, did not execute their code directly. Portable launcher distributes original user-supplied scanner ZIP intact and uses separate research source.

## Actual raw replay

Five DETAIL archives (18 Dec 23:08, 19 Dec 08:21, 20 Dec 20:54, 20 Dec 23:19, 21 Dec 07:20). Original vs inverse, 0/1/3m delay, 5/15/30/60/120/240/480m, 42 exit policies: HOLD, 36 legacy TP/SL, TP1.2/SL0.8, 2 trailing, 2 causal 1m ATR variants. One price cache per archive; no lookahead for decisions/entry/receipts, stop-first on same bar, gap adverse open, trailing activates after receipt. Costs 0.10/0.20/0.35pp. Group/version identities and capped legacy R11/R111 READY events preserved; R112 legacy archive labeled UNVERIFIED, not production parity. Raw outcomes from exported candle paths. Counts are configuration-period observations and signal memberships, not unique trades or statistically independent tests.

| Period | Group signal memberships | Planned grid | Observed | N>=30 after nonoverlap/top3 | Positive cost .20 | Positive cost .35 |
|---|---:|---:|---:|---:|---:|---:|
| 18 Dec | 9876 | 91728 | 45252 | 18380 | 5127 | 2661 |
| 19 Dec | 334438 | 162288 | 122472 | 108748 | 3268 | 877 |
| 20 Dec 20:54 | 69595 | 208152 | 124152 | 75206 | 4186 | 1075 |
| 20 Dec 23:19 | 88785 | 165816 | 88540 | 64226 | 8161 | 3217 |
| 21 Dec 07:20 | 385771 | 165816 | 122640 | 113513 | 7519 | 2524 |
| Total | 888465 | 793800 | 503056 | 380073 | 28261 | 10354 |

Missing/unmatured path 290744 configuration-period cells with no observation. Periods restricted to decision time > prior export snapshot, path end before current snapshot. Different archives/coverage and times, no claim complete point-in-time universe; R12/R7 old ledgers and technical tags are recorded candidates, not exact predicate re-creation. Exclusions select whole contributing symbols by net .20 and remove all their observations; same-symbol full-horizon nonoverlap, including early exits. Broad matched-time HOLD market median across >=20 available symbols is only a market context comparator, not frozen same-family NO_TRIGGER match or like-for-like barrier benchmark. Causal ATR uses prior closed 1m bars with one-bar lag and receipt cutoff; not original R8 ATR. No calibrated probabilities or corrected significance available.

Cloud batch times 10.48/92.01/37.29/38.61/95.31 seconds (273.70s total). 18 Dec + 20 Dec 20:54 reference Python lab_grid finished; other reference replays running at checkpoint. This is not apples-to-apples speedup nor Windows benchmark.

## Chronological crosscheck

Post-hoc research rule: choose exact source/version/rule/original/effective direction/orientation/delay/horizon/exit keys with n>=30 and positive cost .35 in at least two of first four disjoint decision periods; exclude UNVERIFIED versions. Compare only to morning period. 37 eligible keys, 37 observed with n>=30, **zero positive** at .35. Morning best among these -0.182513pp, worst -0.264248pp. No independently preregistered prospective holdout, no significance claims. Strict n>=100 and >=30 time clusters plus cost stress and market excess: zero in all unstratified windows. Do not promote a formula. New morning regime strata actual replay: BEAR 41,328 eligible/3,659 cost-stress-positive; BULL 1,008/0; RANGE 112,811/2,334; ALL 113,513/2,524. Strata overlap ALL, not independent tests. Regime reconstructed causally from BTC prior candles; unknown availability remains unknown.

## R8 actual historical evaluation

Paired 20:54 export with user-supplied older R8 snapshot (separate provenance); captured rows bounded within export snapshot, derived SQLite only. Panel output: 3,009 observed, 6,353 pending, 472 missing path; 1,195 matched same-minute family/direction/lane controls (BOOK uses reconstructed PATH proxy). Beta-alpha available 0 due insufficient historical coverage/warmup. 18 matched cohorts n>=30, six both matched gross excess and net .20 positive; not nonoverlap/holdout promotion. Examples FLOW_REVERSAL LONG PATH 60m n=34 excess +0.166259pp net +0.651499pp and COIL_FLOW LONG PATH 60m n=49 excess +0.148956pp net +0.452350pp. Separate R8 exit evaluator 112 groups n>=30 after 8h nonoverlap/top3, 14 positive at .20, 7 at .35. Lifecycle reconstruction 792 symbol/session/side groups, 1,005 unassigned PATH triggers, zero proven links/transitions/exits because warmup missing. Swing not tested: need native 4h/1d/OI/funding parity/embargo archive. R8 v1.0-frozen remains incomplete.

## Implemented and tested

* research/office_batch.py vectorized cache (NumPy), immutable period runs, separate causal regime cohorts, settings reload between exports, 42 default exits. Regression against default repo HOLD/fixed/trail/inverse, gap/future receipt, exclusions: 3/3 passed. Configured custom grid smoke passed.
* Existing 5 Lab grid + 10 frozen R8 regression tests passed Linux. These are not live scanner verification.
* research/office_r8.py actual bounded backup of research SQLite, derived-only pruning, panel + exit wrapper exercised on older 20:54 raw data with success.
* tools/START-OFFICE-RESEARCH.ps1 + START-OFFICE.bat start one opt-in R7/R8 scanner and hidden below-normal research worker on D:; explicit existing DB or MIGRATE-C/NEW; no deletion, no second scanner, no silent fallback C:. Periodic export, expanded grid, separate R8 audit and benchmark, settings checked between runs. Windows launcher has not been executed/tested on user's PC; check worker.log, actual heartbeat/DB path and processes. Existing C: original retained after migration until verification. Output may exceed 100 MB across multiple reports; ZIP export cap remains scanner implementation; upload selected audit reports or split, don't delete history.

Open issues: full exact R10 entry ledger unavailable in older exports; exact R11.2 version parity, fresh R8 capture, lifecycle/E3/beta/alpha/Swing independent coverage, strict controls for all policies, corrected multiplicity and prospective calibration, scanner UI regressions and actual Windows CPU/RAM/queue benchmark. Research stays separate from production.

### Launcher follow-up: automatic database resolution
Office launcher no longer requires a database prompt each launch. Configured existing D: has priority; without config bounded Scalp Radar path discovery is used. A sole non-D: legacy database is backed up to default D: (with R8/Swing sidecars and original preserved); no known history creates a new D: DB. Missing configured path, competing known histories, orphan sidecars or conflicts stop instead of silently resetting. Explicit -Database remains recovery override. Seven resolver/backup tests passed on Linux; actual Windows launch unverified.

### Office startup hotfix
Reported Windows PowerShell NativeCommandError from Microsoft Store python.exe alias. Prefer py -3, skip WindowsApps python alias, validate real interpreter >=3.10, pass verified executable to scanner wrapper, and locally allow expected native stderr during DB discovery, NumPy probe, export, and grid. No DB or formula changes. Actual Windows execution still unverified.
