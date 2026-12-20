"""R8 frozen research storage primitives; never write the production SQLite.

Coverage tuple order is symbol-major, direction-major, family-minor. Only a
real evaluated rejection is eligible as a non-trigger control.
"""
import hashlib
import json
import math
import sqlite3
import zlib
from contextlib import closing
from pathlib import Path
from filters.r7_live import RULES

VERSION = "R8 v1.0-frozen"
COVERAGE_VERSION = "r8_cov_v1"
DIRECTIONS = ("LONG", "SHORT")
NO_TRIGGER, TRIGGERED, NOT_EVALUATED, DATA_UNAVAILABLE = range(4)
MINUTE = 60_000


def manifest(symbols):
    symbols = tuple(sorted(set(symbols)))
    parts = (symbols, DIRECTIONS, RULES)
    encoded = tuple(json.dumps(part, separators=(",", ":")) for part in parts)
    digest = hashlib.sha256(("|".join((COVERAGE_VERSION, *encoded))).encode()).hexdigest()
    return digest, *encoded


def pack_coverage(codes):
    """High nibble first; within each nibble PATH occupies the high two bits."""
    data = bytearray((len(codes) + 1) // 2)
    for i, (path, book) in enumerate(codes):
        if path not in range(4) or book not in range(4):
            raise ValueError("invalid coverage code")
        data[i // 2] |= ((path << 2) | book) << (4 if i % 2 == 0 else 0)
    return zlib.compress(data, 6)


def unpack_coverage(blob, count):
    if count < 0:
        raise ValueError("invalid tuple count")
    data = zlib.decompress(blob)
    if len(data) != (count + 1) // 2 or (count % 2 and data[-1] & 15):
        raise ValueError("invalid coverage length or padding")
    out = []
    for i in range(count):
        value = (data[i // 2] >> (4 if i % 2 == 0 else 0)) & 15
        out.append((value >> 2, value & 3))
    return out


def controls(symbols, blob, count, direction, family, lane):
    keys = [(s, d, f) for s in symbols for d in DIRECTIONS for f in RULES]
    if count != len(keys) or lane not in ("PATH", "BOOK"):
        raise ValueError("coverage schema mismatch")
    k = 0 if lane == "PATH" else 1
    return [s for (s, d, f), code in zip(keys, unpack_coverage(blob, count))
            if d == direction and f == family and code[k] == NO_TRIGGER]


def separate_path(production, target, name):
    production, target = Path(production).resolve(), Path(target).resolve()
    if (target.name != name or target == production
            or (target.exists() and production.exists() and target.samefile(production))):
        raise ValueError("research database must be physically separate")
    # Refuse to repurpose a production database copied under the research name.
    if target.exists():
        with closing(sqlite3.connect(target.as_uri()+"?mode=ro", uri=True)) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables & {"r12_entries", "r12_events", "market_observations", "events", "signals"}:
            raise ValueError("research target contains production tables")
    return target


def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS r8_coverage_manifests(
        manifest_hash TEXT PRIMARY KEY, schema_version TEXT NOT NULL,
        symbols_json TEXT NOT NULL, directions_json TEXT NOT NULL,
        families_json TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS r8_coverage_compact(
        minute_ts INTEGER PRIMARY KEY, manifest_hash TEXT NOT NULL
            REFERENCES r8_coverage_manifests(manifest_hash),
        tuple_count INTEGER NOT NULL, blob_zlib BLOB NOT NULL);
    CREATE TABLE IF NOT EXISTS r8_raw_triggers(
        trigger_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
        symbol TEXT NOT NULL, family TEXT NOT NULL, direction TEXT NOT NULL,
        cutoff INTEGER NOT NULL, ts_ms INTEGER NOT NULL, lane TEXT NOT NULL,
        price_ref REAL NOT NULL, atr15m REAL, atr5m REAL NOT NULL,
        book_bid_t0 REAL, book_ask_t0 REAL, spread_pct REAL, qvol24h REAL,
        payload TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS r8_quote_probes(
        trigger_id TEXT NOT NULL REFERENCES r8_raw_triggers(trigger_id),
        delay_s INTEGER NOT NULL, due_ts INTEGER NOT NULL,
        sample_ts INTEGER, source_ts INTEGER, bid REAL, ask REAL, status TEXT NOT NULL,
        PRIMARY KEY(trigger_id,delay_s));
    CREATE TABLE IF NOT EXISTS r8_quote_samples(
        trigger_id TEXT NOT NULL REFERENCES r8_raw_triggers(trigger_id),
        sample_ts INTEGER NOT NULL, source_ts INTEGER NOT NULL,
        bid REAL NOT NULL, ask REAL NOT NULL,
        PRIMARY KEY(trigger_id,sample_ts,source_ts));
    """)


def save_coverage(db, minute_ts, symbols, codes):
    symbols = sorted(set(symbols))
    digest, sj, dj, fj = manifest(symbols)
    values = [codes.get((s,d,f), (DATA_UNAVAILABLE, NOT_EVALUATED))
              for s in symbols for d in DIRECTIONS for f in RULES]
    db.execute("INSERT OR IGNORE INTO r8_coverage_manifests VALUES(?,?,?,?,?)",
               (digest, COVERAGE_VERSION, sj, dj, fj))
    db.execute("INSERT OR IGNORE INTO r8_coverage_compact VALUES(?,?,?,?)",
               (minute_ts, digest, len(values), pack_coverage(values)))


def quote_at(book, now, connected):
    """Use real exchange and receipt times; no stale or future snapshots."""
    if book is None or connected is None:
        return None
    bid, ask, source, receipt = book
    if (not all(math.isfinite(v) for v in book)
            or not 0 < bid <= ask or connected > receipt
            or not 0 <= now-source <= 5000 or not 0 <= now-receipt <= 5000):
        return None
    return bid, ask, source, receipt


class Collector:
    """Opt-in, bounded queue. Collection runs on its own worker, never WS receive.

    This stage preserves raw R7 triggers and coverage; it does not invent
    lifecycle transitions or re-evaluate R7 formulas.
    """
    def __init__(self, production, engine):
        import queue
        import threading
        import uuid
        self.path = separate_path(production, Path(production).parent/"research_r8.sqlite",
                                  "research_r8.sqlite")
        self.session_id = uuid.uuid4().hex
        self.engine = engine
        self.queue = queue.Queue(maxsize=256)
        self.done = threading.Event()
        self.error = None
        self.dropped = 0
        self.worker = threading.Thread(target=self._run, name="r8-storage", daemon=True)
        self.worker.start()

    def offer(self, cutoff, symbols, coverage, triggers):
        import queue
        if self.done.is_set() or not self.worker.is_alive():
            self.dropped += 1
            return
        try:
            self.queue.put_nowait((cutoff, tuple(symbols), dict(coverage), tuple(triggers)))
        except queue.Full:
            self.dropped += 1

    def close(self):
        self.done.set()
        self.worker.join(timeout=10)

    def _run(self):
        import queue
        import time
        from contextlib import closing
        from filters import r12
        pending = {}
        clock = lambda: int(time.time()*1000)
        try:
            with closing(sqlite3.connect(self.path, timeout=5)) as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("PRAGMA foreign_keys=ON")
                schema(db)
                while not self.done.is_set() or not self.queue.empty():
                    try:
                        cut, syms, codes, triggers = self.queue.get(timeout=.20)
                    except queue.Empty:
                        triggers = None
                    if triggers is not None:
                        with db:
                            save_coverage(db, cut+1, syms, codes)
                            for s, family, direction, ts, atr5, price, bid, ask, spread, gated, qvol in triggers:
                                # As-of filter excludes late repair inserted after original decision.
                                raw = self.engine.candles(s,"15m",15,cut+1,observed_at=ts)
                                parsed = r12.parse(raw or [],cut)
                                expected = (cut+1)//(15*MINUTE)*15*MINUTE-1
                                atr15 = r12.atr(parsed) if r12.contiguous(parsed,15*MINUTE,expected) else None
                                for lane in ("PATH","BOOK"):
                                    if lane=="BOOK" and not gated:
                                        continue
                                    identity=f"{self.session_id}:{s}:{family}:{direction}:{cut}:{lane}"
                                    db.execute("INSERT OR IGNORE INTO r8_raw_triggers VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                        (identity,self.session_id,s,family,direction,cut,ts,lane,price,atr15,atr5,bid,ask,spread,qvol,
                                         json.dumps({"source":"R7","atr15_source":"cache_as_of_decision","lifecycle":"UNAVAILABLE"})))
                                    if lane=="BOOK":
                                        # Probe t0 is the actual R7 snapshot, not a later read.
                                        db.execute("INSERT OR IGNORE INTO r8_quote_probes VALUES(?,?,?,?,?,?,?,?)",
                                                   (identity,0,ts,ts,None,bid,ask,"R7_T0"))
                                        pending[identity]=(s,ts,[15,30,60],None)
                    now=clock()
                    with db:
                        for identity,(s,t0,delays,last_receipt) in list(pending.items()):
                            with self.engine.lock:
                                b=self.engine.best_book.get(s)
                                connected=self.engine.connected.get((s,"depth"))
                            book=quote_at(b,now,connected)
                            if book and t0<book[3]<=t0+65000 and book[3]!=last_receipt:
                                db.execute("INSERT OR IGNORE INTO r8_quote_samples VALUES(?,?,?,?,?)",
                                           (identity,book[3],book[2],book[0],book[1]))
                                last_receipt=book[3]
                            for delay in delays[:]:
                                due=t0+delay*1000
                                if now<due and not self.done.is_set():
                                    continue
                                # Never substitute a much-later or before-due sample.
                                observed=book if book and due<=book[3]<=now<=due+5000 else None
                                if now<due:
                                    status="SHUTDOWN"
                                elif now>due+5000:
                                    status="PROBE_MISSED"
                                else:
                                    status="OK" if observed else "PROBE_STALE"
                                if status=="PROBE_STALE" and now<due+1000 and not self.done.is_set():
                                    continue
                                db.execute("INSERT OR IGNORE INTO r8_quote_probes VALUES(?,?,?,?,?,?,?,?)",
                                    (identity,delay,due,observed[3] if observed else None,observed[2] if observed else None,
                                     observed[0] if observed else None,observed[1] if observed else None,status))
                                delays.remove(delay)
                            if now>=t0+65000 or self.done.is_set() or not delays:
                                del pending[identity]
                            else:
                                pending[identity]=(s,t0,delays,last_receipt)
        except Exception as exc:
            self.error=str(exc)[:200]
            print("R8 storage stopped:",self.error,flush=True)
