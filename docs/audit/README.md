# Audit Scalp Radar · 27 Desember 2026

**Keputusan operasional tetap WAIT untuk formula baru.** Filter R08 lama tetap berjalan. Tidak ada bukti kalibrasi yang membenarkan probabilitas per transaksi. Skor dan frekuensi historis di bawah tidak mengubah scanner.

## Hasil utama

Dari 340 kombinasi indikator, arah dan horizon, 290 memenuhi syarat perbandingan. Sebanyak 131 memiliki median gross positif. Tidak ada yang memiliki median net positif setelah pengurangan 0,20 poin persentase. Setiap kombinasi bisa memiliki cakupan waktu berbeda. Ini pemeringkatan deskriptif, belum ada periode prospektif yang dikunci.

| Pemicu 60 menit | Jendela positif net dan excess | Median gross | Median net | Skor konsistensi |
|---|---:|---:|---:|---:|
| VWAP INVERSE LONG | 2/4 | +0,118% | −0,082% | 50,00 |
| Gabungan INVERSE LONG | 1/3 | +0,158% | −0,042% | 33,33 |
| Gabungan INVERSE SHORT | 1/3 | +0,146% | −0,054% | 33,33 |
| Volume Z ≥ 2 LONG | 1/5 | +0,065% | −0,135% | 20,00 |

VWAP INVERSE LONG berarti harga di bawah VWAP pada sampel Technical. Skor gabungan INVERSE LONG berasal dari pemicu SHORT ≥75 yang dibalik. Untuk uji berikutnya, kunci kedua kandidat ini sebelum membuka data baru. Pisahkan hasil dari sesi yang dipakai untuk memilih kandidat.

## Cara membaca keluaran

- [Konsistensi lintas waktu](consistency.csv) memberi bobot sama pada setiap jendela. Skor 100 × jumlah jendela dengan net dan excess keduanya positif dibagi jumlah jendela layak. Perlu minimal tiga jendela dengan masing-masing ≥100 observasi non-overlap dan kontrol pada ≥80% observasi. Skor tinggi dari tiga jendela masih bersifat eksploratif.
- [Rincian tujuh ekspor](windows.csv) memisahkan indikator, arah akhir, orientasi dan horizon 5/15/30/60/120 menit. Hanya keputusan sesudah snapshot sebelumnya dan sebelum snapshot saat ini. Label harus sudah tersedia di snapshot itu. Celah ekspor tetap kosong. Ekspor ringkas tidak memuat semua fitur. Angka n=0 dapat berarti kolom tidak ada, tidak ada pemicu atau jalur harga tidak lengkap.
- [Indikator HOME](indicators.csv) mencakup 19 indikator teknikal, lima pengukuran Spot dan satu kombinasi. Hanya batch 23 Des 23.29 WIB punya CORE berpasangan dalam replay ini. Jangan menambahkan hasil itu ke tabel tujuh ekspor. Frekuensi net positif hanya ditampilkan untuk n≥100. Technical memakai perpetual, Spot memakai sampel R12 OK. Label harga selalu dari perpetual.
- [Formula HOME](formulas.csv) merangkum 131 nama dari 2.253.976 baris konfigurasi batch yang sama. SHA256 rekonstruksi 22b534fc0f72f17e8702f0f3d1c66639bcf3e1cc02cdab7af4eb99b93977645f. Hanya HOLDOUT eligible, delay 0, TP3_SL1.5. Ada 2.102 kelompok, 1.320 dengan setidaknya satu sel n≥100. ORIGINAL 189/660 dan INVERSE 434/660 memiliki median gross positif. Sesudah asumsi biaya 0,20 poin persentase tersisa 12 dan 93. Kelompok ini bisa memakai transaksi yang sama. Jangan menjumlahkannya menjadi jumlah transaksi.

## Pengaturan yang bisa diubah

[Bobot riset](../../research/indicators.json) memberi 25 poin untuk tren 1h, 25 untuk EMA 15m, 15 untuk RSI 15m, 20 untuk flow 15m dan 15 untuk flow 60m. Ambang 75 dipilih sebagai contoh pembanding. Satu input hilang membatalkan skor. INVERSE membalik arah setelah pemicu. Volume dan volatilitas tanpa arah diuji LONG dan SHORT sekali saja. Fitur 5m dipertahankan untuk perbandingan historis.

