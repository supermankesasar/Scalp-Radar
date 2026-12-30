LEGACY OFFICE RESEARCH INSTRUCTIONS (historical). For normal Windows operation use START.bat and README.md.

SUPERSEDED: use START.bat and README-START.txt for the one-root D:\ScalpRadar distribution.

SCALP RADAR OFFICE RESEARCH — 21 Dec 2026
1. Extract this ZIP to any folder on D:. Close any currently running Scalp Radar scanner normally. Do not delete old databases.
2. Double-click START-OFFICE.bat (PowerShell / Python 3 on Windows).
3. Automatic DB selection: existing saved SCANNER_DB/config is authoritative; otherwise detect known Scalp Radar installations on D: and the old canonical C: DB. A sole old C: database is backed up to D: (original retained, R8/Swing sidecars copied); a genuinely new installation creates D:\ScalpRadar-Office-Data\Active\signals.sqlite3. Missing configured paths or competing histories STOP with diagnostic; only then use explicit -Database with the PowerShell launcher. No routine manual selection.
4. One scanner starts visibly and one background worker handles regular DETAIL exports, grid, R8 backup/evaluation and benchmark. Scanner package is the original user-supplied preview, not an asserted GitHub release. No automatic trades or production ranking changes. No C: database fallback.
5. See D:\ScalpRadar-Office-Research\worker.log and Results. office-settings.json allows interval (30–720m), regime on/off, horizons, entryDelays, targetsPct and stopsPct; edits apply starting next complete export. Default 180m; first run waits for fresh heartbeat then exports immediately.
6. To stop: close scanner normally; worker waits for heartbeat. Stop the hidden research worker if desired from Task Manager; do not force kill scanner. Do not launch a second worker. On first run, NumPy installed into a D: virtualenv only if missing.
7. Windows launcher is not yet tested on this PC. Linux regression 18/18 passed plus custom grid smoke; actual replay and R8 historical audit performed on uploaded data. First export/grid can take several minutes. If error, send worker.log plus latest export.log, grid.log or r8.log. Preserve old C: source after migration until D: database verified. No auto order.

8. Upload DETAIL.zip, matching AUDIT.json, and RESEARCH-BATCH.zip from Results. If research ZIP exceeds 100 MB, split selected outputs.

9. Python startup fix: prefer py -3, ignore Store python.exe aliases, probe actual Python 3.10+, and start scanner with the verified executable. If no real Python is installed, install Python 3.12 and restart. Windows native stderr probes are nonfatal; actual exit codes checked.
