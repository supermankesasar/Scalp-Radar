# Ubuntu 24.04 · live V1 + S1

Rilis ini untuk pemeriksaan Alfred. Tidak ada proses pemasangan di PC pengguna. Aplikasi hanya mendengar di 127.0.0.1:8765. Nginx, autentikasi, TLS, SSH, Cockpit dan database tetap dikelola di VPS. Tidak ada order. Jangan membuka port Python.

## Perilaku pasar

Urutan default Binance, OKX, Gate. SCANNER_VENUES di live.env menerima daftar berurutan dengan ejaan persis ini. Satu sesi aktif per pasar, tidak ada penggabungan harga antarvenue. Metadata dan seed REST publik dari venue aktif, selanjutnya WS ticker dan candle native. Recovery REST hanya untuk jendela yang hilang. Revalidasi metadata setiap 15 menit. Setelah 16 menit tanpa validasi, keputusan baru wajib menunggu. Perubahan daftar atau pengali menghentikan generasi feed terkait dan memerlukan metadata baru. Penolakan 403/451 menahan venue enam jam, limit 418/429 sepuluh menit, gangguan lain 60–900 detik. Tidak ada proxy atau rotasi jaringan. Pilihan tetap tunduk pada kelayakan lokasi masing-masing exchange. Handshake tidak membuat layanan siap.

### Daftar Binance dan verifikasi fallback

