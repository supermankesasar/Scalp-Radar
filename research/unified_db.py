"""Single-root DB discovery/restore. Never overwrites or removes source history."""
from __future__ import annotations
import hashlib, json, os, shutil, sqlite3, tempfile, zipfile, time
from contextlib import closing
from pathlib import Path

DB_NAMES = ("signals.sqlite3", "research_r8.sqlite", "swing_history.sqlite")
LOG_NAMES = ("r10-heartbeat.json", "r10-runtime.jsonl")
ZIP_NAME = "ScalpRadar-Backup.zip"

def check(path, full=False, *, quick=False):
    """Bounded routine startup preflight; exhaustive checks for restores.
    SCANNER_STARTUP_FULL_CHECK=1 retains the former exhaustive startup check.
    A successful preflight is NOT a full integrity certificate.
    """
    started=time.monotonic()
    path=Path(path)
    if not path.is_file() or path.stat().st_size < 100:
        raise RuntimeError(f"Not a complete SQLite file: {path}")
    size=path.stat().st_size
    with path.open("rb") as f:header=f.read(100)
    page=int.from_bytes(header[16:18],"big")
    if page==1:page=65536
    if header[:16]!=b"SQLite format 3\0" or page<512 or page>65536 or page&(page-1) or size%page:
        raise RuntimeError(f"Invalid or truncated SQLite header/page size: {path}")
    # Header page count is authoritative only when its change counter matches
    # version-valid-for. In WAL mode a valid committed size may live in WAL.
    if (not Path(str(path)+"-wal").exists() and header[24:28]==header[92:96]
            and int.from_bytes(header[28:32],"big")*page>size):
        raise RuntimeError(f"Truncated SQLite database: {path}")
    thorough=full or quick or os.getenv("SCANNER_STARTUP_FULL_CHECK")=="1"
    mode="integrity_check" if full else "quick_check" if thorough else "startup preflight"
    print(f"Database {mode}: {path.name} ({size/1024**3:.2f} GiB)",flush=True)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=10)) as db:
            db.execute("PRAGMA query_only=ON")
            if thorough:
                rows=db.execute("PRAGMA integrity_check" if full else "PRAGMA quick_check").fetchall()
                if rows != [("ok",)]: raise RuntimeError(f"SQLite integrity failed: {path}: {rows[:3]}")
            if path.name=="signals.sqlite3":
                tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not {"events","market_observations"} <= tables:
                    raise RuntimeError(f"Not an initialized Scalp Radar history: {path}")
                # Exercise each root btree without walking the historical archive.
                db.execute("SELECT * FROM events LIMIT 1").fetchone()
                db.execute("SELECT * FROM market_observations LIMIT 1").fetchone()
            else:db.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
    except sqlite3.DatabaseError as exc:
        raise RuntimeError(f"SQLite {mode} failed: {path}: {exc}") from exc
    print(f"Database {mode} OK in {time.monotonic()-started:.2f}s" +
          (" (not a full integrity check)" if not thorough else ""),flush=True)

def backup(source, dest):
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro", uri=True, timeout=10)) as a, closing(sqlite3.connect(dest)) as b:
        a.backup(b,pages=1000,sleep=.05)
    check(dest,quick=True)

def publish(src, dest):
    if dest.exists(): raise RuntimeError(f"Restore destination exists: {dest}")
    if os.name=="nt":src.rename(dest)
    else:os.link(src,dest)

