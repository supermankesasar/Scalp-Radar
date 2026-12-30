# Dua preset 3+3 dan uji S/R

Audit 30 Desember 2026. Acuan sebelum perubahan adalah `f4969c9` di main. Pengujian berlangsung di checkout terpisah. Tidak ada perubahan pada `formulas.json`, parameter produksi, histori aktif, launcher, atau retensi.

## Keputusan dan alur data

- `StreamEngine` mengumpulkan candle Futures. `minute_research_loop` mengarsipkan candle, menyelesaikan observasi jatuh tempo, lalu menjalankan `refresh_experimental`. Satu konfigurasi, satu waktu keputusan dan satu jendela berisi 99 candle tertutup berurutan per simbol dan timeframe dipakai bersama.
- `scanner/experimental.py` memvalidasi dua preset secara terpisah. `scan_math.py` menyimpan pembacaan per ID dan periode selama pemrosesan satu jendela saja. Normalisasi, bias arah, dan poin dihitung untuk tiap preset. Penggantian indikator yang sudah tersedia cukup di JSON. Untuk indikator baru, tetapkan jumlah periode di `PERIODS`, rumus mentah di `indicator_value` dan normalisasi di `experimental_values`. Uji dan naikkan revisi skor bila makna perhitungan berubah.
- `scalp-01-ac25c4f923` memakai MACD 5/13/4, RSI 14, OBV flow 3. `scalp-02-643b62222e` memakai selisih EMA 9/21, RSI 14, ROC 5. Bobot utama keduanya 25, 25, 20. RVOL 20, ATR Wilder 14 dan ADX 14 masing-masing berbobot 10. Skor 0 menunjukkan bias SHORT maksimum, 50 netral, 100 bias LONG maksimum. AVG adalah rata-rata aritmetika tiga skor sebelum pembulatan. Skor tidak mengukur peluang sukses.
- Compact menjalankan 1m/5m/15m. Fungsi `score(..., frames=SWING_FRAMES)` menerima 15m/1h/4h dari pemanggil yang sudah memilih sumber data. Profil ini belum menjalankan evaluasi Swing atau Spot kontinu. Spot memerlukan candle Spot sendiri. Alur R8 lama hanya menyelesaikan event yang sudah tercatat.
- `scanner/screening_history.py` menyimpan satu hasil per revisi, simbol, timeframe dan waktu tutup. Top 3 dan Potensi menggunakan jarak AVG dari 50. Sudah berasal dari TARGET simulasi AVG dalam jendela enam jam. Observasi historis dan rincian skor terkini diberi label terpisah. Tidak ada order.

Graphify memetakan 185 berkas kode dan 3 dokumen aktif pada acuan awal. Dari 2.374 simpul dan 6.230 relasi, pusat utama adalah StreamEngine, SignalStore dan MarketArchive. Pemeriksaan ekstraksi menandai 1.237 relasi dengan simpul tujuan atau asal tak terpetakan, 7 relasi ke diri sendiri dan 940 relasi yang digabung dalam graf tak berarah. Keputusan di atas diperiksa terhadap pemanggil, source dan tes. Graf tidak membuktikan bahwa modul tanpa relasi sudah tidak dipakai.

## Temuan yang dapat direproduksi

| Pemeriksaan | Sebelum | Sesudah |
|---|---|---|
| Panggilan RSI, RVOL, ATR, ADX untuk satu simbol pada dua preset | Masing-masing 6 kali | Masing-masing 3 kali, satu per timeframe |
| Mode terbatas | Pemilihan 10 teratas sebelum filter bisa menghilangkan simbol yang relevan | Filter simbol mendahului pemeringkatan dan hitungan siap |
| Fixture dengan waktu keputusan atau horizon berbeda | 12 pasangan | 3 pasangan persis |
| Tab Experimental | Daftar tersendiri dan riwayat API selalu Futures | Komponen bersama, preset dan riwayat terpisah, respons lama diabaikan |
| Ekspor | Batas ukuran tidak diterapkan dan transaksi baca panjang | Snapshot sementara, pembagian pada batas baris, header berulang, batas 100.000.000 byte |

