# Experiment Results — preserve failures and denominators

## 18 Dec 2026 — 5% persistence

Fixed 63-symbol replay, 9,765 native 1m candles, 75 rolling checkpoints. Held at end for 11/44, 21/82 and 39/133 touched directional windows over 15/30/60 minutes. Delayed endpoint after a two-close confirmation and assumed 20 bp cost averaged −0.877%, −1.374%, −1.215% on 18/43/77 evaluable paths respectively. All touches occurred in the high-ATR sample. Windows overlap. The earlier R08 evidence gets new labels only. EDEN faded, INIT had one qualifying close. [Gerak 5% dan hasil simulasi](archive/MOVE_WATCH_2026-12-18.md).

## 18 Dec 2026 — per-session price paths

`fec3f80` recorded 93.059% successful opportunities after 15 minutes including reuse, 75.8652% at the first pass across seven retained transitions. Of 41 R08 events in the crypto/gold subset, one touched 5% within 30 minutes on subsequent public data. Zero ended 5% ahead. No 5% directional touch on the R12 focus paths complete in the original local archive. The denominators and source windows differ. The 90-bar held-final replay checks timing logic only. [Handoff 18 Desember](archive/HANDOFF_2026-12-18.md) preserves all counts and caveats.

## 17 Dec evening — negative live result and fresh replay

530 Windows scans, 31.5551% successful overall and 32.9294% after the first 15 minutes. Latest 15 minutes 27.8541%. Offline startup reconstruction found zero complete 5m windows despite 97.56% of native slots available. New candidate passed 172 local tests and 24/24 expected outcomes across 6,570 fresh native candles. [Methods, data and limitations](archive/LIVE_RECOVERY_2026-12-17.md).

## 17 Dec 2026 - native 5m recovery fault replay

The follow-up added bounded per-scan summaries to separate warmup. 161 tests
passed locally and a [second fresh capture](../../research/results/candle-recovery-2026-12-17-session2.json)
passed 24/24 cases. The first replay and its limits remain recorded below.

Final candidate passed 163 local tests, including history preservation, and
24/24 cases on a [third fresh capture](../../research/results/candle-recovery-2026-12-17-final.json).
No live WS or signal quality conclusion follows from these replays.

Six fresh Binance USD-M symbols, 309 closed bars each, 24/24 expected outcomes across tail, scattered, mixed-archive and unavailable cases. Restored windows and indicators matched; unavailable data stayed missing. Faults and receipts were simulated. This is operational validation, with no live WS, full-universe or profitability conclusion. [Methods and limits](archive/CANDLE_RECOVERY_2026-12-17.md) · [Per-symbol results](../../research/results/candle-recovery-2026-12-17.json).

**Verification level:** numerical summaries transcribed from existing repository research on 2026-11-26. They are **EXPLORATORY** proxy outcomes, not trades, audited P&L, or validated strategy performance. The complete original files remain authoritative.

## v0.5 retrospective replay, published 2026-11-22

[Full report](../../research/BACKTEST_V05_2026_REPORT.md). Binance USDT-M Futures; Aug 11–30 (4 pairs, bull) and Nov 1–21 (8 pairs, bear); open-after-signal proxy; closed candles; 0.20% round-trip assumed cost.

| Cohort | Top5 simulated events | Mean gross | Mean net | Net-positive | Close-based target hit | Timeout |
|---|---:|---:|---:|---:|---:|---:|
| August bull | 893 | +0.0111% | **−0.1889%** | 15.34% | 2.13% | 92.72% |
| November bear | 2,057 | +0.0050% | **−0.1950%** | 21.00% | 3.06% | 86.63% |
| Combined | **2,950** | +0.0068% | **−0.1932%** | 19.29% | 2.78% | 88.47% |

LONG 729 events, −0.1896% mean net; SHORT 2,221, −0.1944%; score ≥90 group 837, −0.1894%. Separate RSI70–80 hypothetical SHORT: 163, −0.1740%, **not** v0.5 live SHORT. Delaying simulated entry 5m: target 1.49% (n=2,759); 10m: 0.32% (n=2,538), selection not matched. Alternative close-target 0.25%, 0.35%, 0.50%, 0.65% all net negative (−0.1942%, −0.1936%, −0.1929%, −0.1919%). Results overlap by coin/time; `n` not independent trades; scanner timing/EMA parity incomplete. **Decision: NO-GO for auto-entry.**

## R01–R05 exploratory technical follow-up (23–24 Nov 2026)

[Exact table and strata](../../research/TECHNICAL_FOLLOWUP_2026-11-24.md). 28 pairs; eight 2h windows; 2,688 5m screening points (2,649 liquid), 1,078 unique pair/time/direction snapshots, 15/30/60m horizons. At 30m: original B21 first episodes **142, −0.0260%**; EMA9/9 first **233, −0.0825%**; EMA21 1h first **44, +0.1593%**, but explore subgroup **−0.3602% (n=10)** and later subgroup **+0.4097% (n=25)**; 9/9+EMA9 5m cross first **89, +0.0482%** with mixed windows. RVOL 0.85–<1.1 + VWAP near joint stratum **n=7, +0.2422%**; account share aligned **n=11, +0.2991%**, heavily confounded. No variant promoted.

## R06 modular futures research (23–24 Nov 2026)

[Complete R06 report](../../research/R06_REPORT_2026-11-24.md). 30 new pairs (former 28 excluded), 8 windows, 2,880/2,880 points with OI/global ratio/realized funding, 4,992 unique candidate pair/time/direction snapshots across tags; first-episode net **30m** below, assumed 0.20% cost:

| R06 rule | First n | Mean net 30m |
|---|---:|---:|
| EMA9 crossing standalone | 509 | −0.1466% |
| EMA21 pullback standalone | 241 | +0.0007% |
| OI build continuation | 468 | −0.1461% |
| OI build fade | 468 | −0.2904% |
| OI unwind continuation | 414 | −0.0599% |
| OI unwind fade | 414 | −0.3442% |
| Taker dominance | 532 | −0.0932% |
| Taker + volume spike | 193 | −0.0210% |
| OI build + flow | 179 | −0.2432% |
| OI unwind + flow | 178 | −0.0007% |
| Account shift | 165 | −0.0154% |
| Crowd continuation | 60 | +0.0227% |
| Crowd fade | 60 | −0.0885% |
| Funding continuation | 84 | −0.1706% |
| Funding fade | 84 | −0.1567% |

Caution: some groups change sign across dates (e.g. account shift November 23 −0.3379%, November 24 +0.7055%). OI unwind+flow LONG +0.3397% (68) versus SHORT −0.2111% (110); taker+spike LONG +0.4936% (69) versus SHORT −0.3073% (124): **regime/confounding warning**, not standalone edge.

## R07/R08/R09/R10

- **R07:** implemented independent EMA timing challenger; no validated profitability. [R07](../../research/R07_SCALP_V2.md).
- **R08:** 16 hypothesis tags and CORE/FULL/ablation; case-driven discovery, not independent out-of-sample proof. [R08](../../research/R08_MULTI.md).
- **R09 audit (reported R10, 2026-11-26):** WebSocket observed latency about **5.49s**, long gap **~17h49m**; all **12** minute formulas negative at assumed **0.20%** costs. R08 exhaustion +**0.2541%** at 60m in pooled sample, but **−0.0816%** excluding EVAA and BIGTIME, illustrating concentration. Neither is a selection rule. [R10 audit](../../research/R10_RESEARCH.md).
- **R10:** 13 shadow hypotheses, fixed future holdout and symbol/day clustering planned/implemented in ledger/reporting infrastructure, but **no completed independently profitable holdout or real-fill evaluation available here**. Costs tested as assumptions 0.10/0.20/0.35%. [R10](../../research/R10_RESEARCH.md), [report generator](../../research/report_r10.py).

