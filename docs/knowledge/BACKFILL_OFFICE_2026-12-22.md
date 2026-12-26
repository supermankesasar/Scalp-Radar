# OFFICE historical backfill audit — 2026-12-22

Read-only trial; no production/database/R8 changes.

Source: user-uploaded status-14.json, active-usdt.json and progress.jsonl, generated with trial_transfer.py at 29a7a74228ed74003e88043cbbe3c3c4bce5e8bc.

- Requested UTC days 2026-12-08–21, 517 currently active USD-M USDT perpetuals.
- Klines: 6,721 successful symbol-days (Dec 8–20, all 517 symbols), each validated as 1,440 unique minute timestamps (9,678,240 candles). 517 Dec 21 archives returned 404; publication timing is a hypothesis, not confirmed.
- Metrics: 7,238 HTTP 404. Downloader previously generated SYMBOL-DATE.zip instead of SYMBOL-metrics-DATE.zip. Corrected filename in this commit; public repository issues #509 and #558 give examples. Live corrected download not yet verified.
- Funding: 517 successful API jobs, not a completeness proof for individual funding timestamps.
- Replay data lacks live receipt timestamps, spot and historical order book. Active-universe survivorship bias. No claim of a profitable formula.
- Resume same 14-day command; prior verified kline/funding cache reused. Report per-kind counts in status-14.json. Old progress.jsonl retained.
- Local regression: 5/5 passed including literal metrics URL, checksum/cache and per-kind status.
- Historical replay adapter and independent statistical validation remain separate work.
