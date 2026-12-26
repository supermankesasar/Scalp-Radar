# Decision Log — versioned, with reasons

## 18 Dec 2026 — observe persistence, keep current rules

Use the first open of a complete rolling window and two consecutive 1m closes at least 5% away in the same direction for the observation panel. The rule was fixed before retrieval. Retain adverse and negative results. Do not promote the post-confirmation scenario into trading logic. Use a separate crypto/gold scope without changing full scanner counts. Keep live and retrospective data sources separate. [Gerak 5% dan hasil simulasi](archive/MOVE_WATCH_2026-12-18.md).

## 18 Dec 2026 — retain the recovery gain and measure the first scan

Keep the 776-symbol denominator. Measure new 5m cutoffs separately from reuse. Hold validated finals within a two-second bound, release only after the local clock reaches the exchange event, and keep the 1m receipt gate strict. Archive recent native minutes even when the current minute is missing. Include compact R08 outcomes in the daily export so another chat can work without the DB. Keep R08 unchanged and R12 in shadow. No release or dedicated repeat trial. See [Handoff 18 Desember](archive/HANDOFF_2026-12-18.md).

## 17 Dec evening — reject the previous recovery build for release

Treat simultaneous 5m and 15m gaps as an operational blocker. Restore partial 5m windows at startup, isolate WS 5m, bound concurrent repairs using observed weight, retain all symbols, and freeze the session before SQL. No main merge or signal changes. [Rationale and limitations](archive/LIVE_RECOVERY_2026-12-17.md).

## 17 Dec 2026 - bounded native 5m repair

Add up to 64 chronological per-scan summaries to distinguish startup from a
measured interval. Retain cumulative session totals and explicitly count older
summaries omitted. The first audit's latest-only view was insufficient for that
comparison. [Evidence](archive/CANDLE_RECOVERY_2026-12-17.md).

Preserve existing signal history by default. The previous writer deleted
events older than 30 days and stale `last_rows` older than 36 hours. Explicit
`SCANNER_PRESERVE_HISTORY=0` restores the old policy. Normal updates remain
active. The retained data can grow over time. The isolated tests cover both
settings. [Final validation](archive/CANDLE_RECOVERY_2026-12-17.md).

Implement a dedicated, fair 5m recovery lane with archive-first reads, at most one REST request per attempt and existing shared request pacing. Preserve the full denominator, original receipt times, no fabricated WS events, all R08/R12 rules and the existing DB. No main merge or automated orders. [Implementation and fresh validation](archive/CANDLE_RECOVERY_2026-12-17.md).

| Date/stage | Decision and status | Reason / evidence |
|---|---|---|
| Oct 2026, early chat | **HISTORICAL proposal:** start with browser dashboard and public market feeds; phase in alert and AI later | User beginner in code/trading and specifically asked to view candles and whale activity without complexity; no successful deployment verified |
| Oct 2026, early chat | **HISTORICAL** illustrative large-trade size filters and example TP alert | Teaching/demo affordance, **not** derived from signal statistics |
| Nov 22, v0.5 | **NO-GO** on live/autotrade from v0.5 Top5 | 2,950 event retrospective mean net −0.1932% with 0.20% assumed costs; target rarely reached; latency and fill mismatch |
| Nov 24, R01–R05 | **KEEP** EMA21 baseline and separate EMA9/21 timing challengers, RSI/MACD contextual | Mixed/low-N cohorts; no independent profitable holdout; no weight promotion |
| Nov 24, R06 | **KEEP** OI/flow/positioning/funding as independent research tags | OI and account ratios cannot attribute actors or contract direction; negative and regime-dependent results |
| Nov 25, R07 | **HISTORICAL**, SCALP_V2 launch/default trial, then **SUPERSEDED by R08 CORE** | Needed short-frame timing experiment; profitability unvalidated |
| Nov 25, R08 | **CURRENT** R08_MULTI_CORE as default live **watchlist** filter; R08_FULL shadow/optional; 16 tags independent | Avoid silently requiring unavailable fresh derivative/breadth context; no profit claim |
| Nov 25, R09 | **KEEP** public WS + REST cache/recovery; 1m rules and R09_HYBRID not live default | Stream can reduce stale inputs but gaps/latency and costs still require validation |
| Nov 26, R10 | **CURRENT** local-only; no paid/runtime AI, hosting or auto-order; 13 R10 tags shadow only | R09 weak audit, concentrated R08 exhaustion and missing real forward data; prioritize prospective holdout and operational resilience |
| Nov 26, R10 | **CURRENT** fixed future holdout, explicit UNOBSERVED, no look-ahead; local persistent canonical DB and restart telemetry | Avoid selection bias, missing-path false wins, accidental data loss |