No numeric new experiment was performed **in this chat**; no raw exchange market dataset or local live-result ZIP for this migration was available. Never conflate simulated outcome counts with live positions.

<!-- migration-note:2026-11-26-r09-r10-operational-audit -->
## Handoff research — 22–24 Nov discovery, reported not recomputed
Initial rule TP5%/SL3%, 1h, no fees/leverage: batch2 LONG 20 (8 TP first/9 SL/3 neither), SHORT 15 (1/9/5); batch3 LONG 20 (3/7/10), SHORT 18 (1/9/8). No-go.
Batch3 620 hourly snapshots: 11 +5% extreme, 8 −5% extreme, 227 intermediate, 374 <1% moves. Median RSI/RVOL5m/ATR%/normalized delta30m: pump 52.80/1.19/.91/−4.41%; dump 57.88/2.08/1.38/−2.31%; quiet 47.84/.78/.47/−1.73%. Prior ret30m pump −.21%, dump +1.28%. 7/8 dumps had EMA9>EMA21 beforehand. Small exploratory sample.
Squeeze fuel on BLESS PIEVERSE NIGHT XRP LTC: 1,005 snapshots, 2 qualifiers both NIGHT, zero +5% in following hour. External archive reported big print 13.3% probability of 5% move in 1h, lift2.8×, direction53% up/47% down; unverified, no valid controls.
Claude V1 reported 131 pairs (60 additional, 30 random control, 41 validation), 884,512 5m candles, 1,172 events (547 pump/625 dump), 8,204 snapshots, 52,455 simulations including repeated parameters, 1–24 Nov. AUC at −60m in extra 1–22 Nov, pump/dump: trade count Z .660/.568; ATR ratio .652/.606; RVOL15 .648/.589; RVOL5 .648/.565; BB width .643/.518; OI .523/.542; funding .537/.530; RSI14 .515/.434; CVD1h .489/.465. AUC is not win rate.
| Claude reported OOS strategy | n | mean net |
|---|---:|---:|
| Breakout expansion LONG |1386|−.250%|
| Breakout expansion SHORT |1873|−.261%|
| OI continuation LONG |1220|−.232%|
| OI continuation SHORT |1027|−.238%|
| Exhaustion fade LONG |164|−.369%|
| Exhaustion fade SHORT |110|−.128%|
| Failed breakout LONG |12350|−.268%|
| Failed breakout SHORT |9796|−.146%|
OOS label is historical report wording, not genuine forward validation: see leakage caveats. Market sync extra 1–22 Nov: 356/591 dumps and 60/430 pumps in hours with ≥10 same-direction events; removing synchronized events reduced several AUCs toward .5. Independent market-wide case 23 Nov 20:55–21:30 WIB: XRP+8.50 SOL+7.83 ADA+7.36 LTC+6.82 ETH+6.73 BNB+5.57 NIGHT+5.18 BTC+5.14%; 7/8 local high 21:25. Cause not established.

## Overnight exports (separate, not cumulative)
25 Nov `scalp-radar-20261125-081109.zip` prior audit, historical assistant report: 507 dashboard events (17 target,50 stop,323 replaced,112 timeout unobserved,5 pending); 26/33 archive runs complete,42 errors,516 pairs,33,682 snapshots,61,866 candidates,353,866 outcomes,1,321,806 observations; 191 5m cutoffs, mean coverage34%, delay151s. 60m/5m confirm net at .20% assumed cost: BASELINE −.0578%, EMA21 pullback −.2019%, EMA9 cross −.1929%, 1h EMA21 trend −.0554%; 60m/15m confirm trend −.0369%. Do not pool with next export.
26 Nov `scalp-radar-20261126-082750.zip`, SQLite reopened, quick_check ok, 591,126,528 bytes. Directly recounted 516 pairs, 1,338,449 observations; 25,402 5m snapshots,79,837 candidates,451,124 outcomes; 79,512 WS snapshots,49,867 candidates,142,965 outcomes; 198 events (10 target/18 stop/151 rank replacement/14 timeout unobserved/5 pending); 11 archive runs (4 complete,4 partial,2 interrupted,1 running),21 errors. 10/28=35.71% among TP/SL only, **not overall win rate**. Prior audit reports active ~4h25m, gap ~17h49m, WS mean lag5.49s, 5m131.7s, 5m coverage86.4%, WS average ~300/516, candle WS98.9%, liquidation coverage97.7%, trades95.8%, depth88.5%, ATR ready56.9%. Coverage not proof of complete trade feed. 26.6% WS 60m outcomes unobserved (prior audit).
| R09 60m rule | observed n | mean net at .20% |
|---|---:|---:|
| Depth Vacuum |214|−.167%|
| Acceleration |3000|−.208%|
| Absorption |631|−.209%|
| Multi Micro |2915|−.213%|
| EMA9 |6055|−.219%|
| EMA10 |5762|−.219%|
| EMA14 |4953|−.220%|
| RVOL Control |4814|−.221%|
| Flow Continuation |3438|−.222%|
| Book Imbalance |3073|−.233%|
| Big Agg Print |103|−.251%|
| Liquidation Burst |1|−.600%|
Recomputed above from SQLite state TARGET=target−.20, STOP=−stop−.20, TIMEOUT=endpoint−.20; excludes unobserved. Prior rounded EMA14 −.221% corrected to −.220% at 3 decimals. Legacy ideal threshold proxy, not execution.
Prior R08 audit 60m/5m confirm net: exhaustion +.2541% (120); sweep −.0599%; breadth −.1309%; EMA14 cross1m Sync5 −.1339%; EMA21 pullback −.1399%; fast reversal −.1424%; absorption −.1426%; ScalpV2 −.1603%; core −.2223%; baseline −.3587%; positioning flow −.4308%. Exhaustion 15m n123 +.2711%, 30m n120 +.3175%; fragile concentration as documented. No promotion. R10 no live outcome data yet.

<!-- migration-note:2026-11-26-early-45-pair-chat-detail -->
Detailed per-pair outcomes, first-batch failed SHORT examples, batch3 filter ablations, hourly group medians and NIGHT two-signal retest are preserved in [original discovery appendix §§B–E](research/EARLY_DISCOVERY_2026-11-22_24.md). Same 45-pair research already summarized above, **not another 45 or a new backtest**. Batch2 SKDD initially included (equity) then excluded; only corrected totals belong in crypto results. Batch3 true median differs from earlier upper-middle baseline. No independent validation implied.

