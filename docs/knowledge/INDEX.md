# Scalp Radar — Knowledge Base Index

**20 Dec 2026.** [Long directional movement and exit audit](LONG_MOVE_AUDIT_2026-12-20.md). Extends price paths through six hours, tests prior-only regime-aware early detection and six exit policies. Large moves are real retrospective extremes but no candidate passes aggregate cost-adjusted replay. No live promotion.

**19 Dec 2026.** [Office replay and adaptive DETAIL export](OFFICE_2026-12-19.md). Restored missing 1m audit paths at the original cutoff. R08, R12 and three exploratory alternatives remain negative after assumed costs. No live signal change.

**Home export reconciliation.** [Latest verified database selection and compact audit](HOME_EXPORT_SOURCE_2026-12-18.md). The 23:18 home ZIP contained an older 22:11–22:27 session, not the later verified 22:48–23:05 recovery; formula evidence remains insufficient. Export source check and automatic JSON companion; no formula promotion.

**Latest audit.** [Missed 5% opportunities and compact packet](MISSED_MOVES_2026-12-18.md). Office census shows low matched coverage even during fresh scans. Home recovery log is healthy after warmup; home formula audit not yet accessible. No formula promotion.

**18 Dec 2026.** [DETAIL and candle dashboard](DETAIL_2026-12-18.md). Latest checkpoint with the daily ZIP schema, candlestick UI, R08 outcomes, R12 reconciliation and first-pass figures from the active 3a94186 session.

**Latest checkpoint.** [Gerak 5% dan hasil simulasi](MOVE_WATCH_2026-12-18.md) and [Handoff 18 Desember](HANDOFF_2026-12-18.md). Build `3a94186` adds a closed-minute dashboard and R08 persistence evidence. Delayed follow-through was negative in the fixed panel. No trading rule change or repeat PC trial.

**Earlier checkpoint.** [17 Dec native 5m recovery and session audit](CANDLE_RECOVERY_2026-12-17.md). The [17 Dec baseline](HANDOFF_2026-12-17.md) preserves prior evidence and responsibilities.

