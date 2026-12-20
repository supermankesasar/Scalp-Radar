# R8 diagnostics and home measurements

Remote base 7020fdc. Isolated PR #27. [First panel CI](https://github.com/supermankesasar/Scalp-Radar/actions/runs/50644773073) passed Windows and Ubuntu on 61d60ae. No deployment. Local preview 79512ab and both legacy Lab ZIP contents remain unreconciled.

## Run on Windows
Use a separate checkout of PR #27 and Python on PATH. From the project root run

```powershell
.\tools\HOME-LAB.ps1 -Detail "D:\exports\scalp-radar-DETAIL-20261220-205410-266203.zip"
```

Omit -Detail to search Downloads and known export folders by filename. Use -LegacyZip with an array of paths for a SHA256 inventory of legacy source members. It never executes ZIP code. Keep local databases, raw exports and reports private. Default output D:\ScalpRadar-Lab-Results. Observe 12 samples five seconds apart, reporting system CPU, available RAM, drive throughput/queue, WAL, read duration, durable queue depth, oldest queued time and technical age. CPU covers the entire PC. Missing counters are unknown. The 90s heartbeat warning is diagnostic. Replay of completed files proceeds even with no heartbeat. A short observation alone cannot attribute resource use to the scanner. Compare idle and loaded sessions before inferring speedup.

## Evidence and limits

Run `python research/compare_periods.py`. Office Dec 19 and home Dec 20 prior replay CSVs share 384 keys by rule, direction, horizon and exit. With at least one ex-top3 episode in both, 360 keys remain, 3 positive office, 2 positive home, zero positive both. Requiring 30 in each leaves 216 with zero positive in either at 0.20 pp. Requiring 100 leaves 72. These were previously explored periods. No fresh holdout, no promotion, no combined significance test. Latest 20:54 JSON includes EARLY_BREAK PATH UP means -0.043264/0.226234/0.376464/0.497103 pp over 5/15/30/60m with 104/66/41/18 observed. Horizon cohorts differ. A matched holdout is still required.

`research/r8_panel.py DETAIL.zip --output new.json` requires exported R8 SQLite with validated digest. Same-minute NO_TRIGGER peers by lane, direction and family, prior ATR15 quintile, turnover tertile and sign of previous return. Minimum five matched peers with complete paths. Gross excess is zero cost against zero cost. Beta uses causal aligned prior returns. Historical universe coverage and warmup are mandatory. A 24h minute export cannot supply full 480m beta plus future observation. BOOK PATH proxies are explicitly labeled. Phase reconstruction uses PATH triggers, bounded warmup, available bars and decision deadlines up to +15s. E3 is a reconstructed diagnostic. Live transitions, same-trigger BOOK attribution and exact episode boundaries across session gaps remain unverified. 36h 15m export supports 112-bar warmup when available. No change to production schema.

`python -m research.swing_rules --history PATH --symbols SYMBOLS --start MS --split MS --end MS --output NEW.json` uses UTC 4h boundaries. It requires prior DQ-OK OI with verified alignment and checksum, 200 4h bars, daily bars, Regular funding and a 7-day embargo. The supplied universe and 120-bar beta are explicit research choices. No automatic OI archive parity sweep. Native bar-end carry is approximate, especially on partial exits. S2 uses the EMA21 route. No live orders.

Qwen local task: compare legacy ZIP manifests and source to PR #27, preserve dirty checkout, run HOME-LAB on the exact 20:54 file and report sanitized metrics. Gemini task: audit feature receipts, E3 transitions, beta alignment and funding timing. Keep independent changes on separate branches.
