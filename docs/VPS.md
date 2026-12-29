# Scalp Radar di VPS Linux

Target awal adalah satu scanner di Ubuntu 24.04 dengan systemd. Dashboard dipakai secara pribadi melalui SSH. API aplikasi belum memiliki login. Jangan membuka port 8765 di firewall publik. Untuk akses bersama, pasang autentikasi dan HTTPS di depan aplikasi terlebih dahulu.

## Instalasi baru

Gunakan akun administrator VPS. Perintah berikut mengasumsikan folder aplikasi dan akun layanan belum ada. Kode dan data disimpan terpisah. Mesin kantor dan rumah tidak perlu dihubungkan.

```sh
sudo apt-get update
sudo apt-get install -y git python3-venv curl
sudo useradd --system --user-group --home-dir /var/lib/scalp-radar --shell /usr/sbin/nologin scalpradar
sudo git clone --branch main --single-branch https://github.com/supermankesasar/Scalp-Radar.git /opt/scalp-radar
cd /opt/scalp-radar
sudo python3 -m venv .venv
sudo .venv/bin/python -m pip install -r requirements-unified.txt
sudo install -d -m 0750 -o scalpradar -g scalpradar /var/lib/scalp-radar
sudo install -m 0644 tools/scalp-radar.service /etc/systemd/system/scalp-radar.service
```

Untuk VPS baru yang memang perlu riwayat kosong, inisialisasi sekali. Langkah ini berhenti jika file tujuan sudah ada. Untuk memakai riwayat yang ada, lewati langkah ini dan gunakan salinan SQLite konsisten dalam keadaan offline. Jangan menyalin hanya file utama saat WAL masih aktif.

```sh
sudo -u scalpradar .venv/bin/python -B -c 'from pathlib import Path; from signals import SignalStore; p=Path("/var/lib/scalp-radar/signals.sqlite3"); p.touch(exist_ok=False); SignalStore(p)'
```

## Menjalankan dan memeriksa

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now scalp-radar
sudo systemctl status scalp-radar --no-pager
curl -fsS http://127.0.0.1:8765/api/health
curl -fsS http://127.0.0.1:8765/api/websocket
sudo journalctl -u scalp-radar -n 40 --no-pager
```

Health mengecek aplikasi dan akses ke database. Periksa juga koneksi WebSocket, waktu candle, jumlah koin siap serta ruang disk. Data Binance perlu tersedia di jaringan VPS. Saat startup, skor Experimental menunggu 99 candle lengkap per timeframe. Arsip dapat bertambah terus.

Dari komputer pribadi, ganti `pengguna` dan `alamat-vps` lalu jalankan perintah berikut. Selama SSH tersambung, buka [dashboard VPS](http://127.0.0.1:18765) di browser.

```sh
ssh -N -L 127.0.0.1:18765:127.0.0.1:8765 pengguna@alamat-vps
```

## Pengaturan dan pembaruan

Profil [systemd](../tools/scalp-radar.service) memakai Futures R08 Core, cache WebSocket, arsip lokal dan dua proses kalkulasi. SSE lokal, browser otomatis dan batch riset Windows dinonaktifkan. Profil ini tidak menyinkronkan database Windows.

Untuk konfigurasi lokal yang tetap terpisah dari Git, tambahkan `SCANNER_FORMULAS=/etc/scalp-radar-formulas.json` di `/etc/scalp-radar.env`. Salin contoh dari `/opt/scalp-radar/formulas.json` ke lokasi tersebut dan beri izin baca kepada akun layanan. Sesudah mengganti lokasi, restart sekali. Perubahan isi formula terbaca pada siklus menit berikutnya.

```sh
cd /opt/scalp-radar
sudo git status --short
sudo git fetch origin main
sudo git log --oneline HEAD..origin/main
sudo systemctl stop scalp-radar
sudo git merge --ff-only origin/main
sudo .venv/bin/python -m pip install -r requirements-unified.txt
sudo install -m 0644 tools/scalp-radar.service /etc/systemd/system/scalp-radar.service
sudo systemctl daemon-reload
sudo systemctl start scalp-radar
curl -fsS --retry 5 --retry-connrefused http://127.0.0.1:8765/api/health
```

Referensi resmi [systemd.exec](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html) dan [OpenSSH](https://man.openbsd.org/ssh).
