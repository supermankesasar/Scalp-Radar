# Scalp Radar

Satu scanner Binance USDⓈ-M. Launcher Windows **START.bat** memakai profil compact dengan engine 3+3 sebagai skor utama **Futures**. Tab **Experimental** memakai mesin dan candle yang sama, tetapi preset pembanding berbeda. R8 tetap tersedia untuk riset historis, bukan ranking compact. Pada profil Fresh, skor dan hasilnya tersimpan terpisah dari data pasar.

[Audit dua preset dan uji S/R](docs/audit/COMPACT_3PLUS3.md) · [Ubah formula](formulas.json) · [Panduan Windows](docs/README-START.txt) · [Persiapan VPS](docs/VPS.md) · [Handoff](docs/knowledge/CURRENT_HANDOFF.md) · [Audit dan hasil riset](docs/audit/README.md)

Universe compact: seluruh kontrak perpetual USDT Binance yang terverifikasi sebagai crypto, ditambah **XAUUSDT** saja. Saham, indeks, dan kontrak TradFi lain tidak masuk kolektor/scanner; histori lama tidak dihapus. Audit historis crypto-only tetap memakai universe semula.

## Peta kode

| Kebutuhan | Lokasi |
|---|---|
| Ganti indikator, periode, bobot atau kombinasi aktif | [formulas.json](formulas.json) |
| Lihat perhitungan indikator | [scan_math.py](scan_math.py) |
| Ikuti alur scanner | [app.py](app.py) menerima data, [scanner/experimental.py](scanner/experimental.py) mengevaluasi dua preset, [scanner/screening_history.py](scanner/screening_history.py) menyimpan hasil |
| Cek data dan proses streaming | [stream_engine.py](stream_engine.py), [scanner/](scanner/) dan [market_archive.py](market_archive.py) |
| Lihat aturan produksi dan pembanding historis | [filters/](filters/) |
| Cek hitungan Experimental | [scanner/experimental.py](scanner/experimental.py) |
| Menjalankan studi offline | [research/](research/) |
| Launcher, paket, update dan pemulihan | [tools/](tools/), [local_runner.py](local_runner.py) dan [office_release.py](office_release.py) |
| Dashboard | [index.html](index.html) dan [ui.js](ui.js) |
| Tes, prosedur dan riwayat | [tests/](tests/), [docs/](docs/) dan [archive/](archive/) |

## Mulai dari nol (Fresh)

Gunakan **START.bat** di `D:\ScalpRadar` setelah scanner lama dihentikan. Ini satu-satunya launcher normal Windows. Profil compact membuat pasangan database langsung di `database/` jika direktori kosong, atau membuka pasangan yang sudah valid. Jika ada database legacy atau pasangan lama di `database/fresh/`, jangan menimpa data; pindahkan/migrasikan secara terpisah setelah verifikasi. VPS menggunakan profil compact yang sama, lihat [panduan VPS](docs/VPS.md).

| Database | Isi |
|---|---|
| market.sqlite3 | Candle Binance native yang sudah tutup: 1m, 5m, 15m, 1h, 4h; rolling cache dengan total anggaran 2 GB (file utama dibatasi sekitar 0,98 GB, sisanya cadangan rollback journal). |
| signals.sqlite3 | Riwayat R8 lama, skor utama Futures dan Experimental per 1m/5m/15m/AVG, versi formula, kontribusi 6 indikator, dan hasil evaluasi. Tidak dipotong otomatis. |

Fresh menghentikan pencatatan research R10/R11/R12, Spot flow dan arsip derivatif lama; tab dan tampilan tetap sama. Tidak ada pengambilan REST tambahan demi pencatatan Experimental. Satu scanner, satu sumber candle. Jika candle belum lengkap, tidak ada skor palsu.

Kedua preset aktif memakai jendela 3 jam per TF: 180 candle 1m, 36 candle 5m, 12 candle 15m. Bobot utama 23/22/23, sekunder 11/10/11 (RVOL/ATR/ADX). Periode 1m dan 5m tetap; periode 15m disingkat agar valid dalam 12 candle. Spot/swing tidak memakai pembatasan tiga jam. Semua definisi ada di satu file, hanya dua aktif; preset 99-candle dan 3 jam V1 asli tetap tersedia untuk reproduksi. Experimental aktif memakai directional V2 (normalisasi ATR, penalti extension, ADX searah DI); Futures tetap kontrol V1. Perubahan ini adalah hipotesis baru, bukan klaim ketepatan trading.