**16 Dec 2026 — [TEST 1 Windows V3 and delivery checkpoint](PYTHON_WASP_STACK.md#16-dec-handoff--test-1-complete-operational-fallback-dashboard-bridge).** Coverage 100% sampled; full signal parity remains open. Existing dashboard fallback remains the operational path.

**14 Dec 2026 — [Claude Independent Audit 1.1 reconciliation](CLAUDE_INDEPENDENT_AUDIT_1_1.md).** User decision: discontinue Claude consultations; retain existing evidence and independently validate relevant proposals. Read with Dec10 handoff.

**LATEST HANDOFF — [10 Dec 2026: resume Hybrid V3 Windows validation](HANDOFF_2026-12-10.md).** Read first for current branch, completed fixes, and the next justified live trial. This checkpoint is on PR26; main remains unchanged.

**PR26 audit checkpoint (4 Dec 2026)** — [Windows V3 bootstrap, WAIT census and archive repair](PYTHON_WASP_STACK.md#4-dec-2026--windows-v3-bootstrap-and-archive-audit).

**LATEST SESSION — [1 Dec 2026 Hybrid V2 / Gemini Round 5 handoff](HANDOFF_2026-12-01.md).** Read this immediately after INDEX, before older release notes; verify actual main and linked branch evidence.


Updated: 2026-11-26. Scope: consolidated knowledge with research provenance; **not** a trading recommendation or deployment approval.

## Latest handoff — read first

[CURRENT_HANDOFF.md](CURRENT_HANDOFF.md) — consolidated Nov29–30 research, R12/P1–P7 implementation, user instructions, tests, limitations, and next steps. Then follow reading order; verify main and linked PRs rather than treating branch work as released.

## Reading order

1. [MASTER_PROJECT.md](MASTER_PROJECT.md) — user goals, constraints, scope.
2. [CURRENT_STATUS.md](CURRENT_STATUS.md) — current branch and operational/validation status (read this before historical files).
3. [DECISION_LOG.md](DECISION_LOG.md) — decisions, rationale, superseded approaches.
4. [RESEARCH_HISTORY.md](RESEARCH_HISTORY.md) — chronology and discovery vs validation.
5. [COIN_CASE_STUDIES.md](COIN_CASE_STUDIES.md) — named case hypotheses, evidence limits.
6. [FORMULA_DATABASE.md](FORMULA_DATABASE.md) — versioned rules, thresholds, scores and example-only values.
7. [EXPERIMENT_RESULTS.md](EXPERIMENT_RESULTS.md) — quantitative results, including failures.
8. [DATA_DICTIONARY.md](DATA_DICTIONARY.md) — sources, fields, timestamps and horizons.
9. [DEVELOPMENT_HISTORY.md](DEVELOPMENT_HISTORY.md) — prototype-to-R10 evolution.
10. [KNOWN_ISSUES.md](KNOWN_ISSUES.md) — gaps, conflicts, risks, operational caveats.
11. [FUTURE_RESEARCH.md](FUTURE_RESEARCH.md) — unvalidated ideas and next experiments.
12. [MIGRATION_LOG.md](MIGRATION_LOG.md) — sources inspected, deltas, inaccessible material.

## Existing primary research (authoritative for full methods and raw aggregates)

- [v0.5 exploratory backtest](../../research/BACKTEST_V05_2026_REPORT.md)
- [R01–R05 technical follow-up](../../research/TECHNICAL_FOLLOWUP_2026-11-24.md) and [methodology](../../research/README_TECHNICAL.md)
- [R06 report](../../research/R06_REPORT_2026-11-24.md) and [runner notes](../../research/README_R06.md)
- [R07 Scalp V2](../../research/R07_SCALP_V2.md)
- [R08 multifactor](../../research/R08_MULTI.md)
- [R09 WebSocket](../../research/R09_WEBSOCKET.md)
- [R10 local research](../../research/R10_RESEARCH.md)
- [Overnight collection](../../research/OVERNIGHT.md)
- Source datasets and immutable samples: [research/](../../research/); implementation: [filters/](../../filters/), [app.py](../../app.py), [signals.py](../../signals.py), [stream_engine.py](../../stream_engine.py).

## Evidence conventions

**VERIFIED-REPO** = observed in repository documentation/code at migration; not proof of on-device performance. **USER-CHAT** = user requirement from this conversation. **ASSISTANT-CHAT** = proposal or claim in old assistant response, not independently verified. **HYPOTHESIS** = unvalidated proposed mechanism. **EXPLORATORY** = retrospective non-independent test. **SHADOW** = recorded/tested but not live ranking. **CURRENT** = checked against main on 2026-11-26. **HISTORICAL / SUPERSEDED** = preserved for provenance, not current behavior.

Do not merge experiment tags into a single success metric, infer whale identity from volume/flow, promote rules from a discovery sample, or infer real fills from candle-close outcomes. For exact numbers, prefer the linked original research over this navigational synthesis.

<!-- migration-note:2026-11-26-scalping-swing-local-ai-arkham -->
## Tambahan migrasi chat: fokus scalping/swing dan AI lokal

Knowledge Base juga menampung keputusan dari chat terpisah tentang **scalping futures, swing trading, whale monitor dikesampingkan karena Arkham, dan preferensi AI lokal/framework siap pakai**. Lihat [MASTER_PROJECT](MASTER_PROJECT.md), [DECISION_LOG](DECISION_LOG.md) dan entri tambahan di [MIGRATION_LOG](MIGRATION_LOG.md). Catatan ini adalah konteks produk dan tidak mengubah filter/default R10.

<!-- migration-note:2026-11-26-r09-r10-operational-audit -->
## R09/R10 operational chat migration (2026-11-26)
Latest reading priority: [CURRENT_STATUS](CURRENT_STATUS.md) and [DECISION_LOG](DECISION_LOG.md) for operational-first directive (research in background, no hosting), [EXPERIMENT_RESULTS](EXPERIMENT_RESULTS.md) for two overnight exports and handoff statistics, [COIN_CASE_STUDIES](COIN_CASE_STUDIES.md) for 45-pair discovery, [KNOWN_ISSUES](KNOWN_ISSUES.md) for Claude audit and access limits. Prior notes about unavailable data are specific to earlier migrations. See [MIGRATION_LOG](MIGRATION_LOG.md).

<!-- migration-note:2026-11-26-early-45-pair-chat-detail -->
## Original 45-pair discovery chat — detailed evidence
[Early discovery detail](research/EARLY_DISCOVERY_2026-11-22_24.md) adds original candle/OI timelines, pair-level return/drawdown/run-up and failed-signal tables, historical calculation differences, external report audit and exact NIGHT squeeze retest. This is an extension of the earlier 45-pair handoff, not a new cohort or a live rule. Read [CURRENT_STATUS](CURRENT_STATUS.md) first for current R10 operational direction.

<!-- migration-note:2026-11-26-claude-v1-original-artifacts -->
## Claude V1 — original research artifacts now audited
[Source/CSV audit, formulas, negative results, synchronization and manifest](research/CLAUDE_V1_ARTIFACT_AUDIT.md) and [131-pair main-window table](research/CLAUDE_V1_PAIR_DATA.md). Supplements earlier handoff without recounting cohorts; original script/CSV accessible in this migration, not raw exchange candles. Historical only; read CURRENT_STATUS first.

<!-- migration-note:2026-11-26-v05-scalp-swing-desktop-chat -->
## V0.5 feature-branch Scalping/Swing chat and desktop discussion

[Historical V0.5 branch evidence](research/V05_SCALPING_SWING_FEATURE_CHAT_2026-11-22_25.md) consolidates user-corrected timeframes, exact historical scoring, TOP80 meaning, RSI warnings, coin-logo work, failed-event/Signal Journal design, and the **not-yet-approved** desktop packaging concept. This was **not** a new profitable market experiment or a change to R10 main. Cross-reference [CURRENT_STATUS](CURRENT_STATUS.md), [FORMULA_DATABASE](FORMULA_DATABASE.md), [DECISION_LOG](DECISION_LOG.md), [KNOWN_ISSUES](KNOWN_ISSUES.md), [FUTURE_RESEARCH](FUTURE_RESEARCH.md) and [MIGRATION_LOG](MIGRATION_LOG.md).

<!-- migration-note:2026-11-26-r01-r06-modular-overnight-chat -->
## Original R01–R06 modular / first overnight chat (24 Nov)
[Detailed evidence appendix](research/R01_R06_MODULAR_OVERNIGHT_CHAT_2026-11-24.md) preserves the original attached two-window R01–R05 tables, earlier 28-pair crossing pilot, discarded scoring proposals, ALL-pair correction, modular implementation and observed startup/screenshot. Later expanded technical/R06 reports remain authoritative; no additional independent cohort or R10 validation.

## R11.1 coverage and entry work
[R11.1 P1–P6 implementation and limitations](R111.md). R11 v1 remains comparison; see CURRENT_STATUS for branch/release state and EXPERIMENT_RESULTS for the underlying first export audit.

[Database relocation](DATABASE_RELOCATION.md) — persistent drive selection and safe migration.

[Lite export and per-coin continuity](LITE_EXPORT.md) — compact routine upload and targeted candle history.

[R11.1 performance hotfix](PERFORMANCE_R111.md) — archive cache, pending-only ledgers and scheduler isolation.

[R11.2 Impulse Exhaustion Radar](R112.md) — prospective paired momentum controls and recovery challenger.

[P0 safety, backup and rollback](P0_SAFETY.md) — staged recovery implementation and outstanding release gates.


## R12 microstructure and money flow
[R12 microstructure v2](R12_MICROSTRUCTURE.md) — implementation and limitations, provisional thresholds, data sources and shadow-only status. [Nov29 target reachability research and revised objective](https://github.com/supermankesasar/Scalp-Radar/blob/research/r12-candle-replay-20261129/docs/knowledge/EXPERIMENT_RESULTS.md) (separate research branch, not production).

## Node.js migration research (PR23 merged; native preview/shadow)
[NODE_MIGRATION.md](NODE_MIGRATION.md) — matched math microbenchmark, isolated transport challenger, database/feature parity gates. R12 Adaptive and Gemini Round4 remain on PR22 research branch.

## Python + Wasp stack candidate (opt-in PC trial)
[PYTHON_WASP_STACK.md](PYTHON_WASP_STACK.md) — isolated Python/Pandas/TA-Lib/CCXT diagnostic and Wasp snapshot UI overlay; PR24 merged, first user-PC trial audited (240/240, candle scheduling lag); no production filter switch or signal validation.

[Hybrid V2](PYTHON_WASP_STACK.md#hybrid-v2--user-approved-15-minute-trial-binance-primary-1-dec-2026) — Binance primary, 15-minute trial, bounded WS/REST and partial formula parity.

[Hybrid V2 PC audit](PYTHON_WASP_STACK.md#hybrid-v2--15-minute-user-pc-audit-1-dec-2026) — 405/420 planned OK, 23 Binance pairs, decision age 3.27s, WS share 38.55%, clock anomaly, production promotion blocked.


## 3 Dec 2026 — Hybrid V3 Android latency audit and Windows candidate
[Android raw sample and performance engineering checkpoint](PYTHON_WASP_STACK.md#3-dec-2026--android-latency-audit-and-windows-candidate) — new measured latency decomposition, immutable numeric window cache, feed revision cursor, timestamp correction, regression tests; candidate only.
