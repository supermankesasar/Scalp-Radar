# Live Whale / Shark tape — 23 Dec 2026

Previously: existing Futures aggTrade collector emits per-minute bigBuy/bigSell
and quote imbalance; offline trial tests dynamic/fixed/bounded thresholds.
No independent live Whale/Shark alert was attached to dashboard. No evidence
of whale identity, supply ownership, or validated directional prediction.

Live alert implementation (next controlled local main deployment; not hot
trial allowlist): attaches to existing StreamEngine Futures aggTrade and
24hrTicker streams, no new subscription/REST/database. Only metadata-verified
crypto USDT perpetuals. Native 24h quote turnover ticker must be timely;
no zero imputation. Thresholds match prior BOUNDED exploratory profile:
Shark .05% of turnover bounded 1k–10k USDT altcoins, 10k–100k BTC/ETH/SOL;
Whale .2% bounded 5k–50k altcoins, 50k–500k majors. This is a descriptive
alert heuristic, not optimized/trading-proven. Aggressive BUY/SELL from
maker flag. Reject duplicates/reconnect repeats, stale/future events. 
Cluster: contiguous IDs, same aggressor side, <=2s, <=500ms gap, <=0.10%
price spread, at least 5 prints, per-print minimum min(1000, shark/5).
Each individual print below Shark threshold; exclude large single prints from
clusters. Update same cluster ID as it grows. Split flow is NOT evidence of a
single entity; no iceberg, spoofing, or TWAP proof. Raw alert memory bounded
512, output latest 100 in 2min, 60s icon, no history deletion. Prior DB retains
existing per-minute maxima but discrete new alert events not persisted.

UI: separate panel above results, latest up to 16, 🐋 Whale and 🦈 Shark,
green BUY/red SELL, nominal USDT, actual age and cluster icon label. Clicking
opens current coin inspector. Row + top card icons when current event <=60s.
Existing scoring/entry/exit and R8 unchanged. Local endpoint polled at 2s,
no Binance call from UI. Alert unavailable vs no observed trade distinct.
No Spot tape yet (Spot existing closed kline is not individual execution).
No push/audio notifications, no confidence estimate.

Verification: 15 offline unit/integration regressions (including synthetic
aggregate trades, duplicate across reconnect, cluster/gap/side reset, stale
turnover/noncrypto exclusion, HTTP endpoint) and JS syntax check.
Live Binance feed and installed HOME/OFFICE UI not verified. Main source
changes require a single coordinated local update and future normal start;
trial auto-updater does not deliver these five files.
