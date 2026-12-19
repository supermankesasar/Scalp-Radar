#!/usr/bin/env bash
# Android Debian/PRoot, or Linux. No secrets in source or command history.
set -euo pipefail
cd "$(dirname "$0")/../.."
PY=".venv-hybrid/bin/python"
if [[ ! -x "$PY" ]]; then echo "Create .venv-hybrid and install requirements first."; exit 1; fi
if [[ "${1:-}" == "--retry" ]]; then
  [[ $# == 2 ]] || { echo "Usage: bash archive/launchers/START-HYBRID-V3-ANDROID.sh --retry RUN_ID"; exit 1; }
  "$PY" -m research.python_wasp.archive_v3 "$2"
  exit
fi
[[ $# == 0 ]] || { echo "Use no arguments or --retry RUN_ID"; exit 1; }
command -v gh >/dev/null
command -v git >/dev/null
"$PY" -m research.python_wasp.archive_v3 v3-20000101T000000_000000Z --check
run_id="$("$PY" -c 'from datetime import datetime, timezone; print(datetime.now(timezone.utc).strftime("v3-%Y%m%dT%H%M%S_%fZ"))')"
echo "Run: $run_id"
"$PY" -m unittest research.python_wasp.test_candidate research.python_wasp.test_trial research.python_wasp.test_v2 research.python_wasp.test_v3 research.python_wasp.test_archive_v3 -v
set +e
"$PY" -m research.python_wasp.trial_v3 --minutes 15 --no-browser --run-id "$run_id"
trial_rc=$?
set -e
if [[ -f "hybrid-trials/$run_id/summary.json" ]]; then
  if ! "$PY" -m research.python_wasp.archive_v3 "$run_id"; then
    echo "Upload or verification failed. Data kept. Retry: bash archive/launchers/START-HYBRID-V3-ANDROID.sh --retry $run_id"
    exit 1
  fi
else
  echo "No terminal summary; local data preserved."
  exit 1
fi
exit "$trial_rc"
