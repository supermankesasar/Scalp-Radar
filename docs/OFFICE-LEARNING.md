# Arsip OFFICE dan LightGBM

Semua fitur ini mati secara default. Hanya untuk PC kantor sesudah settlement, evaluasi forward, backup dan audit Alfred. Jangan memulai ulang scanner untuk mengambil data saat eksperimen. Tidak ada akses ke highmove-research.sqlite3, HOME, VPS, API baru, akun atau order. Tidak ada model yang dimuat oleh scanner.

## Aktivasi manual setelah audit

Pakai checkout penuh yang sudah diuji. Jalankan dari root yang memuat app.py dan tools/office_archive.py. Pada instalasi bertingkat, sesuaikan working directory ke folder sumber. Gunakan proses scanner OFFICE yang sudah ada, jangan jalankan proses kedua. Jangan memasang job di HOME.

1. Pastikan lokasi database OFFICE dan ruang D. Cadangkan seperti biasa. Gunakan venv pilot LightGBM 4.7.0 untuk job arsip dan pelatihan. Dari PowerShell di root checkout, lakukan uji lokal dan impor ledger paper yang tersedia.

        $py = 'D:\AI\LightGBM\venv\Scripts\python.exe'
        $archive = 'D:\AI\LightGBM\ScalpRadar\office-archive'
        & $py -B -m unittest tests.test_office_learning
        & $py -B -m tools.office_archive archive --db D:\ScalpRadar\database --root $archive

2. Periksa watermark.json, jumlah minutes/rows/fresh/missing/ambiguous pada block, cakupan native dan kecocokan SHA. File lama tidak dihapus. Job membuka signals.sqlite3 dan market.sqlite3 dalam mode ro dan query_only. Tulisan hanya masuk ke root arsip. Raw yang sudah lepas dari retensi tidak bisa dipulihkan oleh job. Jangan mengedit watermark untuk menutupi gap.
3. Hanya pada peluncuran normal OFFICE yang sudah disetujui, tetapkan variabel proses berikut sebelum menjalankan START.bat seperti biasa. Pastikan path yang sama dengan job. Jangan set global.

        $env:SCANNER_OFFICE_ARCHIVE = $archive

   Sesudah cutoff, hook menyimpan input setiap menit dari feed Futures yang sama untuk seluruh simbol kripto, termasuk WAIT dan data tidak lengkap. V1/V2 dihitung sebagai pembanding skor saja, tidak dipublikasikan kembali sebagai eksperimen. Validasi waktu keputusan dan CPU setelah aktivasi. Jika terlihat OFFICE archive gap di log, periksa kapasitas, izin dan file modul. Tanpa variabel tersebut, tidak ada input baru setelah cutoff. Arsip lama tetap dapat dibaca.
4. Di Windows Task Scheduler, buat dua tugas untuk user OFFICE biasa. Program adalah path $py di atas. Start in adalah root checkout. Gunakan prioritas rendah, tanpa hak admin, jalankan ulang setelah jadwal terlewat, jangan memulai instance kedua. Argumen tugas pertama setiap satu jam pada menit 15, tugas kedua harian 12.45 WIB.

        -B -m tools.office_archive archive --db D:\ScalpRadar\database --root D:\AI\LightGBM\ScalpRadar\office-archive
        -B -m tools.office_archive train --root D:\AI\LightGBM\ScalpRadar\office-archive

   Kedua tugas memakai satu lock berkas. Jika overlap, coba lagi pada jadwal selanjutnya atau sesudah job pertama selesai. Proses menurunkan prioritas Windows, membatasi thread numerik ke satu dan keluar setelah sekali jalan. Retensi 1m sumber sekitar enam jam. Jeda beberapa jam berisiko kehilangan bar. Simpan setidaknya 30 hari. Ada peringatan di bawah 40 GiB, job berhenti di bawah 10 GiB. Ukur ukuran satu hari penuh dan proyeksikan ulang ruang bulanan. Tidak ada penghapusan otomatis atau jaminan muat sebulan. Untuk jeda, nonaktifkan kedua jadwal dan hilangkan variabel saat peluncuran berikutnya.

## Kontrak data

- Satu direktori per tanggal WIB. inputs berisi satu gzip JSONL per menit. Header menyimpan venue, market, versi schema, cutoff, waktu observasi dan keputusan, serta referensi formula. Berikutnya satu baris per simbol berisi fitur, freshness dan keputusan per versi. Blok lama menggunakan paper_ticks yang sudah ada. Setiap jam menyimpan registry, hash, jumlah cakupan dan watermark sesudah penulisan atomik. File native per jam memuat array asli per simbol/TF/close dari Binance Futures 1m/5m/15m. Receipt/event/route yang tidak terekam tetap null. Windows lama bisa hanya memiliki waktu ketersediaan maksimum. Jangan menyamakan recorded dengan receipt exchange.
- labels mengukur gerak pada 30 candle native mulai dari open menit penuh berikut. Ambang ±3% harga. UP dan DOWN independen, keduanya bisa benar, sentuhan pertama di candle sama ditandai ambiguous. Gap memberi MISSING dan label null. Episode paper tersimpan terpisah sesuai state tercatat, termasuk PANTAU, zona, S/R bila ada, invalidasi dan hasil TP/SL. Blok disegel setelah dua jam dan enam menit dari awal jam. Episode yang masih terbuka saat itu tetap tercatat seperti saat dibaca. Tidak ada klaim fill riil.
- Training memakai subset lengkap dan segar setiap 30 menit tanpa tumpang tindih. Hanya blok baru setelah 2 Januari 2027 pukul 11.00 WIB. Seluruh periode 1 Januari 17.04 hingga 2 Januari 10.00 dan satu jam tambahan dikarantina. Audit selesai tidak otomatis melepaskan karantina. Pilot lama hanya referensi desain. Matriks baru menggunakan daftar FEATURES dari tools/office_archive.py sesuai scanner/momentum.py, termasuk A = ATR5%, z = ATR1%, r = return persen, DI, perubahan RSI, akselerasi, volume, count, flow dan wick. Tidak memakai outcome atau status paper sebagai fitur.
- Jendela maksimum 30 hari. Minimal 168 blok jam, 5.000 anchor baru, 1.000 per split dan jeda sehari antarmodel. Dua hari untuk kalibrasi, hari terakhir untuk tes, periode sebelumnya untuk latih. Label yang menyentuh batas dibuang. Minimal 100 contoh tiap kelas saat latih, 20 saat tes. Kalibrasi Platt hanya bila kedua kelas memiliki setidaknya 20 contoh pada blok kalibrasi. Pembanding ATR5% dan kekuatan atau arah skor V1/V2 memakai subset sama. Bandingkan prevalensi, jumlah positif, AP, AUC, Brier dan hit desil atas. Pengujian bergulir dapat memakai waktu tes lama sebagai latih di versi berikutnya. Koin berkorelasi dan blok harian tidak menjamin independensi.
- models/LGBM-* menyimpan tiga booster, report.json, parameter, fingerprint kode dan sumber, kalibrasi dan SHA256.txt. Tidak ada promosi. Jangan menafsirkan hit pergerakan sebagai win rate atau probabilitas yang sudah teruji. Model baru memerlukan audit terpisah dan evaluasi forward yang belum pernah dilihat.
