#!/bin/bash
# Create/update this workspace's Python environment; does not launch Roblox.
set -euo pipefail
cd "$(dirname "$0")"
if [ "$(uname -s)" != Darwin ]; then
    echo "This setup script is for macOS." >&2
    exit 1
fi
BOOTSTRAP_PYTHON="${ROBLOX_BOOTSTRAP_PYTHON:-python3.12}"
if [ ! -x .venv/bin/python ]; then
    "$BOOTSTRAP_PYTHON" -m venv .venv
fi
.venv/bin/python -c 'import sys; assert sys.version_info[:2] == (3, 12), "Use a Python 3.12 virtual environment"'
.venv/bin/python -m pip install -r requirements-mac.txt
exec .venv/bin/python roblox_launcher.py check