def migrate(source_dir, data, archive=None):
    """Stage each DB, verify, publish primary last. Original/ZIP always retained."""
    data.mkdir(parents=True,exist_ok=True)
    if (data/DB_NAMES[0]).exists():raise RuntimeError("Primary history already exists; no overwrite")
    for n in DB_NAMES[1:]:
        if (data/n).exists():raise RuntimeError(f"Orphan research history at destination: {data/n}; refusing overwrite")
    size=0
    if archive:
        with zipfile.ZipFile(archive) as z:
            members={i.filename:i for i in z.infolist() if i.filename in set(DB_NAMES+LOG_NAMES+tuple(n+"-wal" for n in DB_NAMES))}
            if DB_NAMES[0] not in members:raise RuntimeError("Backup ZIP has no signals.sqlite3")
            if len(members)!=sum(i.filename in members for i in z.infolist()):raise RuntimeError("Duplicate DB member in backup")
            size=sum(i.file_size for i in members.values())*2
    else:size=sum((source_dir/n).stat().st_size for n in DB_NAMES+tuple(n+"-wal" for n in DB_NAMES) if (source_dir/n).is_file())
    if shutil.disk_usage(data).free<size+128*1024*1024:
        raise RuntimeError("Insufficient D: space for verified restore; source untouched")
    with tempfile.TemporaryDirectory(prefix=".restore-",dir=data) as t:
        stage=Path(t);ready=stage/"verified";ready.mkdir()
        if archive:
            source_dir=stage/"source";source_dir.mkdir()
            with zipfile.ZipFile(archive) as z:
                for n in members:
                    with z.open(n) as a,(source_dir/n).open("xb") as b:shutil.copyfileobj(a,b,1024*1024)
        for n in DB_NAMES:
            src=source_dir/n
            if src.is_file():
                backup(src,ready/n)
        if not (ready/DB_NAMES[0]).is_file():raise RuntimeError("No signals.sqlite3 found")
        for n in LOG_NAMES:
            src=source_dir/n
            if src.is_file() and not (data/("legacy-"+n)).exists():shutil.copy2(src,ready/("legacy-"+n))
        # Stop before publishing any file if a destination appeared.
        for src in ready.iterdir():
            if (data/src.name).exists():raise RuntimeError(f"Restore collision: {src.name}")
        for src in sorted(ready.iterdir(),key=lambda x:x.name==DB_NAMES[0]):publish(src,data/src.name)
    check(data/DB_NAMES[0],quick=True)
    return data/DB_NAMES[0]

def discovered(drive):
    paths=[]
    for f in drive.iterdir():
        if not f.is_dir() or not f.name.lower().startswith(("scalpradar","scalp-radar","scalp radar")):continue
        paths += [f/"signals.sqlite3",f/"data/signals.sqlite3",f/"database/signals.sqlite3",f/"Active/signals.sqlite3",
                  f/"hybrid-trials/V3-Windows/data/signals.sqlite3"]
        for sub in f.glob("ScalpRadar*"):
            if sub.is_dir():paths += [sub/"signals.sqlite3",sub/"data/signals.sqlite3"]
    return paths

def legacy_config(home):
    paths=[]
    if os.environ.get("SCANNER_DB"):paths.append(Path(os.environ["SCANNER_DB"]))
    cfg=home/"database-location.json"
    if cfg.is_file():
        try:paths.append(Path(json.loads(cfg.read_text(encoding="utf-8-sig"))["database"]))
        except (OSError,ValueError,TypeError,KeyError):print(f"Ignoring malformed legacy path metadata: {cfg}",flush=True)
    return paths

def resolve(root, legacy, configured=(), other=(), archives=(), allow_new=False):
    data=root/"database";dest=data/DB_NAMES[0]
    if dest.is_file():
        check(dest)
        return dest
    if any((data/n).exists() for n in DB_NAMES[1:]):raise RuntimeError("Research history exists but primary missing; refusing empty DB")
    # A valid configured source wins over unconfigured archives; obsolete missing
    # paths may refer to deleted installations. Never manufacture a replacement.
    # Prior single-root release used data/. Prefer its already-active history,
    # even if the retained C: original still exists. Never overwrite database/.
    prior=root/"data"/DB_NAMES[0]
    active=list(dict.fromkeys(p.resolve() for p in configured if p.is_file()))
    candidates=list(dict.fromkeys(p.resolve() for p in [legacy,*other] if p.is_file()))
    sources=[prior.resolve()] if prior.is_file() else active or candidates
    if len(sources)>1:raise RuntimeError("Multiple existing DB histories; select/retain correct backup first: "+", ".join(map(str,sources)))
    if sources:
        print(f"Restoring existing history from {sources[0]} (original retained)",flush=True)
        return migrate(sources[0].parent,data)
    found=list(dict.fromkeys(p.resolve() for p in archives if p.is_file()))
    if len(found)>1:
        hashes={_digest(p) for p in found}
        if len(hashes)>1:raise RuntimeError("Multiple different backup ZIPs; put the desired one in the application folder")
    if found:
        print(f"Restoring {found[0]} (backup retained)",flush=True)
        return migrate(None,data,found[0])
    if not allow_new:raise RuntimeError("No prior DB/backup found. Put ScalpRadar-Backup.zip next to START.bat and retry. No empty DB created.")
    data.mkdir(parents=True,exist_ok=True)
    with dest.open("xb"):pass
    # Only an explicit new installation may initialize an empty DB.
    return dest

def _digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
    return h.hexdigest()

