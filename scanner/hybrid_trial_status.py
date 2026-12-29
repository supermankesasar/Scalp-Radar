"""Read-only dashboard bridge to the last completed local Hybrid V3 trial.
Not a live feed, signal provider, database writer, or replay engine.
"""
import json
import re
from pathlib import Path

RUN_ID = re.compile(r"v3-\d{8}T\d{6}_\d{6}Z")
MAX_BYTES = 16 * 1024 * 1024

def trial_status(root):
    base = Path(root) / "hybrid-trials"
    empty = {"available": False, "mode": "HISTORICAL_DIAGNOSTIC",
             "signalAvailable": False}
    try:
        runs = sorted((p for p in base.iterdir() if RUN_ID.fullmatch(p.name)
                       and p.is_dir() and not p.is_symlink()), reverse=True)
        if not runs:
            return dict(empty, reason="NO_LOCAL_TRIAL")
        path = runs[0] / "summary.json"
        if path.is_symlink():
            return dict(empty, reason="INVALID_SUMMARY")
        with path.open("rb") as f:
            raw = f.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return dict(empty, reason="SUMMARY_TOO_LARGE")
        data = json.loads(raw)
        if (data.get("schema") != "hybrid-v3-status"
                or data.get("status") != "FINISHED"
                or data.get("error") is not None
                or data.get("signalAvailable") is not False):
            return dict(empty, reason="TRIAL_NOT_FINISHED")
        planned = data["discovery"]["planned"]
        cycles = data["cycles"]
        counts = data["counts"]
        if (type(planned) is not int or not 0 < planned <= 10000
                or type(cycles) is not int or not 0 < cycles <= 15
                or not isinstance(counts, dict)
                or any(k not in ("OK","WAIT","LATE","ERROR") or type(v) is not int or v < 0
                       for k,v in counts.items())
                or sum(counts.values()) != planned * cycles):
            return dict(empty, reason="INVALID_DENOMINATOR")
        commit = data.get("source_commit")
        finished = data.get("finished_wall_ms")
        if (not isinstance(commit,str) or not re.fullmatch(r"[0-9a-f]{40}",commit)
                or type(finished) not in (int,float) or not 0 < finished < 10**15):
            return dict(empty, reason="INVALID_PROVENANCE")
        return dict(empty, available=True, runId=runs[0].name, sourceCommit=commit,
                    finishedAt=finished, planned=planned, cycles=cycles,
                    observations=planned*cycles, ok=counts.get("OK",0),
                    coveragePct=100*counts.get("OK",0)/(planned*cycles))
    except FileNotFoundError:
        return dict(empty, reason="NO_COMPLETED_LOCAL_TRIAL")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return dict(empty, reason="INVALID_SUMMARY")
