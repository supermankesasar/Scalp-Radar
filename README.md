# Scalp Radar

[Audit 27 Desember 2026](docs/audit/README.md) · [Skor formula](docs/audit/formulas.csv) · [Indikator](docs/audit/indicators.csv) · [Perbandingan antarperiode](docs/audit/windows.csv)

Gunakan `main` sebagai sumber kode terpadu. Scanner memakai Binance USDⓈ-M dan mempertahankan **R8 Signal Engine** sebagai filter bawaan. R12 dan seluruh skor audit berjalan untuk riset. Aplikasi tidak mengirim order.

## R8 engines

| Engine | Fungsi | Identitas kompatibilitas |
|---|---|---|
| **R8 Signal Engine** | Ranking dan sinyal operasional LONG/SHORT (Core/Full). | R08, `R08_MULTI_CORE`, `R08_MULTI_FULL`, `r08-multi-v1`. |
| **R8 Research Engine** | Capture, lifecycle, replay, target/exit, matched control dan alpha. Status riset. | R8 Frozen, `SCANNER_R8_CAPTURE`, `research_r8.sqlite`. |

Keduanya memakai satu codebase dengan fungsi terpisah. Nama tampilan berlaku mulai 27 Desember 2026. ID historis, versi, tabel, path database, skor,
aturan dan [kontrak v1.0-frozen](docs/knowledge/R8_FROZEN.md) tetap berlaku.
R8 Research Engine belum tervalidasi penuh untuk penggunaan sebagai filter live.

## Windows

Untuk instalasi tiga folder di `D:\ScalpRadar`, pertahankan `main`, `trial` dan `database`. Gunakan launcher instalasi yang sudah ada. Jangan menimpa folder aktif dengan ZIP source. Lihat [tata letak](docs/knowledge/THREE_FOLDER_LAYOUT_2026-12-21.md) dan [prosedur OFFICE](docs/knowledge/OFFICE_20261225.md).

## Mengubah formula riset

- [Bobot indikator](research/indicators.json) mengatur kombinasi sinyal yang diuji ulang pada DETAIL. Total bobot harus 100.
- [Bobot evaluasi](research/ranking.json) mengatur penilaian hasil historis. Perubahan di sini tidak mengubah sinyal.
- [Registry](filters/registry.py) menyusun indikator produksi. Eksperimen tidak otomatis dipromosikan.
- [Riwayat audit](docs/knowledge/INDEX.md) mencatat keterbatasan data, versi sebelumnya dan eksperimen.

## Pengujian dari root repositori

Gunakan Python 3.12 dengan dependensi di `requirements-unified.txt`. Studi MTF historis memakai tambahan `research/requirements-mtf.txt`. Probe MEXC opsional memakai `requirements-mexc.txt`.

```bat
python -m unittest discover -s tests
python -m unittest discover
node --test "node_runtime/*.test.mjs"
python node_runtime/parity_test.py
```