<!-- migration-note:2026-11-26-claude-v1-original-artifacts -->
## Claude original CSV re-audit
[Full audit](research/CLAUDE_V1_ARTIFACT_AUDIT.md#c-result-details-beyond-existing-aggregate) verifies 52,455 rows, 27,926 base combined OOS rows, 32,804 distinct symbol/time/side keys (not independent trades), fee difference .1% exactly, eight negative gross returns (gross includes modeled slip), precise lift/precision/recall/control and test-only metrics. [Synchronization audit](research/CLAUDE_V1_ARTIFACT_AUDIT.md#d-recomputed-cross-pair-synchronization-and-direction-discovery) reproduces earlier cluster counts and adds −60m medians and directional AUC before/after filter (1,021→605); most differences disappear. No corrected backtest or new holdout. Earlier statements of unavailable source/CSV apply only to previous migrations.

<!-- migration-note:2026-11-26-v05-scalp-swing-desktop-chat -->
## V0.5 feature-branch CI versus financial outcomes (not a new backtest)

The dual-profile Scalp/Swing implementation, 60/40 RSI warning badges, crypto icon fallback and fixed Swing expiry were covered by feature-branch GitHub Actions offline regression run [45012562202](https://github.com/supermankesasar/Scalp-Radar/actions/runs/45012562202) at `7e404b84` (**success**: Python compile, JS syntax, unit tests). **No Windows/live market run, user-recorded trade outcome, full historical replay or profitable OOS test** of the new profiles was supplied in the chat. The user said they were trying the app but provided no result logs. The existing negative 2,950-event v0.5 result is **not** a performance estimate for rewritten Scalping/Swing formulas; it remains a warning against assuming edge. [Specific limitations](research/V05_SCALPING_SWING_FEATURE_CHAT_2026-11-22_25.md#d2-test-evidence-and-limitations).

<!-- migration-note:2026-11-26-r01-r06-modular-overnight-chat -->
## Original short-window replay recovered (23–24 Nov)
[Exact original R01–R05 tables](research/R01_R06_MODULAR_OVERNIGHT_CHAT_2026-11-24.md#c-original-attached-r01r05-two-window-replay--verified-local-report-transcription) from reopened attached report, not newly recomputed: two windows, 672 points, isolated EMA9 68/158 and EMA21 63/140 correct direction at30m; full-rule 21/21 n89 net −.1418%,9/9 n167 −.1200%, 30m/close5m. At15m no target hit in any full-rule variant; at60m 16/89 vs36/167 targets but net −.0572%/−.0343%. All horizon/confirm and ablation counts retained, including removal of Anti-FOMO −.2097%, trend4h −.1814%; unchanged RVOL/VWAP/EMA5 aggregate does not prove irrelevance. Earlier 12:30 pilot separate; expanded 8-window report and R06 tables already documented above, not new independent datasets. No new market replay in migration.

<!-- audit:2026-11-26-export-141430 -->
## R10/R11 first operational export audit — 26 Nov 2026
Source: user-uploaded scalp-radar-20261126-141430.zip (260,136,159 bytes), SQLite 1,055,395,840 bytes, read-only PRAGMA quick_check=ok. Timestamp range from database, WIB, not filename: R10 cycles 09:45:59–14:23:59; R11 cycles 13:58:59–14:22:59, READY decisions 14:02:03–14:23:12. Heartbeat session ~24.5m; latest archive 516/516 complete, 0 errors; prior session gap 338.2s. Export contains cumulative older R09 data; do not add to earlier exports. Latest PR #3 confirmed merged at 12417cb06caac35f60def8ec964c1c2ebbb321c8. 
R10: 53,951 grouped setups (1m 24,959; 5m 28,992), 425,505 policy/horizon outcome rows (overlapping, not independent trades). Holdout starts Dec 3 09:46:41 WIB; none yet. FIXED, mean gross minus .20 percentage points, excluding UNOBSERVED:
| Source | Horizon | Settled rows incl missing | Missing | TARGET | STOP | Mean net |
|---|---:|---:|---:|---:|---:|---:|
| 1m |15|23376|69|933|3176|-.2080%|
| 1m |30|22479|61|2020|5932|-.2214%|
| 1m |60|19822|82|3487|7817|-.2217%|
| 5m |15|27165|322|1152|3661|-.2061%|
| 5m |30|26035|273|2677|6773|-.2097%|
| 5m |60|22958|286|4617|9054|-.2062%|
R10 cycles: 275 (273 nonzero universe), mean observed 52.90%, fresh 41.35%, ATR-ready 42.69%, decision lag 5.60s; 274 UNKNOWN, 1 MIXED. R08_MULTI_CORE tag on 5m FIXED15, observed n1723, net -.1956%; overlapping tags, not a matched R11 comparison.
R11-preview-v1: 2911 event transitions, 2189 PREPARE, 635 ENDED, 50 READY (32 UP/18 DOWN, 50 distinct within direction), 33 MONITOR, 4 LATE. PREPARE reasons 1799 AWAIT_DIRECTION_OR_TRIGGER, 376 QUOTE_OR_SPREAD_UNKNOWN, 13 WIDE_SPREAD, 1 TRIGGER_REJECTED; transitions not unique setups or per-cycle denominator. READY prepare-to-ready lead mean 96.0s, median 59.385s, max780s, 22 zero /28 positive, positive median120.488s; decision lag mean4.77s. Lead measures internal stage separation only, not lead before price event. R11 19 completed 15m outcomes, 31 pending: 1 TARGET, 18 TIMEOUT, gross +.1035%, net -.0965% at .20% costs, five gross>.20%; mean full-horizon MFE .224%, MAE -.176%. Continuation 27 READY/8 outcomes/net -.0362%; breakout 19/10/-.1179%; reversal 4/1/-.3656%. Tiny unmatched exploratory sample, not a ranking or improvement claim. R11 matched 24 nonzero eligible cycles: eligible 51.22%, R10 fresh 40.91%, R10 observed 52.93%; definitions differ. R11 only 6 of 24 nonzero-universe cycles >=60% eligible. R11 quote/spread unknown and incomplete coverage are priority diagnostics, not justification to remove freshness/spread gates. No true missed-event recall measured yet; no actual fill evidence. 
Recommendations: instrument per-symbol drop reasons (missing close, seed/continuity, delayed processing, quote, depth); compare same cutoffs and future-open outcomes; separate first PREPARE/READY from future movement onset; preserve R10/11 evidence. No threshold promotion or code change from this audit. Manual decision support only.

<!-- audit:2026-11-28-lite-090937 -->
## R11.1 operational Lite audit — 28 Nov 2026
Source: scalp-radar-LITE-20261128-090937-178905.zip, 1,270,083 bytes, ZIP CRC OK; reported source SQLite 5,951,565,824 bytes (not independently quick_checked), 4,709,010 market observations, cumulative not additive to earlier exports. Snapshot 09:09:37 WIB. Heartbeat session ~40.1h, last scan 516/516 in 176.508s. Archive last 48 run records: 43 COMPLETE, 4 PARTIAL, 1 RUNNING; complete median14.5625m, min14.1323m, max18.7383m, compared with prior ~30m extrapolation (not measured old completed sweep). Latest run109 150/516 zero errors. Last 100 errors: 79 urlopen timeout, 11 read timeout, 9 SSL handshake timeout, 1 remote reset; not full error history. Four aggregate sections timed out: r10_rules_24h, r10_outcomes_all, r10_rules_all, research_rules_all. No optional detail errors. No raw full DB, independent fill or holdout validation.
24h synchronized cycles n1440 each: R11 eligibility 62.0156%, R11.1 62.0528%. Latest 360 cycles: 81.2624% /81.2979%; R11.1 57/360 all516, 221/360 >=90%. R11.1 24h NO_WS_CLOSE 209914/743040 symbol-cycles (28.25%), SEED_OR_GAP 71908 (9.68%), BOOK_STALE 2197. Latest 360 NO_WS_CLOSE 26905, SEED_OR_GAP 7739; BTCUSDT missing WS close 177/360, PORTAL229, EVAA218, ONE209, BLUR208. These are observed lack of live receipt, not proven network cause. Archive 24h continuity: 742843/743040 1m slots (99.9735%), 197 missing, 352/516 gapless, 497/516 missing count equals trailing lag; longer 5m/15m/1h/4h 100% for all 516. Archive recovered candles cannot substitute for real-time freshness. Rolling regime UNKNOWN 1221/1440 (84.79%); native fallback UNKNOWN55/1440 (3.82%), separate aged context. Recent 359 audited movement cycles mean path coverage91.70%.
24h READY/outcome comparison (FIXED 15m, simulated future-open proxy, no independent trades): R11 7823 READY,7655 settled,0 UNOBSERVED,521 TARGET,1407 STOP,5727 TIMEOUT,168 pending; gross -.022429%, net -.222429% at .20pp, mean internal prepare lead208.09s, decision lag3.063s. R11.1 13098 READY,12888 settled,0 UNOBSERVED,965 TARGET,2348 STOP,9575 TIMEOUT,210 pending; gross -.010997%, net -.210997%, internal lead170.19s, decision lag3.684s. READY count +67.43%, net difference +.011432pp, both negative gross and all cost sensitivities. Cumulative R11 12542 READY/12374 settled/net -.212011%; R11.1 22183/21973/net -.204309%. R11.1 24h all 8 setup/direction/variant groups net negative even at .10pp. Pullback UP n304 gross+.033883%, DOWN n250 gross-.072073%; reversal UP n443 gross+.027547%; no promotion. R10 FIXED recent 15/30/60 net: 1m -.201663/-.206089/-.213162%, 5m -.203317/-.207960/-.215791%. Dashboard cumulative 2115 events:77 TARGET,147 STOP,1691 rank replacement,192 timeout unobserved,3 timeout,5 pending. No real win rate.
Missed movement 24h 4808 threshold crossings (rolling 15m close return +/-1%, directional cooldown, not onset/independent trades). R11 BEFORE_WINDOW251, DURING374, NO_READY_WITH_DATA198, COVERAGE_GAP3985; R11.1 BEFORE404,DURING498,NO_READY_WITH_DATA218,COVERAGE_GAP3688. Any READY 625 vs902, +277, but extra alerts and different coverage. Both classifiable without coverage-gap label: 680 events, R11 482 with READY, R11.1 466; 168 missed by both. Coverage classification itself favors matched READY even when other windows incomplete; not a fully observed causal comparison. Average lead to threshold among detected 817.4s/872.8s, not onset or profit. More alerts did not establish higher quality. 
Next: prioritize WS transport diagnostics per shard (arrival/event timestamps, reconnect/queue lag, missing receipt vs continuity; BTC missing frequently), preserve strict freshness and distinguish historical completeness. Evaluate selective challenger against matched cutoffs, setup family, coin/day and alert budget; measure precision/recall for prospective movement windows, false alarms and cost-adjusted directional returns; avoid tuning on these development outcomes. No threshold promotion, no new signal code in audit. Manual decision support only.

<!-- audit:2026-11-28-lite-pattern-discovery -->
## Pattern discovery from 28 Nov Lite export — not independent validation
Reopened exact scalp-radar-LITE-20261128-090937-178905.zip. Two-hour raw sample was selected by exporter using recent moves/READY (20 symbols including BTC, not representative). Offline reconstruction: contiguous 31 closed 1m bars, 15 subsequent closed bars starting at the first full future minute after an assumed positive decision delay (entry open at cutoff+60001 ms), 1463 evaluable symbol/minutes, 20 coins, cutoffs 07:39:59–08:52:59 WIB. Features use historical source timestamps, not verified live receipt; no spread/slippage or executable fill. RVOL=current quote volume/median prior20, flow5=2*sum(taker buy quote)/sum(quote)-1, returns from close. Per-pattern per-symbol/side 15m cooldown; overlapping across sides/patterns. Split by median timestamp with 16m embargo (discovery sensitivity only; both slices inspected). Gross signed endpoint returns, not R11 FIXED exit outcome.
| Pattern | n | gross 5m | gross 15m | early n/gross15 | later n/gross15 |
|---|---:|---:|---:|---:|---:|
| Momentum (RVOL>=1.5, abs ret5>=.30%, signed flow5>=.10) |72|-.0794%|-.2326%|21/-.2769%|34/-.2268%|
| Inverse of same momentum (post-hoc) |72|+.0794%|+.2326%|21/+.2769%|34/+.2268%|
| Exhaustion (abs ret15>=.60%, opposite ret1>=.03%, RVOL>=1.5) |34|+.0763%|-.2974%|12/-.5977%|15/-.1373%|
| Flow-price divergence (abs ret5>=.15%, opposing flow5>=.15 magnitude, RVOL>=1.1; direction opposite ret5) |20|+.0981%|-.0840%|7/+.2698%|12/-.4243%|
| Compression/pressure (current15 range/prior15 range<=.70, RVOL>=1.1, abs flow5>=.15; direction flow) |37|-.0316%|-.1158%|11/-.0647%|23/-.0871%|
| BTC relative strength (abs ret15-BTCret15>=.50%, relative-direction ret1>=.03%) |78|+.0756%|+.0609%|28/-.0009%|35/+.2033%|
Inverse momentum UP after sell impulse n35 gross15 +.401729%, net at .20 +.201729%; DOWN after buy impulse n37 gross+.072522%, net -.127478%. UP early11 +.331092%, later19 +.224169%; DOWN early10 +.217220%, later15 +.230064%. Pooled inverse excluding top2 IDOL/CFG n63 gross+.156642% (net negative); UP excluding CFG/IDOL n30 net-.056586%. Relative strength excluding ACE/CYS n68 gross-.030181%. No rule promotion, no statistically independent holdout, no real fills. This extends earlier documented FLOCK/PIEVERSE exhaustion research with specific opposite-direction control, not a new claim that all volume spikes reverse.
READY/outcome CSV inner join by symbol/cutoff: R11.1 n1290, 465 coins, 07:18:59–08:52:59 WIB; R11 n832. R11.1 READY feature-event sample starts 08:58:59, outcome latest 08:52:59; ZERO matched feature payloads for either engine because independently capped exports. Thus no actual feature-level outcome attribution possible. R11.1 ATR bins 0–.075 n280 gross-.038462%, .075–.12 n531 -.015188%, .12–.15 n205 -.039185%, >.15 n274 -.083261%. High ATR bin worse in both exploratory time slices (early n93 -.065361%, later n142 -.101666%). MFE>=.20 n590/1290 (45.74%), >=.35 n293 (22.71%), >=.65 n113 (8.76%); full-horizon MFE cannot establish TP-before-SL ordering. Exact 15m future candle path available for only 39 joined READY, selected sample; 1/3/5/10/15m endpoint means -.0796/-.0873/-.1554/-.0453/-.1681%; no universal earlier exit inferred.
Coin-level temporal check: derive earlier disjoint period from cumulative minus last24h weighted sums; select earlier mean gross>.20%, n>=5, later n>=5. R11.1 41 coin-direction groups, later535 observations gross+.04384% (net negative); n>=10 earlier: 11 groups/later158 gross+.05857%. RIF DOWN alone met earlier n>=5, later n>=10 and both gross>.20% (11 +.208848%,17 +.430647%), retrospective case only, not a watchlist whitelist. R11 equivalent 44 groups/later396 gross+.02133%. No general coin whitelist supported.
Next: versioned prospective impulse-exhaustion challenger and same-direction control, separate UP/DOWN, distinguish failure of continuation from true exhaustion via structure/absorption/recovery, compare time-matched costs and coin/day concentration; relative-strength context rather than mandatory direction. Export joined READY payload and corresponding outcome keyed by symbol/cutoff, balanced chronological settled cohorts including rejected opportunities and forward paths for exit testing; avoid only newest state events. Do not tune thresholds on this sample or replace R08/R11.1. No runtime code changes in this audit.


## 29 Nov 2026 — R12 candle-only top/bottom 10 replay (EXPLORATORY)

Off-PC user-requested study, 28 Nov 22:00 to 29 Nov 13:00 WIB. Binance USD-M 24h ticker at ~13:02 WIB, 769 returned USDT symbols (underscore excluded, no independent exchangeInfo status/type audit), retrospective top/bottom 10. 20,400 contiguous 1m candles including 120 warmup minutes per coin from 20:00 WIB, 900 study minutes. 178 five-minute cutoffs/coin from 22:00 through 12:45; 3,560 overlapping future15 windows. Closed bars only; next minute open to 15th future close, zero assumed latency. UP>=1%, DOWN<=-1%, OTHER otherwise. No actual quotes/fills, OI/depth/liquidation/spot or live source receipt timestamps. Hindsight selection, no full-universe precision/recall or holdout.

| Symbol | 24h % | Since 22:00 % | UP/DOWN windows | Ignition / correct >=1% | TP warning |
|---|---:|---:|---:|---:|---:|
| O | 24.029 | -25.205 | 46/71 | 5/1 | 18 |
| THE | 19.386 | 10.127 | 46/34 | 10/2 | 6 |
| TAG | 18.337 | 2.447 | 25/19 | 12/2 | 5 |
| PARTI | 17.596 | 18.981 | 36/31 | 4/0 | 7 |
| IDOL | 16.872 | 15.310 | 25/16 | 8/1 | 5 |
| LAB | 16.549 | -9.410 | 43/47 | 6/2 | 8 |
| ELSA | 15.621 | 9.283 | 42/27 | 9/0 | 4 |
| LISTA | 13.570 | 3.703 | 30/28 | 4/0 | 5 |
| ARIA | 12.358 | 11.985 | 17/4 | 9/1 | 3 |
| NIGHT | 11.383 | 4.390 | 17/10 | 17/2 | 0 |
| BULLA | -21.967 | -17.928 | 23/40 | 5/1 | 10 |
| BLUR | -17.866 | -5.785 | 25/28 | 10/1 | 5 |
| MET | -12.598 | -8.011 | 4/5 | 11/0 | 0 |
| SLX | -12.461 | -7.843 | 7/6 | 7/0 | 2 |
| SONIC | -10.330 | .179 | 2/4 | 9/0 | 0 |
| ME | -10.030 | -8.891 | 2/6 | 10/1 | 0 |
| MOVE | -9.755 | -6.888 | 4/7 | 15/0 | 0 |
| MMT | -9.591 | -8.186 | 36/50 | 13/6 | 13 |
| AGT | -9.571 | -1.427 | 6/6 | 9/0 | 1 |
| SAPIEN | -9.253 | -6.733 | 2/5 | 9/0 | 1 |

Provisional replay definitions, not finalized R12: TFI5=sum(2*taker buy quote - quote volume)/sum quote over 5 bars; normalized CVD15 same ratio over 15, not independent divergence. RVOL1=current quote/median prior20. KER20=abs(close-close20)/sum abs one-minute close changes. CHOP14=100*log10(sum TR14/(highest high-lowest low))/log10(14). VWAP stretch=100*(close/(sum quote/sum base over rolling60)-1). Compression=mean TR% last15 / mean TR% preceding nonoverlapping60 <=.70; TR% relative prior close, not native VCS. Pressure RVOL>=1.5 and abs(TFI5)>=.10, direction sign TFI. Ignition close breaks prior15 highs/lows, RVOL>=1.5, aligned TFI>=.10. Compressed ignition adds compression immediately before trigger. Momentum abs(ret5)>=.30% same sign, inverse opposite. No actual spread/chase/recovery gates or cooldown; no exact R08/R112 replay.

| Future15 label | n | Compression | RVOL | TFI5 | normalized CVD15 | KER20 | CHOP14 | VWAP stretch % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| UP | 438 | 1.025 | .919 | -.009 | -.007 | .215 | 49.431 | -.130 |
| DOWN | 444 | .906 | .969 | .014 | .020 | .204 | 50.430 | .148 |
| OTHER | 2678 | .932 | .876 | -.013 | -.017 | .178 | 49.449 | -.119 |

Compression 531 windows, 118 abs future endpoint>=1% (22.2%), mean abs return .807%; no compression 3029, 764 (25.2%), .849%. No lift. Small opposite flow differences not proof of absorption.

| Entry | n | Coins | Correct direction >=1% | Gross mean % | Net mean % .20pp cost |
|---|---:|---:|---:|---:|---:|
| Pressure | 689 | 20 | 56 | -.131 | -.331 |
| Ignition | 182 | 20 | 20 | -.150 | -.350 |
| Compressed ignition | 32 | 16 | 4 | -.079 | -.279 |
| Momentum | 1627 | 20 | 260 | -.093 | -.293 |
| Inverse | 1627 | 20 | 309 | .093 | -.107 |

TP proxy: abs(ret15)>=1% defines past direction; warn if TFI5 opposite and KER20 lower than 15m earlier. Warn 93 windows/15 coins; adverse endpoint 44 (47.3%), adverse>=1% 16, mean signed hold +.380%, MFE +1.795%, MAE -1.321%. No warn among eligible 798/20 coins, adverse 436 (54.6%), adverse>=1% 200, mean signed hold -.147%, MFE +1.508%, MAE -1.642%. Not matched actual entry episodes; premature exit risk, no causal TP utility. All entries net negative; no promotion. Need full-universe point-in-time controls, clustered/chronological holdout, concentration exclusions, predefined onset and lead, matched exit policies and costs. Native VCS, sweep/reclaim, actual depth/flow absorption, R12.2 chase, R12.4 derivatives, GK, beta residual, true CVD divergence and AVWAP not tested. No production code changes. Research branch only to avoid triggering START-AUTO restart on main while user cannot access PC.


## 29 Nov 2026 — five-coin R12 derivative and cross-venue deep dive (same cohort, not independent validation)

Follow-up to preceding selected 20-coin replay; O/LAB/PARTI/IDOL/BULLA, same 22:00–13:00 WIB window. Binance USD-M 200 5m bars per coin (20 warmup, 180 study), 201 5m OI timestamp records per coin, sumOpenInterest quantity not USD valuation. Bybit linear 180 matching 5m study bars for four coins; BULLA returned invalid symbol, no synthetic fill. Pearson correlation of matched candle open-close returns. 885 evaluable five-minute cutoffs, 177/coin from 22:05 to 12:45, future 15m next-open to third future close; zero assumed decision latency. OI uses timestamp <= cutoff (exact grid), actual publication/receipt delay unverified. Same selected hindsight cohort, overlapping observations, no live full-universe recall, book, spot-flow, liquidation timeline or verified news catalyst.

| Coin | Binance 15h % | Bybit 15h % | 5m correlation | Binance OI quantity 15h % | High/low relative start % |
|---|---:|---:|---:|---:|---:|
| O | -25.205 | -25.087 | .999 | +10.807 | +10.418/-29.431 |
| LAB | -9.410 | -9.320 | .999 | +6.829 | +9.046/-16.558 |
| PARTI | +18.981 | +19.050 | .999 | +35.320 | +30.422/-.233 |
| IDOL | +15.310 | +15.065 | .991 | +1.764 | +19.108/-.225 |
| BULLA | -17.928 | unavailable | unavailable | -1.168 | +2.017/-20.117 |

Retrospectively selected extreme future15 windows, not detected onset/lead. Time WIB (Nov28 unless Nov29 noted). Features computed at cutoff: past15 return, RVOL5 current 5m quote / median prior20 5m quotes, TFI15 quote-weighted (2*buyQuote-quote)/quote over 3 bars, OI15 quantity change, next15 return.

| Coin/cutoff | Past15 % | RVOL | TFI15 | OI15 % | Next15 % |
|---|---:|---:|---:|---:|---:|
| O 23:30 | -6.645 | 1.187 | -.042 | .620 | +8.061 |
| O 23:10 | +3.080 | 1.003 | .015 | 2.808 | -8.425 |
| LAB 22:05 | +1.555 | .830 | .031 | 1.549 | +4.417 |
| LAB Nov29 12:35 | -1.194 | .534 | -.012 | -.064 | -11.721 |
| PARTI 22:35 | +2.171 | 5.714 | .340 | .405 | +17.332 |
| PARTI 22:50 | +17.365 | 71.436 | .033 | 13.473 | -13.348 |
| IDOL 22:05 | .441 | 1.403 | -.017 | -.969 | +4.858 |
| IDOL Nov29 02:25 | .638 | 1.347 | -.053 | .075 | -2.127 |
| BULLA Nov29 07:00 | .210 | 2.264 | .014 | .159 | +4.650 |
| BULLA 22:20 | +1.909 | 1.834 | .051 | -.324 | -8.548 |

O 23:30 swept prior 3 lows and closed back above; PARTI 22:35/22:50 and BULLA 22:20 broke prior3 highs. No inferred whale identity, stop hunt or causal short covering. PARTI flow deceleration despite volume/OI spike is TP hypothesis; LAB negative example for volume prerequisites.

| Candidate | n | coins | Gross % | Net % .20pp |
|---|---:|---:|---:|---:|
| Momentum abs(past15)>=1%, follow | 377 | 5 | -.166 | -.366 |
| Momentum + OI15>=1%, follow | 62 | 3 | -.262 | -.462 |
| Momentum + OI15<=-1%, inverse | 27 | 3 | .719 | .519 |
| Sweep reclaim prior3 levels + aligned TFI15>=.10 | 15 | 3 | .010 | -.190 |
| Sweep + RVOL>=1.5 + effort>=2 | 42 | 5 | -.120 | -.320 |
| Break prior3 highs/lows + RVOL>=1.5 + aligned TFI15>=.10 | 41 | 5 | .185 | -.015 |

Sweep lower side tested first if both sides swept; effort=RVOL/(abs(5m body %)+.05), not ATR-normalized encyclopedia formula. Provisional variants, not production R12. OI unwind inverse net at .10/.20/.35 cost = .619/.519/.369%; O n12 net -.910%, LAB n4 +.606%, PARTI n11 +2.046%, IDOL/BULLA zero. Exclude PARTI n16 net -.531%; greedy 15m nonoverlap within coin n15 net +1.144%, still concentrated. No promotion.
On identical Bybit-covered 708 cutoffs (four coins), momentum n312 net -.354%, adding Bybit same-direction prior15 return unchanged n312 and outcome; breakout n29 net +.157%, adding Bybit same-direction prior15 unchanged n29 and outcome. Cross-price sign confirmation adds no incremental discrimination on this cohort, not a venue lead/lag test.
Exploratory post-hoc TP proxy: abs(past15)>=1%, RVOL>=3, prior nonoverlapping 15m TFI aligned>=.10 and latest aligned TFI<=.05. n3 from one coin, all three future adverse, mean signed hold -7.485%; no warning n374, 210 adverse, mean -.107%. Extremely concentrated, outcome-inspired threshold, overlapping windows; no validated TP effect. Use matched frozen episodes and independent controls next.
External web search snippets (snapshots not historical replay): CoinGlass https://www.coinglass.com/currencies/BULLA at 04:12 UTC reports BULLA 24h price -23.02%, aggregate USD OI -29.50% to $28.90M, volume $79.95M, liquidations $152.68K; different units, venues and window from Binance quantity. Blockmetric https://blockmetric.io/markets?cat=crypto&cols=all&sort=change24h at 05:56 UTC shows IDOL +17.78% and USD OI +26.5% 24h, PARTI +17.28%; https://blockmetric.io/markets?all=1&cat=crypto&minMove=5&sort=change24h at 05:01 UTC BULLA -24.07%, OI change -25.2%. CryptoLovers https://cryptolovers.me/best-gainers-today aggregates Binance/Bybit/OKX/Bitget/MEXC and confirms LAB/O/PARTI/IDOL among gainers, not independent raw feeds. Coinlytica https://coinlytica.com/daily Nov28 report corroborates O/IDOL/PARTI movers. CMC AI https://coinmarketcap.com/cmc-ai/lab/price-analysis/ at Nov28 15:05 UTC reports no verified fresh LAB catalyst; article https://www.24crypto.news/lab-token-jumps-30-toward-0-042-as-buying-volume-spikes-111123 discusses trading competitions but no causal proof. Some external page opens failed cache miss; use search snippets only, not claim full inspection. No verified contemporaneous on-chain transfer, funding or per-venue historical liquidation inference.
Next: R12.3 flow deceleration/price progress and matched exit policies, R12.1 actual reclaim/confirmation, P15 depth/OFI and R12.4 incremental spot/OI quantity/lead-lag tests, no same-direction venue gate promotion. Branch-only docs, no main or code change; avoid START-AUTO restart while user off-PC.


## 29 Nov 2026 — R12 target-area replay, revised user objective (EXPLORATORY; same 20-coin cohort)

USER-CHAT 22:19 WIB: replace 1% primary movement benchmark with 3% and preferably >=5%; remove fixed minimum RVOL from research, KER supplementary, discontinue term/concept TP Warning in new research (preserve historical evidence), assess likelihood of reaching target area, not certainty or exit commands. Include all R12 formula families and volume/flow/price response/OI/MACD/RSI etc in research, separate features and joint tests rather than mandatory all-AND. RVOL>=3x with flow deceleration worth continuing. No further other exchange comparisons except MEXC if accessible; user plans migration. Developer provisional name Market Target Probability / Target Reachability, 3/5/8/10% raw price, 15/30/60m horizons, adverse 3% comparison (not user-mandated stop or trading recommendation). No live rule or dashboard change.

Same retrospective ranking cohort as above (O,THE,TAG,PARTI,IDOL,LAB,ELSA,LISTA,ARIA,NIGHT,BULLA,BLUR,MET,SLX,SONIC,ME,MOVE,MMT,AGT,SAPIEN), Nov28 22:00 to Nov29 13:00 WIB. Binance 280 contiguous 5m bars per coin (100 warmup, 180 study) and 281 historical OI timestamps per coin retrieved; 5,600 candle bars + 5,620 OI rows, repeated retrievals not counted twice. 169 common cutoffs/coin from 22:00 through 12:00 inclusive; 3,380 cutoffs, 6,760 hypothetical direction scenarios per horizon, paired LONG/SHORT, not independent signals/trades. Entry next 5m open, no actual quote/decision latency; target touched by favorable high/low (not confirmed fills), adverse comparison 3% by opposite extreme, same-bar ambiguous not counted as target first. All windows overlap, outcome selection retrospective; hit counts count directional scenarios not distinct events. OI feature used for rules is lagged one 5m timestamp, quantity sumOpenInterest, 15m delta; actual receipt delay unknown. No book/tape/actual spread/liq/spot/funding features in this replay; no synthesized unavailable data.

| Horizon | N | Hit 3/5/8/10% | Target before adverse 3%, for 3/5/8/10% |
|---|---:|---|---|
| 15m | 6760 | 380/130/37/13 | 362/122/35/11 |
| 30m | 6760 | 712/271/83/39 | 667/248/74/33 |
| 60m | 6760 | 1235/509/167/86 | 1120/452/145/67 |

60m two-direction baseline 5% hit 7.53%, before adverse 3% 6.69%. Five focus coins alone 304/1690 (17.99%), first 252/1690 (14.91%), other15 205/5070 (4.04%), first 200/5070 (3.94%); major volatility concentration. Per coin 5% hit of 338 scenarios: O114, LAB74, PARTI91, IDOL4, BULLA21, THE27, TAG22, ELSA22, LISTA38, ARIA22, NIGHT0, BLUR6, MET0, SLX6, SONIC0, ME0, MOVE0, MMT54, AGT0, SAPIEN8. O/PARTI/LAB account for 279/509 hits; MMT54. No generalization or accuracy claim.

| RVOL5 (current quote / median prior20 closed 5m quote) | N | Hit5 | First5 |
|---|---:|---:|---:|
| <.5 | 892 | 52 | 47 |
| .5–<.85 | 1980 | 137 | 124 |
| .85–<1 | 740 | 53 | 48 |
| 1–<1.5 | 1412 | 97 | 85 |
| 1.5–<2 | 616 | 41 | 37 |
| 2–<3 | 534 | 48 | 41 |
| >=3 | 586 | 81 | 70 |

RVOL>=3 has 13.82% 5%-touch vs baseline 7.53%; includes both directions and is activity/volatility clue, not directional predictor. Low RVOL not excluded. The earlier focus-five 31.33% at >=3 falls materially after expanding.

Features: quote weighted TFI15=sum(2*taker buy quote-quote)/sum quote of three 5m bars, previous nonoverlapping TFI15, signed CVD increments, price response and RVOL, prior3 high/low break/sweep reclaim (lower side precedence if both), RSI14 Wilder-style smoothing from warmup and change vs 15m earlier, MACD12/26/9 histogram normalized as %close and 15m change, KER20 (100m) path efficiency, CHOP14, simple TR14 mean/price ATR%, GK20 sqrt mean log OHLC variance, rolling100m quote/base VWAP stretch, trade count ratio prior20 median, compression mean latest3 TR / preceding12 TR, effort=RVOL/(abs body/ATR+.05). Some descriptive features profiled on five focus coins only; not a fitted full multivariate model, not exact native R12 production formulas. On focus five, exclusive future60 up5/down5/both5/neither5 n113/151/20/561: median ATR%1.783/2.848/2.975/1.373; GK%1.489/2.178/2.381/1.031; RVOL1.132/.843/1.457/.903; KER .189/.179/.207/.194; RSI48.091/50.661/54.083/47.823; TFI15 -.020/.014/.007/.007; lagged OI15 .074/.110/-.056/-.001; MACD hist% -.082/-.028/-.031/.007; VWAP stretch% -.935/.435/-.818/-.231. Volatility looks more informative for reach than directional indicators; no causal/independent result.

| Provisional 60m directional rule | n | Hit5 | First5 |
|---|---:|---:|---:|
| TFI abs>=.10, follow | 1688 | 63 | 61 |
| TFI abs>=.10 and RVOL>=3, follow | 179 | 17 | 16 |
| Break prior3 + aligned TFI>=.10 | 505 | 27 | 27 |
| Sweep reclaim | 856 | 69 | 63 |
| Sign MACD histogram change | 3380 | 240 | 214 |
| Sign RSI change | 3380 | 243 | 219 |
| KER>=.30 and abs(TFI)>=.10 follow | 496 | 20 | 20 |
| TFI abs>=.10 + aligned RSI/MACD change + lagged OI15>0 | 598 | 36 | 36 |
| abs(past15)>=1% and lagged OI15<=-1%, inverse | 69 | 16 | 11 |
| RVOL>=3 + prior TFI aligned>=.10 + current aligned TFI<=.05, inverse past15 direction | 21 | 5 | 3 |

Last deceleration variant intentionally does not require abs(past15)>=1%; research past-move threshold is distinct from target label. Five focus n5, hit5=3, first=1; other15 n16 hit5=2 first=2. Overall 23.81% touch and 14.29% first, n21 sparse and same discovery cohort; not confirmed formula, not TP warning. OI inverse 23.19% touch and 15.94% first, n69, previous study concentration failure remains relevant; no matched volatility control/exclusion yet. Full TFI+RSI+MACD+OI combination 6.02% first; adding everything as hard AND not supported. Actual calibrated probability/entry expectancy not computed. No direct comparison of these directional selected cohorts with same-time matched control, no costs/funding/fill at barriers; endpoint net summaries are not target-strategy P&L.

MEXC docs: https://www.mexc.io/api-docs/futures/integration-guide (public market REST and WS, api.mexc.com), https://www.mexc.fm/api-docs/futures/market-endpoints/get-candlestick-data, https://www.mexc.io/api-docs/futures/market-endpoints/get-ticker-contract-market-data (holdVol contracts), https://www.mexc.io/api-docs/futures/market-endpoints/get-funding-rate-history, https://www.mexc.io/api-docs/futures/market-endpoints/get-contract-order-book-depth. Direct PARTI_USDT historical kline URL through web failed inaccessible; no MEXC actual candles verified. Need validate pair mapping, contract multiplier, time units, historical aggressor-side availability and timestamped OI, fees/account region, local collector. Do not replace Binance taker volume with guessed MEXC buy/sell. No other exchanges checked in this follow-up.

Next design: estimate P(target touched by H | causal feature set,direction) and P(target before adverse threshold), separate volatility/reachability from direction and update as market state changes; target zones with range and horizon not certainty. Preserve P14/P15 data contract, full R12 registry including funding, depth/thinning, event OFI, true CVD divergence, liquidation, AVWAP, BTC beta/residual, volume rotation, extra indicators; not all evaluated in this replay. Test nested ablations and non-linear interactions on full eligible universe with matched controls, clustered/non-overlap results, leave-top-coins-out and chronological holdout; calibrate with reliability/Brier only after independent evidence, no arbitrary probability score. Keep raw 3%/5%+ targets separate from leverage and actual costs. Branch-only docs to avoid unexpected START-AUTO restart; no source code modifications.


## 29 Nov 2026 — R12 broad feature-model chronological replay and spot/basis ablation (EXPLORATORY)

User requests continuing all formula research here. Same previously selected 20-coin discovery cohort, subset six O/PARTI/LAB (A), IDOL/BULLA/MMT (B). Train 28 Nov 22:00 through 29 Nov 12:00 cutoff WIB, outcomes complete by 13:00; discard 12:05–12:55. Test cutoffs 29 Nov 13:00 through 20:00, future60 outcomes through 21:00. Per group 1,014 paired directional training scenarios (169 cutoffs/coin) and 510 test (85 cutoffs/coin); 102 top-ranked test scenarios for each model (20% retrospective quota, NOT live alert threshold). Binance 516 consecutive 5m futures candles per coin incl 240 warmup, 301 OI rows per coin from 2h before training start, 11 realized funding records per coin; BTC same grid, reused per group. OI feature lag one 5m timestamp; funding latest strictly prior realized record, not estimate. Future60 target by high/low relative next candle open, adverse 3% comparator, same-bar target/adverse ambiguous not first. No executable prices, fee/funding P&L, actual receipt timestamps, independent universe or nonoverlapping events. Later chronological test not independent prospective holdout because coins selected retrospectively, prior experiments inspect training period. Model per group fitted separately, no cross-coin group transfer tested; no pooled performance claim. Group B adds features/fixes after A, not identical model.

Regularized logistic classification separately for 3/5/8/10% touch, standardized using train mean/SD, clip standardized values +/-5, absent -> train mean, intercept, 220 full-batch gradient steps learning rate .15, L2 .025 (except intercept). Target ranking top 20% test ex post by score, no outcome in ranking. Separate target models not monotonic calibrated probabilities; no live recommendation.

Feature families: ATR14 Wilder, GK20, BB width20, CHOP20, KER20, VCS ATR5m*sqrt12 / simple mean TR14 of trailing rolling 60m blocks (not native aligned 1h Wilder), RVOL median prior20, count ratio, subset-three volume share relative prior20 mean (not full universe), mean abs bar TFI (VPIN-like, not real VPIN), abs log return/quote impact proxy (not Kyle), Corwin-Schultz 2-bar spread proxy clipped nonnegative (not measured spread), effort RVOL/(body/ATR+.05), abs OI15; quote weighted TFI15/z vs prior20 values/flow change, normalized CVD increment change, price return/(abs TFI+.05), CLV/wick imbalance, prior3 breakout and sweep (lower precedence), 15m/60m returns, rolling100m VWAP stretch, causal AVWAP latest RVOL>=3 and abs ret15>=1 anchor (else study start), BTC beta residual with intercept over 60 prior 5m returns (A regression overlaps first 2 of residual window, B excludes all residual window), normalized MACD12/26/9 hist and delta15, RSI14 and delta15 (A log-return smoothing, B price-delta smoothing), DI, MFI14, CCI20, normalized OBV20, raw StochRSI14 (not K3), ROC5, realized funding, lagged OI15/60 and price sign interactions, flow-delta*log1p(RVOL), OI unwind, flow deceleration*log1p(RVOL). Directional features multiplied by candidate sign; unsigned features shared. Group A 47 columns but ADX mistakenly entire array rather than scalar, all missing/imputed constant; 46 numerically active, not full corrected result. Group B correct scalar Wilder ADX, adds YZ20 approximation (population variances, .145/.855 weights; not exact textbook coefficient) and trade-count acceleration proxy; 49 finite columns, no missing. True Hawkes, equal-volume VPIN, event OFI, actual weighted order book, side thinning, historical liquidation, actual bid/ask chase/spread, full-universe rotation and exact synthetic liquidation zones unavailable/not identifiable; no fabricated replacements.

| Group/model | 5% test baseline or top n | Hit5 | First5 | AUC | Brier |
|---|---:|---:|---:|---:|---:|
| A baseline | 510 | 76 | 64 | — | — |
| A volatility/activity (includes abs OI) | 102 | 22 | 20 | .6397 | .1300 |
| A +flow/response | 102 | 23 | 21 | .6161 | .1295 |
| A +technical | 102 | 30 | 26 | .6304 | .1306 |
| A all 47 nominal | 102 | 29 | 23 | .6164 | .1303 |
| A all minus OI/funding | 102 | 29 | 25 | .6292 | .1312 |
| B baseline | 510 | 98 | 79 | — | — |
| B volatility/activity | 102 | 37 | 26 | .6680 | .1559 |
| B +flow/response | 102 | 34 | 23 | .6220 | .1579 |
| B +technical | 102 | 34 | 23 | .6836 | .1508 |
| B all 49 | 102 | 21 | 14 | .5091 | .1670 |
| B all minus OI/funding | 102 | 31 | 19 | .6406 | .1530 |

Concentration: A technical top102 O64 scenarios/22 hits, PARTI6/0, LAB32/8; B volatility top102 IDOL32/0, BULLA70/37, MMT0/0. A all top hits O21/LAB8; B all top hits BULLA20/IDOL1. No reliable edge across coins. A train baseline hit5 279/1014, B 79/1014; test rates reverse order (regime shift). B all AUC near chance. Adding all features doesn't establish benefit; separate reach and direction, ablation and independent controls needed. Group A individual median-split (train medians, test counts) examples: VCS high37/160 vs low39/350; RVOL45/260 vs31/250; trade count47/264 vs29/246; abs OI36/156 vs40/354; KER34/222 vs42/288; funding oriented59/255 vs17/255; strong confounding by direction/symbol, no standalone gate. ADX missing in A noted.

| Target | A test baseline hits/510 | A all top hits/102 | A AUC | B test baseline hits/510 | B all top hits/102 | B AUC |
|---|---:|---:|---:|---:|---:|---:|
| 3% | 156 | 59 | .6604 | 164 | 49 | .5976 |
| 5% | 76 | 29 | .6164 | 98 | 21 | .5091 |
| 8% | 32 | 7 | .5146 | 48 | 30 | .8082 |
| 10% | 14 | 4 | .5657 | 38 | 22 | .7840 |

All B 8% and 10% top hits from BULLA only; not proof of robust higher-target prediction.

### Binance spot/perp and mark/index tests
Spot historical 5m request successful for PARTI/MMT, invalid symbol for O/LAB/IDOL/BULLA. Separate matched PARTI/MMT dataset 376 bars each futures, spot, mark, index (100 warmup, 276 study, all aligned); same cutoffs/horizon/purge. Train baseline 145/676 5% touches, test 10/340 (all first) dramatic regime change. Fixed provisional thresholds:
| Directional candidate | Train hits/n | Test hits/n |
|---|---:|---:|
| Futures abs TFI15>=.1 | 25/116 | 2/84 |
| Spot abs TFI15>=.1 | 44/217 | 2/121 |
| Both abs>=.1 same sign | 14/75 | 2/47 |
| Spot minus perp TFI abs>=.2, sign difference | 21/107 | 2/75 |
| Futures/spot basis abs>=.2%, inverse | 43/210 | 2/98 |
| Mark/index premium abs>=.1%, inverse | 59/255 | 2/122 |
| Basis 15m change abs>=.1%, same sign | 45/192 | 2/83 |
| Spot RVOL>=2 and abs spot TFI>=.1 | 10/45 | 2/23 |

All test hits PARTI; none MMT. Spot activity result sparse, no independent evidence of incremental value. Spot/perp difference is normalized flow proxy, not full event CVD divergence. No other exchange tested per user; previous MEXC access limitation unchanged. No measured historical depth/liq or actual trade sequence simulation; all formulas cannot truthfully be considered tested. No production code/threshold changes. Research branch only.

## 1 Dec 2026 — hybrid operational trial (not signal backtest)
[Full first PC trial audit](archive/PYTHON_WASP_STACK.md#1-dec-2026--first-user-pc-hybrid-trial-observed-operational-pass-limited-scope): 240/240 successful REST observations, 60/60 cycles, 299 closed bars each; all five common indicator deltas <=2.474e-10 on these overlapping BTC/ETH windows. Mean combined compute 5.931ms; start-relative candle age 43.481s is the main observed timing issue. No market target/entry/exit performance result; keep earlier negative experiments unchanged.

## 1 Dec 2026 — Hybrid V2 PC trial (operational, not market backtest)
[Full audit](archive/PYTHON_WASP_STACK.md#hybrid-v2--15-minute-user-pc-audit-1-dec-2026): 405/420 planned observations OK, Binance 345/345 discovered, native WS used 133/345; decision mean3.267s p95 4.704s, process CPU mean1.593%, no R08 extract differences, no R12 READY or validated signals. Negative receipt-source timestamp in 129/133 WS observations; do not infer network latency. No performance/profitability claim or threshold change.
