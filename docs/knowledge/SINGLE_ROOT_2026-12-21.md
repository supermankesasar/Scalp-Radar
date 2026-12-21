> **Layout superseded:** see [THREE_FOLDER_LAYOUT_2026-12-21.md](THREE_FOLDER_LAYOUT_2026-12-21.md). Historical validation below remains valid.

# Single-root installer, 2026-12-21

Supersedes the separate Office/Preview/Lab packages and manual database prompt.
Canonical install: D:\ScalpRadar, with START.bat, EXPORT.bat, data/, results/, runtime/ and internal modules. Old launchers remain in Git for history; not used by this distribution. The package was staged from the user's verified R8 Preview archive (SHA256 6364c721174676626efca9caf011b4255ac71097f1f9402c36e1abd8a0582544), flattened, with the current research integration files, R8 evaluator corrections and Git branch export_lite/export_detail/export_r8 modules. It is not asserted to be byte-identical to a checkout of a single pre-existing commit. Build script assembles a single-root distribution from a repository checkout.

## Data recovery policy

One active database at data/signals.sqlite3. Existing valid root DB wins. Otherwise use exactly one valid legacy configured/existing history, including canonical LOCALAPPDATA source; stale deleted paths do not override recoverable history. Discover explicit known Scalp Radar paths, not recursively search the whole drive. If only the ZIP remains, place ScalpRadar-Backup.zip beside START.bat; auto-detect this and known Downloads/legacy folder copies. Distinct competing archives or histories stop, never guess. SQLite online backup including WAL, check verified copy, stage and publish primary last, original retained. Old heartbeat/runtime logs preserved as legacy-* (never presented as fresh). No automatic blank DB if expected history unavailable; explicit --new only for intentional new installations. No automatic source deletion or merge. All active DB/temp/runtime/results paths inside D: root. No transactions.

## Actual office backup verification

ScalpRadar-Backup.zip (263 MiB) contains 1,137,950,720-byte signals.sqlite3, empty WAL, SHM, runtime/heartbeat logs. ZIP CRC and full SQLite integrity checks OK. Actual full ZIP restore performed in an isolated test directory; source unchanged. Counts before and after restore and scanner schema initialization:
- market_observations 1,910,289
- research_candidates 181,153
- research_outcomes 1,016,334
- r10_setups 63,181; r10_outcomes 501,543

Actual archive latest data 26 Nov 2026, 15:12 WIB; no R8 or Swing separate DB in uploaded archive. No claim of December capture. Ran old archive DETAIL export at recorded snapshot clock (historical, not a verified live session), 32,887,380 bytes, CRC OK. R8, R12 and lab_r112 unavailable, R10 ledger available 63,179 rows. Grid: 516 symbols, 279,089 signal memberships, 89 groups, 308,700 planned configuration cells, 239,492 observed, 190,126 n>=30 after exclusions, 2,327 positive net 0.20pp, 175 positive net 0.35pp, 69,208 no observations. 82.28s grid in Linux cloud; not office PC benchmark. No promotion, probabilities uncalibrated, no new strict prospective holdout. Historical old data is not comparable to a contemporaneous forward test without assumptions.

## Runtime / validation

START.bat uses verified Python executable, local venv with required deps; skips WindowsApps python alias and nonfatal native stderr probes. No nested scanner extraction. Python runner reuses production local_runner/collector, flags on incl. R7/R8 capture; research thread produces one DETAIL on fresh session heartbeat, grid and R8 evaluation concurrently, benchmarks and explicit partial status. Rolling windows deliberately repeat so immature long paths can mature; do not combine rolling cohorts as independent samples. Config reload per batch. Manual EXPORT.bat uses same data and output root. Source-only Linux 38 targeted tests passed (database, launcher, grid, R8 frozen, migration, exporter). Actual scanner module initialization on restored backup retained original row counts. Windows PowerShell bootstrap, live network capture and office runtime benchmark are not yet verified. Full R8 lifecycle/alpha/Swing, strict controls/prospective confirmation, and exact formula parity remain open.
