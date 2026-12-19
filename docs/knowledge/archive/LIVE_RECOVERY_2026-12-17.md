> **SUPERSEDED — historical evidence only.** Retained for provenance; follow the current README and knowledge index for active instructions. Old launch commands are not current deployment approval.

# 17 Dec 2026 evening — Windows recovery audit and next candidate

**Pembaruan 18 Desember.** [Handoff 18 Desember](HANDOFF_2026-12-18.md) memuat hasil uji pengganti `fec3f80`. Petunjuk menjalankan versi tersebut di bawah ini sudah selesai dilaksanakan. Lanjutkan dari checkpoint 18 Desember.

**Catatan 17 Desember.** Versi `9672ca6` gagal memenuhi kebutuhan coverage. Uji versi lama sudah selesai. Kode pengganti [`fec3f80`](https://github.com/supermankesasar/Scalp-Radar/commit/fec3f800e4563f473dfa42d2030c13b1a9c32a87) lulus tes otomatis. Yang masih perlu diukur adalah coverage live di Windows dengan versi pengganti. Seluruh hasil negatif tetap berlaku. [Panduan uji di PC](#next-measurement).

## Provenance and decision

- Verified `main` at `42926e37434171496cb81390e2c1fa70a2a1d242` and draft PR26 at `499609e565ad912a483bfaca6588b742f9587a6f` before this work. Branch `research/gemini-round5-audit` contains the latest KB. Keep main unchanged. The clean Windows test checkout and both session records identify `9672ca6da3e5a6aa3230216e982558c81268abab`, with history preservation enabled.
- The supplied ZIP `scalp-radar-LITE-20261217-170559-599137.zip` passed CRC. Its manifest snapshot is 17:05:59.600 WIB. Process start is 17:06:33.990, **34.390 seconds later**. Runtime files were read after long SQL queries. The ZIP's 288 ledger rows predate this process. Its newer audit only covers eight startup scans through 17:10:22 with 106 / 6,208 ready. Never attribute that ZIP's rolling outcomes to this build.
- A later local snapshot on the same PC matched session ID, process start, source hash, commit and preservation flag. A query-only SQLite connection selected 530 cycles within the session. Aggregate opportunities and cache readiness reconcile exactly. Each of the last 64 retained scan decisions matches the ledger by timestamp, denominator and success count. The previous 466 cycle-level WS summaries are unavailable. No raw database, session IDs, user ZIP or per-symbol log is published.
- [Audit code](../../../research/audit_recovery_session.py), [aggregate report with hashes](../../../research/results/recovery-9672ca6-live-2026-12-17.json) and [530-cycle aggregate CSV](../../../research/results/recovery-9672ca6-cycles-2026-12-17.csv) retain the evidence. Blank CSV cells mean telemetry unavailable. Counts are symbol-scan opportunities, including reuse.

## Negative live result

| Window, WIB | Scans | Successful / opportunities | Coverage | Skipped |
| --- | ---: | ---: | ---: | ---: |
| 17:06:34–22:02:50 | 530 | 129,780 / 411,280 | 31.5551% | 281,500 |
| Exclude first 15 min, first retained scan 17:22:10 | 502 | 128,277 / 389,552 | 32.9294% | 261,275 |
| Last 288 scans | 288 | 81,967 / 223,488 | 36.6762% | 141,521 |
| Last 15 min | 27 | 5,836 / 20,952 | 27.8541% | 15,116 |

All windows have zero failed rows. The full session included 110,460 computed and 19,320 reused successes. Excluding the first 15 minutes is a reporting convention. Even excluding the first hour gives only 114,043 / 326,696 (34.908%). The earlier 76.264% over 288 scans used 773 symbols on a different session. This result is operationally poor, with no matched A/B causal inference.

After the first 15 minutes, the first missing timeframe was 5m for 139,368 skips, 15m for 116,445, 1h for 608 and 4h for 4,854. Together 5m and 15m account for 97.91% of skips. First-missing counts mask simultaneous failures. Across the full session only 171,322 opportunities had 15m ready, compared with 256,189 for 5m. At the last scan 280 / 776 had 5m ready, 265 had 15m ready, 374 had 1h ready, 750 had 4h ready and 153 had all four. The latest close was missing for 326 symbols at 5m and 386 each at 15m and 1h.

For eight distinct 5m cutoffs in the retained history, use the last observation of each cutoff once. Of 6,208 symbol-closes, 2,775 were timely, 585 late and 2,848 had no WS final by that observation. The last cutoff has shorter follow-up. The 5m repair worker recorded 9,062 REST requests and two errors during the session, about 153 requests per five minutes on average. The old workers shared a lock across network calls and also waited 0.8 seconds after completion. This limited throughput. The archive restore path had excluded 5m from its parallel startup pass. These are verified code constraints. Packet loss, clock skew, source delivery and local scheduling contributions remain unresolved.

## Archive reconstruction

[Read-only replay](../../../research/replay_archive_startup.py) uses the ZIP's symbol census, listing metadata and original process start as a fixed source/receipt boundary. The reader has no writable connection to historical data. Test stores use a temporary database. [Result](../../../research/results/archive-startup-2026-12-17.json) reproduced from the ZIP and local archive across 776 symbols with zero read errors, zero REST and zero WS receipts.

| Native timeframe | Slots loaded / required | Complete windows |
| --- | ---: | ---: |
| 5m | 233,923 / 239,784 | 0 |
| 15m | 171,531 / 177,704 | 0 |
| 1h | 175,385 / 177,704 | 0 |
| 4h | 174,584 / 177,704 | 750 |

Despite 97.56% of 5m slots being present, no symbol had a full 309-bar 5m window. There were 558 tail gaps, 213 history gaps and five known young listings. The reconstructed 4h shortfalls coincide with 26 listings too young for 229 bars. All 776 remain in the denominator. This fixed-clock replay measures data availability, with no claim about actual startup speed.

## Changes on PR26

1. Restore partial native 5m windows during the four-reader startup pass, together with the other timeframes. Preserve original archive receipt and actual local load times. Both network workers give local restore up to 30 seconds to run first. Later 5m reads target gaps. Apply the same fixed-decision availability check to every scan input, including optional 1m.
2. Isolate native 5m WS groups from 15m, 1h and 4h groups. Ignore open kline updates before acquiring the shared ingest lock. At 776 symbols all 3,880 candle subscriptions remain unique, with at most 180 streams per candle connection. The general message counter now excludes those ignored open updates. Reject early finals, track accepted timely/late frames, duplicates and selected validation failures by timeframe. No synthetic bars or invented WS receipts.
3. Keep the 5m fair queue, with up to three distinct symbols in flight. Run up to three parallel context jobs in the operational archive path. Recheck gaps before dispatch, skip known impossible listing history, and allow local reads during REST cooldown. Never hold the dispatch lock during HTTP. Request pacing is shared across these two recovery paths. It does not control unrelated clients or the independent archive collector.
4. Estimate kline costs using Binance's [USD-M kline weight table](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data#klinecandlestick-data). Bound rolling 60-second recovery starts to 15% of the detected minute limit, at most 360 weight. Unknown limit uses 75. Fast spacing requires headers no older than ten seconds and projected usage at or below 60%. Otherwise apply at least 0.8 s between starts. Defer at 75% with fresh headers and honor the shared cooldown. These are conservative implementation choices. Confirm actual dispatch and 429/418 observations on Windows.
5. Write an empty session identity at launch. Freeze bounded runtime files once before lengthy SQL work. Reject future audit/heartbeat timestamps and omit a mismatched heartbeat with an explicit reason. Report session identity and last observation in the manifest. The sidecar and SQLite remain distinct sources. Always filter by the session interval.
6. Keep all R08/R12 rules, original universe, manual-only use and history preservation. No production schema or database changes were made during this audit. No CPU or RAM benchmarks. No standalone V3 rerun or signal tuning.

## New offline evidence

Local Python 3.12.10 passed 29 root tests and 143 tests under `tests/` (172 total). A three-party synchronization test exercises the real 5m scheduler with mocked HTTP. Other regressions cover delayed gap closure, cooldown and header uncertainty, receipt bounds, subscriptions, impossible listings, and restarting during export.

A new Binance USD-M capture at 22:15:34–22:16:04 WIB contains 6,570 closed native rows across BTCUSDT, BNBUSDT, AVAXUSDT, XAUUSDT, ETHUSDT and SOLUSDT. Per symbol there are 99 × 1m, 309 × 5m and 229 each × 15m, 1h and 4h. [Replay runner](../../../research/validate_native_session.py) and [24 cases with normalized input hash](../../../research/results/native-recovery-2026-12-17.json) are available. To request the same historical cutoffs where public REST is accessible, run `python research/validate_native_session.py --fetch-asof-ms 1797520534248`. Check the row hash before treating a refetch as identical.

| Injected fault | Ready / 6 | Simulated REST requests | Requested slots |
| --- | ---: | ---: | ---: |
| Complete archive | 6 | 0 | 0 |
| Missing recent bars on restart | 6 | 24 | 102 |
| Mixed current and historical holes | 6 | 30 | 96 |
| Data unavailable | 0 | 12 | 12 |

All 24 cases behaved as expected. Restored raw windows and scan math matched in 18 recoverable cases. Six unavailable cases stayed blocked. The export matched every replay and no WS receipt was fabricated. The replay simulates decisions, outages, receipt times and REST replies. It bypasses live dispatch and measures neither API throughput nor profitability.

## Next measurement

The tested runtime is `fec3f800e4563f473dfa42d2030c13b1a9c32a87` on [draft PR #26](https://github.com/supermankesasar/Scalp-Radar/pull/26). Six GitHub Actions jobs passed on this commit, two per workflow on Windows and Ubuntu. See [Scalp Radar offline](https://github.com/supermankesasar/Scalp-Radar/actions/runs/50087391170), [Node parity](https://github.com/supermankesasar/Scalp-Radar/actions/runs/50087391154) and [Python Wasp offline](https://github.com/supermankesasar/Scalp-Radar/actions/runs/50087391186). All 28 files in the code and evidence commit were read back from GitHub and matched the local files. The follow-up checkpoint only changes documentation. The existing test checkout was clean at `9672ca6` when inspected. The live runner has not yet switched to the new code.

### Uji satu sesi Windows

Jika scanner lama masih aktif, hentikan secara normal dengan Ctrl+C. Gunakan CMD di folder uji yang sama. Pertahankan database dan riwayat. Jangan menjalankan dua scanner, START-AUTO, reset, atau migrasi.

```bat
cd /d D:\ScalpRadar-5m-Test
set "SCANNER_DB=D:\ScalpRadar\data\signals.sqlite3"
set "SCANNER_PRESERVE_HISTORY=1"
set "SCANNER_LIVE_UPDATE=0"
git fetch origin research/gemini-round5-audit && git switch --detach fec3f800e4563f473dfa42d2030c13b1a9c32a87 && START-WINDOWS.bat
```

Setelah pemuatan awal selesai, ukur 10–15 menit yang mencakup minimal dua penutupan candle 5m. Bila antrean pemulihan masih macet, ekspor hasil pada akhir interval itu juga. Tidak perlu menunggu semalaman. Biarkan scanner aktif dan buka CMD kedua.

```bat
cd /d D:\ScalpRadar-5m-Test
set "SCANNER_DB=D:\ScalpRadar\data\signals.sqlite3"
EXPORT-DAILY.bat
```

Gunakan ZIP terbaru dan tautan [checkpoint ini](https://github.com/supermankesasar/Scalp-Radar/blob/research/gemini-round5-audit/docs/knowledge/LIVE_RECOVERY_2026-12-17.md) saat pindah chat. Periksa kembali main, PR dan SHA runtime. Cocokkan ID sesi, waktu mulai, batas ekspor, status perlindungan riwayat dan waktu observasi terakhir. Pisahkan startup, periode pengukuran dan 15 menit terakhir jika tersedia. Catat jumlah simbol aktual, sukses termasuk reuse, skip, failed, kesiapan 5m/15m/1h/4h, distribusi WS final dan penolakan, antrean REST dan status 429/418. Bandingkan dengan baseline 776 simbol tanpa mencampur sesi atau menghapus simbol yang gagal. Keputusan masih terbatas pada kesiapan data. Jangan mengubah formula atau menyatakan profitabilitas dari sesi singkat.
