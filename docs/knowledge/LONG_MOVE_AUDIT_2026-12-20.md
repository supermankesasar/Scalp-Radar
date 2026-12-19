# Long directional movement and exit audit — 20 Dec 2026

## Evidence and scope

Office adaptive DETAIL, original snapshot 19 Dec 2026 08:21:18 WIB (1797643278640), verified session commit `6df283066771def882c745b2f601a67969a7b054`. As described in [office replay](OFFICE_2026-12-19.md), the original cutoff was reconstructed from the archive without importing later arrivals. All nine sections complete; 1,088,726 closed minute candles, 195,982 technical snapshots, 1,465 recorded events, 606,107 R12 rows. The new study uses only the four relevant completed sections. No new recording required.

Separate **price movement** (open-to-future high and low, not entry profitability) from candidate detection and exit simulation. Price-only windows start every 15 minutes, extend 5/15/30/60/120/240/360 minutes, and overlap when horizon exceeds 15 minutes. Each direction is counted separately; overlapping observations are not independent or distinct market episodes. Only prior CRYPTO/GOLD metadata qualifies. Missing prior metadata counted separately (2,441 anchors across rolling scope); stale technical data excluded from candidate features but not price-only labels. A complete contiguous candle path must cover the entire horizon. Report rolling and verified steady-session results separately; steady starts 15 minutes after session startup. Pending or incomplete are not zero returns. Larger targets are 3/5/8/10/15/20%. First target before adverse 3% excludes uncertain same-minute ties.

## Price movement results (steady scope)

| Horizon | Windows per direction | Up >=5% | Down >=5% | Median first 5% touch up/down (min) |
|---|---:|---:|---:|---:|
| 15m | 30,444 | 54 | 47 | 10 / 7 |
| 60m | 28,896 | 305 | 201 | 33 / 30 |
| 120m | 26,832 | 697 | 370 | 70 / 57.5 |
| 240m | 22,704 | 1,674 | 555 | 140.5 / 92 |
| 360m | 18,576 | 2,582 | 590 | 207 / 111 |

Examples at 360m, measured from the anchor's first open; peak time is opening time of the minute containing the extreme, not an exact second:

| Symbol | Direction | Anchor WIB | Extreme candle WIB | Excursion |
|---|---|---|---|---:|
| EDENUSDT | UP | Dec 18 17:45 | Dec 18 23:23 | +53.72% |
| MMTUSDT | UP | Dec 18 21:30 | Dec 19 02:00 | +40.74% |
| TAKEUSDT | DOWN | Dec 18 22:45 | Dec 19 02:53 | -37.39% |
| MMTUSDT | DOWN | Dec 19 02:00 | Dec 19 07:19 | -25.43% |
| GALAUSDT | DOWN | Dec 19 01:45 | Dec 19 02:05 | -24.63% |

Extremes may be wicks, not realizable fills. At 6h, 2,389 UP and 448 DOWN reached 5% before adverse 3%; R08 alert matches 468 and 95 respectively (same direction/symbol, from 10m before anchor to strictly before target minute). R12 matches 1,719 and 201; these are diagnostic overlap counts, not unique alerts or returns.

## Prior-only early detection and regime

BTC context uses a contiguous 60-minute path received strictly before the decision, at most 4 minutes old. Volatile if high-low span >=1.8%, otherwise bull if return >=0.6%, bear <=-0.6%, range otherwise, unknown if missing. These thresholds are hypotheses, not optimized parameters. Compare historical R08 tag, FLOW_ACTIVITY, and new REGIME_EARLY rule, which requires aligned trend pullback plus directional flow/relative volume in bull/bear; in range, early flow and volume/ATR expansion; no entry in volatile, unknown if indicators unavailable. Snapshots recorded/closed strictly before decision and at most 8 minutes old. This is research-only, not live screening.

| Rule | 60m selected | Hit 5% before adverse 3% | 360m selected | Hit 5% before adverse 3% |
|---|---:|---:|---:|---:|
| R08_TAG | 1,439 | 21 | 864 | 70 |
| FLOW_ACTIVITY | 1,693 | 22 | 1,029 | 73 |
| REGIME_EARLY | 323 | 5 | 265 | 18 |

The stricter rule reduces candidates but does not establish an improvement: 60m coverage 5/449 vs 21/449, 360m 18/2,837 vs 70/2,837. Its net results under all six fixed exit policies are negative across aggregate horizons. BTC regime is not equivalent to individual altcoin trend: in measured 60m volatile windows 85/4,128 UP vs 26/4,128 DOWN reached 5%; range 157/18,060 UP and 121/18,060 DOWN. Do not generalize the sample's upward bias.

## Exit replay on actual recorded R08 events

Reference next full minute open after actual R08 decision; candidate comparisons instead use hypothetical anchor open. Fixed TP/SL %, time-only comparison, no leverage or real execution. Same-minute ambiguity assumes stop first; adverse gaps at open, favorable gaps capped at target. Round-trip cost 0.20 percentage points and stress 0.35; funding, exact fees, actual sizes and fills are not available. Full common horizon required even if a stop hits early.

| Max hold | Complete events | TP 0.6 / SL 0.4 | TP 1.2 / SL 0.8 | TP 2.4 / SL 1.2 | TP 5 / SL 2.5 | TP 10 / SL 4 | Time-only |
|---|---:|---:|---:|---:|---:|---:|---:|
| 15m | 579 | -0.175% | -0.157% | -0.132% | -0.139% | -0.152% | -0.157% |
| 60m | 558 | -0.161% | -0.167% | -0.174% | -0.233% | -0.222% | -0.245% |
| 120m | 516 | -0.180% | -0.285% | -0.292% | -0.316% | -0.343% | -0.364% |
| 240m | 432 | -0.181% | -0.284% | -0.274% | -0.239% | -0.356% | -0.361% |
| 360m | 361 | -0.183% | -0.239% | -0.176% | -0.048% | -0.175% | -0.400% |

All entries are mean net percentage movement of the unlevered reference. Stress subtracts another 0.15pp. At 6h, 5/2.5 looks least negative in full sample but early chronological split (196 events) gives -0.468%; later split has no fully observed 6h events. No candidate or fixed exit deserves promotion. Split uses chronological 2/3–1/3 with crossing paths excluded, so long horizons lose many observations. Do not optimize thresholds on this same session or directly compare horizon cohorts as if identical.

## Delivery and next iteration

`long_move_audit.py` can work on an existing complete DETAIL archive (`py -3 long_move_audit.py "path-to-DETAIL.zip" --output "long-moves.json"`); output path must not exist. New DETAIL export includes `detail/long_moves.json` with schema/cutoff and manifest status; the compact audit packet includes it if present. Existing short census, LIVE R08, shadow R12, production TP/SL and main are unchanged. Full office result compressed about 123 KB, compatible with 96 MB ZIP cap when space permits; report marked size_limit if omitted. Raw office data remains local. Partial/invalid required source produces explicit non-ok status, not fabricated results.

Next research: combine coin-specific relative strength against BTC, persistence/acceleration of signed flow, and pre-breakout compression/expansion in independent sessions; separately test reversal/volatile conditions, ATR-scaled barriers and staged/trailing exit with chronological forward replay. Prioritize finding leads before the move and minimizing adverse excursion, not merely using wider targets or longer holding. Keep WAIT allowed. No evidence here supports an actual trading recommendation.
