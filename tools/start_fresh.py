"""Initialize or start a compact scanner in an isolated data directory."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]


def initialize(folder):
    from market_archive import MarketArchive, MARKET_LIMIT
    from scanner.screening_history import ScreeningHistory
    from signals import SignalStore
    folder = Path(folder).resolve()
    signal_path, market_path = folder/"signals.sqlite3", folder/"market.sqlite3"
    folder.mkdir(parents=True, exist_ok=True)
    if signal_path.exists() or market_path.exists() or any(folder.glob("*.sqlite*")):
        raise RuntimeError("Fresh directory is not empty; no databases changed: " + str(folder))
    signal_path.touch(exist_ok=False)
    store = SignalStore(signal_path)
    MarketArchive(market_path, threading.RLock(), max_bytes=MARKET_LIMIT)
    ScreeningHistory(store.path, store.lock)
    print("Initialized:", folder, flush=True)


def validate_pair(folder):
    folder = Path(folder).resolve()
    for name, table in (("signals.sqlite3", "screening_formulas"),
                        ("market.sqlite3", "market_observations")):
        p = folder / name
        if not p.is_file():
            raise RuntimeError("Fresh database pair incomplete: " + str(p))
        with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                raise RuntimeError("Not a fresh scanner database: " + str(p))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--init-only", action="store_true")
    p.add_argument("--port", type=int, default=8765)
    a = p.parse_args()
    folder = a.folder.resolve()
    if a.init_only:
        initialize(folder)
        return 0
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", a.port))
        except OSError as exc:
            raise RuntimeError("Port already used. Stop the existing scanner first.") from exc
    if not folder.exists() or not any(folder.iterdir()):
        initialize(folder)
    validate_pair(folder)
    env = dict(os.environ, SCANNER_COMPACT="1", SCANNER_DB=str(folder/"signals.sqlite3"),
               SCANNER_ALLOW_NEW_DB="0", SCANNER_WEBSOCKET="1", SCANNER_OVERNIGHT="1",
               SCANNER_BACKGROUND="1", SCANNER_LIVE_FILTER="R08_MULTI_CORE",
               SCANNER_PRESERVE_HISTORY="1", SCANNER_OPEN_BROWSER="1", SCANNER_LOCAL_SSE="0",
               HOST="127.0.0.1", PORT=str(a.port))
    return subprocess.call([sys.executable, "-u", str(ROOT/"app.py")], cwd=ROOT, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
