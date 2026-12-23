# Spot/Futures market data audit and isolated collector correction — 23 Dec 2026

**Authority:** exploratory engineering; no live orders, no formula promotion, no production restart.
Source: OFFICE research branch at 6938437e548489edf3e1cd22e311ab3d95f518a6.
Latest available uploaded batch 20261223-161939 (trial 9b88459), not a direct runtime session.
Main default branch 42926e37434171496cb81390e2c1fa70a2a1d242. Installed source hashes require local confirmation.

## Evidence
- OFFICE FULL prior audit: 26/756,600 numeric Spot feature rows (0.00344%),
  16/370,096 event rows (0.00432%). Latest 16:19 companion: 0/28,550
  feature rows (16,874 zlib-decoded with all keys, 11,676 null payload);
  0/19,155 event rows (17,819 have keys). Both byte-capped, not all DB.
- Existing Futures stream_engine is shared between scanner, research and radar;
  archive/REST is a supplemental collector; adaptive 100ms depth is optional
  (not equivalent to 500ms top-5, not enabled by this work). Trial uses one DETAIL
  + local readonly SQLite; no exchange calls. Spot is a separate in-process lane,
  currently only final 1m kline, no persistent raw Spot history. R12 samples are
  keyed by exchange/symbol/cutoff/version and contain both market features.
  Existing derivatives/event store stays intact.
- Code defects demonstrated: Spot rejected early finals rather than staging;
  R12 computed once on first timely Futures candle and did not wait for Spot;
  Spot divergence required 21 contiguous known-at-decision bins and nonzero
  delta variance, and all unavailable cases were collapsed to null. Spot
  discovery bypassed the REST guard; only compared Spot metadata to Futures
  symbol strings; no per-symbol final/late/gap telemetry. Its recv loop could
  time out forever with an apparently running worker. Heartbeat only stamped
  start, so a frozen heartbeat does not prove death. Cannot distinguish which
  failure dominated the actual OFFICE period without live endpoint telemetry.
- Futures current routes already correct; 1m groups 60, 5m 120, higher 180
  streams, aggTrade 50, depth 60. The earlier 33 shard reconnects and
  399/776 fresh are user supplied prior audit, not a new runtime measurement.
  Existing shard reconnect policy responds to missing closes; actual cause of
  each network failure cannot be inferred from snapshot. See trial captures.

## Trial change (existing auto updater allowlist)
- office_batch captures only localhost:8765 radar/r12, websocket, runtime,
  rest-budget; endpoints bounded and time-stamped separately from archive.
  Adds market-data-health JSON, per-symbol bounded Spot feature coverage and
  24h stored receipt/age/gap counts. No Binance HTTP/WS from trial. Storage lag
  includes REST seed/recovery, not network latency. Result may be capped or
  unavailable; no data is not numeric zero.
- Add raw Spot closed-bar JSONL projection (20 MiB cap, conditional upon rows
  in original DB) into ordinary compressed research batch; no redundant live
  store. Neither export subset is a full backup. For VPS migration use a
  SQLite online backup snapshot on D:, verify integrity and checksum, then ZIP
  split by upload limit. Do not copy only a live .sqlite without WAL/snapshot,
  or delete history after transfer before verification.
- RVOL: 1m quote turnover / previous 20 contiguous completed 1m candles' median
  within the same market. Initial >=2.4 followed by two >=1.8. Direction =
  price change over three candles. 23 bars all received within 15 s, actual
  later receipt gates paired decisions; entry at next full minute. Futures
  universe baseline and common-availability Futures, Spot-only signal,
  aligned/opposed/no-Spot-pulse and signed three-minute quote delta aligned/
  opposed. All exits evaluated on same Futures paths, original and inverse,
  LONG and SHORT, 5/15/30/60/120. Spot-only describes signal source, not execution
  venue. Delta is aggressive quote imbalance, not capital/holder identity.