Pada contoh respons berisi 775 simbol dari replay lokal, serialisasi rapat 1.487.674 byte menjadi 232.050 byte dengan gzip tingkat 1. Ini ukuran satu payload. Kebutuhan CPU, RAM, disk dan jaringan VPS 24 jam tetap perlu diukur.

## Kebijakan riset sr-v1

S/R merupakan fungsi terpisah di `scan_math.price_zones`. Hanya puncak atau lembah yang lebih ekstrem dari dua candle di kiri dan dua candle **yang sudah tutup** di kanan yang masuk. Tidak ada pivot dari dua candle terbaru. Ambil low di bawah acuan untuk support, high di atas acuan untuk resistance. Kelompokkan dari yang paling dekat dengan lebar maksimum 0,35 ATR(14) timeframe tengah. Pusat zona adalah rata-rata harga minimal dua pivot. Ambil maksimal tiga zona terdekat per sisi.

Kekuatan menghitung pivot, termasuk yang muncul di timeframe berbeda pada pergerakan sama. Angka tersebut tidak menunjukkan jumlah pengujian independen. Panel menampilkan timeframe asal dan jarak terhadap harga snapshot atau close terbaru yang diberi label. Garis hanya muncul pada jendela grafik terbaru.

Untuk riset Scalping, bekukan S1/R1 terhadap close 1m yang diketahui saat observasi. LONG memakai R1 sebagai target dan S1 sebagai stop. SHORT menukarnya. Jarak stop minimal 0,5 ATR 5m, jarak target minimal sebesar jarak stop dan maksimal 4 ATR. Periksa syarat pada harga acuan dan open 1m pertama setelah keputusan. Tidak ada pencarian level baru setelah entry. `NO_SETUP` berarti zona atau jarak tidak memadai. `ENTRY_GAP` berarti harga masuk membatalkan rencana. Semua ambang adalah hipotesis.

Evaluasi tetap 3%/1,5% berjalan pada horizon 1/5/15 menit sesuai timeframe dan 15 menit untuk AVG. Kedua kebijakan membaca candle native 1m yang sama. Sentuhan pertama menentukan TARGET atau STOP. Jika kedua batas tersentuh dalam satu candle pertama yang mengenai batas, hasilnya AMBIGUOUS. TIMEOUT berarti tidak ada sentuhan. Setelah jeda toleransi satu jam, data tidak lengkap menjadi UNOBSERVED. Tidak ada pemotongan histori atau pengisian S/R secara retrospektif pada database aktif.

## Membaca ekspor

| Berkas | Penggunaan |
|---|---|
| `formulas.csv` | Gabungkan `id` dengan `revision` untuk urutan indikator dan kebijakan |
| `coverage.csv` | Jumlah simbol, yang punya skor dan yang belum tersedia per keputusan baru. Tidak tersedia untuk skema lama |
| `screening_results.csv` | Skor, arah UP/LONG dan DOWN/SHORT, waktu Unix ms, poin dan nilai mentah berurutan sesuai preset untuk tiap TF. AVG memakai ketiga TF tertutup. Entry, TP dan SL tetap diturunkan dari harga masuk dan parameter revisi. `sr_tp`, `sr_sl`, `sr_atr` dan `sr_state` milik kebijakan riset |
| `summary.csv` | Hitungan per versi, timeframe, horizon, arah, batas bawah rentang skor 10 poin dan status. Rentang terakhir mencakup 100 |
| `matched_summary.csv` | Pasangan dengan simbol, timeframe, candle, waktu keputusan, awal dan akhir horizon identik. `matched_count` mencakup semua status. `valid_pairs` mensyaratkan kedua hasil tetap TARGET, STOP atau TIMEOUT |

`return_pct`, MFE dan MAE mengikuti arah sepanjang horizon, terpisah dari sentuhan pertama. High dan low direkonstruksi dari ekstrem persentase itu. Fee, slippage dan eksekusi tidak disimulasikan. PENDING, AMBIGUOUS, NEUTRAL dan UNOBSERVED tidak dihitung sebagai kalah. Untuk membandingkan S/R pada sampel identik, saring kedua status S/R juga. Kolom baru pada histori lama tetap kosong.

