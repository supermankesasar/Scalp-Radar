# Whale / Shark visual aggregation — 23 Dec 2026

Scope: observational UI only. The existing bounded descriptive classifier
(`thresholds()`, 24h Futures quote turnover, major/alt floors and caps) and
production R8/scoring/entry/exit are unchanged. This is **not market cap**:
the floors/caps can make thresholds equal across different pairs. No new cap
or liquidity data is guessed. A classifier redesign is a separate experiment.

- Move the live tape below the signal table. Whale above Shark; three fixed
  latest alert slots per tier, two-minute alert expiry. No horizontal ticker.
  Green aggressive BUY/red SELL, pair, compact USDT, age, exact event timestamp
  in tooltip, click opens inspector. Existing 2-second backend poll.
- Each coin's signal cell, Top 3 card and inspector show counts and quote USDT
  for aggressive BUY and SELL separately, and signed net flow per tier. Select
  5/15/30/60 minutes (default 60) in the panel.
- `GET /api/large-trades?minutes=60` exposes summary window, actual bucket
  cutoff, per-symbol readiness, thresholds, and aggregate cells alongside the
  existing short raw tape. Invalid window returns 400.
- Sparse per-symbol minute buckets store count and notional for four exclusive
  cells. Up to 61 minute buckets per symbol, independent of 512 raw alert cap.
  Oldest incomplete minute is excluded (effective window may be up to 59.999s
  shorter). Replacing an evolving cluster subtracts its prior tier/minute
  contribution before adding its latest value; it is one alert, not a wallet.
- Coverage is explicitly partial after startup/reconnect/ID gap or missed
  turnover; no observed data, stale feed, disabled backend and zero observed
  alerts are distinct. No historical backfill or persistence; restarting
  clears RAM counters. Continuous complete coverage is not asserted without
  a currently fresh eligible trade and turnover.
- Uses existing aggTrade/ticker and the same stream lock. No additional Binance
  requests/subscriptions, database changes, formula changes or research changes.
- Validation: 19 Python alert/stream tests, 10 existing R8 Frozen regressions,
  JavaScript syntax, Node DOM-contract test, and HTML section checks passed
  offline. Browser rendering not verified: Chromium executable missing in
  environment. No live tape or HOME/OFFICE deployment tested.
