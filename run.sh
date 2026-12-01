#!/usr/bin/env bash
# Quick-start: create venv, install deps, launch server
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
    python3 -m venv .venv
fi
source .venv/bin/activate
pip install -q -r requirements.txt

echo "Starting TN Rain server on http://localhost:8787"
echo "Open docs/index.html in a browser, or serve docs/ with:"
echo "  python3 -m http.server 8080 --directory docs"
python3 server.py