- Same-time matched peer on universe baseline HOLD, prior 20 bars median
  liquidity and range within factor two, equal prior price drift sign,
  non-triggering peer nearest log distance, no future outcome selection.
  Peer can be reused; no inferential independence/CI or matched paired controls
  claimed. Broad same-time HOLD control in existing scorecard remains distinct.
  Funding/OI interactions, true paired matched control, rare repeated pump/dump
  classification and independent confirmation remain unverified. No symbol
  cherry-pick. Do not infer 70–75% win probability.

## Actual archive replay (20261223-091900-079432 DETAIL)
513 crypto metadata symbols; 33,043 eligible contiguous timely Futures windows;
1,430 triggers in 383 symbols; 1,245 triggers could be matched before outcome
availability. Matched HOLD per symbol non-overlap, percent price return,
fee .20 percentage points round trip, signed direction:
| horizon | long N | long gross | long net .20 | long excess | short N | short gross | short net .20 | short excess |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|5|551|.014|-.186|-.014|310|-.031|-.231|.030|
|15|484|.140|-.060|-.026|293|-.078|-.278|.134|
|30|467|.594|.394|-.005|285|-.463|-.663|.150|
|60|439|1.052|.852|.018|271|-.919|-1.119|.156|
|120|385|1.768|1.568|.145|249|-1.604|-1.804|.179|
LONG 60m gross win 79.73% but peer gross +1.034%; evidence largely market
drift, not an independently supported edge. LONG 120m only five observed
4h blocks, SHORT three. Controls are not independent. Spot test B–D has
no eligible raw paired rows in supplied OFFICE files. No status promotion.

## Isolated collector patch (do NOT auto-distribute to running main)
- SpotFlow still same worker: verified native base/quote on both metadata
  sets, no implicit multiplier guessing. Unverified mappings remain null
  pending explicitly verified underlying/multiplier map. Job reports actual
  final activity and per-symbol stale/late/duplicate/gap plus queue errors.
- Spot finals validation; stage verified early events, preserve original raw
  receipt, late archived but no timely live use; heartbeat, 90s idle reconnect,
  backoff jitter, pre-24h rotation, group retention. Store only actual Spot
  bars in existing market_observations kind spot_kline_1m, with native OHLCV,
  quote and taker USD-equivalent USDT, source/event/receipt. Batch async
  writer using existing archive lock, no SQLite within socket receive.
  Existing combined r12_feature_samples payload gets spotDataStatus, quote/
  taker/delta/RVOL when known; no new feature table or retroactive R12 decision.
- Futures shard rotation/reconnect jitter + retain identical groups on universe
  changes; existing recovery/close dedup routes preserved. No guaranteed gap-free
  overlap rotation; further soak and real reconnect traces needed.
- Shared canonical REST cache/single-flight between app and archive; Spot
  exchangeInfo joins guard with separate header telemetry; 418/429/403/451
  pause; parse HTTP-date or seconds Retry-After. No alternate host/proxy bypass.
  Existing pacing and /futures/data local cap retain. Cache timestamps preserved
  by shared request helper. Nginx not selected: does not multiplex WS and
  duplicates in-process cache/deployment complexity. REST mark/ticker
  migration and Spot gap recovery not yet performed; existing gaps explicitly
  excluded from live windows.
- Verify local patch separately, before scheduling production maintenance:
  writer backlog, actual mapping coverage, freshness of 21 contiguous bins,
  raw receipts and data status, WS per-lane/spot errors, REST headroom, SQLite
  writer contention, old feature schema & R8 hashes. Current live cannot pick
  up main changes via trial updater; approval and controlled future restart
  required. No actual Windows runtime/soak validated from cloud.

Official Binance references:
https://developers.binance.com/docs/binance-spot-api-docs/web-socket-streams
https://github.com/binance/binance-spot-api-docs/blob/master/web-socket-streams.md
https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams/Connect
https://developers.binance.com/docs/derivatives/usds-margined-futures/general-info

Spot 1024 streams/socket, 5 incoming control messages/s, 300 connections/5min/IP,
server ping 20s/pong within 60s. Futures 1024, 10 incoming/s, 3min ping/
10min pong, /market and /public routes. Both 24h session lifetime.
