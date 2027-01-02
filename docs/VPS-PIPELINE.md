# Pipeline realtime VPS

Basis `d42886cd313112361adef36e7758cb50bac7c63c`. Implementasi di `42f094a`, `e993ec9`, `ecb69da`, `1797ee4`, `24bd322`, `24dd616`. Bukti lokal memakai fixture. Tidak ada observasi produksi baru. CI harus cocok dengan SHA rilis, termasuk dokumen ini.

## Cara membaca hasil

Fitur lengkap berarti profil utama memperoleh skor dari jendela tertutup tanpa input wajib yang hilang. Siap berarti skor itu disertai quote aktual dan bukti WS yang relevan saat diperiksa. `admittedSymbols` menghitung baris siap yang lolos pemeriksaan input saat keputusan, termasuk keputusan WAIT dari formula. Hanya `boards[].signals` yang lolos pemeriksaan entry dan masa berlaku saat respons. Koneksi, jumlah skor, kesiapan, dan jumlah sinyal berbeda.

Di `/api/health` lihat setiap pasar, `timing.groups.all` dan `ready`. Penyebut `total` adalah seluruh pasangan native cocok atau subset siap sekarang. `n` adalah jumlah observasi nyata dari tahap tersebut. Persentil dan `byMs` relatif terhadap awal menit, berdasarkan baris terkini per simbol. Publikasi semua baris termasuk WAIT. Pembaruan dapat menggantikan angka WAIT. `ws1m` hanya konfirmasi native WS pada cutoff, terpisah dari jumlah semua rute yang diterima. Contoh terakhir menyimpan simbol, TF/rute, close, E bila tersedia, receipt. Distribusi E ke receipt dibatasi 512 observasi lintas TF. Tidak menghitung semua paket jaringan. Baris scan memuat `sourceTs, receivedAt, observedAt, featureAt, scoredAt, decisionAt, publishedAt` bila tersedia. Cache hit menandai waktu fitur tersedia untuk putaran itu. `metrics.ms` menjumlahkan durasi putaran satu cutoff. `passMs/passSymbols` hanya putaran terakhir. Di browser `measurePublication.samples` menyimpan maksimal 60 pengamatan lokal dari publikasi hingga dua requestAnimationFrame, dengan rentang berdasar RTT. Ini proksi paint.

### Pengukuran

Jalankan `python -B -m tools.bench_vps` dari checkout uji dengan dependensi CI dan psutil, tanpa variabel SCANNER_* produksi. Untuk basis gunakan commit benchmark `42f094a`. Seluruh SQLite bersifat sementara. Windows, afinitas dua CPU, 30 cutoff berurutan, input Gate sintetis valid pada +6 detik, jumlah trade dan taker tetap null. Konfigurasi V2/S1 dan preview RAM. Ini mengukur beban komputasi, bukan durasi koneksi 30 menit atau replay pasar. Sampel volume konstan membuat komponen aktivitas V2 dapat ditentukan. Volume berubah dengan count tidak diketahui bisa tetap NO_PROFILE.

| Pengukuran | Basis | Cache | Setelah multipass |
|---|---:|---:|---:|
| Skor lengkap dan siap per putaran | 186 F + 225 S | sama | sama 30/30 |
| Median / p95 / maksimum gabungan, ms | 364 / 874 / 1060 | 335 / 559 / 1071 | 364 / 590 / 1096 |
| p95 CPU proses, ms | 875 | 547 | 578 |
| Puncak working set MiB | 218,92 | 232,95 | 233,49 |
| Restore semua jendela, ms | 1599 | — | 1711 |

Digest skor, poin dan status sama `a4a8107f911f2bd32e3f18f58c4be2033152443c48d3aa7036069be2ef7e0db8`. Perbandingan di atas diambil sebelum penguatan akhir batas dan metrik. Uji tambahan pada `24dd616` membagi simbol berurutan ke lima grup modulo 5. Satu menit setelah seed, masukkan final 1m dan quote lewat Feed.accept dengan E 100 ms sebelum receipt, panggil Live.run_ticks tiap gelombang. Jam penerimaan ditentukan fixture, waktu kerja diukur. RAM puncak 230 MiB. Restore 124.248 + 67.500 bar dalam 40 + 40 kueri.

| Batas sejak close | WS kumulatif F / S | Terbit siap sebelum batas F / S | Skor lengkap setelah gelombang F / S | Durasi putaran ms |
|---|---:|---:|---:|---:|
| +2 s | 38 / 45 | 0 / 0 | 38 / 225 | 782 |
| +5 s | 75 / 90 | 38 / 45 | 75 / 225 | 94 |
| +6 s | 112 / 135 | 75 / 90 | 112 / 225 | 102 |
| +8 s | 149 / 180 | 112 / 135 | 149 / 225 | 83 |
| +10 s | 186 / 225 | 149 / 180 | 186 / 225 | 90 |

