# R7 — one prospective scanner session, not another historical replay

Branch research PR #26; no main merge. Run the normal START-WINDOWS.bat
with `SCANNER_R7_FORWARD=1`, `SCANNER_LIVE_UPDATE=0`,
`SCANNER_PRESERVE_HISTORY=1`, and the existing persistent database.
Stop the previous collector gracefully before launching. No migration or
new database is required. R08 ranking, original R12 candidates and manual-only
operation remain unchanged.

Seven new versioned rule families, CRYPTO only:

- FLOW_REVERSAL: earlier contrary 60m flow, fresh 5m confirmation.
- COIL_FLOW: compressed five-minute range and flow acceleration.
- EARLY_BREAK: confirmed 1h box breakout, relative volume and anti-chase.
- COILED_BREAK: EARLY_BREAK after a causal 15m relative-compression watch.
- SWEEP_RECLAIM: shallow liquidity sweep/reclaim with flow confirmation.
- EXHAUSTION: stretched impulse, rejection wick, effort/flow reversal.
- RUNNER_RECLAIM: causal breakout leg, pullback/reclaim, 72-hour BTC beta and
  aligned flow. Requires adequate hourly cache; no extra REST request.

These are frozen **prospective variants**, not claims that the round-6
offline formulas were profitable. The runner variant uses an in-session
watched breakout, not an ex-post swing pivot. Swing 4h–7d still needs
separate persistent history and funding-aware evaluation.

Every trigger records a `R7_*_PATH` hypothetical entry at next whole
minute open; quote intentionally NULL. `R7_*_BOOK` becomes READY only
with fresh quote, spread <=0.08%, and chase within [-0.25,0.40] ATR.
Both tracks remain research-only. BOOK WAIT does not erase PATH evidence.
Version `r7-forward-v1` separates R7 from every previous cohort.
Original R12 is processed first; R7 uses remaining 15s decision budget
and bounded in-memory cooldowns (15m general, 60m runner) and at most 40
trigger pairs/minute, with cap/deadline/missing diagnostics. No new REST
or WebSocket subscriptions. Cooldown/watch are per-process research
state, not a portfolio simulator; restart resets them.

Observe `[R7 SHADOW]` in the console and `/api/radar/r12`
`latestCycle.r7Forward`. No minimum count is manufactured. Run during
normal use; export once at normal session end with EXPORT-DAILY.bat.
R12 ledger evaluates 5/15/30/60m; extended 120/240/480m and exit
comparisons use archived 1m paths through `research/shadow_replay.py`.
Incomplete future paths remain unavailable, not losses. No repeated
manual exports or separate runs per rule. Source hash now includes R7/R12
runtime files; portable Git commit may still be null.
