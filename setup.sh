#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm install --ignore-scripts --no-audit --no-fund --cache .cache/npm
.venv/bin/python scripts/vendor.py
echo 'Hotovo. Spusťte ./start.sh.'
