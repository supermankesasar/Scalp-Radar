# Validasi entry Scalp Radar · 31 Desember 2026

**Keputusan** — pertahankan kedua preset dan batas minimum pergerakan harga 3%. Jangan aktifkan profil seleksi ini. Pada periode lanjutan, masing-masing kontrol hanya menangkap 1 dari 51 gerakan ≥3% dengan seleksi awal. Satu target atau satu stop pada sampel sekecil ini tidak cukup untuk memilih pemenang. AVG menunjukkan bias indikator 0–100. Tidak ada estimasi probabilitas, order, ML atau perubahan dalam `formulas.json`.

Pekerjaan melanjutkan `85174e5` di atas `f4969c9` melalui fast-forward lokal di checkout terisolasi. Rujukan lama di [audit 3+3](COMPACT_3PLUS3.md) tetap berlaku untuk kondisi sebelum perubahan. Graphify membantu melacak `minute_research_loop → refresh_experimental → snapshot_pair → ScreeningHistory`. Graf lama memiliki relasi tak terpetakan. Alur dan perubahan berikut diperiksa pada source, tes dan replay.

## P0 · SEBAGIAN

**Mekanisme selesai.** [Seleksi dan lifecycle](../../scanner/episodes.py), [ledger](../../scanner/screening_history.py) serta [dashboard](../../scanner/experimental.py) memisahkan observasi, arah, dan kelayakan. Arah berasal dari sisi AVG terhadap 50. Setiap TF harus searah, momentum 15m harus mendukung arah, candle terakhir harus berasal dari menit keputusan dan quote maksimal berusia 10 detik sesuai cache harga stream. Umur quote diperiksa lagi setelah komputasi. Skor dan alasan tetap tersimpan walau WAIT. Tanpa profil riset yang cocok, panel tidak mengisi Top 3. Daftar Sudah dan hitungan Experimental tetap menampilkan simulasi baseline berlabel.

**Hipotesis.** Empat ambang menggunakan median blok pelatihan. Futures dan Experimental masing-masing membutuhkan kekuatan |AVG−50| minimal 7,271 dan 7,629, momentum searah dalam unit ATR minimal 0,473 dan 0,276 (lihat profil hasil perhitungan untuk presisi). RVOL 5m median 0,618 dan ATR 5m median 0,324% dipakai bersama. Estimasi pergerakan memakai median antarblok dari median MFE/ATR di kelompok arah, tren 1 jam, volume, volatilitas, momentum yang sama. Skala dikembalikan ke persen melalui ATR saat keputusan. Perlu minimal dua blok untuk melihat variasi. Pilihan median, pengelompokan dan syarat minimum ini adalah hipotesis yang dapat gagal. Tidak ada pencarian ambang pada holdout.

**Episode.** Saat syarat pertama kali terpenuhi, simpan sisi, keputusan, versi skor dan profil, skor per TF, level struktural, target dan stop persen. Latch persisten mencegah episode berulang pada setup yang sama, termasuk setelah restart. Quote putus tidak otomatis mengakhiri setup. Acuan merupakan open native 1m pertama sesudah keputusan, sehingga baru tersedia setelah candle pertamanya diterima. Level harga mengikuti acuan itu. Fresh berakhir 15 menit sejak keputusan. Kedaluwarsa melarang entry baru tetapi tidak menghentikan penelitian. Checkpoint 5/15/30 menit dari entry, sentuhan pertama, recovery sesudah STOP, dan kolom kelanjutan 60 menit terpisah. STOP yang pulih tetap STOP. Dua batas pada candle pertama yang sama berarti AMBIGUOUS. Jeda data tetap PENDING lalu UNOBSERVED setelah toleransi 60 menit. TIMEOUT menunjukkan tidak ada sentuhan, signed close dapat positif atau negatif. MAE sampai exit TARGET disimpan sebagai batas jika urutan intrabar tidak diketahui. Untuk STOP diasumsikan keluar tepat di ambang. MAE horizon memakai semua candle. Swing dan Spot tidak diubah atau diisi menggunakan candle Futures.

### Cakupan dan waktu