`aligned_nonoverlap_pairs` hanya menghitung pasangan valid yang tutup pada kelipatan horizon UTC dan masuk tepat pada menit berikutnya. Ini menghindari jendela tumpang tindih per simbol, timeframe dan pasangan revisi. Rata-rata return pada CSV tetap memakai semua pasangan valid. Hitung ulang return dari baris terpilih untuk estimasi tanpa tumpang tindih. Jangan gabungkan timeframe atau menganggap koin pada waktu yang sama independen.

## Hasil observasi lokal

Ekspor pertama dari histori pra-aktivasi menghasilkan 231.410 pasangan AVG, 223.274 valid dan 8.209 valid sejajar tanpa tumpang tindih per simbol. Angka berikut memakai kelompok terakhir dan kebijakan tetap.

| Preset | Target | Stop | Timeout |
|---|---:|---:|---:|
| Futures | 90 | 278 | 7.841 |
| Experimental | 84 | 286 | 7.839 |

Replay terpisah memakai tiga penutupan 15m pada 30 Desember 2026 pukul 14.30, 14.45 dan 15.00 UTC. Ambil candle berwaktu penerimaan paling lambat saat observasi tersimpan, lalu periksa kesamaan AVG sampai lima desimal. Seluruh 1.652 skor pada 826 pasangan cocok. Evaluasi hanya pada horizon dengan hasil tetap yang dapat direproduksi.

| Preset | Tanpa setup | Gap entry | Layak | Target S/R | Stop S/R | Timeout S/R | Tetap pada sampel layak |
|---|---:|---:|---:|---:|---:|---:|---|
| Futures | 745 | 41 | 40 | 9 | 16 | 15 | 1 stop, 39 timeout |
| Experimental | 741 | 46 | 39 | 8 | 15 | 16 | 1 stop, 38 timeout |

Sampel layak S/R berbeda antarpreset. Ini uji mekanisme selama tiga waktu pasar dan tidak membuktikan keunggulan. Sentuhan lebih sering juga bisa berasal dari target yang lebih dekat.

## Urutan lanjut

1. Sebelum aktivasi, buat cadangan terverifikasi dan jadwalkan restart dengan persetujuan pemilik. Saat pertama dibuka, ledger menambah kolom nullable dan tabel cakupan pada signals.sqlite3. Tidak perlu reset atau inisialisasi ulang.
2. Ukur durasi siklus, persentase simbol siap, pemulihan koneksi, antrean pending, pertumbuhan signals.sqlite3 dan ruang sementara ekspor. Anggaran 2 GB hanya untuk market.sqlite3 beserta journal. Histori hasil terus tumbuh. Uji 24 jam di VPS dibutuhkan sebelum menyatakan kapasitas memadai.
3. Kunci dua preset dan dua kebijakan. Uji periode waktu baru lintas kondisi pasar dengan biaya, slippage, cakupan dan ketidakpastian per blok waktu. Tunda ML dan perubahan produksi sampai manfaat tambahan bisa diukur pada periode yang belum dipakai untuk optimasi.

## Verifikasi sebelum aktivasi

- Windows, Python 3.12 dengan requirements-ci.txt, 490 tes lulus tanpa skip. Node menjalankan 13 tes dan 64 kasus paritas terpisah. Smoke HTTP memakai server lokal dengan transport fixture.
- Edge dan Playwright menguji navigasi, kategori, isolasi antar-tab, tiga skor, riwayat melalui API, detail, garis S/R dan collapse pada 320, 390, 768, 1024, 1366, 1440 dan 1920 px. Pemeriksaan visual juga memakai snapshot lokal terpisah tanpa memasukkan ticker atau arus transaksi buatan.
- EXPORT.bat lulus di direktori sementara drive D dengan fixture. Uji pemecahan memakai batas lebih kecil. Ekspor akhir Python dari histori aktual lewat mode baca-saja menghasilkan satu ZIP 94.007.401 byte dan lolos pemeriksaan CRC. Jumlah pasangan di atas berasal dari ekspor pertama selama scanner masih mengumpulkan observasi.
- Migrasi skema dan restart diuji pada fixture. Versi baru belum dijalankan terhadap pasangan database aktif. Belum ada validasi live pasca-restart, pengujian VPS 24 jam atau bukti keuntungan.
