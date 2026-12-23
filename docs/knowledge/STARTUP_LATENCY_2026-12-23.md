# Startup latency audit — HOME / OFFICE

The identical research/unified_db.py blob at HOME 2b6a8fb and OFFICE e5be97d
ran PRAGMA quick_check over the entire growing SQLite database before starting
local_runner.py. This synchronous delay precedes browser and sockets. It also
affected HOME's choose_database. It is a proven code path, not yet timed on
either Windows PC. Cold disk, WAL recovery and one-off schema/index creation
can add time.

Routine existing database startup now verifies SQLite header/page alignment,
authoritative header page count where applicable (without WAL), required
schema and sample row readability in query_only mode. Logs check and duration.
No complete integrity certificate is implied. Migration backup/restore
retains quick_check explicitly, full=True retains integrity_check. Set
SCANNER_STARTUP_FULL_CHECK=1 for an exhaustive routine preflight if wanted.
No DB rotation/deletion/schema changes. Tests: 12 pass (migration, WAL,
wrong file, truncated file, read-only hashes, explicit checks). Cached fixture
437.7 MiB: quick_check 0.205s; bounded preflight 0.00046s on cloud filesystem.
Not a Windows disk benchmark.

Second latency: after browser bind, first scan requires 309 closed 5m bars,
229 each 15m/1h/4h, retries cache-skipped coins every 30s. Local seed and
REST gap restoration are separate, rate-limited, and can take time after HOME
outage. Old dashboard rows can be shown stale but never be new signals.
No weakening of feature freshness gates. Confirm /api/scan fields and
/api/runtime workers.local-cache-seed and five-minute-recovery; separate
pre-browser duration from cache warmup.

Packaged file lives in trial/research/unified_db.py. The live trial updater
does NOT include unified_db.py in its allowlist, so a one-time pinned file
replacement at normal shutdown is necessary; no main change or scanner
restart during a running session.
