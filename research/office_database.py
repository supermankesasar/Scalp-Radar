"""Office-only DB resolver. Existing configured location wins; no silent fallback."""
import argparse
from contextlib import closing
import os
import sqlite3
import sys
import tempfile
from pathlib import Path


def known_paths(drive, scanner, canonical, default):
    paths = [default, canonical, scanner / "data/signals.sqlite3",
             scanner / "signals.sqlite3"]
    # Bounded discovery across earlier Scalp Radar installations, not a whole-disk crawl.
    for folder in drive.iterdir():
        if not folder.is_dir() or not folder.name.lower().startswith(
                ("scalpradar", "scalp-radar", "scalp radar")):
            continue
        paths.extend(folder / p for p in ("signals.sqlite3", "data/signals.sqlite3",
                     "Active/signals.sqlite3",
                     "hybrid-trials/V3-Windows/data/signals.sqlite3"))
        for sub in folder.glob("ScalpRadar*"):
            if sub.is_dir():
                paths.extend([sub / "signals.sqlite3", sub / "data/signals.sqlite3"])
    return paths


def select(configured, candidates, default, on_d):
    """Return (mode, source). Explicit missing config never silently creates a DB."""
    if configured is not None:
        p = configured.resolve()
        if not p.is_file():
            raise RuntimeError(f"Configured database missing: {p}; refusing new database.")
        if on_d(p):
            return "existing", p
        other = {x.resolve() for x in candidates if x.is_file() and on_d(x.resolve())}
        if other:
            raise RuntimeError("Configured DB is outside D: but existing D: history also found: "
                               + ", ".join(map(str, sorted(other))) + "; use -Database to select.")
        return "migrate", p
    existing = sorted({p.resolve() for p in candidates if p.is_file()})
    if len(existing) > 1:
        raise RuntimeError("Multiple database histories; refusing to guess: "
                           + ", ".join(map(str, existing)) + "; use -Database to select.")
    if not existing:
        return "new", default
    p = existing[0]
    return ("existing" if on_d(p) else "migrate"), p


def backup_sidecar(source, dest):
    if dest.exists():
        raise RuntimeError(f"Research destination already exists: {dest}")
    fd, name = tempfile.mkstemp(prefix="research-migration-", suffix=".tmp", dir=dest.parent)
    os.close(fd)
    tmp = Path(name)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(tmp)) as dst:
                src.backup(dst)
                if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise RuntimeError(f"Research backup check failed: {source}")
        if os.name == "nt":
            tmp.rename(dest)
        else:
            os.link(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def resolve(scanner, drive, default):
    # Reuse the exact scanner location/migration modules shipped with the package.
    sys.path.insert(0, str(scanner))
    import database_location as loc
    import migrate_database as migration
    if migration.port_active():
        raise RuntimeError("Scanner still active; close normally before selecting a database.")
    on_d = lambda p: p.resolve().drive.upper() == drive.drive.upper()
    mode, source = select(loc.configured(), known_paths(drive, scanner, loc.canonical(), default),
                          default, on_d)
    print(f"Database mode: {mode}; source: {source}", file=sys.stderr)
    if mode == "existing":
        dest = source
    elif mode == "migrate":
        dest = default
        if not on_d(dest):
            raise RuntimeError("D: destination resolves outside D:")
        if dest.exists():
            raise RuntimeError(f"Destination exists: {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Research history is separate from production. Copy before switching config.
        for name in ("research_r8.sqlite", "swing_history.sqlite"):
            old = source.parent / name
            if old.is_file():
                backup_sidecar(old, dest.parent / name)
        migration.migrate(source, dest)
        print("SQLite backup verified; original retained.", file=sys.stderr)
    else:
        dest = default
        if not on_d(dest):
            raise RuntimeError("D: destination resolves outside D:")
        if any((dest.parent / name).exists() for name in ("research_r8.sqlite", "swing_history.sqlite")):
            raise RuntimeError("Research history exists but production DB missing; refusing to create.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Reserve without clobbering a DB created by another process.
        with dest.open("xb"):
            pass
        with sqlite3.connect(dest) as db:
            db.execute("PRAGMA user_version=0")
        db.close()
        print("No known DB found; created new D: database.", file=sys.stderr)
    if not on_d(dest):
        raise RuntimeError("Resolved database is not on D:")
    loc.save_location(dest)
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("scanner")
    args = parser.parse_args()
    drive = Path("D:/")
    default = drive / "ScalpRadar-Office-Data/Active/signals.sqlite3"
    try:
        print(resolve(Path(args.scanner).resolve(), drive, default))
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        print(f"Database resolver stopped: {exc}", file=sys.stderr)
        sys.exit(1)