Kedua preset menggunakan 3 indikator utama + 3 indikator sekunder. Di `formulas.json`, bagian `evaluation` terpisah dari skor dan bisa diganti. Default sementara: target 3%, stop 1,5%, horizon 1m/5m/15m sesuai TF dan AVG 30m untuk kedua preset. Ini bukan parameter teruji. Setiap candle/timeframe dicatat sekali per versi formula + evaluasi + revisi mesin skor; arah dihitung dari skor timeframe sendiri (50 netral). Entry adalah open 1m berikutnya setelah keputusan aktual; data harga yang lebih awal tidak boleh menjadi hasil. Sesudah horizon selesai, status menunjukkan TARGET, STOP, AMBIGUOUS (keduanya di satu menit), TIMEOUT, NEUTRAL, atau UNOBSERVED (data tidak lengkap setelah masa tunggu satu jam). Return, MFE dan MAE diukur atas horizon utuh, bukan P&L eksekusi. Fee tidak mengubah skor.

Dashboard compact menggunakan satu tabel, Top 3, empat kategori, dan panel detail untuk dua preset. Tab Experimental memilih `/api/scan?preset=experimental` dan `/api/events?preset=experimental`. Hasil AVG pada panel formula menghitung observasi untuk revisi evaluasi aktif. Satu koin bisa muncul tiap menit. Angka ini tidak menunjukkan jumlah transaksi independen.

Pada grafik 1m/5m/15m, S/R memakai trio Scalping. Grafik 1h/4h memakai trio Swing. S/R tidak menambah poin. `sr-v1` menyimpan simulasi pembanding di baris observasi yang sama. Profil compact belum memasok candle Spot untuk ini.

**Ekspor Windows** menggunakan [EXPORT.bat](EXPORT.bat). Ambil ZIP beserta semua bagian `.partNNN.zip` dengan nama dasar sama dari `exports/`. Setiap bagian maksimal 100 MB dan dapat dibuka terpisah. Gabungkan CSV bernama sama dengan satu header. Untuk VPS gunakan `python -m scanner.screening_history /path/to/database/signals.sqlite3 comparison.zip`. Sediakan ruang untuk salinan kerja sementara SQLite, indeks dan ZIP. Lihat [kontrak kolom dan batas interpretasi](docs/audit/COMPACT_3PLUS3.md).

