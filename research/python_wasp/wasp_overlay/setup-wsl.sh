#!/usr/bin/env bash
set -euo pipefail
# Explicit opt-in. Run under WSL with installed Wasp 0.26 and compatible Node.
if [ "$#" -ne 2 ]; then echo "Usage: bash setup-wsl.sh NEW_PROJECT_NAME /absolute/path/hybrid-v2-status.json"; exit 2; fi
name="$1"; snapshot="$2"
[[ "$name" =~ ^[a-zA-Z][a-zA-Z0-9-]*$ ]] || exit 2
[[ "$snapshot" = /* && -f "$snapshot" && ! -e "$name" ]] || exit 2
command -v wasp >/dev/null
overlay="$(cd "$(dirname "$0")" && pwd)"
wasp new "$name" -t minimal
cp "$overlay/main.wasp.ts" "$name/main.wasp.ts"
cp "$overlay/src/"*.ts* "$name/src/"
cd "$name"
printf 'SCANNER_WASP_V2=%s\n' "$snapshot" > .env.server
wasp install
wasp start
