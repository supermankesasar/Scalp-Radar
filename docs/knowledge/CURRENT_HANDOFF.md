## 1 Januari 2027 · paper momentum OFFICE

Mulai dengan START.bat. Kode peluncuran memilih paper OFFICE. Satu-satunya sumber konfigurasi adalah formulas.json. Ubah satu kode paper.main.futures (B bawaan, V1/V2/A/B/C/D valid) atau paper.main.spot (S1 bawaan atau S2) saat scanner berhenti, lalu mulai ulang. Slot experiment maksimum 10, 6 Futures dan 2 Spot sekarang. Kode utama mereferensikan hasil yang sama. Jangan hapus preset lama. Revisi asli tersedia di Git 80ca1b236761c7ded5741e811ecd49a35abcd650 dan DB screening_formulas. Untuk mengembalikan seluruh jalur V1/V2 awal termasuk NO_PROFILE, set SCANNER_PAPER=legacy saat meluncurkan START.bat. Jangan ubah parameter lama secara in-place. Bila matematika di scanner/momentum.py berubah, naikkan IMPLEMENTATION untuk membuat ID baru.

Semua adalah pengamatan dan simulasi kertas. Tidak ada order. B menguji kompresi, ekspansi dan akselerasi. Dipilih karena TP pertama 24/146 vs C 14/118 dan hasil gross proksi terbaik menurut pemeriksaan owner. C mendahului lebih banyak impuls ketat (7 vs 4 dari 202). Semua angka untuk definisi lama. Kapasitas dan gate baru belum tervalidasi. Kapasitas menggabungkan ATR1 dan ATR5 dengan penguatan per mekanisme. Arah berdiri sendiri. Nilai bukan probabilitas. Anti-kejar, ruang tersisa, wick, RR dan konflik zona disimpan. Harga entry Futures memakai open penuh berikut di dalam zona sebagai proksi. Tidak ada jaminan eksekusi. Spot native hanya BELI/WAIT. S1 adalah pullback sendiri. S2 menguji retest dengan konfirmasi volume dan alasan sederhana, terinspirasi konsep publik [Spot Signal Scanner](https://github.com/raihan-g-i-t/Spot-Signal-Scanner). Tidak menyalin implementasi atau memakai feed sentimen. Spot tidak ikut program audit.

DB OFFICE tetap di D:\ScalpRadar\database. Tabel paper_ticks di signals berisi kumpulan skor JSON zlib bersama per cutoff. paper_events berisi episode publik dan WATCH terpisah. market_observations menyimpan bar native bersama, paper_receipts menambahkan informasi route dan waktu bila tersedia. Retensi window riset dipertahankan dalam anggaran market yang ada. Periksa ukuran, status dan kesenjangan receipt sebelum analisis. Akses /api/scan?preset=experimental untuk status. Keputusan eksperimen harus sebelum 2 Januari 2027 10.00 WIB. Settlement Futures tetap berjalan sampai horizon 60 menit ditambah jeda receipt dan masa pemulihan gap 5 menit. Main tetap berjalan. Jalankan dari root setelah 11.06 WIB

    main\runtime\venv\Scripts\python.exe -m tools.paper_export database

ZIP di exports mencakup formulas, scores, native, episodes, paired dan hourly. Kandidat sebelum filter dapat bertumpang tindih. Bandingkan fixed dan adaptive pada cohort identik dan cek kelompok admitted. Gross tanpa biaya memakai hasil pasti saja, ambiguous dan unknown terpisah. Net unknown. Jangan gabungkan watch dengan signal. Jangan membuka DB riset beku untuk append.

HOME memakai START-HOME.bat dari distribusi terpisah di drive D, hanya dua alias utama. Ketik quit lalu Enter di konsol untuk drain dan pembersihan file runtime milik main/runtime/home setelah proses anak keluar normal. Ctrl+C, crash dan mati listrik tidak memicu penghapusan. Jangan memakai direktori data OFFICE sebagai runtime HOME.

## 31 Desember 2026 - Experimental directional V2 dan tracker BTC

Owner meminta uji saran Gemini pada Experimental saja. Futures tetap `scalp-01-3h` V1; Experimental `scalp-02-3h-v2`, tetap EMA/RSI/ROC + RVOL/ATR/ADX. V2 menormalisasi EMA dan ROC terhadap ATR lokal, RVOL memakai v/(1+v), impulse ATR diredam 1/max(1,impulse), ADX mendukung bias hanya jika +DI/-DI searah. Bobot dan lookback 3 jam sama. Skor V2 merupakan 50+50*bias*gain dengan kontribusi per indikator yang ekuivalen. TP 3%, SL 1,5%, AVG horizon 30m yang sama pada kedua preset untuk perbandingan adil. Skor arah bukan probabilitas, profil entry belum dikalibrasi (WAIT). Replay 42 pasangan sebelumnya: Futures V1 1 TARGET/3 STOP/38 TIMEOUT, Experimental 3h V1 1/5/36, V2 1/4/37. Tidak membuktikan edge.

Tracker memakai USDT/IDR Indodax, USDT/USD Coinbase dan BTC/USDT Binance Spot, cache 60 detik, 100 trade aktual per pair, masing-masing timestamp, perubahan dari sampel dan status freshness/offline. Ketiga sumber berhasil dibaca pada 11:31 WIB.

## 31 Desember 2026 - Lookback scalping 3 jam

Keputusan owner: 180/36/12 candle tertutup pada TF 1m/5m/15m. Bobot utama 23/22/23; sekunder RVOL 11, ATR 10, ADX 11. Periode 15m mengikuti keterbatasan 12 bar: MACD(3,7,3), EMA(3,8), RSI(6), OBV(3), ROC(5), RVOL(10), ATR(6), ADX(5). Periode 1m/5m dan perhitungan skor tidak diubah selain bobot; swing tetap memakai window 99. Dua preset lama tidak dihapus, ID versi baru mencakup window/parameter. TP/SL tetap 3%/1,5%; tidak ada aktivasi profil seleksi atau perubahan formula V2 berdasarkan hasil terbatas.

Audit aktual OFFICE read-only sekitar 05:22-11:22 WIB (6 jam hingga 11:22, nonoverlap 15m, universe crypto + XAU berdasarkan metadata yang tersedia): 5.313 pasangan matang, 939 gerakan absolut >=1%, 170 >=2%, 71 >=3%, 23 >=5%. Median maksimum gerak ke salah satu arah 0,480%, P90 1,318%. Timeout signed close mean +0,027% Futures / +0,082% Experimental, bukan +0,8-2%. Pada subset replay kausal 28 simbol (pengurutan hash tanpa pemilihan outcome), 42 observasi cocok dari tiga blok 08:30/09:00/09:30 WIB. Semua skor lama dan hasil horizon 15m cocok dengan ledger; hasil 15m tetap Futures 0/3/39 dan Experimental 0/5/37 (TARGET/STOP/TIMEOUT) sebelum/sesudah. Horizon 30m masing-masing 1/3/38 dan 1/5/36. Skor baru mengubah arah 3 dan 4 observasi, belum meningkatkan TP pada sampel ini. Rata-rata signed close 15m Futures -0,16092% -> -0,14248%; Experimental -0,27724% -> -0,29586%. Sampel hanya cek awal, bukan validasi out-of-sample. Prioritas selanjutnya deteksi kapasitas gerak 3% sebelum arah dan hindari entry terlambat; jangan menyamakan score dengan probabilitas.

## 31 Desember 2026 — Seleksi dan evaluasi compact

Pengembangan resmi di main melanjutkan 85174e5. Baca [audit dan batas validasi](../audit/ENTRY_VALIDATION.md) beserta [agregat blok lanjutan](../audit/entry_later.csv). Commit 8430b7d menghubungkan tracker USDT, de4b311 memisahkan skor dan entry, f90d928 menguji skor v2 offline, c155c30 mengevaluasi risiko dan zona, dffff69 membatasi sinyal ke koin serta menyatukan raw reading, cce12b2 dan db7a8de menambahkan Data dan memperketat tampilan entry. Gate riset masih belum layak dipromosikan. Masing-masing preset menangkap satu dari 51 gerak besar pada blok lanjutan dengan gate awal berbasis candle.

Pertahankan formulas.json dan dua DB yang ada. Tanpa profil riset, WAIT adalah hasil yang benar. Tidak ada perubahan terhadap checkout scanner yang berjalan. Saat kelak diaktifkan dengan persetujuan, skema baru menambah tabel dan kolom nullable. Siapkan backup yang lolos restore, ukur kapasitas untuk detail 30 hari dan jadwalkan uji 24 jam. Jangan menyimpulkan keuntungan dari simulasi atau menerapkan profil replay pada produksi.

## 30 Desember 2026 — Dua preset 3+3

Keputusan owner: pada profil compact, Futures memakai preset utama 3+3 dan Experimental memakai indikator pembanding. Satu collector Binance dan satu pembacaan window candle per simbol; versi preset dan hasil evaluasi independen dalam signals.sqlite3. R08 legacy tetap utuh untuk reproduksi historis tetapi compact tidak menjalankan promosi R08. Fast watcher hanya menyelesaikan event legacy yang sudah tercatat, tanpa menambah event baru. `formulas.json`: active=scalp-01 (MACD/RSI/OBV + RVOL/ATR/ADX); experimental=scalp-02 (EMA/RSI/ROC + RVOL/ATR/ADX), bobot sama 25/25/20 + 10/10/10. Eksperimental dapat dinonaktifkan dengan null. Skala 0 SHORT / 50 netral / 100 LONG, AVG tiga TF 1m/5m/15m; bukan probabilitas. Tidak ada gate entry atau TP/SL production baru; parameter evaluasi ledger tetap hipotesis. UI Futures memakai skor utama tanpa mengubah formula R8 historis; chart teknikal terpisah. 468 regression test lokal Windows selesai tanpa gagal (6 skip); perlu validasi real feed setelah restart aman, GitHub CI dan pengukuran hasil independen sebelum menyimpulkan edge.

## 29 Desember 2026

[Experimental 3+3](../../README.md#mengubah-skor-experimental) membaca cache Futures dan mengirim satu snapshot per menit melalui `/api/experimental`. Tidak ada promosi ke daftar R8 atau penulisan hasil eksperimen ke SQLite. Kontrak [tampilan MTF](MTF_SCORE_UI_20261229.md) tetap berlaku untuk event produksi. Riwayat pengujian sebelumnya tidak menilai preset ini.

[Profil VPS Linux](../VPS.md) terpisah dari HOME dan OFFICE. Untuk OFFICE lama dengan daftar file tetap, rilis perantara `5a1590ff7ef412da0e318ef37ab381febbdfe20b` memperbarui installer sebelum rilis modular. Bila menjalankan installer langsung dari source terbaru, gunakan [prosedur OFFICE](OFFICE_20261225.md) dengan SHA lengkap versi yang disetujui. Jangan memasang sebagian file dari GitHub ke folder aktif.

## 27 Desember 2026

Nama resmi: **R8 Signal Engine** (R08) dan **R8 Research Engine** (R8 Frozen). ID dan kontrak historis tetap kompatibel. Lihat [mapping](../../README.md#r8-engines).

[Audit gabungan dan hasil replay](../audit/README.md). Catatan di bawah mengikuti versi pada tanggal masing-masing.

## Latest market data audit (23 Dec 2026)
[Spot/Futures collector and RVOL audit](MARKET_DATA_2026-12-23.md). Trial-only automatic coverage/replay update; isolated main patch requires separate validation and explicit maintenance. No formula promotion.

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

- Owner correction 30 Dec: preserve original dashboard layout (Top 3, four categories, table and inspector). Both 3+3 presets share one decision time and data; compare saved outcomes by revision, matching symbol, timeframe, candle time and entry time. No formula search/new indicators. Use EXPORT.bat to export a ZIP of both presets, formula definitions and outcome summary. Potensi is a directional observation (not a validated entry); Sudah is an actual ledger TARGET.
