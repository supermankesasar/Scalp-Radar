# Home audit — 20 December 2026, 23:19 WIB

Status: research evidence only; no production formula promotion or transaction execution.

## Input identity and operational finding

- `ScalpRadar-DETAIL-20261220-231947.zip` and `ScalpRadar-DETAIL-20261220-231947-AUDIT.json`: user-provided export of active `%LOCALAPPDATA%\ScalpRadar\data\signals.sqlite3`. Audit JSON schema scalp-radar-audit-packet-v1, snapshot 1797783589433.
- Previous comparison `scalp-radar-DETAIL-20261220-205410-266203-AUDIT.json`, and stale re-export 22:55 from `D:\ScalpRadar-Home-Data\signals.sqlite3`.
- DIAGNOSTIC.txt found D: DB last modified at 20:54 (2.07 GB), C: DB actively updated at 23:18 (6.65 GB). Old standalone Lab was reading D: and producing arsip.json. Preserve both DBs; do not merge or relocate live SQLite by copying its main file alone.
- Active session 307ce5fa6cc04868b02b5d9ebd218bc6, start 21:15:32, last scan 23:19:25, export 23:19:49 WIB. Scan age 0.4 min, latest minute age 0.82 min, latest technical age 4.42 min. Prior stale export scan age 121.4 min.
- Evidence status remains unverified_session; runtime commit=null and R08 session reach unavailable. The active scanner version is not proven. The archives overlap rolling 24h; not independent holdout.
- Separate user-uploaded research_r8.sqlite is a read-only backup of the older D: research DB. Lab-Results.zip contains older archives. Binary ZIP/SQLite materialization and actual raw replay are not verified in this turn (local execution unavailable); do not treat those as new live outcomes.

## Coverage

| Metric | 20:54 D: export | 23:19 active C: export |
|---|---:|---:|
| 5m candle rows | 223488 | 223488 |
| 1m candle rows | 228967 | 640495 |
| Technical snapshots | 12299 | 81394 |
| Events | 105 | 414 |
| R12 decision rows | 85857 | 280120 |
| R12 cycles | 129 | 558 |
| R12 eligible/universe observations | 68015 / 97000 | 408919 / 429128 |
| Processing deadline observations | 1552 | 1 |

This compares different databases/coverage, not a controlled performance benchmark. All detail sections report OK and zero invalid rows. Missing minute coverage still limits matured samples.

## Existing export formula audit (224 cohort rows)

Recomputed from full formulaAudit JSON array. Assumed round-trip cost 0.20 percentage points; entry first whole-minute open after decision, exit final close; overlapping signals and horizons; no actual fills. R12 includes all asset types. 137936 recorded versus replay comparisons summed across cohorts/horizons, zero mismatches; not unique independent trials.

| Horizon | Cohorts >=30 observed | Net positive original | Net positive inverse gross-negation screen |
|---|---:|---:|---:|
| 5m | 37 | 0 | 0 |
| 15m | 36 | 1 | 1 |
| 30m | 33 | 3 | 4 |
| 60m | 21 | 7 | 8 |
| Total | 127 | 11 | 13 |

All 11 positive original cohorts are DOWN. Inverse net computed as negative mean gross less 0.20pp, not an inverse TP/SL replay. Directional market confounding requires matched controls; no calibrated probability or significance claim.

| Cohort (60m, DOWN) | Observed | Mean net % | Positive net frequency % |
|---|---:|---:|---:|
| R12_4_OI_FLOW | 73 | +1.286733 | 67.12 |
| R12_SAMPLED_OFI | 1415 | +0.202685 | 55.62 |
| R12_1_SWEEP | 103 | +0.200475 | 54.37 |
| R12_4_SPOT_CONFIRM | 517 | +0.174240 | 61.90 |
| R12_1_IGNITION | 115 | +0.166841 | 46.96 |
| R12_0_BTC_RESIDUAL | 1616 | +0.145850 | 50.68 |
| R12_WEIGHTED_OBI | 8467 | +0.101600 | 49.56 |

R08 CRYPTO all eight direction/horizon cohorts negative after cost. DOWN 60m -0.009484% (113), UP 60m -0.284120% (110). Positive net frequency is observed historical frequency, not calibrated win probability.

## Separate long-move exit robustness audit

Existing audit JSON contains 472 steady ALL exit-policy robustness records; 104 retained >=30 samples after greedy non-overlap per symbol and exclusion of top 3 net contributor symbols. Exactly 3 net positive at 0.20pp cost; none positive at 0.35pp. Do not conflate this cohort grid with the standalone Lab's 7,326 combinations.

| Rule / policy (60m DOWN) | N | Net % at 0.20pp | Net % at 0.35pp |
|---|---:|---:|---:|
| RELATIVE_FLOW / SCALP_12_08 | 52 | +0.047100 | -0.102900 |
| FLOW_ACTIVITY / SCALP_12_08 | 51 | +0.018293 | -0.131707 |
| RELATIVE_FLOW / MOVE_24_12 | 52 | +0.007850 | -0.142150 |

These are fragile discovery candidates, no independent validation, no multiple-testing adjusted inference. No formula promotion.

## Handoff / next work (parallel)

1. Identify actual active scanner executable/commit and its resolved DB path. Verify Lab LIVE against active C: DB; capture heartbeat and latest generated artifacts without restarting scanner.
2. Plan safe SQLite migration to D: with canonical path, online backups and checksum/row-count verification; preserve each history separately until conflict/duplicate rules are tested. No live copy or deletion.
3. Replay raw DETAIL and Lab archives, inspect R8 DB lifecycle/target/control/alpha/swing coverage, and reconcile package provenance. Use separate research process; do not alter production.
4. Run all formulas and both orientations across horizons 5/15/30/60/120/240/480m, using causal features, matched market control, non-overlapping samples, cost stress, contribution exclusions, out-of-sample periods and multiple-testing safeguards. Market direction confound is high priority.
5. Benchmark active home system with scanner and Lab concurrent; report queue depth, latency, CPU/RAM, disk and SQLite contention. No raw replay or home benchmark is claimed complete here.
