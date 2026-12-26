"""Export a bounded, independent R8 research SQLite subset.
The production archive and R8 store cannot share a transactional snapshot.
This module never creates or updates either source database.
"""
import hashlib
import sqlite3
import tempfile
import time
import zlib
from contextlib import closing
from pathlib import Path

from r8_shadow import schema

DAY = 86_400_000
NAME = "detail/research_r8.sqlite"
TABLES = ("r8_coverage_manifests", "r8_coverage_compact", "r8_raw_triggers",
          "r8_quote_probes", "r8_quote_samples")


def export_into(z, production, now, budget, *, seconds=20, max_raw_bytes=128*1024*1024):
    """All-or-nothing 24h subset, with dependency rows and explicit omissions.

    budget is compressed bytes available including ZIP overhead. Missing or
    oversized data is NOT represented as an empty successful sample.
    """
    production = Path(production).resolve()
    source = production.parent / "research_r8.sqlite"
    info = dict(schema="r8-research-export-v1", fromExclusiveMs=now-DAY,
                toInclusiveMs=now, independentlyFrozen=True,
                scope="rolling capture preview; not a full database backup")
    if not source.is_file():
        return dict(info, status="unavailable", reason="research database absent")
    if source.samefile(production):
        return dict(info, status="unavailable", reason="research database aliases production")
    if budget <= 4096:
        return dict(info, status="size_limit")
    deadline = time.monotonic() + seconds
    start = now-DAY
    try:
        with tempfile.TemporaryDirectory(prefix="r8-export-") as tmp:
            target = Path(tmp)/source.name
            counts = {}
            with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro", uri=True, timeout=2)) as src, \
                 closing(sqlite3.connect(target)) as dst:
                src.execute("PRAGMA query_only=ON")
                src.set_progress_handler(lambda:int(time.monotonic() >= deadline), 10000)
                src.execute("BEGIN")
                src_tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not set(TABLES) <= src_tables:
                    return dict(info,status="unavailable",reason="capture schema incomplete",
                                missing=sorted(set(TABLES)-src_tables))
                info["unexportedTables"] = sorted(src_tables-set(TABLES)-{"sqlite_sequence"})
                dst.execute("PRAGMA foreign_keys=ON")
                dst.execute("PRAGMA max_page_count=%d" % max(1,max_raw_bytes//4096))
                schema(dst)
                queries = (
                    ("r8_coverage_manifests", "SELECT * FROM r8_coverage_manifests WHERE manifest_hash IN (SELECT manifest_hash FROM r8_coverage_compact WHERE minute_ts>? AND minute_ts<=?)", (start,now)),
                    ("r8_coverage_compact", "SELECT * FROM r8_coverage_compact WHERE minute_ts>? AND minute_ts<=?", (start,now)),
                    ("r8_raw_triggers", "SELECT * FROM r8_raw_triggers WHERE ts_ms>? AND ts_ms<=? AND cutoff<=ts_ms", (start,now)),
                    ("r8_quote_probes", "SELECT p.* FROM r8_quote_probes p JOIN r8_raw_triggers t USING(trigger_id) WHERE t.ts_ms>? AND t.ts_ms<=? AND t.cutoff<=t.ts_ms AND p.due_ts<=? AND (p.sample_ts IS NULL OR p.sample_ts<=?) AND (p.source_ts IS NULL OR p.source_ts<=?)", (start,now,now,now,now)),
                    ("r8_quote_samples", "SELECT p.* FROM r8_quote_samples p JOIN r8_raw_triggers t USING(trigger_id) WHERE t.ts_ms>? AND t.ts_ms<=? AND t.cutoff<=t.ts_ms AND p.sample_ts<=? AND p.source_ts<=?", (start,now,now,now)),
                )
                for table,sql,args in queries:
                    # Check exact schema: unknown future versions must be adapted, not stripped.
                    expected = [r[1] for r in dst.execute("PRAGMA table_info("+table+")")]
                    cursor = src.execute(sql,args)
                    if [d[0] for d in cursor.description] != expected:
                        raise ValueError("unsupported columns in "+table)
                    insert = "INSERT INTO "+table+" VALUES("+",".join("?" for _ in expected)+")"
                    counts[table] = 0
                    while True:
                        if time.monotonic() >= deadline:
                            raise TimeoutError("R8 capture export deadline")
                        batch = cursor.fetchmany(512)
                        if not batch:
                            break
                        dst.executemany(insert,batch)
                        counts[table] += len(batch)
                dst.commit()
                if dst.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("R8 foreign key check failed")
            # Measure actual deflate bytes without loading SQLite into RAM.
            if target.stat().st_size > max_raw_bytes:
                return dict(info,status="size_limit",rows=counts)
            compressor=zlib.compressobj(6,zlib.DEFLATED,-15)
            digest=hashlib.sha256()
            compressed=0
            with target.open("rb") as f:
                for chunk in iter(lambda:f.read(65536),b""):
                    if time.monotonic() >= deadline:
                        raise TimeoutError("R8 compression deadline")
                    digest.update(chunk)
                    compressed+=len(compressor.compress(chunk))
                    if compressed+4096>budget:
                        return dict(info,status="size_limit",rows=counts)
            compressed+=len(compressor.flush())
            if compressed+4096>budget:
                return dict(info,status="size_limit",rows=counts)
            z.write(target,NAME,compress_type=8,compresslevel=6)
            return dict(info,status="ok" if not info["unexportedTables"] else "partial",
                        file=NAME,rows=counts,sha256=digest.hexdigest(),
                        rawBytes=target.stat().st_size,compressedBytes=z.getinfo(NAME).compress_size)
    except (sqlite3.Error,OSError,ValueError) as exc:
        return dict(info,status="query_error",reason=str(exc)[:200])
