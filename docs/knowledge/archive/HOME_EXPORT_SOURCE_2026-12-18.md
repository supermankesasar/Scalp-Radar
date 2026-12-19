> **SUPERSEDED — historical evidence only.** Retained for provenance; follow the current README and knowledge index for active instructions. Old launch commands are not current deployment approval.

# Home audit source reconciliation — 18 December 2026

Research PR #26. No signal, ranking, risk, R08/R12 or scanner changes. Main remains unchanged.

## What the returned packet actually contains

The compact packet generated from the DETAIL ZIP timestamped 23:18:08 WIB has a recovery session from 22:11:31 to 22:27:37 WIB, with commit unknown, 566/776 ready at its final scan, and latest archived 1m candle at 22:25:59. Its snapshot is approximately 50.5 minutes later than the last recorded scan. This differs from the previously delivered standalone recovery/heartbeat logs (22:48:43–23:05:20, clean 3be671f, 750/776). It proves the ZIP did not capture the later session, but not the exact physical DB path or cause. A stale or different DB is a likely explanation. Earlier log evidence alone did not establish which DB was exported.

| Horizon | R08 decisions | Complete observed | Incomplete | Pending |
|---|---:|---:|---:|---:|
| 5m | 7 | 4 | 3 | 0 |
| 15m | 7 | 0 | 7 | 0 |
| 30m | 7 | 0 | 7 | 0 |
| 60m | 7 | 0 | 3 | 4 |

Four 5-minute observations average gross -0.314601%, net -0.514601% using the documented assumed 0.20 pp cost, zero positive net. Three observed crypto outcomes average net -0.661194%; one OTHER net -0.074820%. These are not sufficiently independent, complete or numerous for selection/tuning. R12 has zero recorded entries; do not interpret this as R12 failure or prove it was disabled. No steady-session evidence because the commit is unknown. All 31/37/37 first-touch 5% counts (15/30/60m) have UNKNOWN asset group and no prior technical snapshot; do not count them as a live missed-signal rate. FOCUS has no complete windows. The previous office audit remains separate.

## Prevent the source mismatch

`EXPORT-DAILY.bat --latest-session` explicitly inspects local project database candidates: canonical, configured/override, checkout and common ScalpRadar sibling folders; no recursive drive scan. The newest logged last-scan timestamp wins **only** if a unique database has matching recovery/heartbeat start, known commit, and recent technical and 1m rows near/after the same session start. A newest unverified or tied session fails closed rather than silently taking an older DB. This is a read-only selector, not a change to saved configuration/launcher/migration. Does not prove continuous scanning or same-row writer identity. A custom path outside known locations requires `--database` using the scanner's printed path. The exporter rechecks selected session ID/commit before exporting to avoid a race.

Every normal DETAIL CLI export now writes a companion `*-AUDIT.json` after finishing the ZIP, using the stored missed-move replay and formula audit (not requerying live data); existing files never overwritten. The evidence block separates successful execution from a matched session with fresh complete windows, and reports stale scan/candle/technical ages. It is not a profitability judgement. Old ZIPs can still be analyzed without scanner/DB access using `missed_moves.py ZIP --packet --output NEW.json`.

For a home machine where the previous earlier DETAIL ZIP might already contain the later session, replay the earlier exact ZIP first, or export once from the latest verified DB. No further live trial is needed simply to resolve the source mismatch. For a genuinely useful formula audit, use the actual later session's evidence and preserve original DBs without merging or overwriting them. Do not promote new setup thresholds from this short stale packet.

## Validation

Local offline suites: 29 root + 172 tests in tests/ including five new source-selection/packet tests. Tests cover mismatched/ambiguous session and missing archive, read-only selection, changed session abort and stored packet reuse. Actual home directory layout and data still require confirmation. GitHub CI validates integration with the current PR head; no runtime restart requested.
