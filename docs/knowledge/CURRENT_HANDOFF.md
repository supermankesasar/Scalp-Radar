## Keputusan 23 Desember 2026 — arah dan arus agresif

[Baca studi 1h, 15m, 5m dan 1m](MTF_FLOW_2026-12-23.md).
Dari 216 kombinasi dengan minimal 100 transaksi per periode, nol konsisten
positif di biaya 0,20%. C5 tetap observasi. Jangan memakai ekstrem RSI,
ukuran transaksi agregat atau sweep sebagai tombol entry. Periode berikutnya
hanya dua blok kalender. Belum ada konfirmasi. Pengujian terisolasi tanpa
perubahan pada kolektor atau channel pembaruan.

## Keputusan 22 Desember 2026 — histori dan OFFICE

[Baca hasil dan cara menjalankan satu pengujian gabungan](JOINT_EVIDENCE_2026-12-22.md).
Tidak ada sinyal terverifikasi untuk entry. C5 INVERSE SHORT hanya untuk
observasi terpisah pada data baru. R08 tetap pembanding. Jangan menjumlahkan
sampel rolling atau mengubah main, database, channel live maupun R8 Frozen.
Gunakan `RUN-JOINT-OFFICE.cmd` dari salinan riset terisolasi.

## HOME research collaboration update (22 Dec 2026)

- Read [Multi-AI collaboration protocol](AI_COLLABORATION_PROTOCOL.md)
  before interpreting forwarded AI messages. AI feedback is advisory;
  the project owner sets scope and ChatGPT independently coordinates
  technical implementation.
- [Independent AI review](AI_REVIEW_2026-12-22.md) records the latest
  response to Gemini, evidence limitations, and statistical decisions.
- HOME source checkpoint preceding this documentation update:
  `29a7a74228ed74003e88043cbbe3c3c4bce5e8bc` (297 GitHub tests passed).
  Transfer utilities are implemented but actual downloads and integrated
  replay are unverified. Latest supplied HOME batch ran `2b6a8fb`;
  do not infer deployment from a GitHub commit.
- HOME uptime is intermittent; separate nodes and provenance. Resume
  implementation/testing of replay and data quality before additional
  methodological debate. No changes to main, existing database or R8 Frozen.

## Latest follow-up audit (21 Dec 2026)
[Audit cd1aab4](AUDIT_CD1AAB4_2026-12-21.md). Release `4f9c7e5` verified in GitHub-tested live trial channel (57 local tests, CI success). Original/inverse and LONG/SHORT split, raw same-bar audit, strict common denominator, reduced representative BY (0 passes), archive receipt cadence identified. Auto companion adds read-only bounded spot projection to RESEARCH-BATCH.zip, original DETAIL unchanged. Main/database/R8 frozen unaffected. P2 design only. PC must confirm active commit and finished batch; spot data and edge still unverified, no promotion. Research scripts are reproducible offline; only allowlisted office_batch hot-loads.

## Latest follow-up audit (21 Dec 2026)
[Audit of 01ec6b1](AUDIT_01EC6B1_2026-12-21.md): trial telemetry release `cd1aab4`, 54/54 tests, GitHub Actions and channel verified. Integrated Dec 18 replay unchanged grid (83,412 observed) and new pipeline CSV/summary. Matched peer audit with BY correction produced no candidate eligible for promotion; no main/database edits. Spot feature coverage on active PC remains unverified. Offline tools in repository, not hot-loaded by original allowlist.

## Latest research release (21 Dec 2026)
[Gemini audit and causal trial results](GEMINI_AUDIT_TRIAL_2026-12-21.md): release `01ec6b1`, 49 tests and CI passed; three actual v3 replays complete, C5 did not improve production and no candidate promoted. Trial auto-update; main and database unchanged.

## Live trial updates (21 Dec 2026)
See [GitHub live trial channel](TRIAL_LIVE_UPDATE_2026-12-21.md). Experiment code switches between batches without collector restart; main changes require a separate upgrade.

## Current installer layout (21 Dec 2026)
Use [THREE_FOLDER_LAYOUT_2026-12-21.md](THREE_FOLDER_LAYOUT_2026-12-21.md). Canonical root is D:\ScalpRadar with main/, trial/, database/. Previous flat launchers are superseded.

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
