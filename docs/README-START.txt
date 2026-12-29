SCALP RADAR - THREE FOLDER INSTALLATION / 21 DEC 2026

Root: D:\ScalpRadar (same on home and office PC).
  main\      Stable scanner, web UI, shared primitives and runtime.
  trial\     Experimental research code, settings and results.
  database\  One common active database for scanner and shadow capture.
  START.bat   Starts one scanner plus research worker.
  EXPORT.bat  Manual DETAIL export into trial\results.

Extract ZIP to D:\ so root START.bat exists. Double click START.bat.
If upgrading previous flat layout, existing D:\ScalpRadar\data is automatically
copied to database\ and verified. Old data and code are retained until you verify
the new installation. For a clean first install only main/trial/database dirs exist.
Legacy DB elsewhere including canonical C: is automatically recovered, unless
conflicting histories require attention. If original no longer exists, put
ScalpRadar-Backup.zip beside START.bat or in database\; do not erase backup.
A missing database and backup halts instead of silently creating new history.

Dependencies and temp files are inside main\runtime. Scan flags preserve
history. No automatic transactions, no promotion of trial formulas. Research
automatically exports once heartbeat fresh and runs grid and R8 audit together,
repeats every 180 minutes; edit trial\research-settings.json for next run.
Outputs to trial\results; derived snapshots there are audit artifacts, not
active databases. Overlapping rolling windows are exploratory only.
See main\runtime\worker.log for errors and progress.
Stop through Ctrl+C and wait for graceful shutdown.

Linux regression/restore/schema-init tested. Live scanner and PowerShell
bootstrap on actual Windows not yet verified. R8 lifecycle, alpha, Swing and
exact all-formula parity remain under investigation.

The GitHub live trial channel polls every five minutes and stages tested trial
releases without restarting the collector. See main/docs/knowledge/TRIAL_LIVE_UPDATE_2026-12-21.md.
Main changes still require a normal restart; trial updates never promote signals.

FRESH: Jalankan START-FRESH.bat setelah scanner lama dihentikan.
Database baru: D:\ScalpRadar\database\fresh\market.sqlite3 dan signals.sqlite3.
Tidak menghapus/migrasi database lama. Untuk update Fresh, gunakan paket lengkap.
