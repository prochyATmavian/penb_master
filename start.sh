#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo 'Chybí virtuální prostředí. Spusťte ./setup.sh.' >&2
  exit 1
fi
if [ ! -f web/vendor/vue.js ]; then
  .venv/bin/python scripts/vendor.py
fi
export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-1}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"
export VECLIB_MAXIMUM_THREADS="${VECLIB_MAXIMUM_THREADS:-1}"
export MKL_NUM_THREADS="${MKL_NUM_THREADS:-1}"
echo 'RE:BUILD · http://127.0.0.1:8765'
exec .venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8765 --no-access-log
