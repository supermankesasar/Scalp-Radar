> **SUPERSEDED — historical evidence only.** Retained for provenance; follow the current README and knowledge index for active instructions. Old launch commands are not current deployment approval.

# 17 Dec 2026 - native 5m recovery and session audit

**17 Dec evening update.** The Windows trial below has finished. [Actual coverage, negative result and replacement candidate](LIVE_RECOVERY_2026-12-17.md). Do not repeat the earlier trial or create another worktree.

## Status and evidence

Implemented on `research/gemini-round5-audit` for PR26. Main, R08 scoring,
R12 shadow rules, trading behaviour and the historical database schema remain
unchanged. The previous [17 Dec handoff](HANDOFF_2026-12-17.md) remains the
baseline evidence. Its 288-scan window had 169,782 / 222,624 successful scans
including reuse (76.264%), 52,842 skips, and 45,793 first-missing 5m cases.
The existing audit could not separate a current tail gap from historical holes.
The root cause of the persistent gaps remains unproven.

## Implementation

- `candle_recovery.py` checks the exact 309 native closed 5m slots. It restores
  a missing tail first, then a bounded historical span. It checks original
  archive receipts before at most one REST request per repair attempt. Two
  bounded archive reads can cover a tail and a historical gap in one attempt.
- The dedicated 5m worker prioritizes small tail gaps and reserves one of four
  selections for the oldest eligible work. Failed attempts back off from 15s
  to 300s. Recovery REST calls share the existing 0.8s spacing with the other
  recovery worker. Existing higher-timeframe recovery continues separately.
- `stream_engine.py` distinguishes `READY`, `NO_BARS`, `TAIL_GAP`,
  `HISTORY_GAP`, and known `LISTING_TOO_YOUNG`. Exchange listing metadata is
  used only when available. The denominator still includes those symbols.
  Invalid or open klines cannot fill a gap. A REST or archive value never
  creates a WebSocket final receipt. The first local availability time is
  checked against the scan decision for 5m data.
- `market_archive.py` reads only the requested bounded range and original
  receipt times. Recovery may append missing native candles through the
  existing `INSERT OR IGNORE` path. No new DB migration, deletion or replacement
  is performed.
- The latest session audit is atomically written beside the configured DB as
  `candle-recovery-session.json`, capped at 1 MiB. It includes process start,
  Git HEAD and runtime file hash, exact scan opportunities and ready/missing
  counts by timeframe, repair totals, and latest per-symbol source and WS-final
  freshness. If the cap is reached, symbol details are omitted and explicitly
  marked truncated while aggregates are retained. `EXPORT-DAILY.bat` includes
  the audit when available. A fresh process starts fresh session counters.

The 15m, 1h and 4h production windows remain 229 bars each. Existing R08
calculation and the remaining context requirements are unchanged. Recovery
readiness is not proof of signal quality or of full-universe live readiness.

## Automated tests and fresh data

Python 3.12.10 offline tests passed 29 root tests and 131 tests under `tests/`
(160 total). Test databases were isolated in a temporary directory. No CPU or
RAM benchmark was run. The regression suite covers archive-first repair,
late receipts, no fabricated WS receipts, invalid bars, listing age, fair
selection/backoff, session denominators and read-only export behaviour.

Fresh public Binance USD-M native 5m data was captured on 17 Dec 2026 at
09:56:42 WIB for BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, DOGEUSDT and LINKUSDT.
Each source response contains 320 rows. Replay uses the latest 309 valid,
closed bars per symbol, 1,854 distinct bars across the six symbols. The
[captured sample](../../../research/validation_samples/candle-recovery-2026-12-17.json)
has SHA-256 `10b7b72b5a7e45a914daadd91729304f96556333ae4850f528a47697f09109ad`.
The [per-symbol result](../../../research/results/candle-recovery-2026-12-17.json)
records 24 / 24 expected outcomes.

| Injected scenario | Cases | REST calls | Requested slots | Archive used | REST used |
| --- | ---: | ---: | ---: | ---: | ---: |
| Tail | 6 | 6 | 6 | 0 | 6 |
| Scattered history | 6 | 6 | 1,836 | 0 | 36 |
| Mixed archive | 6 | 12 | 1,206 | 12 | 24 |
| Unavailable | 6 | 6 | 6 | 0 | 0 |

Restored windows and indicator output matched the source for the three
recoverable scenarios. Unavailable data remained missing. No replay created
a WS receipt. Faults, archive receipt times and REST responses were simulated
from the real closed bars. The test did not measure live WebSocket delivery,
full-universe recovery, market-direction accuracy, fills or profitability.
Large requested spans for scattered holes remain a cost of the bounded-span
strategy and should be monitored in the live audit.

