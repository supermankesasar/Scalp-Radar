## Current canonical layout: three folders (21 Dec 2026)
**[Read the current installer contract](THREE_FOLDER_LAYOUT_2026-12-21.md)**. Both PCs: D:\ScalpRadar\main, trial, database. Production and trial separated; single shared active DB per PC. Earlier flat layout superseded. No automatic trades or formula promotion; live Windows verification pending.

# Current handoff — 20 Dec 2026

PR #26 `research/gemini-round5-audit`; main tidak berubah. Jalankan scanner
manual. R08 tetap default, R12 shadow, tanpa auto-orders. **Jangan promote
formula dari audit kantor yang negatif.**

- [Office replay](OFFICE_2026-12-19.md): arsip cutoff yang direkonstruksi.
- [Long move audit](LONG_MOVE_AUDIT_2026-12-20.md): 3/5/8/10/15/20%, 5m–6h,
  regime dan exit; hasil negatif tetap berlaku.
- [Forward home results](HOME_2026-12-20.md): sesi 5,99 jam, coverage
  membaik; FLOW_REVERSAL LONG/COIL_FLOW LONG 2h layak diteliti,
  belum layak live. [Hipotesis beku](FORWARD_HOME_2026-12-20.md).
- [R12 breakdown & shard diagnosis](R12_RULE_AUDIT_2026-12-20.md), [multi-target spec](MULTI_TARGET_RESEARCH_SPEC.md): audit terlebih dahulu, tidak mengubah sinyal live.
- [Inventaris perapian](REPO_INVENTORY_2026-12-20.md).
- [Gemini round 6](GEMINI_ROUND6_2026-12-20.md): shadow replay with timestamp
  controls; positive long office returns vanish against market median.
  No candidate promoted; runner and swing need longer history.
- [Handoff sebelumnya dan bukti historis](archive/README.md).

Export rumah sudah diaudit; runtime hash/heartbeat cocok, exact Git commit
tidak tersedia. Perlu bukti independen lintas regime dan horizon lebih panjang,
bukan pengulangan export yang sama. Baseline R08 dan R12 tetap negatif.

**Next normal scanner run:** [R7 forward trial](R7_FORWARD_TRIAL.md).
Seven separately versioned prospective rule families, opt-in
`SCANNER_R7_FORWARD=1`. No need to rerun historical replay first or run
individual formula sessions. One ordinary daily DETAIL export.

**R8 next:** [frozen contract and capture preview](R8_FROZEN.md). Continue R7
without restarting for this stage; full R8 validation remains blocked by
lifecycle, controls and Swing parity/backtest completion.

## Isolated candidate branch
See [R8/Lab integration checkpoint](LAB_INTEGRATION_2026-12-20.md). This branch is based on verified remote 7020fdc, not an assertion that the local 79512ab or Lab packages have been synchronized. No deployment/promotion.

## Offline research checkpoint, 20 December
[Panel and home runbook](R8_PANEL_HOME.md) supersedes the pending list for offline controls, lifecycle reconstruction, swing diagnostics and archived period comparison. No live activation. Review PR #27.

## 2026-12-21: office unified research checkpoint (research only)
See [OFFICE_UNIFIED_2026-12-21.md](OFFICE_UNIFIED_2026-12-21.md) for actual five-period raw replay, Windows single-launcher instructions, test results, R8 audit and limitations. No production promotion. Start with `START-OFFICE.bat`; verify fresh R8 capture and office benchmark on actual Windows. The portable package contains the user-provided scanner preview unchanged; Git source-only branch requires `-ScannerRoot` or `scanner-preview.zip`. Full frozen R8 lifecycle/alpha/Swing, exact R10 ledger, strict controls, calibration and prospective holdout remain open.

## Current canonical installer: single-root (2026-12-21)
Use `START.bat` / `EXPORT.bat` and `README-START.txt`, not older Office/Preview/Lab launchers. All active data and research inside D:\ScalpRadar. See [SINGLE_ROOT_2026-12-21.md](SINGLE_ROOT_2026-12-21.md) for verified raw backup restore, historical replay and limitations. Production formula changes remain prohibited without validation. Windows live run unverified.