Penyebut akhir 186 F dan 225 S, seluruhnya siap. Total kerja 1.151 ms. Receipt p50/p95 6.000/10.000 ms untuk keduanya. Publikasi p50/p95 F 6.099/10.087 ms dan S 6.101/10.089 ms. Input yang tiba tepat +10 s tidak mungkin semuanya sudah dihitung sebelum +10 s. Pengukuran tidak memasukkan antrean scheduler live, internet, durasi perbaikan data atau beban pengguna lain.

## Matriks perbaikan

Nomor T merujuk ke bukti di bawah. “Teruji” berarti lokal. “Canary” berarti masih perlu pengukuran pada layanan sesungguhnya.

| ID | Sebelum dan bukti | Sesudah dan status | Verifikasi |
|---|---|---|---|
| G1 | Task shard gagal memutus seluruh grup | Retry lokal berjeda acak, 500/503 lokal, jeda venue bersama untuk 429, 403/451 tetap keluar. Teruji | T2 T12 |
| G2 | wait_reason menghentikan analyze | Fitur kausal tetap dihitung, skor disimpan bersama waktu dan WAIT, tanpa zona/TP/SL baru saat quote gagal. Teruji | T3 T4 |
| G3 | last per pasar mengunci menit setelah satu tick | +2 sampai sebelum +15, revisi dan transisi kesiapan per simbol, keputusan versi yang sudah diterima dibekukan. Satu writer dan publikasi singkat | T1 T7 T13 |
| G4 | Limit 600 global, thrashing belum terbukti | Maks 3 × simbol per feed, cap 1600. F 5m hit 4092→4464, 15m 4836→5208 dari 5580. S 1h dan 4h masing-masing 0→225 dari 450 akses frame. Eviction 0 pada fixture | T5 T8 |
| G5 | Final Gate yang tidak membawa w hilang, proporsi nyata belum diukur | Hanya w=true eksplisit diterima sebagai final WS. Flag hilang/false tetap provisional sekalipun bucket berganti; recovery REST tertutup tetap berlabel REST dan bukan syarat WS untuk entry. Konflik dikarantina | T5 |
| G6 | REST metadata mendahului WS dan restore | Hint ber-digest, identitas, daftar Binance, TTL asli 16 menit. WS boleh mulai, ingestion menunggu verifikasi. /currencies bersama 5 s, gzip sesuai respons, log byte/durasi. Penghematan jaringan belum diukur | T6 |
| G7 | Estimasi kirim 201/161 × 110 ms, bottleneck belum terbukti | Urutan TF inti dahulu. Pantau subscribeMs, peakPacketsPerSec, lastPacket, restarts. Pacing, queue 64 dan ping tidak dituning tanpa bukti | T2 T9 canary |
| G8 | VPS meminta movement, held dan large-trades yang tidak didukung | Capability di HTML, nol permintaan itu saat smoke VPS. OFFICE tetap punya rute | T11 |
| G9 | Gangguan sesaat mengosongkan panel | Snapshot bertanggal tetap terbaca, badge nol. Perubahan venue/native membatalkan detail | T11 T13 |
| G10 | Refresh HTTP 5 s | Probe versi 500 ms hanya sekitar close +1,5–17 s di VPS terlihat. Ambil scan jika berubah. Jalur 5 s tetap untuk quote | T9 T11 |
| A | Date.now lokal dipakai sebagian, penyebab semua stale belum terbukti | Waktu server + batas atas RTT, lalu jam monoton untuk tenggat, umur, badge dan radar | T10 |
| B | Timer grid lama tersisa, loop tanpa akhir belum terbukti | Satu timer expiry aktif per halaman, dibatalkan saat ganti tab, offline atau render ulang | T10 T11 |
| C | Kegagalan HTTP menghapus kartu | Status usang dan hanya baca, pulih dengan snapshot berikut | T11 |
| D | Tabel dibangun ulang walau isi sama | Pakai ulang baris VPS tanpa event dengan kunci tampilan, jeda scan saat tab tersembunyi, pertahankan fokus. Lima render 186 baris rata-rata desktop 50,16→0,74 ms, mobile 48,14→0,66 ms | T11 |
| E | Detail hingga 668 bar dalam guard | Salin referensi konsisten di lock pendek, indikator di luar, cek generasi sesudah. Inspector memakai cache kecil sendiri | T13 |
| F | Backfill per simbol hingga 930 F + 900 S permintaan saat kosong | Tiga worker partisi tetap, scoring TF didahulukan, frame lain tetap mendapat giliran tiap lintasan. Worst case jumlah sama | T12 canary |
| G | Watchdog 360 s tergantung evaluasi | Kesehatan bergantung quote dan bar aktual, shard punya timeout penerimaan sendiri | T14 |
| H | Tuple seluruh jendela disalin setiap akses frame aktual | Token generasi, revisi, cutoff, venue, market, native, TF, panjang dan versi. Receipt tetap diperiksa. Tidak mengasumsikan jumlah salinan | T5 T8 |
| I | SELECT tiap simbol dan TF | IN hingga 24 nama, 1830→80 kueri. Restore pertama 1599→1711 ms, belum terbukti lebih cepat. Batas halaman dan journal tetap | T6 T8 |
| J | Konflik dipindai jika ada, copy/recover memegang guard | Tidak menambah indeks tanpa bukti bottleneck. Copy hanya episode terkait saat retry, recovery tetap kronologis, di luar guard baca | T5 T7 T13 |
| R1 | Koneksi, skor dan kelayakan bercampur | connectedShards, featureSymbols, readySymbols, admittedSymbols, waitReasons dan sinyal terpisah | T3 T9 |
| R2 | Spot bergantung final 1m untuk semua skor | Skor 15m/1h/4h tetap tersedia. Entry hanya saat batas jam, quote <10 s, bukti WS 1m dan 1h. Health updater tetap membutuhkan 1m | T3 T14 |
| R3 | Kegagalan satu worker menyebar | Isolasi G1, satu venue aktif per pasar tetap | T2 T12 |
| R4 | Tick tunggal, guard panjang, jam klien | Gabungan G3, A dan E. Satu cutoff tidak bisa memajukan decision updater dua kali | T1 T7 T10 T13 |