Reproduce the stored replay from the repository root with
`python research/validate_candle_recovery.py --input research/validation_samples/candle-recovery-2026-12-17.json`.
Use `--fetch` for a new public-data sample where Binance is reachable.

## Follow-up - bounded scan history and second validation

The first implementation at `9afbee81de01450fd969772c6ece3a8140e8442c`
passed 160 Python tests and all three offline workflows on Windows and Linux.
[Scalp Radar](https://github.com/supermankesasar/Scalp-Radar/actions/runs/49965059240),
[Node parity](https://github.com/supermankesasar/Scalp-Radar/actions/runs/49965059222)
and [Python Wasp](https://github.com/supermankesasar/Scalp-Radar/actions/runs/49965059174)
completed successfully. That version only held session totals and the latest
scan. Warmup could not be separated exactly after the fact.

The follow-up adds `scanHistory`, a rolling maximum of 64 scan summaries with
decision time, cutoff, denominator, readiness, missing reasons, 5m WS-final
counts and late archive slots. `scanHistoryOmitted` counts older summaries no
longer retained. Full-session totals remain cumulative. Use the timestamps to
select the post-warmup interval, and report any omitted scans. No trading rules
or database schema changed.

The follow-up passed 161 isolated Python tests and 24 / 24 new replay cases.
The [second fresh capture](../../../research/validation_samples/candle-recovery-2026-12-17-session2.json)
was completed at 10:14:09 WIB for the same six symbols, with 320 rows each.
Its SHA-256 is `389659cacc1249d9b4d479141bc40f706e66b78c49c358106467c9f6cdebd417`.
The [second result](../../../research/results/candle-recovery-2026-12-17-session2.json)
retains all cases. Scenario totals match the table above. Faults and receipts
are still simulated, so live coverage remains unverified.

## Final candidate - preserve existing history by default

Review found that the existing signal writer pruned events older than 30 days
and stale `last_rows` older than 36 hours. The new default disables those two
automatic purge statements. Normal event updates and per-symbol `last_rows`
refreshes continue. Setting `SCANNER_PRESERVE_HISTORY=0` explicitly restores
the old purge policy. Retained records can increase storage over time. Do not
disable preservation during validation.

The runtime identity now includes `signals.py` and the active preservation
setting. Two isolated DB tests cover the default and the legacy opt-out.
Final local regression passed 163 tests. A third fresh six-symbol capture,
completed at 10:18:05 WIB, passed 24 / 24 replay cases. The
[final sample](../../../research/validation_samples/candle-recovery-2026-12-17-final.json)
has SHA-256 `c9dbf2a02fdaec8c6fa74cba97733a880fa01e3074633b262ce5b194271581d9`.
See the [final result](../../../research/results/candle-recovery-2026-12-17-final.json).
All three captures and the previous limitations remain recorded.

## Verified code and CI

Code commit `9672ca6da3e5a6aa3230216e982558c81268abab` passed all three
offline workflows on Windows and Linux. The tested source includes the
scan-history and preservation changes. The [Scalp Radar run](https://github.com/supermankesasar/Scalp-Radar/actions/runs/49966795229),
[Node parity run](https://github.com/supermankesasar/Scalp-Radar/actions/runs/49966795094)
and [Python Wasp run](https://github.com/supermankesasar/Scalp-Radar/actions/runs/49966795139)
each completed successfully on both operating systems. The subsequent
documentation commit contains no runtime changes.

## Next validation

Stop the existing scanner with Ctrl+C first. Run one targeted Windows session
for 10–15 minutes after warmup using the tested code. Export with
`EXPORT-DAILY.bat` from a second CMD without restarting. Compare the new session's exact
denominators, missing reasons, source/WS freshness, recovery requests and
errors. Report startup separately. Preserve `D:\ScalpRadar\data\signals.sqlite3`
and the existing backup. No main merge or automatic update is needed for this
trial. The development checkout has uncommitted work. A detached sibling Git
worktree keeps it intact. Use CMD from the existing checkout.

```bat
cd /d D:\ScalpRadar-App
git fetch origin
git worktree add --detach D:\ScalpRadar-5m-Test 9672ca6da3e5a6aa3230216e982558c81268abab
cd /d D:\ScalpRadar-5m-Test
set "SCANNER_DB=D:\ScalpRadar\data\signals.sqlite3"
set "SCANNER_PRESERVE_HISTORY=1"
START-WINDOWS.bat
```

Stop if a command fails. The launcher refuses a missing configured DB. In a
second CMD use the same DB selection for the export.

```bat
cd /d D:\ScalpRadar-5m-Test
set "SCANNER_DB=D:\ScalpRadar\data\signals.sqlite3"
set "SCANNER_PRESERVE_HISTORY=1"
EXPORT-DAILY.bat
```

Do not run two collectors against the same database. Signal outcome validation
remains separate and requires its actual 15/30/60m horizons.