[Penilaian formula](../../research/ranking.json) memakai persentase sel rezim yang positif pada gross, net, net setelah 5% hasil terbaik dibuang dan alpha kontrol. Bobot awal 35/25/25/15 adalah pilihan analisis, belum dioptimalkan. Semua komponen memakai pembagi seluruh sel yang lolos n. Kolom control_positive hanya memakai kontrol tersedia. Kontrol butuh ≥100 pasangan dan ≥4 blok. Tidak ada yang memenuhi keduanya pada subset ini sehingga maksimum teramati 85. Skor kosong berarti bukti kurang. Ringkasan asli melaporkan 2.532 wakil kontrol dan nol lolos koreksi Benjamini–Yekutieli.

## Metode replay baru

Keputusan maksimal satu menit sejak penutupan. Entry pada open menit berikut setelah keputusan. Sentuhan TP 3% dan SL 1,5% di menit sama dihitung SL dan ditandai ambigu. Sisa posisi keluar pada close horizon. Satu posisi per simbol per pengujian sampai akhir horizon. Return dalam persen harga tanpa leverage. Net mengurangi 0,20 poin sebagai skenario biaya. Excess membandingkan rata-rata koin lain di arsip pada menit, arah dan aturan keluar yang sama, minimal 80% koin lain memiliki jalur lengkap. Ini pembanding pasar luas tanpa pencocokan risiko. Tidak ada simulasi fill, gap slippage atau funding. Data yang hilang, korelasi koin dan banyaknya kombinasi membatasi interpretasi.

## Bukti lama yang memengaruhi keputusan

[Audit lintas periode](../knowledge/JOINT_EVIDENCE_2026-12-22.md) menemukan 11 konfigurasi positif setelah biaya pada dua bagian pertama. Semuanya kehilangan konsistensi saat tiga kontributor terbesar dibuang. C5 INVERSE SHORT menjanjikan pada satu sesi OFFICE. [Uji MACD, RSI dan arus](../knowledge/MTF_FLOW_2026-12-23.md) menunjukkan risiko konsentrasi. [Validasi 25 Desember](../knowledge/OFFICE_20261225.md) belum memiliki blok konfirmasi yang cukup. R8 Frozen, Swing, support/resistance dan Whale/Shark tetap terpisah. Nama formula historis tidak membuktikan bahwa setiap fitur mentah tersedia dalam arsip.

## Reproduksi

Jalankan dari root dengan nama keluaran baru. Simpan MANIFEST.json dan dua ZIP scorecard di folder batch. Untuk argumen dengan tanda kurung sudut, ganti seluruh penanda dengan path aktual. Urutan DETAIL diurutkan otomatis.

```text
python -m research.rank_formulas <folder-batch> formulas.csv
python -m research.indicator_replay <DETAIL.zip> <CORE.zip> indicators.csv
python -m research.compare_archives windows.csv <DETAIL-1.zip> <DETAIL-2.zip> <DETAIL-lain.zip>
python -m research.window_scores windows.csv consistency.csv
```

## Integrasi Git

Basis OFFICE f4a58bb memuat dashboard Futures, Spot, Course dan perbaikan Spot yang lebih baru. HOME f6d35f1 dan 6904adb menyumbang studi, alat deployment dan tes. Node 2706342 tetap terisolasi. Modul R12 adaptive d8472df dan probe MEXC 3fe6324 tidak dipasang pada jalur live. Probe memakai decoder yang sudah tersedia. Riwayat v0.5 7e404b8 dipertahankan dengan utilitas RSI tanpa mengembalikan launcher lama. Hasil replay 5ad2abf sudah tercatat dalam EXPERIMENT_RESULTS. Implementasi UI f36e3c6 dan collector 4415ed0 yang bertabrakan mengikuti OFFICE. Cache REST eksperimental tidak diaktifkan. Jalur release/trial-live tetap untuk distribusi manifest. Jangan hapus cabang sumber workflow updater tanpa migrasi terpisah.