- Baseline awal lintas universe lama, 8.209 pasangan AVG valid pada grid 15 menit. Futures 90 TARGET / 278 STOP / 7.841 TIMEOUT. Experimental 84 / 286 / 7.839. Itu observasi skor. Jangan pakai sebagai denominator performa entry.
- Tanggal 30 Desember UTC. Sampel pertama pukul 13.00–16.30, tiap 30 menit. Futures 3.185 dan Experimental 3.331 observasi, 3.185 cocok, 146 hanya Experimental. Setelah klasifikasi metadata tersisa 2.260 pasangan koin. Latih empat blok sampai 14.30 (861), pisahkan 15.00 (168), uji 15.30/16.00/16.30 (1.231). Profil dibekukan sebelum pengamatan lanjutan. SHA256 JSON `e75f88183a50e3f0eb1f3371b7dadf9bdb9043d855f42775bc87931e7725eb73`.
- Lanjutan 17.30/18.00/18.30. Futures 2.010 dan Experimental 2.137, 2.010 cocok, 127 hanya Experimental. Tersisa 1.431 pasangan koin (513/405/513), sekitar 92,6% dari 515 × 3 potensi jendela. Tepat pukul 17.30.26 sebanyak 1.500 skor disalin baca-saja sebelum entry. Seluruh waktu, skor, arah dan horizon tersebut identik ketika diperiksa kembali setelah matur. Dua blok berikutnya diperoleh dari arsip setelah matur. Ini validasi waktu maju atas data kontrol dengan profil terkunci. Belum ada episode live dari kode baru.
- Pencocokan persis simbol, candle, waktu observasi, entry dan jatuh tempo. Gunakan 99 candle native yang sudah diterima saat keputusan per TF, hasil native 1m utuh, AVG cocok hingga 5 desimal, entry dan baseline 15 menit cocok. Tidak ada mismatch pada 3.691 pasangan koin. Tidak ada tumpang tindih 30 menit per simbol. Koin dalam blok bisa bergerak bersama. Jendela ini tidak membuktikan jumlah episode independen karena histori lama tidak menyimpan latch, quote saat keputusan atau snapshot universe tiap menit. Penyaringan metadata Binance satu waktu dapat menimbulkan bias seleksi historis. Replay mengabaikan syarat quote yang tidak dapat diuji dan karenanya tidak boleh disebut sinyal siap dipublikasikan.

### Hasil koin pada sampel identik

Urutan angka pada tabel adalah TARGET / STOP / TIMEOUT / AMBIGUOUS. Fixed memakai 3% dan 1,5%. Kolom seleksi awal memakai fixed 30 menit setelah filter, sebelum pemeriksaan stop dinamis. Gerak besar adalah high atau low menyentuh 3% dalam 30 menit. Terdeteksi berarti arah yang lolos juga menyentuh 3%, terlepas dari urutan stop. Recall mengukur cakupan arah.

| Periode · preset | Fixed 15m | Fixed 30m | Lolos awal · hasil | Terdeteksi / besar | Terlewat | Dinamis |
|---|---|---|---|---|---|---|
| Uji · Futures | 16/44/1170/1 | 33/83/1114/1 | 6 · 0/5/0/1 | 3/60 | 57 | 0 |
| Uji · Experimental | 17/50/1163/1 | 33/87/1110/1 | 6 · 1/4/0/1 | 2/60 | 58 | 2 STOP |
| Lanjutan · Futures | 20/35/1376/0 | 35/75/1321/0 | 2 · 1/1/0/0 | 1/51 | 50 | 1 STOP |
| Lanjutan · Experimental | 16/42/1373/0 | 30/77/1324/0 | 3 · 1/1/1/0 | 1/51 | 50 | 1 TIMEOUT |

Pada lanjutan, return close searah / MFE / MAE rata-rata seluruh jendela fixed 30m masing-masing +0,113% / 0,722% / −0,506% dan +0,239% / 0,777% / −0,451%. Median sentuhan target keduanya menit 15. Tiga dan dua stop kemudian menyentuh target. Proporsi TARGET fixed antarblok berkisar 1,48–3,12% dan 1,23–2,92%. Tiga blok tidak cukup untuk interval keyakinan yang andal. Tidak ada perhitungan fee, slippage atau hasil eksekusi. Gross close di menit 30 tetap mencakup pergerakan setelah stop.

Pada lanjutan, 1.429 dan 1.428 kandidat ditolak sebelum pemeriksaan struktur. Estimasi di bawah 3% tercatat 1.402/1.401 kali, TF tidak selaras 877/618, volume rendah 730/730, momentum lemah 713/848, arah lemah 745/406, ATR rendah 433/433. Satu baris dapat memiliki beberapa alasan. Batas paling membatasi adalah forecast. Menghapus kandidat lebih banyak tidak membuktikan perbaikan kualitas.

