> **SUPERSEDED — historical evidence only.** Retained for provenance; follow the current README and knowledge index for active instructions. Old launch commands are not current deployment approval.

# Audit peluang 5% yang terlewat — 18 Desember 2026

PR #26, research only. Builds on `4e15724`. Tidak mengubah skor, R08, R12 shadow, ranking, entry/TP/SL, database, UI, atau scanner. Main tidak disentuh.

## Ekspor dan paket audit ringkas

Ekspor DETAIL tetap maksimum 96.000.000 byte, termasuk `detail/missed_moves.json` dan status pada `detail/manifest.json`. Analisis hanya memakai CSV dari ZIP yang sama setelah transaksi baca dilepas. Untuk arsip DETAIL lama maupun baru, tanpa perlu menjalankan scanner atau membaca database:

```cmd
py -3 missed_moves.py "D:\exports\scalp-radar-DETAIL-20261218-231808-140058.zip" --packet --output "D:\exports\audit-rumah.json"
```

Sesuaikan lokasi ZIP jika berbeda. File tujuan yang sudah ada tidak ditimpa. Paket JSON berisi manifest, formula audit, census, ringkasan runtime recovery (tanpa ledger per simbol/scan berulang). Kirim JSON ke chat apabila transfer ZIP tidak tersedia; simpan ZIP lengkap lokal untuk replay. Paket bukan pengganti OHLC mentah. Jika sumber arsip tidak lengkap, status `partial_sources`, bukan nol peluang.

## Metode

- Window 15/30/60 menit fixed UTC, tanpa tumpang tindih per horizon dan simbol; antar-horizon bisa memuat episode sama. Bukan exhaustive sliding windows. Semua menit harus valid, kontinu dan sudah diterima pada cutoff. Window tanpa satu pun candle tidak masuk denominator. Ukur first-touch +5% dari open pertama sebelum adverse -3%; pisahkan tie semenit dan adverse-first. HELD/FADED/BRIEF/WICK_ONLY memakai definisi move_path.
- FOCUS = crypto/gold menurut metadata terekam sebelum awal window; OTHER dan UNKNOWN terpisah. Metadata atau snapshot setelah awal tidak dipakai untuk label penyebab. 
- Cocokkan keputusan R08/R12 searah dan simbol sama pada 10 menit sebelum window hingga ketat sebelum open menit target. R12 join outcome dideduplikasi. Tidak mencocokkan alert yang baru ada pada menit target. Ini *coverage of opportunities*, bukan laba, probabilitas prediksi terkalibrasi atau recall semua peluang yang dapat ditradingkan. Harga masuk alert bisa berbeda dari open acuan.
- Rolling 24h dapat mencakup downtime dan restart. Subset steady_session membutuhkan manifest recovery dan heartbeat yang cocok, interval mulai 15 menit setelah proses launch dan berakhir paling lambat lastScanMs; bukan bukti setiap scan selama interval sukses. Hanya snapshot awal yang tersedia dipakai untuk indikasi alasan R08; bukan diagnosis kausal semua keputusan berikutnya. Fresh = snapshot dan close berumur <= 8 menit saat awal.
- First5 = touch5 - tie5 - adverseFirst. Semua first5 memiliki salah satu label before_window, during_before_touch atau missed untuk masing-masing engine. Hanya pengamatan yang berpeluang, tidak digunakan untuk decision rule.

## Bukti PC kantor (snapshot 16:42:42 WIB)

ZIP DETAIL v2 72.010.807 byte, commit scanner 3a94186. Subset **steady_session** FOCUS (bukan sesi rumah):

| Menit | Window lengkap | First5 | R08 terdeteksi | R12 terdeteksi | R08 terlewat | NO_SETUP pada snapshot awal |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 15 | 10320 | 51 | 4 | 11 | 47 | 45 |
| 30 | 5160 | 47 | 6 | 11 | 41 | 41 |
| 60 | 2064 | 39 | 3 | 17 | 36 | 36 |

Semua window subset FOCUS memiliki teknikal fresh. 17/19/19 first5 berakhir HELD. Rolling 24h first5 107/94/79, R08 match 4/6/4, R12 match 11/11/20, R08 missed 103/88/75; 50/42/35 missed memiliki snapshot stale, sehingga rolling tidak boleh dianggap gagal formula saja. R08 fixed-horizon net mean sebelumnya -0,228/-0,259/-0,218/-0,214% (5/15/30/60m): tidak ada bukti edge. R12 menangkap lebih banyak kesempatan pada sampel ini, belum bukti profit/layak promosi. Jangan melonggarkan NO_SETUP secara global; uji kandidat deteksi awal secara shadow dengan evaluasi terpisah, false positive, biaya dan walk-forward.

## Bukti PC rumah — sumber berbeda

Recovery session log bersumber dari commit bersih 3be671f, preserveHistory true. 31 scan, 16.707/24.056 kesempatan scan sukses termasuk reuse. Final 750/776 siap semua timeframe (96,65%); 26 belum cukup umur 4h. 1m WS fresh 776/776, 5m ready 776; 15m/1h ready 771. First scan after launch dari setiap 5m close: 95, 578, 750, 750; age sekitar 19-20 detik. Saturasi 750 pertama sekitar 11 menit 21 detik dari launch. REST repairs 584 requested, 1593 rows used, 0 errors. Runtime JSONL mencatat error scheduling setelah shutdown; belum ada bukti kegagalan recovery live. Ini hanya sekitar 17 menit; tidak cukup untuk bukti formula. ZIP rumah terakhir 16.086.184 byte terdaftar di Library tetapi isi belum bisa diakses pada PC kerja. Jangan menilai audit formula rumah dari log recovery atau DB+shm terpisah tanpa snapshot konsisten.

## Validasi

Lokal: 29 + 167 unittest lulus (termasuk 2 census baru, detail ZIP dan UI contracts), replay ZIP kantor lulus. Branch remote berisi pembaruan UI dan formula audit lebih baru daripada checkout lokal; CI branch tetap menjadi verifikasi integrasi. 
