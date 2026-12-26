# Python + Wasp research candidate (not production)

Read [Knowledge Base](../../docs/knowledge/archive/PYTHON_WASP_STACK.md). Existing Python and native Node launchers are untouched. Use a separate checkout and venv; do not install into production.

## Offline first (Windows PowerShell, repository root, Python 3.11/3.12)

    py -3.12 -m venv .venv-research
    .\.venv-research\Scripts\python.exe -m pip install -r research/python_wasp/requirements.txt
    .\.venv-research\Scripts\python.exe -m unittest research.python_wasp.test_candidate -v
    .\.venv-research\Scripts\python.exe -m research.python_wasp.run --output python-wasp-preview.json

Default is a deterministic synthetic fixture. The diagnostic output compares TA-Lib and existing scan_math on the same closed rows. The JSON is separate and never touches SQLite. A failed run does not update the last good file, whose actual cutoff remains visible.

Optional one-shot REST check only after stopping the existing scanner and confirming network access and rate budget:

    .\.venv-research\Scripts\python.exe -m research.python_wasp.run --live --venue mexc --symbol BTC/USDT:USDT --output python-wasp-preview.json

No background loop or private APIs. Use binanceusdm for the other venue. CCXT OHLCV volume units and missing quote/taker fields are not inferred. One venue at a time; no automatic fallback or actual signal.

## Wasp overlay (experimental, not a compiled Wasp distribution)

Wasp 0.26 docs: https://wasp.sh/docs/features/spec and https://wasp.sh/docs/features/data/operations/queries. On Windows the documented CLI platform is WSL. Create a minimal Wasp starter with the 0.26-compatible CLI in a separate WSL directory, copy overlay main.wasp.ts and src files into it. Set SCANNER_WASP_PREVIEW on the Wasp **server** to the absolute readable WSL path of the generated JSON, e.g. /mnt/d/research/python-wasp-preview.json, then follow Wasp starter installation/start instructions. Keep it local, no cloud deployment or remote access. The starter, generated package dependencies and WSL path are not bundled or verified. No Prisma migration or existing database access. Reload displays the saved observation; it does not fetch market data.

Python modules and Wasp build have not been executed in this chat. Dependency ranges are provisional; freeze a lock after verified Windows/WSL installation and run the offline checks. No live performance claim.

## One-hour PC trial (1 Dec user approved)

Stop START-AUTO and all existing collectors (including other ports/IP peers). Update main and double-click START-HYBRID-TRIAL.bat. Dedicated Python 3.12 venv, dependency install, offline checks, then 60-minute session. No parallel heavy scanner. Default-port checks cannot detect all processes. Local fallback dashboard http://127.0.0.1:8801; no WSL needed for this fallback. Automatically stops after duration (an in-flight request may finish slightly later), Ctrl+C for early stop. Up to four sequential OHLCV requests per minute (BTC and ETH 1m, both venues), reuse CCXT clients, metadata loaded per venue, no catch-up burst; rate limit/DDoS cooldown 300s, permission cooldown 3600s, network cooldown 60s. No order flow, WS trial, production ranking or all-pair claim. Logs are separate: hybrid-trials/<UTC-run>/trial.jsonl and summary.json. Send both files. Latest successful MEXC BTC preview is written in the same directory for optional Wasp; failure is not silent substitution by Binance. Windows native fallback is NOT Wasp; Wasp requires WSL setup per official docs and separate starter/build. See knowledge base for scope and CI evidence.

## V2: 15-minute Windows test, Binance primary
Stop other collectors, run START-HYBRID-V2.bat (not old 60-minute baseline launcher). Setup/dependency installation and metadata discovery are before 15-minute measurement. Local fallback dashboard :8801. 24 fixed Binance bases, four MEXC major comparisons; unsupported symbols explicitly WAIT. Native Binance final 1m WebSocket with native CCXT REST bootstrap/gap recovery, MEXC ticker/kline Protobuf diagnostic and closed 1m CCXT REST. 2s target start, 15s evaluation deadline, no trade signals. Send cycles.jsonl + summary.json. Optional Wasp: in WSL with Wasp 0.26 installed, run bash research/python_wasp/wasp_overlay/setup-wsl.sh ScalpRadarTrial /absolute/WSL/path/to/hybrid-v2-status.json from a writable location. Script creates new minimal starter (refuses existing directory), copies overlay, installs dependencies and starts Wasp. Not built or tested on PC; native fallback doesn't require WSL. Do not expose network interfaces. Old preview instructions above are historical for v1.

The historical START-HYBRID-TRIAL.bat now forwards to V2 as well. Binance cycle results are published before MEXC completes. Measurement is capped at 15 minutes; setup/discovery and graceful request/shutdown can add overhead.