[Agregat uji](entry_held.csv) dan [agregat lanjutan](entry_later.csv) memuat tiap formula, arah, tren koin, blok Unix ms, ATR, alasan, recovery, MFE, MAE dan waktu sentuhan. Subset saling tumpang tindih. Kolom tanpa prefiks memakai fixed 30 menit. Baris 1m/5m/15m memakai arah masing-masing TF pada entry dan horizon 30m yang sama. Seleksi hanya untuk AVG. Kolom old = fixed 15m, sr = sr-v1 30m, dynamic = rencana dinamis 30m. Kolom kosong berarti metrik tidak berlaku.

### USDT Tracker · SELESAI

Commit `8430b7d` menggunakan perdagangan pair langsung di [Indodax](https://indodax.com/trade/USDTIDR) dan [Coinbase Exchange](https://exchange.coinbase.com/trade/USDT-USD). Kontrak sumber tersedia di [Indodax Public REST](https://github.com/btcid/indodax-official-api-docs/blob/master/Public-RestAPI.md) dan [Coinbase product trades](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-trades). Cache per proses 60 detik, pembacaan sesuai permintaan, maksimal 100 transaksi terbaru per pair. Grafik dan perubahan memakai transaksi pertama hingga terakhir dalam sampel. STALE setelah 180 detik dari transaksi, OFFLINE mempertahankan waktu asli atau kosong bila belum tersedia. Verifikasi Edge di 1.504 dan 390 px pada 31 Desember WIB menghasilkan IDR 18.546 pukul 02.35.08 (−0,00539%, 61 menit) dan USD 0,99883 pukul 02.35.03 (0%, 4 menit). Putus sumber disimulasikan terpisah. Keduanya berubah OFFLINE tanpa mengganti harga atau waktu.

## P1 · SEBAGIAN

Commit `f90d928` mempertahankan enam slot, urutan bobot 25/25/20 dan 10/10/10, serta AVG tiga TF. [research_frame](../../scan_math.py) hanya dipanggil oleh replay. Nama versi adalah versi kontrol dengan akhiran `-v2`. Perubahan digabung dalam satu hipotesis, sehingga efek setiap komponen belum terisolasi.

| Gemini | Status | Hasil |
|---|---|---|
| 2.1 | SELESAI untuk uji mekanisme | Kontrol menjepit RVOL ≥1 dan ADX ≥25, sehingga bias maksimal masih bisa memberi 85 saat dukungan nol. V2 memakai v/(1+v) untuk RVOL dan v/(25+v) untuk ADX. Rata-rata dukungan berbobot mengalikan bias. Dukungan nol menghasilkan 50. |
| 2.2 | SEBAGIAN | Selisih EMA dan MACD dalam ATR lokal, ROC dalam ATR persen × akar periode. Asumsi skala akar waktu masih perlu diuji. Dua contoh 0,5 ATR memberi hasil sama. P10–P90 AVG Futures lanjutan menyempit 34,28–59,47 menjadi 43,54–53,18. Distribusi tiap TF dan kelompok volatilitas ada di CSV. |
| 2.3 | SEBAGIAN | Kontrol memberi dukungan maksimal setelah impuls satu ATR. Di 146 observasi dengan impuls 5m ≥1 ATR, Futures 2 TARGET/10 STOP, dibanding 33/65 pada 1.285 lainnya. V2 meredam ekstensi tanpa menambah poin momentum. Efek wick dan retest tersendiri belum terisolasi. |
| 2.4 | SEBAGIAN | ADX kontrol tidak berarah. Pada V2, +DI/−DI hanya mengizinkan dukungan ADX saat searah bias. Tidak ada suara arah tambahan. Belum ada uji komponen tunggal. |
| 2.5 | SEBAGIAN | Taker imbalance tiga candle mengganti slot OBV di V2 Futures. Pada 1.431 sampel perubahan absolut median vs satu bar sebelumnya 0,140 dibanding 0,419 untuk OBV, pembalikan tanda 444 vs 483. Lebih halus belum membuktikan daya prediksi. |
| 2.6 | SEBAGIAN | Gate terpisah dari skor. Pada lanjutan, V2 Futures lolos awal 3 dengan 2 TARGET dan 1 STOP, V2 Experimental 3 dengan 1 TARGET, 1 STOP, 1 TIMEOUT. Belum cukup untuk promosi. |

## P2 · SEBAGIAN

Commit `c155c30` memindahkan S/R ke setelah seleksi awal. Satu hasil lokal per simbol dan cutoff tiga TF Futures dipakai bersama. Detail menghitung sesuai permintaan dari cache harga/candle. Belum ada cache persisten antar-klik. Zona memakai pivot terkonfirmasi dua candle kanan dan kiri, kelompok maksimal 0,35 ATR, jumlah pivot, sumber TF dan waktu konfirmasi terakhir. Tidak ada bobot ketujuh.

Pada sampel lanjutan, sr-v1 lolos aturan zona dan gap pada 81 Futures (18/36/27) dan 67 Experimental (23/15/29). Fixed 30m pada baris identik menghasilkan 3/2/76 dan 2/1/64. Target sr-v1 sering lebih dekat dari 3%, sehingga hanya dipakai sebagai kontrol. Dari kedua preset hanya satu baris Experimental memenuhi ketiga kebijakan. Fixed dan sr-v1 TARGET, dinamis TIMEOUT. Tidak cukup untuk menyimpulkan metode terbaik.

TP dinamis mengikuti forecast, hambatan S/R ditandai. SHORT dengan estimasi 4% tidak dinaikkan ke support 8%. LONG dengan estimasi 2% tetap WAIT. Stop mempertimbangkan ATR dan jarak invalidasi plus P90 wick, atau P90 MAE bila struktur tidak ada. Risiko dihitung dari semua hasil dalam kelompok, minimal 10 sampel untuk desil deskriptif. Stop yang lebih lebar dari target ditolak. Rentang median antarblok menunjukkan variasi estimasi. P90 bukan batas kerugian. Dua kandidat dinamis lanjutan mendapat estimasi MAE P90 9,92% (n=58) dan 6,23% (n=52), melebihi TP 4,60% dan 4,31%. Struktur menghasilkan stop lebih sempit. Ini risiko yang perlu diuji sebelum penggunaan.

## P3 · SEBAGIAN

Commit `dffff69` memakai klasifikasi positif exchangeInfo untuk compact. Hanya TRADING, PERPETUAL, USDT, COIN dan subtipe Crypto. Metadata aktual memuat 515 koin, 258 TradFi dan 2 indeks dari 775 perpetual. Saat refresh gagal, pertahankan daftar valid terakhir dalam proses. Tanpa metadata awal yang valid, jangan asumsikan suatu instrumen adalah koin. Histori lama tidak dihapus.

### Pengukuran

Scanner lama PID 17096, baca-saja, 30 Desember 17.24.48–19.35.57 UTC. CPU naik sekitar 4.674 detik selama 7.869 detik atau 59,4% satu inti rata-rata. RSS 1.930→2.129 MB desimal. Koneksi online 64 di kedua ujung, antrean recovery 14→14, fresh 1m 547→548 dari 775. Skor siap 730/774 → 673/697 (Futures/Experimental). Selisih timestamp observasi dan keputusan 6,85→8,97 detik. Pending 29.402→29.607 termasuk horizon belum jatuh tempo. Dua sampel terakhir berjarak 11,4 menit sama-sama mencatat 635 disconnect kumulatif. Itu tidak mengukur waktu pemulihan tiap gangguan.

Jumlah hasil bertambah 428.994, ukuran halaman signals bertambah 154,2 MB, sekitar 360 byte per observasi dan 1,69 GB/hari bila laju bertahan. Proyeksi kasar 30 hari sekitar 51 GB untuk kode aktif lama. Market berakhir sekitar 328 MB dengan batas yang sudah ada 2 GB termasuk ruang journal. Dua database tetap langsung di `D:/ScalpRadar/database`. Tidak ada database ketiga.

Replay satu penutupan 16.30 UTC, empat putaran per proses, median wall dan CPU untuk snapshot bersama. RSS proses mencakup cache replay. Database fixture kosong diisi sekali dengan observasi pending. Temp SQLite diukur sesudah materialisasi dan indeks melalui jumlah halaman. Ukuran ini belum mencakup puncak sort, ZIP atau ruang journal.

| Versi | Simbol siap | Wall / CPU detik | RSS MB | Byte/observasi | Temp byte | ZIP byte |
|---|---:|---:|---:|---:|---:|---:|
| 85174e5 | 685 | 1,954 / 1,954 | 298 | 543,4 | 2.097.152 | 447.717 |
| Revisi, simbol sama | 685 | 1,926 / 1,922 | 298 | 538,2 | 2.224.128 | 464.801 |
| Revisi, subset koin | 475 | 1,400 / 1,383 | 220 | 544,3 | 1.576.960 | 325.688 |

Pada 5.480 observasi, tabel hasil turun dari 1.630.208 ke 1.015.808 byte, tetapi reading bersama menambah 446.464 byte, input 57.344 byte, dan tiga indeks hasil tetap 1.331.200 byte. Total fixture 2.977.792→2.949.120 byte. Tidak ada bukti penghematan besar. Replay belum mengukur loop penuh, beban penyelesaian grid, retensi beberapa hari, atau reconnect setelah aktivasi. Peningkatan kecepatan utama berasal dari mengecilkan universe.

### Provenance dan ekspor

Pembacaan 12 slot menjadi 8 nilai unik per frame yang dibagi. Kunci indikator memakai ID dan periode. Saat satu preset tidak siap atau frame data baru diterima setelah cutoff, ada fallback penyimpanan biasa. Poin per formula dipertahankan. Ekspor mengembalikan nilai sesuai urutan slot. `entry_inputs` memuat input bersama, `entry_windows` menyimpan OHLC untuk grid non-overlap, `entry_profiles` menyimpan parameter, `entry_episodes` menyimpan rencana dan hasil. Data yang tidak pernah direkam sebelumnya tidak diisi ulang. Jalur native di luar grid dan episode belum disimpan lengkap setelah eviction.

`EXPORT.bat` tetap membatasi ZIP 100.000.000 byte per bagian dengan header berulang dan pemeriksaan CRC. Untuk salinan arsip detail lebih tua dari 30 hari, CLI yang sama menerima `--archive-30d` pada output ZIP. Tidak ada penghapusan atau rotasi otomatis. Uji batas usia pada fixture dan verifikasi CRC sudah lulus. Kebijakan pemindahan atau pembersihan aktif masih memerlukan uji pemulihan dan persetujuan.

## P4 · SELESAI untuk antarmuka

Commit `cce12b2` dan `db7a8de`. Tab Data menampilkan riwayat episode, performa, missed opportunity dan arah gerak satu jam per koin. Periode enam jam untuk versi dan profil terpilih. Riwayat menampilkan maksimal 100 episode terakhir. Performa episode dan grid recall memiliki denominator berbeda. Tampilan Futures dan Experimental menggunakan komponen yang sama. Inspector membedakan snapshot keputusan, harga terkini dan hasil. Badge HIGH POTENTIAL khusus target >10% selama fresh. Tidak ada episode buatan atau data replay di antarmuka produksi.

## P5 · SEBAGIAN

Reproduksi dari root menggunakan database salinan atau sumber baca-saja dan metadata Binance yang disimpan sesuai waktu pengamatan. Berkas mentah dan profil hasil perhitungan hanya lokal. Gunakan nama output baru agar tidak menimpa sampel awal.

```text
python -m research.entry_audit sample.jsonl.gz held --capture D:/ScalpRadar/database --metadata exchange.json
python -m research.entry_audit next.jsonl.gz later --capture D:/ScalpRadar/database --metadata exchange.json --reference held.json
```

Ambil sampel kedua setelah blok uji baru tersedia. CLI menghasilkan CSV observasi, CSV kelompok dan JSON profil. File JSON tidak dibaca otomatis oleh scanner. `SCANNER_RESEARCH_PROFILE` tetap tidak disetel. Pengujian Windows lokal meliputi 502 tes Python, 13 tes Node, 64 kasus paritas, smoke HTTP, migrasi, restart fixture, arsip dan EXPORT.bat pada direktori terisolasi. Edge/Playwright memakai fixture di 320, 390, 768, 1024, 1366, 1440 dan 1920 px. Verifikasi tracker menggunakan sumber aktual dan simulasi outage. Hasil CI untuk commit akhir tersedia di [GitHub Actions](https://github.com/supermankesasar/Scalp-Radar/actions/workflows/r07-offline.yml).

**Langkah berikutnya berdasarkan prioritas**

1. Uji terisolasi 24 jam pada environment yang disetujui dengan profil riset nonaktif. Catat p50/p95 waktu siklus, RSS, pertumbuhan tiap tabel, lag, antrean jatuh tempo, kegagalan koneksi dan uji pemulihan arsip. Risiko kapasitas dan hilangnya observasi lebih mendesak daripada menambah indikator.
2. Kunci hipotesis baru sebelum periode berbeda. Ukur recall dari seluruh gerakan koin, peran veto stop, wick/retest, dan kapasitas target per rezim. Bandingkan satu perubahan per uji dengan profil sebelumnya. Gunakan blok hari independen untuk menilai ketidakpastian. Tunda promosi dan ML.
3. Pertimbangkan rotasi arsip dan pengurangan indeks hanya setelah biaya kueri dan restore terbukti pada volume riil. Deploy, perubahan formula dan restart scanner aktif merupakan keputusan tersendiri.
