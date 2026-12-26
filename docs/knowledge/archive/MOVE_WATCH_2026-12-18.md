> **SUPERSEDED — historical evidence only.** Retained for provenance; follow the current README and knowledge index for active instructions. Old launch commands are not current deployment approval.

# Gerak 5% pada 18 Desember 2026

**Keputusan.** Tampilkan gerak harga di dashboard. Jangan memakai dua penutupan sebagai aturan masuk otomatis. Rata-rata hasil skenario sesudah konfirmasi negatif pada ketiga rentang. R08 tetap seperti semula dan R12 tetap dipantau terpisah. Tidak ada perubahan database, ambang trading, pengiriman order, atau main.

Versi kode [3a94186](https://github.com/supermankesasar/Scalp-Radar/commit/3a941862deb3c01dd72b56d955ff6f7a95a3614a) tersedia pada [draft PR #26](https://github.com/supermankesasar/Scalp-Radar/pull/26). Sebelum implementasi, branch riset berada di `d59b4cd680f42b00ce201281b5d7237b74f5be26`, main di `42926e37434171496cb81390e2c1fa70a2a1d242`. Kode dan KB yang disentuh dicocokkan dengan GitHub. [Handoff operasional](HANDOFF_2026-12-18.md) memuat data sesi lama, batasan, dan perintah pemakaian normal yang sudah diperbarui.

## Perubahan yang terlihat

Panel **Gerak 5% · Kripto & emas** pada dashboard Python punya tombol 15, 30 dan 60 menit. Awalnya 30 menit. Pilih salah satu dari empat status untuk menyaring hasil, pilih ulang untuk melihat semuanya dan pilih baris untuk membuka detail pair. Harga acuan berasal dari open menit pertama dalam rentang berjalan. Harga terakhir berasal dari close menit terakhir yang sudah memenuhi jeda 15 detik. Acuan bisa berubah ketika jendela bergeser.

| Status | Arti untuk satu arah |
| --- | --- |
| Bertahan · HELD | Dua penutupan terakhir sama-sama minimal 5% searah dari acuan |
| Mereda · FADED | Pernah ada dua penutupan beruntun, tetapi dua penutupan terakhir sudah tidak memenuhi syarat bersama |
| Tutup singkat · BRIEF | Ada penutupan yang mencapai 5%, tidak pernah dua beruntun |
| Hanya sentuh · WICK_ONLY | High atau low menyentuh target, tanpa satu pun penutupan di ambang tersebut |

Bila data lengkap dan target tidak pernah disentuh, pair tetap dihitung dalam cakupan tanpa baris pergerakan. Panel menampilkan jumlah pair unik dan jumlah per arah. Satu pair dapat menyentuh kedua arah. Kripto memakai metadata perpetual dan underlying COIN/CRYPTO, ditambah pengecualian emas V3. Cakupan scanner utama tetap memakai seluruh kontrak aktif versi sebelumnya.

## Implementasi dan integritas waktu

- [Perhitungan bersama](../../../move_path.py) memakai harga desimal, menghitung sentuhan dari high/low, dan memerlukan dua penutupan berturut-turut untuk konfirmasi. Batas ini dipilih untuk memisahkan lonjakan satu menit dan belum dioptimalkan. Tanda searah positif untuk kenaikan pada UP atau penurunan pada DOWN. Dashboard menampilkan tanda perubahan harga pasar.
- [Endpoint](../../../app.py) `GET /api/movement/held?minutes=30` hanya membaca cache native 1m pada satu waktu observasi tetap. Batas waktu jendela memakai grace 15 detik yang sudah ada. Data hilang, rusak, ganda atau belum tersedia tidak diberi status. Tidak ada permintaan tambahan ke bursa. Cache hasil per rentang maksimal 10 detik dan gugur ketika batas menit atau kelompok berubah. Data historis yang dipulihkan tetap harus tersedia ketika pembacaan dilakukan. Kesiapan cache tidak membuktikan WS tepat waktu.
- [UI](../../../ui.js) memperbarui panel tiap 15 detik saat halaman aktif. Respons dari pilihan rentang sebelumnya diabaikan. Kegagalan jaringan membersihkan hasil lama. [Shell](../../../index.html) dan [cache aplikasi](../../../sw.js) diperbarui. [Identitas runtime](../../../candle_recovery.py) memasukkan modul baru dalam hash.
- [LITE harian](../../../r08_session.py) dan [analisis susulan](../../../research/session_reach.py) memakai logika yang sama dengan acuan tetap open menit penuh pertama setelah keputusan R08. Tidak ada pemindahan acuan seperti pada panel. Field baru dijelaskan di [LITE_EXPORT](../LITE_EXPORT.md) dan [kamus data](../DATA_DICTIONARY.md). Jalur berlubang dan belum matang tetap terpisah dari hasil nol.
- Simulasi keterlambatan memakai open setelah menunggu satu menit penuh dari waktu penutupan konfirmasi pertama. Jika dua penutupan pertama mengonfirmasi, harga referensi simulasi adalah open menit keempat. Hasil searah ke penutupan akhir dikurangi 0,20 poin persentase sesuai skenario biaya riset terdahulu. Tanpa cukup waktu, hasil null. Ini pengukuran sensitivitas dengan harga OHLC. Harga bid/ask, slippage, keterlambatan pengiriman notifikasi dan keberhasilan pengisian order tidak diukur.

## Data baru dan hasil negatif

[Runner](../../../research/validate_move_watch.py) dan [hasil per kelompok, daftar simbol serta hash](../../../research/results/move-watch-2026-12-18.json) tersedia untuk reproduksi. Kelompok ditetapkan sebelum pengambilan harga, memakai snapshot terbaru yang tercatat 07.32 sampai sebelum 07.55 WIB. Dari kripto dengan ATR positif, ambil 30 ATR 5m relatif tertinggi. Pilih 30 lainnya dengan urutan SHA-256 tetap atas nama simbol dari sisa kelompok dan sertakan 3 emas. Tidak ada pemilihan berdasarkan hasil setelah 08.00.

Sebanyak **9.765 candle native 1m** Binance USD-M lengkap, 155 per simbol. Pengambilan pertama 08.00–10.26 WIB memuat 9.261 candle. Tambahan delapan menit hingga 10.34.59,999 WIB memuat 504 candle. Ketersediaan data disimulasikan pada 75 pembacaan tiap interval lima menit yang mencakup tiga rentang. Hasil monitor cocok dengan perhitungan langsung atas baris tiap jendela. Periode awal bertumpang tindih dengan riset R08, sehingga tidak dianggap sampel validasi sinyal independen.

| Rentang | Jendela pair | Sentuhan per arah | Bertahan | Mereda | Tutup singkat | Hanya sentuh |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 15 menit | 1.827 | 44 | 11 | 11 | 6 | 16 |
| 30 menit | 1.638 | 82 | 21 | 25 | 15 | 21 |
| 60 menit | 1.260 | 133 | 39 | 40 | 18 | 36 |

| Rentang | Sempat dua penutupan | Cukup waktu setelah jeda | Positif setelah asumsi biaya | Rata-rata setelah biaya |
| --- | ---: | ---: | ---: | ---: |
| 15 menit | 22 | 18 | 4 | −0,877% |
| 30 menit | 46 | 43 | 14 | −1,374% |
| 60 menit | 79 | 77 | 27 | −1,215% |

Hanya 7, 9 dan 9 simbol berbeda yang menyumbang sentuhan pada masing-masing rentang. Seluruh sentuhan terkonsentrasi di kelompok ATR tinggi. Kelompok pembanding dan emas tidak mencatat sentuhan. Jendela bertumpang tindih dan gerakan yang sama bisa muncul berkali-kali. Hasil ini belum cukup untuk menetapkan filter ATR, win rate atau prediksi keuntungan.

**Bagian yang seluruhnya setelah studi R08 terdahulu** dimulai pukul 10.05 WIB. Pada 252 jendela 15 menit ada empat sentuhan, tiga hanya sentuh dan satu tutup singkat. Pada 63 jendela 30 menit ada tiga sentuhan, dua bertahan dan satu hanya sentuh. Hanya satu jalur 30 menit memenuhi jeda simulasi. Hasilnya +0,487%. Belum ada jendela 60 menit yang lengkap dalam bagian ini. Bagian ini termasuk dalam tabel, jangan dijumlahkan lagi.

## Bukti tambahan pada 41 event terkunci

[Analisis durasi](../../../research/results/r08-persistence-2026-12-18.json) menambah label pada data [susulan sebelumnya](../../../research/results/r08-closed-2026-12-18.json). Hash 2.329 baris identik dan seluruh metrik terdahulu tetap sama. Tidak ada permintaan ulang harga untuk event ini. INITUSDT hanya memiliki satu penutupan melampaui 5% dalam 30 dan 60 menit. EDENUSDT sempat bertahan dalam 60 menit, konfirmasi pertama pada menit ke-49 dan rangkaian terpanjang tiga penutupan. Status akhirnya Mereda. Simulasi sesudah jeda dan biaya menghasilkan −2,053% pada satu-satunya jalur yang memenuhi syarat. Tidak ada event R08 berstatus Bertahan pada akhir 15, 30 atau 60 menit.

## Verifikasi dan kelanjutan

188 tes lokal lulus termasuk tes kontrak interaksi Node, perpindahan rentang, respons lama, filter, tanda perubahan DOWN, batas harga persis, status dua arah, kelengkapan data dan biaya. Enam job GitHub Actions Windows/Ubuntu lulus pada [Scalp Radar](https://github.com/supermankesasar/Scalp-Radar/actions/runs/50218994330), [Node](https://github.com/supermankesasar/Scalp-Radar/actions/runs/50218994176) dan [Wasp](https://github.com/supermankesasar/Scalp-Radar/actions/runs/50218994259). Edge tanpa tampilan gagal menghasilkan tangkapan layar. Tata letak visual dan hasil live versi ini belum diverifikasi. Tidak ada benchmark CPU/RAM. DB utama hanya dibuka untuk baca. Pengujian menulis ke DB sementara saja.

Tidak perlu mengulang pengumpulan sesi lama. Saat ada ekspor pemakaian normal berikutnya, periksa SHA, kesiapan pemindaian pertama, held finals, kekosongan data dan rekonsiliasi hitungan status 5%. Bedakan HELD pada penerimaan candle awal dari HELD pada pergerakan harga. Pertanyaan riset berikut adalah apakah ciri yang tersedia **sebelum** pergerakan mampu membedakan lonjakan dan gerakan bertahan. Bekukan satu pengamatan per episode dan pisahkan periode waktu sebelum evaluasi. Hindari mengejar harga sesudah konfirmasi berdasarkan sampel ini.

Reproduksi opsional oleh pengembang dengan direktori tujuan baru, akses harga publik dan pengecekan hash baris.

```bat
python research/validate_move_watch.py hybrid-trials/verify-move-watch --refetch research/results/move-watch-2026-12-18.json
```