Gate mendokumentasikan penanda akhir yang dapat tidak terkirim pada [Futures](https://www.gate.com/docs/developers/futures/ws/en/) dan [Spot](https://www.gate.com/docs/developers/apiv4/ws/en/). Rollover hanya membuktikan periode berakhir, bukan finalitas isi OHLCV snapshot parsial. Flag yang hilang tidak membuktikan penyebab semua latensi. Entry tetap fail-closed hingga bukti final native memenuhi aturan yang berlaku.

## Bukti uji

`python -B -m unittest tests.test_pipeline tests.test_venues tests.test_vps_update`, `node tests/workspace_ui.mjs`. Gunakan checkout dan DB uji terisolasi, tanpa override SCANNER_* milik layanan.

| ID | Bukti sebelum → sesudah | Status |
|---|---|---|
| T1 | Satu tick → +6/+8/+10 masing-masing masuk, +16 ditolak dalam test_features_before_quote_and_late_arrivals_once_per_minute | Lulus |
| T2 | Putus 1/5 → jumlah panggilan socket [2,1,1,1,1] di test_one_of_five_reconnects_others_keep_running | Lulus |
| T3 | Tidak ada quote → skor 77 tetap ada, tanpa episode. Spot tanpa 1m dapat siap, quote tepat 10 s gagal | Lulus |
| T4 | Gate count/taker null tetap null, profil yang memerlukan data ditolak. test_profiles_and_receipts_use_native_values dan test_vps_previews_share_feed_and_never_persist | Lulus |
| T5 | WS↔REST konflik, pembacaan konfirmasi, restart, rollover tidak sah ditolak. test_exact_ws_rest_and_restart, test_rest_first_duplicate_and_conflicting_reads dan test_rollover_invalid_next_bucket_and_spot_conflict_fail_closed | Lulus |
| T6 | Hint saat official lambat tidak mengizinkan ingest. TTL habis menutup hint. test_opening_hint_never_publishes_or_extends_ttl_while_checking dan test_refresh_does_not_extend_ttl_on_failure | Lulus |
| T7 | Paket dan tick ganda → tiga episode main, nol tick riset, decision pertama tetap sama | Lulus |
| T8 | 30 cutoff 411 simbol dan lima gelombang, lihat tabel. Belum 30 menit di VPS | Lokal lulus, canary terbuka |
| T9 | Timing tiap tahap dan dua penyebut di health. Smoke Edge loopback satu pembaruan per ukuran, interval proksi publikasi ke paint desktop 473–480 ms, mobile 398–404 ms. Sampel terlalu kecil untuk p95 browser | Lokal lulus, canary terbuka |
| T10 | Jam klien ±500 ms, RTT 60 ms, expiry tetap pada +300 ms, radar terklasifikasi sama | Lulus |
| T11 | Edge 1536×940 dan 390×844 pada handler VPS lokal. Paksa 502, 186 baris dan inspector tetap, nol sinyal dan badge, pulih kembali. Jalur abort timeout memakai penanganan sama, tidak diuji dengan putus WAN | Lokal lulus |
| T12 | Dua HTTP error 500/503 → worker lanjut 1m/5m/15m. test_rest_server_errors_do_not_drop_next_frame dan test_retry_after_blocks_both_markets_of_one_venue | Lulus |
| T13 | Saat detail diblokir, guard tetap diperoleh dalam batas 250 ms. Feed berganti, respons lama ditolak. test_detail_computation_is_outside_lock_and_rejects_superseded_feed dan test_scoped_paper_inspector_uses_native_cache_on_office_and_vps | Lulus |
| T14 | Tidak ada entry 420 detik, transport aktif tidak direstart. Jika update berhenti tetap timeout | Lulus |

## Serah terima canary untuk Alfred

1. Verifikasi SHA main dan dua job CI persis. Pertahankan pin lama sampai audit perubahan COMPAT pada `scanner/forward.py`, `scanner/vps.py`, `scanner/momentum.py`. Digest lama `cdda05d971fccabcfa001fa4856d4479bf698e8fe0d74a4c167c72ff2c0453b9`, kandidat `8cf751b37283447ec1eb1ea9fbdf42ee41fb5f695e3b54ce55a3aafb3053b73c`. Jangan melewati guard. Updater, skema, formula dan konfigurasi lokal tidak diganti. Uji lokal kedua arah membuat pasangan SQLite sementara di versi pertama, memeriksa hash byte metadata konfigurasi dan kedua DB sebelum/sesudah preflight versi kedua, lalu membuka ulang satu OPEN Gate V2 dengan entry 100, TP 103, SL 98,5 tanpa perubahan. Belum memverifikasi service Linux riil.
2. Sesudah review independen, validasi digest dari checkout tepercaya dan persetujuan pin sesuai prosedur operator. Stage terisolasi, lease dan preflight read-only. Satu layanan saja, loopback, V2/S1, preview hanya RAM. Pertahankan target release lama dan konfigurasi untuk rollback. Tidak memakai relay untuk 451/403.
3. Periksa healthy kedua pasar dan dua cutoff berbeda dengan quote, closed, decision dan lastClosed maju. Pantau setidaknya 30 menit termasuk satu batas jam. Catat tiap cutoff pada +2/5/6/8/10/15 s, populasi cocok, input lengkap dan siap terpisah, rute, retry, latensi render, RSS, CPU dan ukuran keseluruhan DB+journal. Jangan anggap p95 lokal sebagai SLA. Target normal hitung 1–2 s, maksimum <10 s, RSS <600 MiB, batas service tidak dinaikkan dan arsip pasar ≤2.000.000.000 byte.
4. Tahan perluasan bila cakupan turun, ada sinyal stale, episode ganda, pergantian venue keliru, budget terlampaui atau kedua feed tidak maju. Jika gagal, pause updater, kembalikan pointer dan pin release terverifikasi sebelumnya sesuai prosedur rollback, cek preflight, status dua pasar dan identitas OPEN. Jangan hapus, salin balik atau tulis ulang histori untuk rollback.

## Audit independen Alfred 2 Januari 2027

Kandidat `01b30e5` lulus CI kedua OS tetapi dua edge case dibuktikan dengan fixture. G5/T5: update tanpa w pada T-9 detik sebelumnya diterbitkan sebagai final saat bucket berikutnya muncul, padahal isi akhir tidak terkonfirmasi; `test_gate_finality.py` memastikan tidak ada final/admission dari update parsial, final eksplisit bernilai 106 (bukan 100), REST tetap berlabel REST, konflik dikarantina. G2/G9/R2/T11: quote stale sebelumnya menghilangkan skor 77 di Experimental Spot meskipun engine menyimpan 77; `test_stale_pipeline.py` menguji skor/points/waktu dipertahankan sebagai WAIT read-only untuk kedua market dan Experimental Spot, tidak ada plan actionable, input konflik atau identitas salah tidak dipublikasikan sebagai skor valid. UI menunjukkan snapshot terakhir tanpa mengubah layout; catatan episode historis tetap dipertahankan. Uji awal offline bukan observasi VPS. Pengukuran live T8/T9 dan CI kandidat baru tetap diperlukan.