Binance menentukan daftar kedua pasar secara terpisah. [Futures exchangeInfo](https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Exchange-Information) harus aktif, perpetual, COIN/Crypto, kuotasi dan margin USDT. [Spot exchangeInfo](https://developers.binance.com/docs/binance-spot-api-docs/rest-api/general-endpoints) harus aktif, berizin Spot dan berkuotasi USDT. Verifikasi kelas Spot menggunakan [atribut aset publik Binance](https://www.binance.com/bapi/asset/v2/public/asset/asset/get-all-asset). Endpoint web ini bisa berubah. Kategori baru, bStocks, logam dan fiat tidak otomatis diterima. Untuk sejumlah aset tanpa tag, periksa daftar nama yang sudah ditinjau di scanner/binance_list.py. Spot tidak mensyaratkan pasangan Futures.

Jika Binance menolak akses, jangan meneruskan permintaan ke mesin lain. Operator dapat membawa snapshot metadata statis dari host yang memang diizinkan mengakses sumber resmi. Buat di direktori kosong pada host tersebut dengan checkout tepercaya. Berkas ini tidak berisi harga atau kunci.

    python -m scanner.binance_list binance-universe.json

Bandingkan SHA-256 berkas yang diterima dengan keluaran tepercaya melalui saluran terpisah. Setelah audit, tempatkan binance-universe.json dan binance-universe.sha256 milik root, hanya dapat dibaca oleh layanan, di /etc/scalp-radar/. Ganti secara atomik per berkas. Hash memeriksa integritas, tidak membuktikan identitas pengirim. Tidak ada unduhan otomatis dari PC lain, proxy atau perpindahan trafik Binance. Jika akses Binance pulih, probe metadata saat revalidasi sesudah backoff mengembalikan prioritas ke Binance. Tunggu WS baru, seed dan indikator baru sebelum menganggap pasar siap.

Setiap pasar menyimpan satu daftar Binance beserta waktu dan hash sumber di market_observations. Dua baris daftar ini tetap disimpan saat arsip candle bergulir. Setelah **24 jam** status daftar berubah dari FRESH ke STALE. Gate dan OKX tetap boleh mencocokkan instrumen terhadap daftar terakhir yang terverifikasi, termasuk setelah restart. Ketika Binance tidak terjangkau, listing baru dan delisting Binance mungkin belum diketahui. Jangan memajukan waktu daftar ketika membaca SQLite atau manifest. Daftar rusak, pasar keliru, waktu dari masa depan atau ketiadaan bukti tetap memicu WAIT. Ketika akses resmi pulih, ganti daftar dalam satu transaksi dan hentikan generasi lama saat pasangan berubah.

Status daftar terpisah dari kesiapan pasar. Periksa binance.status, checkedAt, ageMs, matched dan canonical di setiap pasar pada /api/health atau provider.binance di /api/scan. expiresAt adalah waktu daftar mulai STALE. metadataCurrent dan metadataCheckedAt mengacu pada listing native venue aktif. Cache instruments:v1 hanya menyiapkan arsip untuk 32 pasangan pertama sembari menunggu verifikasi resmi. Jika daftar, tick atau pengali berubah, buang hasil awal. Listing native tetap wajib diperiksa setiap 15 menit dan tidak berlaku setelah 16 menit. Harga, quote dan candle WS tetap mengikuti aturan live.

- [Gate Futures](https://www.gate.com/docs/developers/apiv4/en/futures/) harus direct, trading, contract_type kosong, tidak pre-market atau delisting, dengan quanto_multiplier positif. [Spot Gate](https://www.gate.com/docs/developers/apiv4/en/spot/) harus pasangan normal aktif. Kedua pasar mengecek kode serta nama lengkap unik di /spot/currencies, jaringan dan kategori. Nama dibandingkan tanpa membedakan spasi dan kapital. Nama yang sekadar mengulang ticker tidak cukup. Nama alternatif yang belum terverifikasi juga ditolak.
- [OKX](https://www.okx.com/docs-v5/en/) harus instCategory=1 dan ruleType=normal. Swap harus linear, settle USDT, ctValCcy dan uly cocok, ctMult=1, ctVal positif. Instrumen tidak memberikan nama lengkap aset. Pemetaan konservatif OKX_NAMES merujuk ke halaman resmi [BTC](https://www.okx.com/price/bitcoin-btc), [ETH](https://www.okx.com/price/ethereum-eth), [SOL](https://www.okx.com/price/solana-sol), [ADA](https://www.okx.com/price/cardano-ada), [DOGE](https://www.okx.com/price/dogecoin-doge), [LTC](https://www.okx.com/price/litecoin-ltc), [LINK](https://www.okx.com/price/chainlink-link), [DOT](https://www.okx.com/price/polkadot-dot), [AVAX](https://www.okx.com/price/avalanche-avax), [BCH](https://www.okx.com/price/bitcoin-cash-bch), [TRX](https://www.okx.com/price/tron-trx) dan [USDT](https://www.okx.com/price/tether-usdt). Cakupan riil bisa lebih kecil.
- Jangan menghapus prefiks pengali untuk mencari pasangan atau mengonversi harga lintas venue. Identitas ini memakai metadata bursa. Belum ada pembandingan alamat kontrak token lintas jaringan. Koneksi dibagi per 32/80/40 instrumen untuk Binance/OKX/Gate. Maksimal tiga pekerja seed per pasar.

Gate memakai pengali kontrak dan quote amount, OKX swap memakai volCcy sebagai base dan volCcyQuote sebagai quote. Penanda final OKX confirm=1, Gate WS w=true, Spot REST closed=true, Gate Futures REST harus selesai sebelum request dimulai. Harga/volume harus konsisten. Acuan [OKX](https://my.okx.com/docs-v5/en/), [Gate WS](https://www.gate.com/docs/developers/futures/), [Gate REST](https://www.gate.com/docs/developers/apiv4/en/).

Trade count dan taker tidak diisi dari volume. V1 tetap memakai jendela 180/36/12. Pada Gate dan OKX, saat pertumbuhan volume 3/3 >1, kontribusi aktivitas tidak dapat diketahui tanpa jumlah transaksi. V1 bisa menampilkan skor dasar tetapi status WAIT. Bila pertumbuhan ≤1, komponen clip(min(ta,va)−1) selalu nol sesuai aturan V1. Ketiadaan input bisa menyebabkan nol simbol siap walaupun WS hidup. S1 hanya BELI/WAIT dengan jendela asli 15m/1h/4h. OI, depth, tape, dan analisis yang tidak tersedia di jalur VPS ditampilkan kosong. Panel tracker menampilkan BTC/USDT dari Spot aktif serta USDT/IDR. High Move memakai perubahan dua penutupan berjarak 15 menit dengan 16 bar 1m berurutan, ambang absolut 2% dan maksimal enam simbol. Status WAIT formula tidak menutup akses jika data pasar siap.

Bar ditulis sekali dengan kind live:venue:market:tf, nama native, source_ts dan receipt. Timestamp exchange kosong jika memang tidak ada. Bar lama tidak diberi label ulang. Registry, cache, chart dan episode mengikuti venue masing-masing. Perubahan sumber membuat episode lama UNAVAILABLE saat diproses kembali. Tidak ada settlement silang. signals menyimpan konfigurasi dan state aktif serta penanda gap, tanpa ledger eksperimen. Anggaran market 2.000.000.000 byte mencakup cadangan rollback journal. Penyimpanan utama menggunakan kurang dari separuh batas. Aplikasi dibatasi 1.100 MiB, 150% CPU, builder 600 MiB, 75% CPU. Batas ini bukan hasil pengukuran VPS.

### Experimental di VPS

Pertahankan profil lokal V1 dan S1 dengan experimental=[] untuk mematikan perekaman riset. Delapan papan VPS memakai registry yang sama. V1 dan S1 dihitung satu kali. Enam versi lain hanya tersedia dalam RAM. Hasil perbandingan tidak masuk paper_ticks, paper_events atau histori. NO_PROFILE B/D muncul jika bar native tertutup yang tersedia tidak memuat jumlah transaksi atau arus taker. Tanpa observasi, tunggu data. Angka nol yang benar-benar tersedia tetap sah. S1 dan S2 hanya BELI atau WAIT. Badge Experimental menghitung pasangan versi dan simbol yang masih bisa dimasuki. Sinyal yang sudah dibuka, invalid, usang atau kedaluwarsa tidak dihitung.

Periksa /api/health dan /api/scan?preset=experimental. Saat siklus mendekati detik ke-13, baris yang tertunda mendapat WAIT dan metrics menunjukkan deferred. Urutan awal bergeser per menit. Periksa RSS, CPU, latensi, pertumbuhan quote dan closed serta data kedua pasar selama setidaknya 15 menit pada host tujuan. Berhenti jika memori atau keterlambatan terus naik.

Dibandingkan dengan 53dfc99, rilis ini mengubah tiga berkas COMPAT, market_archive.py, scanner/forward.py dan scanner/vps.py. Tidak ada migrasi tabel. Timer yang dipasang untuk 53dfc99 harus menolak perubahan ini. Tahan publikasi dan lakukan audit dua arah termasuk pemulihan state utama dan pemakaian sumber daya sebelum rilis manual. Pertahankan konfigurasi lokal, pointer lama, arsip dan dua database. Jangan mengganti hash untuk melewati verifikasi. Uji updater root secara terpisah.

### Konflik candle dan kesiapan V1

[Gate WS Futures](https://www.gate.com/docs/developers/futures/ws/) menyatakan w=true menandai penutupan jendela dan flag itu bisa tidak dikirim. Bar WS tanpa konfirmasi tidak dipakai. Untuk konflik OHLCV, satu kunci venue/market/instrumen/TF/close dikarantina. Cek journalctl -u scalp-radar untuk QUARANTINE atau REPAIRED. Payload market_observations menyimpan evidence, versi, route, event bila tersedia dan receipt. Bar bernilai null selama konflik. Settlement menunggu bar yang sah atau berakhir MISSING sesuai batas waktu lama.

Pemulihan memakai dua respons REST tertutup yang cocok dari venue yang sama. Konfirmasi terakhir paling cepat 20 detik setelah close dan 5 detik setelah bukti sebelumnya. Ini kebijakan lokal, bukan jaminan finalitas exchange. Tidak ada penulisan ulang keputusan lama. Jika belum pulih setelah percobaan terbatas, bar tetap tidak sah, jendela baru bisa siap setelah bar keluar dari lookback. Riwayat tanpa versi tetap terbaca.

Jika REST_TIMEOUT muncul, hanya permintaan candle itu yang gagal. HTTP 403/451 tetap mengikuti kebijakan pemilihan venue. WS_IDLE menandai koneksi tanpa pesan. FEED_TIMEOUT mencatat waktu quote, final 1m dan keputusan terakhir. Setelah final pertama, Gate diberi waktu maksimal 135 detik antarfinal bila kuotasi masih masuk, agar satu penanda akhir yang hilang tidak langsung memutus satu pasar. Keputusan tetap memerlukan final WS menit yang tepat dan quote segar.

Periksa readySymbols per pasar, counter closed dan quotes serta alasan WAIT pada /api/scan?preset=futures. Kesiapan V1 memerlukan input lengkap dan kuotasi segar. Harga terakhir yang berumur 10 detik atau lebih, final 1m yang terlambat, jendela yang berlubang, atau kontribusi aktivitas yang tidak dapat dihitung bisa menurunkan angka ini. Jumlah simbol siap tidak menyatakan jumlah sinyal.

### Verifikasi bertahap sebelum rilis

Gunakan mesin staging terisolasi 2 vCPU dan 2 GiB, loopback, satu proses non-root, satu feed per pasar dan data uji terpisah. Jangan menjalankan kolektor kedua di produksi. Hentikan timer selama perpindahan manual. Pertahankan unit, SHA lama, konfigurasi V1/S1 dan cadangan konsisten kedua DB.

1. Verifikasi SHA kandidat dan CI Windows serta Ubuntu pada SHA persis itu. Uji pemasangan updater tepercaya terpisah. Di Ubuntu non-root jalankan tes WAL dan rollback, lalu preflight dengan sandbox systemd asli pada salinan DB tanpa sidecar. Paksa kegagalan kandidat dan periksa koneksi lepas serta pointer, file konfigurasi dan isi tabel tetap sama.
2. Mulai dengan fixture tanpa jaringan. Uji cold start, restart dari arsip, kegagalan refresh sementara, daftar kedaluwarsa, karantina, dan pergantian venue. Coba batas sumber daya unit asli, MemoryHigh=850M, MemoryMax=1100M, CPUQuota=150%. Ukur juga page cache cgroup, buffer WS dan lonjakan parsing metadata.
3. Untuk uji publik gunakan daftar resmi yang diizinkan, mulai dari cold start satu pasar di harness staging, lalu jalankan kedua pasar melalui scanner.vps. Jangan memasukkan simbol uji ke profil produksi. Periksa /api/health setiap 10 detik. Dalam tujuh menit, dua observasi pada SHA dan sesi yang sama wajib menunjukkan readySymbols positif di kedua pasar serta kenaikan quotes, closed, lastQuote, lastClosed dan decision. Periksa binance.canonical = matched + missingNative + rejected. venueOnly tidak masuk penyebut. withoutReadyScore mencakup semua anggota daftar yang belum punya skor siap. waitReasons merinci hambatan pada pasangan terpilih.
4. Lanjutkan setidaknya 35 menit hingga dua refresh metadata dan uji restart hangat. Pantau p95 durasi siklus dan deferred di metrics, journal, NRestarts, memory.current, memory.peak, memory.events, cpu.stat, swap serta jumlah byte market.sqlite3 dan journal. Bandingkan paper_ticks dan paper_events sebelum/sesudah. Versi selain utama tidak boleh menambah baris. Buktikan quote dan bar venue asal yang sama untuk sampel setiap pasar.
5. Tahan rilis bila ada OOM, kenaikan memori menetap melewati 850 MiB, siklus tertunda berulang, readiness gagal, asal data tak cocok, atau batas market 2.000.000.000 byte terlampaui. Rotasi urutan simbol dan WAIT pada detik ke-13 menjaga beban. Jangan melonggarkan freshness untuk membuat pemeriksaan lulus.
6. Perpindahan dari 53dfc99 melintasi batas COMPAT. Updater otomatis dan perintah rollback lintas hash harus menolak. Setelah audit migrasi dua arah, operator melakukan pergantian manual dengan layanan berhenti dan pointer atomik ke rilis terverifikasi. Jika gagal, hentikan kandidat, pulihkan pointer serta unit lama dan cek ulang health. Jangan timpa DB dengan salinan lama atau ubah hash untuk memaksa lewat. Aktifkan timer hanya setelah baseline baru ditinjau dan disahkan terpisah.

### Preflight SQLite WAL

Pasang salinan tools/vps_update.py yang sudah diaudit secara manual sebagai /usr/local/sbin/scalp-update. Rilis aplikasi tidak boleh mengganti updater root. Sebelum pemeriksaan kandidat, Python sistem terisolasi (-I -S) berjalan sebagai scalpradar dan membuka dua koneksi mode=ro dengan query_only. SQLite boleh membuat berkas pendamping WAL yang belum ada di direktori data. Proses ini tidak menjalankan kode kandidat. Kedua koneksi ditutup saat pemeriksaan selesai atau gagal. Kode kandidat tetap memakai ProtectSystem=strict dan PrivateNetwork=yes. Jika koneksi awal gagal, rilis lama tetap aktif. Jangan membuat atau menghapus berkas WAL/SHM secara manual.

## Instalasi pertama dari instalasi lama yang sedang berhenti

1. Periksa systemctl cat scalp-radar, akun, folder data, ruang sisa dan backup seperti biasa. Pertahankan /opt/scalp-radar dan salinan unit lama untuk rollback bootstrap. Nonaktifkan **hanya** drop-in lama yang mengharuskan HTTP 200 Binance atau menimpa ExecStart, WorkingDirectory atau konfigurasi. ExecStartPre= di unit dasar tidak membatalkan override yang dibaca kemudian. Jangan menimpa konfigurasi lokal. Dua DB yang sudah ada harus valid dan dapat diakses scalpradar.
2. Gunakan checkout Linux terpisah yang bersih dari SHA yang telah diaudit di main. Periksa git rev-parse HEAD dan git status. Perintah berikut dijalankan dari checkout itu. Python 3.12, python3-venv, Git dan systemd diperlukan. Siapkan user sistem tanpa login scalpbuild bila belum ada.

        sudo useradd --system --no-create-home --shell /usr/sbin/nologin scalpbuild
        sudo install -d -m 0755 /opt/scalp-releases
        sudo install -d -m 0750 -g scalpradar /etc/scalp-radar
        sudo test -f /etc/scalp-radar/formulas.json || sudo install -m 0640 -g scalpradar /opt/scalp-radar/formulas.json /etc/scalp-radar/formulas.json
        sudo install -m 0755 tools/vps_update.py /usr/local/sbin/scalp-update
        # Hanya saat bootstrap awal. Bandingkan hasil dengan nilai yang disahkan secara independen.
        python3 -c 'from tools.vps_update import compatibility,Path;print(compatibility(Path.cwd()))'
        sudo test -f /etc/scalp-radar/compat.sha256 || sudo install -m 0644 /root/reviewed/compat.sha256 /etc/scalp-radar/compat.sha256
        sudo install -m 0644 tools/scalp-radar.service tools/scalp-update.service tools/scalp-update.timer /etc/systemd/system/
        sudo systemctl daemon-reload
        sudo systemctl cat scalp-radar
        sudo systemd-analyze verify /etc/systemd/system/scalp-*.service /etc/systemd/system/scalp-update.timer

   Sebelum bootstrap, path current belum ada sehingga verifikasi executable bisa memberi peringatan. Ulangi setelah berhasil. Pastikan JSON lokal tepat paper.main.futures=V1, paper.main.spot=S1, paper.experimental=[] dan registry identik. live.env opsional, hanya untuk SCANNER_VENUES dan SCANNER_ADMIN_USER. Jangan masukkan rahasia.
3. Jalankan eksplisit satu kali saat service lama berhenti. Updater mengambil main yang lulus [workflow push](https://docs.github.com/en/rest/actions/workflow-runs) dan [kedua job](https://docs.github.com/en/rest/actions/workflow-jobs) pada SHA yang sama, memeriksa Git, membangun venv dan menguji fixture sebagai user terpisah melalui [systemd-run](https://www.freedesktop.org/software/systemd/man/latest/systemd-run.html). Preflight membaca schema dan konfigurasi lokal tanpa write. Tidak ada git pull.

        sudo /usr/bin/python3 -I /usr/local/sbin/scalp-update bootstrap
        curl -sS http://127.0.0.1:8765/api/health
        sudo journalctl -u scalp-radar -n 60

   Dua observasi harus memiliki SHA yang sama, V1 dan S1 siap, counter quote dan candle final bertambah, waktu keputusan maju dan sesi venue stabil dalam tujuh menit. Status 503 wajar saat menunggu. Periksa perubahan aktual dan pemakaian RAM, swap, disk, CPU. Bila bootstrap gagal, service tetap berhenti dan pointer baru dilepas. Salinan instalasi awal tidak dihapus. Kembalikan unit lama dari backup jika diperlukan. Jangan mengaktifkan timer ketika bootstrap belum berhasil.
4. Setelah audit berhasil, opt-in VPS saja.

        sudo systemctl enable scalp-radar
        sudo touch /etc/scalp-radar/update.enabled
        sudo systemctl enable --now scalp-update.timer
        sudo systemctl start scalp-update.service
        readlink -f /opt/scalp-releases/current
        cat /opt/scalp-releases/status

   Timer per 30 menit tidak menyalakan service yang sengaja dimatikan. Lock mencegah dua update. Kegagalan health memulihkan pointer sebelumnya dan meminta systemd menjalankannya kembali. Periksa health lama juga. SHA gagal dikarantina di /opt/scalp-releases/failed. Tinjau penyebab sebelum mengarsipkan penanda itu secara manual. Pertahankan current dan previous. Direktori SHA lain di root khusus ini dapat dipangkas. Ambang ruang kosong 4 GiB. Updater menolak perubahan pada daftar COMPAT, termasuk formula dan jalur penyimpanan. Perubahan batas kompatibilitas memerlukan audit manual dua arah dan rilis manual terpisah. Jangan mengganti hash untuk melewati penolakan.

        sudo systemctl disable --now scalp-update.timer
        sudo mv /etc/scalp-radar/update.enabled /etc/scalp-radar/update.paused
        sudo systemctl status scalp-update.service
        sudo /usr/bin/python3 -I /usr/local/sbin/scalp-update rollback

   Tunggu update aktif selesai sebelum rollback. Perintah rollback mengharuskan previous dan service aktif. Jangan ubah file konfigurasi maupun DB saat switch.

## Panel server

Read-only, default mati. Sebelum mengisi SCANNER_ADMIN_USER dengan nama akun admin yang sah, pastikan Nginx mewajibkan autentikasi di **semua** lokasi proxy dan selalu menimpa header permintaan dengan identitas terautentikasi. Contoh [proxy_set_header](https://nginx.org/en/docs/http/ngx_http_proxy_module.html).

    proxy_set_header X-Scalp-User $remote_user;

Akun mama dan test ditolak termasuk bila salah konfigurasi. Endpoint GET /api/admin memberi 404 pada akun lain dan header ganda. Uji dari Nginx dengan akun biasa termasuk header buatan, lalu akun admin. Akses langsung loopback dipercaya, sehingga jangan aktifkan panel pada host dengan pengguna lokal tak tepercaya. Tidak ada fungsi kendali proses via HTTP, terminal atau akses kredensial. Gunakan operasional systemd melalui akses admin terpisah.
