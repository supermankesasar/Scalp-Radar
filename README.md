# Scalp Radar — Windows lokal

**PR riset #26, bukan rilis main.** Binance USDⓈ-M, R08 live dashboard,
R12 shadow, manual-only, tanpa order otomatis atau AI eksternal.

## Perintah sehari-hari

```bat
START-WINDOWS.bat
EXPORT-DAILY.bat
```

Sesi satu kali (opsional): `py -3 overnight_once.py --hours 6 --shutdown`.
Stop scanner lama sebelum memulai sesi lain. Export setelah sesi selesai
dan sebelum memulai sesi berikutnya jika mengaudit identitas sesi.
Jangan hapus atau memindahkan SQLite asli maupun konfigurasi lokasi DB.
Simpan pekerjaan lain sebelum sesi yang meminta shutdown.

## Folder

- `tools/`: export Lite, migrasi DB, auto-update **main saja** (jangan
  gunakan pada PR riset), dan pengaturan arsip lokal.
- `filters/`, Python runtime di root, dashboard: jalur operasional.
- `research/`, `node_runtime/`: eksperimen historis/shadow dan tes
  kompatibilitas. Bukan launcher harian.
- `archive/`: launcher/prototipe deployment yang sudah tidak aktif.
- [Knowledge base](docs/knowledge/INDEX.md): status, audit dan riwayat.

Tidak ada perubahan pada live R08 atau kebijakan promosi dalam perapian.
Hasil riset negatif tetap tersimpan. Gunakan GitHub PR #26 dan jangan merge
ke main sampai gate validasi terpenuhi.
