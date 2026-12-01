#!/bin/bash
# macOS entry point; process validation and bounded waits live in Python.
set -euo pipefail
cd "$(dirname "$0")"
PYTHON="${ROBLOX_PYTHON:-$PWD/.venv/bin/python}"
if [ ! -x "$PYTHON" ]; then
    echo "Missing Python environment. Run ./setup_mac.sh first." >&2
    exit 1
fi
exec "$PYTHON" "$PWD/roblox_launcher.py" start "$@"