Riwayat ringkas dapat dibaca di [API history](http://127.0.0.1:8765/api/experimental/history). Untuk ekspor CSV dari direktori kode, gunakan interpreter runtime:

```text
python -m scanner.screening_history /path/to/database/signals.sqlite3 scores.csv
```

Simpan konfigurasi formula eksternal bila perlu. Fresh memakai pembaruan kode **paket lengkap/Git**, bukan patch OFFICE lama. Jangan arahkan profil Fresh ke database legacy. Database hasil dapat tumbuh cepat jika semua koin diberi skor setiap menit; pantau disk dan ekspor sebelum memilih kebijakan retensi terpisah.

## Mengubah preset 3+3

1. Di [formulas.json](formulas.json), pilih preset utama Futures pada `active` dan preset pembanding pada `experimental`. Keduanya wajib berbeda; isi `experimental` dengan null jika tidak ada percobaan. Untuk menambah formula, salin satu blok di dalam `formulas` dan beri nama baru.
2. Isi masing-masing tiga indikator di `primary` dan `secondary`. Setiap `id` dipakai satu kali. Semua bobot positif dan totalnya 100. Contoh pengganti MACD adalah `{"id":"EMA","periods":[9,21],"weight":25}`.
3. Simpan. Pada siklus menit berikutnya, buka **Futures** atau **Experimental** dan klik koin untuk melihat enam kontribusi preset masing-masing. Versi berubah mengikuti nama dan isi preset. Preset pembanding yang invalid tidak menghentikan skor utama. Struktur data rusak menghentikan kedua skor (tanpa fallback formula); collector tetap berjalan.

Pengguna updater dapat memilih satu file di luar Git melalui variabel `SCANNER_FORMULAS`. Bila variabel ini kosong, scanner membaca `formulas.json` di samping `app.py`. Satu konfigurasi dibaca sekali per siklus dan kedua preset memakai window candle yang sama. Perubahan file Git yang dilacak secara lokal dapat membuat updater menolak pembaruan.

| ID | Contoh periode | Peran |
|---|---|---|
| MACD | [5,13,4] | Arah histogram |
| EMA | [9,21] | Arah selisih EMA |
| RSI | [14] | Momentum relatif terhadap 50 |
| OBV | [3] | Perubahan OBV dibagi jumlah volume dasar |
| ROC | [5] | Perubahan harga dalam persen |
| RVOL | [20] | Volume kuotasi dibanding rata-rata 20 candle sebelumnya |
| ATR | [14] | Besar pergerakan satu candle dibagi ATR |
| ADX | [14] | Kekuatan tren relatif terhadap 25 |

Nama grup mengatur tampilan. Sifat indikator menentukan cara memberikan poin. MACD dan EMA dipetakan dengan `x / (abs(x) + 0,001 × harga)`, ROC dengan `x / (abs(x) + 1)`. RSI menggunakan `(RSI − 50) / 50`. Rata-rata tertimbang indikator arah memberi bias dari −1 sampai +1. RVOL, ATR dan ADX mengikuti bias tersebut dikali rasio masing-masing, maksimal 1. Volume tinggi sendiri tidak menentukan LONG. Poin tiap indikator adalah `bobot × (1 + nilai) / 2`.

Skala **0 SHORT · 50 netral · 100 LONG**. Masing-masing 1m, 5m dan 15m memakai 99 candle tertutup berurutan. `FINAL = AVG` tanpa pembulatan antara. Tiga bias terkuat diurutkan menurut jarak dari 50 secara independen pada masing-masing tab. Skor bukan sinyal entry, dan belum ada gate admission atau TP/SL live yang disetujui; evaluasi target/stop di ledger hanyalah penelitian. Koin yang datanya belum lengkap tetap terlihat tanpa skor. Endpoint `/api/futures-score` (utama compact) dan `/api/experimental` (pembanding) memakai WebSocket yang sama. Mode REST lama tidak menambah panggilan Binance untuk eksperimen.

Bobot dan skala adalah hipotesis awal. Belum ada klaim profit atau probabilitas. Hasil studi lama tetap menggunakan definisi, urutan operasi dan periode asalnya. Khususnya, ATR sederhana pada replay historis berbeda dari ATR Wilder pada scanner.

## R8 engines

| Engine | Fungsi | Identitas kompatibilitas |
|---|---|---|
| **R8 Signal Engine** | Ranking dan sinyal LONG/SHORT legacy (Core/Full; bukan compact). | R08, `R08_MULTI_CORE`, `R08_MULTI_FULL`, `r08-multi-v1`. |
| **R8 Research Engine** | Capture, lifecycle, replay, target/exit, matched control dan alpha. Status riset. | R8 Frozen, `SCANNER_R8_CAPTURE`, `research_r8.sqlite`. |

Keduanya memakai satu codebase dengan fungsi terpisah. Nama tampilan berlaku mulai 27 Desember 2026. ID historis, versi, tabel, path database, skor,
aturan dan [kontrak v1.0-frozen](docs/knowledge/R8_FROZEN.md) tetap berlaku.
R8 Research Engine belum tervalidasi penuh untuk penggunaan sebagai filter live.

## Windows

Untuk checkout Git langsung di `D:\ScalpRadar`, jalankan START.bat. Paket tiga folder juga memakai satu START.bat. Jangan menimpa folder aktif dengan ZIP atau mencampurkan database legacy. Prosedur historis HOME/OFFICE tersimpan di docs/knowledge.

## Referensi replay historis

- [Bobot indikator](research/indicators.json) mengatur kombinasi sinyal yang diuji ulang pada DETAIL. Total bobot harus 100.
- [Bobot evaluasi](research/ranking.json) mengatur penilaian hasil historis. Perubahan di sini tidak mengubah sinyal.
- [Registry](filters/registry.py) menyusun indikator produksi. Eksperimen tidak otomatis dipromosikan.
- [Riwayat audit](docs/knowledge/INDEX.md) mencatat keterbatasan data, versi sebelumnya dan eksperimen.

## Pengujian dari root repositori

Gunakan Python 3.11 atau 3.12 dan Node 22 atau lebih baru.

```bat
python -m pip install -r requirements-ci.txt
python -m unittest discover
node --test "node_runtime/*.test.mjs"
python node_runtime/parity_test.py
```
