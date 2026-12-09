#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
exec python3 studio/penb_codex.py
