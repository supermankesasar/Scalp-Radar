"""Offline scanner and research tests."""
import os
import tempfile
from pathlib import Path

# app initializes its store and history at import time, before individual test patches.
_store = tempfile.TemporaryDirectory(prefix="scalp-radar-tests-")
os.environ["SCANNER_DB"] = str(Path(_store.name) / "signals.sqlite3")
for _key in ("SCANNER_R8_CAPTURE", "SCANNER_R7_FORWARD", "SCANNER_R12", "SCANNER_COMPACT",
             "SCANNER_WEBSOCKET", "SCANNER_OVERNIGHT"):
    os.environ.pop(_key, None)