| Nov 26, user clarification | **PERMANENT NON-GOAL:** auto-trading is excluded, not deferred | User: “autotrading tidak akan di lakukan sama sekali, jadi tidak perlu jadikan itu patokan”; see [canonical scope and research criteria](MASTER_PROJECT.md#current-scope-and-non-goals-current-verified-repo) |

## Conflict/supersession register

1. **Static GitHub Pages idea vs Python scanner:** early single-file demo hosting idea was superseded in practice by local Python/SQLite scanner; GitHub repository hosting alone does not run an always-on scanner.
2. **Older deployment instructions vs R10 local-only:** `README.md` and `DEPLOY_ONLINE.md` retain a Render/cloud path as historical documentation. `CURRENT_STATUS.md` and R10 say user currently requested **local-only**; do not treat hosting text as present instruction.
3. **R06/R07 branch wording vs current main:** older research reports say branch/main unchanged or R07 default; these are snapshots. Later merge/R08/R10 have precedence.
4. **AI aspiration vs implementation:** TradingAgents-inspired AI was an idea; R10 specifically states **no runtime/paid AI**. No contradiction when dated and classified correctly.

Sources: user chat and requirements attachments; [v0.5](../../research/BACKTEST_V05_2026_REPORT.md), [R07](../../research/R07_SCALP_V2.md), [R08](../../research/R08_MULTI.md), [R10](../../research/R10_RESEARCH.md).

<!-- migration-note:2026-11-26-scalping-swing-local-ai-arkham -->
## Tambahan keputusan pengguna dari chat terpisah (waktu pesan asal tidak lengkap; migrasi 2026-11-26)

| Sumber / urutan | Keputusan atau pembahasan | Alasan | Klasifikasi |
| --- | --- | --- | --- |
| USER-CHAT, sebelum penegasan gaya trading | Custom web yang pernah dicoba **tidak cocok**; ingin memakai framework/trading-AI web yang telah tersedia dengan AI **lokal di PC** | Mengurangi pembangunan UI khusus; tidak bergantung pada AI cloud berbayar | **PREFERENSI**; bukan otorisasi migrasi kode R10 |
| USER-CHAT, setelahnya | **Scalping futures + swing trading** adalah gaya trading saat ini | Menyesuaikan fokus alat bantu entry, monitoring dan exit | **KEPUTUSAN KEBUTUHAN**; belum ada bukti mode swing teruji pada main |
| USER-CHAT, setelahnya | Built-in **whale monitor dikesampingkan** karena pengguna cek **Arkham** secara terpisah | Tidak menggandakan alat eksternal | **SUPERSEDED** dari prioritas whale awal; Arkham bukan integrasi kode |
| ASSISTANT-CHAT | QuantDinger + Ollama direkomendasikan; TradingAgents, OpenAlgo, AI-Trader dan platform lain dibahas | Alternatif reuse open-source | **PROPOSAL**, bukan pilihan final dan bukan komponen R10 |
| ASSISTANT-CHAT | Timeframe 1m/5m/15m untuk scalp, 4h/1D untuk swing | Contoh pembagian analisis | **SARAN**; belum dikonfirmasi pengguna sebagai parameter |

Jika diskusi AI-local tampak bertentangan dengan **R10 tanpa runtime AI**, keduanya benar dalam konteksnya masing-masing: pengguna membahas **arah produk masa depan**, sedangkan main yang diaudit masih berupa scanner/research read-only tanpa Ollama/LLM. Jangan mengganti formula aktif berdasarkan diskusi ini.

<!-- migration-note:2026-11-26-r09-r10-operational-audit -->
## Latest workflow decisions (USER-CHAT, 26 Nov after R10)
- **CURRENT:** "gas r10 secara keseluruhan ... abaikan web untuk di buat online" — implement all R10 locally, not hosting.
- **CURRENT:** "tanpa penelitian lagi ... langsung aja kita skip sambil ambil data ... terlalu banyak test" — proceed operationally now; collect/evaluate in background; prioritize practical entry/exit monitoring, speed and reliability. **SUPERSEDES** older handoff instruction to delay all coding until research completes and assistant's suggestion to wait seven days before further development. Holdout remains recorded for scientific validation; not a release gate for routine improvements. No change to active filter, no permission for actual orders, no assertion of profit.
- **CURRENT:** User asks each old chat to read existing KB then merge only missing information, preserve failures/conflicts, commit docs to main, no force push or source modification. Use this index on new chats.
- **HISTORICAL:** free hosting/no card/normal fixed URL desired; InfinityFree, Quick Tunnel, Render and Tailscale did not produce verified working remote dashboard. Deferred; do not restart hosting task without request.

<!-- migration-note:2026-11-26-early-45-pair-chat-detail -->
22–25 Nov original discovery chat: user explicitly wanted independent pattern discovery, not identical indicator definitions across AIs; standardize only metadata and compare definitions transparently. User explicitly rejected adding chart-pattern/indicator panels: keep existing UI, run complex backend locally without runtime AI. Historical research-first gate was superseded by the later 26 Nov operational-first directive above; do not revive gate or change current code on this migration. See [original discovery appendix](research/EARLY_DISCOVERY_2026-11-22_24.md).

<!-- migration-note:2026-11-26-v05-scalp-swing-desktop-chat -->
## Further user decisions from the historical V0.5 feature chat (not the current main policy)

| User requirement or decision | Temporal/validation status | Consequence |
| --- | --- | --- |
| Scalping **1m/5m/15m/1h** | **USER-CHAT, corrected** | Original requested 3m was explicitly **SUPERSEDED**. Feature branch changed scanner and 1m event cadence; speed/edge not validated |
| Second category named **Swing 15m/1h/4h/8h/1d/1w** | **USER-CHAT, corrected** | Original **Intraday** UI-only 24h sign filter and shared Top5 became historical; independent mode/DB implemented on unmerged branch |
| Exclude 24h price movement from Scalp, but turnover still selects liquid pairs | **USER-CHAT with assistant design choice** | Swing uses 24h price-change *sign gate* (not weighted score); TOP80 refers to pre-filter universe, not passed candidates |
| Display RSI>60 warning in Potensi Naik; opposite in Potensi Turun | >60 explicit **USER-CHAT**; <40 SHORT **ASSISTANT interpretation** | Warnings were added as passive badge, not invalidation/order; thresholds not empirically proven |
| Preserve data of failed/invalidated radar setups | **USER-CHAT** | Separate technical validity from price outcome; Signal Journal proposed, **not yet implemented** |
| Discuss desktop Windows app before development | **USER-CHAT: "jangan di buat langsung, kita bahas dulu"** | Wrapping current local web UI preferred by assistant, but no user decision, no installer or native app built |
| Keep later R10 main operational direction | **CURRENT-MAIN** | R08 CORE default, R09/R10 shadow/research and local-only persist; unmerged V0.5 branch is not replacement |

[Full chronological source and distinctions](research/V05_SCALPING_SWING_FEATURE_CHAT_2026-11-22_25.md).

<!-- migration-note:2026-11-26-r01-r06-modular-overnight-chat -->
## Original research workflow decisions (24 Nov; later R10 workflow supersedes research-first gate)
- USER: Futures-only, rule/real-time basis; history technical/context/outcomes, not predictor standard; no separate adaptive engine. Keep explicit thresholds relative or fixed where appropriate.
- USER: EMA9/21 alternatives; 15/30m validity and 5/15m confirmation; record 60m follow-up; all passing candidates tracked, Top5 only UI; no neutral display; split filters into independent files and centralize history.
- USER: archive previous 28 for R06 and select 30 new; explicitly corrected overnight to **ALL** active crypto pair incl previous ones. Do not conflate research cohort with scan scope.
- Assistant withdrew draft 40/20/20/20 weights pending testing; other early score schemes unadopted. User requested Windows theme preference and D-drive storage (old path only). During adverse screenshot no signal rule change was made. [Provenance](research/R01_R06_MODULAR_OVERNIGHT_CHAT_2026-11-24.md). Current R08/R10 and later operational-first instruction preserved.

<!-- decision:2026-11-26-r11-hybrid -->
## R11 direction approved (USER-CHAT, 2026-11-26)
User approves **Detect Early → Identify Direction → Validate Entry → Monitor Movement**, asks developer to choose the appropriate data transport and account for API/WebSocket limitations. Developer chooses WebSocket-first hybrid: reuse existing public kline, aggTrade/quotes and partial-depth caches; REST for bootstrap, closed-candle repair and derivative context. No additional 30m stream is required for rolling 30m context; do not confuse rolling returns with native closed timeframe candles. No extra per-symbol polling for R11 first phase. Preserve R08 default while the independent R11 preview is implemented, instrument coverage, latency, and request-weight telemetry. Official USD-M references: https://developers.binance.com/en/docs/products/derivatives-trading-usds-futures/general-info and https://www.binance.com/en-IN/support/announcement/detail/ebf9b0aa9eca4ff3804eef6fb09ba32a ; 24h connection lifecycle, routed market/public streams, 1024 streams/connection, 10 inbound control messages/s/connection, IP request weight and 429/418 backoff. Existing R09 lag/coverage evidence is historical, not a guarantee. R11 thresholds provisional; no claims of profitable or earlier alerts until observed. Manual decision support only.

## R11.1 P1–P6 authorization (26 Nov 2026)
User: “ok lakukan p1-p6 gas”. Implement coverage and diagnostic improvements, native 15m context, missed movement tracker and independent entry challenger as specified in [R111](R111.md). Keep original R11 as comparator, no unsupported improvement claims or auto-trading. Developer chose provisional thresholds, depth bid/ask and parallel preview rather than replacing active dashboard.

## 28 Nov 2026 — R11.2
User approves Impulse Exhaustion Radar. Developer chooses cache-only integrated prospective paired controls and confirmed recovery cohort, preserves dashboard and existing formulas, fixes joined export sample mismatch. [R112](R112.md).


## 28 Nov 2026 — user direction: speed, weekly storage, Top10, separate profiles
USER-CHAT: 36m04s ALL scan unacceptable for scalping. Prioritize speed and coverage; show 10 highest-score potential slots (combined sides), sort score descending. Additional technical indicators as research data, not mandatory entry gates. Daily Lite should represent whole observed market, not just newest sample. User prefers weekly database grouping instead of monthly; design hot rolling 7 days plus immutable weekly archive partitions, no auto-delete or rotation until safe migration verified. Warmup requirements remain separate: existing R08 reads 229 closed 4h bars (~38 days) and 229 1h bars (~9.5 days), so a hard 7-day raw cutoff would break current EMA/indicators. Preserve higher-timeframe warmup/cache, all pending/outcome linkage, timestamps and per-coin continuity across weeks; propose Monday 00:00 WIB weekly boundary, archive verified row counts/hash and restore test before deletion; archive-aware research reports needed. Swing tab is separate proposed profile (prior user TF definition 15m/1h/4h/8h/1d/1w vs scalp 1m/5m/15m/1h), separate score, cadence and outcomes; not a change to scalp ranking. Do not blindly add indicator weights or promote negative prior experiments. Implementation now: speed/Top10/shadow indicators/daily export only; weekly migration and swing not implemented in this release.


## 28 Nov 2026 — Swing UI shell only
USER-CHAT: top buttons Scalping / Swing, selectable separate pages; do not implement Swing calculations yet. Developer chooses default Scalping, isolated empty Swing preview, no shared scalp signals displayed as Swing, no backend profile switching, continue existing scalp collection/polling in either view. Prior timeframe and research decisions remain design for future work; do not activate historical feature branch formulas.


## 28 Nov 2026 — expanded USDT perpetual scope and P13 priorities
USER-CHAT: include XAU and other tradable USDT, separate major coin tab, approve process separation; zero Potensi since morning is highest operational concern. Developer interprets scope as all active quote+margin USDT PERPETUAL and TRADIFI_PERPETUAL, not expiring quarterly contracts, preserves scores/entry gates, tags new cohorts, no false stability claim for BTC. Major watchlist selection developer-defined (9 crypto plus 4 gold/silver contracts), live observation only. Prior whole-pass ranking P12 traded off latency against global snapshot; replace with time-bounded rolling publication using same global Top10/cooldown/rotation (actual ROTATION_MARGIN=1 in current source). Investigate via explicit promotion reason data, not loosening rules. First stage moves full per-coin scoring/read-only context into CPU processes; other service process separation remains approved roadmap, not completed. No automated trading or weekly archival deletion.

<!-- approved-r12-safety-roadmap-2026-11-28 -->
## 28 Nov 2026 — User approves P14/P15/R12 roadmap; safety and rollback first
USER-CHAT: "Gas sesuai pikiranmu aja ... sebagai penutup Kita bs lakukan itu semua ... buat data txt ... serta pikirkan cara agar meski error atau apapun kita masi bisa rollback". User delegates technical decisions and approves staged implementation of the consolidated research roadmap in [FUTURE_RESEARCH](FUTURE_RESEARCH.md#external-r12-counter-review-alignment--proposed-consolidated-roadmap-28-nov-2026). This supersedes proposal-only status for staged engineering/shadow research, NOT permission to promote unvalidated live signals, execute trades, delete history, or deploy externally. Keep local Windows/manual-only, zero runtime AI/API keys, simple UI, full universe, R08 default and R11.x controls. Swing remains separate preview.
**Pre-work reference:** main at db5e8560eeb4d80ec9359162aa81d6ed05db6510 (compare identical before this documentation update); P13 code snapshot e6bd8db62f3b61201a3d4cc14cb89566715fea0c. These are recoverable Git references, not certified known-good PC releases. Actual user-PC running commit/schema/path and health must be checked before selecting last-known-good (LKG). Source audit auto_update.py and local_runner.py: fast-forward live update drains old child; failed merge may restart clean old HEAD; successful merge followed by child failure currently retries with backoff, no LKG rollback. START-AUTO checks updates and must not be used for a pinned recovery run until bad target blocked.
**Developer-selected P0 safety gate (design approved by delegated scope, not implemented):**
- Implement/test offline recovery launcher independent of candidate checkout, persistent update state/lock outside repo, verified LKG commit+dependency/config/schema identity, candidate SHA, pending/accepted/failed status, durable atomic manifest. Pin candidate and LKG, block failed SHA across restart until explicit review/new eligible target; do not force-push/reset main, erase dirty files or blindly retry latest. Prefer isolated Git worktrees/versioned releases, never mutate running code; code-only/docs-only distinctions and opt-in staged release channel; preserve single collector and port/DB lock. Separate stable supervisor from candidate; safe fallback even if candidate cannot import. Existing live updater may restart even on docs-only commit; address later.
- Before schema-changing update, stop/drain all writers and use SQLite backup API to a unique independent file (includes committed WAL); verify quick_check/integrity_check, reopen, schema/version, critical table counts, SHA256/size and free space. Keep pre-update backup and current data; copy logs/config/location manifest and dependencies version; no copying just live .sqlite3 or deleting WAL/SHM. Store backups outside Git/checkout; example D drive only if configured/space verified; user-PC path unverified. Keep at least two verified recovery points; additional drive/off-device copy where available; no auto-delete until tested retention policy. For every update record schema compatibility; additive migrations, transactional/idempotent tests, no destructive SQL; maintain old read compatibility or fail closed. Schema migration tested on backup clone, not production. Do not run two collectors or use restored DB as production until integrity and path confirmed.
- Release gate: branch per small stage, regression/CI Windows+Linux, offline replay/fixtures incl missing data, migration and rollback test, fresh launch health/readiness (expected SHA, DB path/schema, API, collector heartbeat, observed progress, no fatal loop; separate upstream downtime/warmup from code failure), then promote LKG after bounded soak. Candidate crashes/invalid migration => stop/drain, block SHA, restore LKG code if compatible; if DB incompatible/corrupt preserve failed-version DB, restore verified backup to separate path, explicitly record post-backup data gap, reconcile only via audited migration. Never automatically overwrite newer research. No guarantee of zero data loss after physical disk failure. Manual recovery: stop auto supervisor and child, confirm actual DB path/backups/schema, create separate worktree at verified compatible LKG commit, START-WINDOWS (no live updater, ensure SCANNER_LIVE_UPDATE disabled) with explicit correct SCANNER_DB; do not use START-AUTO or unverified old version, do not overwrite current DB. For persistent incompatible/corrupt cases, manual restore to new file and verify; no force kill merely to update.
- Tests: corrupt/incomplete backup, disk full, no Git/network, dirty tree, migration interruption, incompatible schema, missing dependency, crash before/after health, stuck drain, failed target loop, second process, wrong DB path, stale/no market data, power loss during manifest write, rollback with preserved post-update data. Fail closed on unknown integrity/schema; no unbounded retries.
**Approved staged roadmap:** P0 safety gate then P14 timely immutable snapshots, telemetry/coverage/lag, mark-price/funding context, shadow new listings; P15 separate side depth, rolling quote-weighted TFI/CVD, sampled event OFI and signed response with coverage; R12.0 pre-pump compression/thinning + BTC residual/volume rotation/CHOP/GK; R12.1 ignition/recovery absorption/sweep/reclaim; R12.2 adaptive anti-chase/spread/adverse drift/causal AVWAP; R12.3 dedicated TP/continuation/exhaustion (KER, VWAP stretch, CVD) independent of SHORT; R12.4 optional OI/liquidation/spot/cross-venue, verified mapping. Cheap candle research may proceed in parallel after point-in-time data contract. Versioned independent feature flags/ledgers and default-safe off switches, freeze thresholds before holdout. Same-time eligible universe/alert budget, CRYPTO/TRADIFI, LONG/SHORT, 5/15/30/60m where appropriate, .10/.20/.35pp costs, coverage/precision/recall/lead/MFE/MAE, cluster uncertainty/concentration top3 exclusion; TP giveback vs missed upside on same entry episodes. Preserve all negative results; no R08 promotion without explicit decision after evidence. No arbitrary weights or fake depth.
**Session close:** documentation/handoff only, no code implementation, real backup, release tag, rollback drill, PC health or backtest executed. Next session starts by inspecting main and actual P13 runtime/export if available, then implements P0 in a branch before enabling changes on main; no need to re-ask roadmap approval. User need not repeat past context.


## 29 Nov 2026 — R12 target-area objective revision (USER-CHAT)
User explicitly rejects 1% as primary movement benchmark; use 3% and prioritize 5%+, larger targets in research. No fixed RVOL minimum in research; lower RVOL eligible, >=3x plus flow deceleration retained as candidate. KER supplementary. Remove term and separate concept TP Warning from future R12 design; historical exit-warning evidence remains archived and must not be misrepresented. Objective is conditional target-area reachability and direction, update with changes in market state, not certainty or automatic exit. Include all R12 feature families, especially volume, transaction pressure, price response, OI, MACD, RSI; investigate individual and interaction effects, not all-AND gates. No further exchange comparisons except MEXC if accessible; user plans to migrate, not an instruction to change production feed yet. Developer chooses provisional title Market Target Probability/Target Reachability, raw price 3/5/8/10%, horizons 15/30/60m, adverse 3% comparison (research only). Evidence and MEXC access limitation: EXPERIMENT_RESULTS section 29 Nov target-area replay. This supersedes previous R12.3 TP Warning design for future research, not permission to remove legacy production UI/rules or promote unvalidated probability. Preserve P14/P15 and manual-only/R08 default, branch-only research to avoid auto-restart. No code changes or full-feature validation in this replay.


## 30 Nov 2026 — Accelerate P1–P7, permanent summarized KB handoff (USER-CHAT)
User authorizes proceeding now without unnecessary delay on R12 microstructure, Money Flow, MEXC, all-eligible AI dataset, backend separation, local SSE and adaptive depth. User explicitly requires future chats to consolidate detailed findings/decisions/source changes/negative results/limitations into GitHub Knowledge Base as summaries, not raw transcripts. Gemini layout adopted as incremental real-data UI inspiration, not fake example, WA ON or BTC SAFE. Preserve R08 manual-only, existing categories, Swing preview, no unvalidated R12 probability or mandatory RVOL. See CURRENT_HANDOFF for exact implementation state and blockers. P8 not enabled. Existing backup/rollback safeguards not explicitly waived; no main merge until latest CI and pre-update backup readiness. Full collector/writer split and live MEXC adapter not yet completed.

## 1 Dec 2026 — exchange priority and trial duration
USER-CHAT explicitly changes primary to Binance, MEXC secondary, after PC REST latency audit. Supersedes previous MEXC primary target; no proof of faster WS or trading quality. All next trials capped 15 minutes by user. Hybrid V2 implements Binance primary and MEXC price-only backup for four majors; existing Node preview routing remains historical until updated. See [PYTHON_WASP_STACK](archive/PYTHON_WASP_STACK.md). No automatic orders or production score changes.

## 1 Dec 2026 — conditional merge authority and Gemini review
User explicitly permits validated changes to main without repeat confirmation, seeks real-market signals and two-way Gemini discussion. V2 operational PASS but production signal replacement NO-GO; missing final WS coverage and calibrated clocks, full gate parity and live quote context. Keep manual-only, no auto-order, no database change. See PYTHON_WASP_STACK.md for evidence and proposed next work.

## 2 Dec 2026 — V3 full crypto universe trial
User rejects 24/100/300 staged rollout and requests ALL eligible USDT futures now; excludes broad TradFi, mentions XAUUSD and major coins. Implement dynamic active crypto USDT perpetuals and explicitly allow active USDT gold contracts, separate cohort. No non-USDT or equity/index TradFi. Trial-only, max15m measurement; actual count not asserted; no production filter or database change. See PYTHON_WASP_STACK.md.

## 2 Dec 2026 — Performance priority (USER-CHAT)
User explicitly deprioritizes reducing RAM: available memory is sufficient. Prioritize faster calculation and shorter decision latency, bug discovery/fixes, data integrity and numerical parity, full-universe coverage and operational stability. Additional RAM for caching/preallocation/buffers or parallel processing is acceptable where measurable speed gains justify it; do not sacrifice correctness or completeness. Retain resource measurements and safeguards against unbounded growth; storage/archive efficiency is separate. Apply to Claude independent engineering audit and subsequent optimizations. No runtime change or benchmark claimed by this decision.
