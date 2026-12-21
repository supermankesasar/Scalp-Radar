# Home overnight audit — 21 December 2026, 07:20 WIB

Research only; no production promotion. Read alongside [20 Dec 23:19 active audit](HOME_ACTIVE_AUDIT_2026-12-20_231947.md).

## Evidence and operation

Inputs: ScalpRadar-DETAIL-20261221-072013.zip, ScalpRadar-DETAIL-20261221-072013-AUDIT.json, Lab-Results(1).zip. Export command explicitly referenced D:\ScalpRadar-Home-Data\Active\signals.sqlite3, so the intended D: target exists and is delivering fresh observations; not an independent filesystem/config verification. Old C:/D: history must be retained. No new research_r8.sqlite was submitted. R8 capture requires SCANNER_R7_FORWARD=1 and SCANNER_R8_CAPTURE=1 on compatible launcher; verify flags/database location and build rather than assume capture is enabled. Lab ZIP and raw DETAIL ZIP were not programmatically opened in this audit due unavailable local execution. Do not claim raw replay, fresh Lab results or R8 lifecycle validation.

Session a699fa7b64314e99bb0e321194c16758 from 20 Dec 23:39:08 to 21 Dec 07:20:14 (~7.685 h); last scan age 2.316 seconds, minute candle age 0.23 min, technical age 4.78 min. Runtime commit remains null, evidence status unverified_session. Shared rolling 24h windows overlap prior audit; not independent holdout. No claim of continuous scanner uptime beyond recorded session and coverage.

| Metric | Previous 23:19 | Overnight 07:20 |
|---|---:|---:|
| 1m candle rows | 640495 | 664455 |
| 5m candle rows | 223488 | 223488 |
| Technical | 81394 | 99824 |
| Events | 414 | 521 |
| R12 decision rows | 280120 | 851589 |
| R12 cycles | 558 | 673 |
| R12 eligible / universe | 408919 / 429128 | 503876 / 519144 |
| Processing deadline | 1 | 1 |

R12 eligibility 97.06%, formerly 95.29%. All detail sections OK; no invalid rows reported. Counts are rolling, not incremental; do not treat differences as since-start additions or causal performance gains.

## Fixed-horizon formula audit

224 cohort rows parsed from AUDIT JSON; round-trip cost 0.20 percentage points, first whole-minute open to final close. 774664 recorded/replay comparisons summed across cohorts/horizons; zero mismatches. Repeated/horizon-overlapping comparisons are not unique independent events.

| Horizon | N>=30 cohorts | Net positive original | Net positive inverse arithmetic screen |
|---|---:|---:|---:|
| 5m | 41 | 1 | 0 |
| 15m | 40 | 1 | 1 |
| 30m | 38 | 3 | 3 |
| 60m | 28 | 3 | 4 |
| Total | 147 | 8 | 8 |

The prior audit had 127 eligible cohorts, 11 positive originals (all DOWN) and 13 positive inverse screens. Inverse screen = negative mean gross - 0.20pp, not reversed barrier replay.

| Original cohort | Horizon | Side | Observed | Net % | Positive net frequency % |
|---|---:|---|---:|---:|---:|
| R12_HAWKES_FIXED | 60m | UP | 37 | +0.348694 | 37.84 |
| R12_1_ARRIVAL_BURST | 60m | UP | 60 | +0.186166 | 40.00 |
| R12_HAWKES_FIXED | 30m | UP | 38 | +0.140230 | 26.32 |
| R12_4_OI_FLOW | 60m | DOWN | 291 | +0.110267 | 44.67 |
| R12_HAWKES_FIXED | 15m | UP | 39 | +0.046160 | 33.33 |
| R12_HAWKES_FIXED | 5m | UP | 40 | +0.033285 | 27.50 |
| R12_1_ARRIVAL_BURST | 30m | UP | 61 | +0.009736 | 29.51 |
| R7_COIL_FLOW_PATH | 30m | DOWN | 72 | +0.007367 | 47.22 |

R12_4_OI_FLOW DOWN 60m declined from +1.286733% (73 obs, 67.12% positive) to +0.110267% (291 obs, 44.67% positive); strong prior result not stable under new coverage. R08 CRYPTO remains negative across all eight side/horizon groups; UP 60m -0.600022% (122), DOWN 60m -0.066649% (208). Inverse arithmetic screen for R08 UP 60m +0.200022%; not a validated strategy. R7_COIL_FLOW_PATH 30m numbers identical to prior export; do not count as independent corroboration.

## Exit robustness grid (different from fixed-horizon cohorts and standalone Lab)

Parsed all 896 steady ALL exit records: 792 retained >=30 after non-overlap and excluding top 3 net contributor symbols; 114 positive at 0.20pp; 76 positive at 0.35pp. Prior 23:19: 472 total, 104 eligible, 3 positive at 0.20pp, 0 at 0.35pp. Coverage/available horizons differ, so do not interpret counts as a controlled improvement in strategy quality.

| Selected rule/policy | Horizon | Side | N after exclusions | Net % 0.20pp | Net % 0.35pp |
|---|---:|---|---:|---:|---:|
| COIL_FLOW / MOVE_5_25 | 240m | DOWN | 33 | +0.768047 | +0.618047 |
| COIL_FLOW / TIME_ONLY | 240m | DOWN | 33 | +0.729327 | +0.579327 |
| FLOW_ACTIVITY / MOVE_5_25 | 360m | DOWN | 77 | +0.671109 | +0.521109 |
| R08_TAG / TIME_ONLY | 360m | DOWN | 70 | +0.622340 | +0.472340 |
| RELATIVE_FLOW / MOVE_5_25 | 360m | DOWN | 117 | +0.607840 | +0.457840 |

These selected candidates are predominantly long-horizon SHORT, and time-only exits also positive. Must distinguish directional market beta from incremental alpha via matched controls, chronological independent holdout, multiple-testing adjustment, overlap across symbols and market regime. Not calibration evidence. 360m is from existing exporter (requested 480m remains separate). No candidate promoted.

## Office parallel priorities

- Start actual replay from available latest raw DETAIL and older office raw dataset, freeze candidate IDs before holdout; check overlap and data completeness.
- Audit R12 Hawkes, arrival burst, OI flow and both orientations; R08 inverse screen must undergo full inverse path exits. Recompute short 240/360m grid versus matched market controls and independent split; evaluate 480m when matured.
- Use one collector, many shadow experiments; office/home data sources keep provenance. No claim of independent test from overlapping market timestamps.
- Inspect standalone Lab new artifacts (extract its JSON files), R8 database/flags and capture parity, then integration test lifecycle/matched control/alpha/swing.
- Benchmark queue/CPU/RAM/SQLite on both machines. Confirm canonical D: location and the actual installed scanner commit, especially after migration. No automatic orders.
